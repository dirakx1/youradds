"""Trial, Stripe webhook and checkout, top-up packs, HD, and the Higgsfield low-balance watch."""
import hashlib
import hmac
import json
import os
import time
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

from tests.test_plans import PlanCase, shared_key

SECRET = "whsec_test"


def sign(body: bytes, secret=SECRET, t=None):
    t = int(t or time.time())
    return f"t={t},v1=" + hmac.new(secret.encode(), f"{t}.".encode() + body, hashlib.sha256).hexdigest()


def stripe_env():
    return patch.dict(os.environ, {"STRIPE_SECRET_KEY": "sk_test_x", "STRIPE_WEBHOOK_SECRET": SECRET})


class BillingCase(PlanCase):
    def event(self, etype, obj, eid=None, **kw):
        body = json.dumps({"id": eid or f"evt_{etype}_{time.time_ns()}", "type": etype, "data": {"object": obj}}).encode()
        with stripe_env():
            return self.client.post("/api/billing/webhook", content=body, headers={"stripe-signature": sign(body, **kw)})

    def row(self):
        from app.db import session_scope
        from app.models import User
        with session_scope() as s:
            u = s.get(User, self.uid)
            return {c: getattr(u, c) for c in ("plan", "plan_status", "stripe_customer_id", "stripe_subscription_id", "plan_period_end")}

    def set_trial_end(self, delta_days):
        from app.db import session_scope
        from app.models import User
        with session_scope() as s:
            s.get(User, self.uid).trial_ends_at = (datetime.now(timezone.utc) + timedelta(days=delta_days)).strftime("%Y-%m-%d %H:%M:%S")


class TrialTests(BillingCase):
    def test_new_accounts_get_fourteen_days(self):
        from app import plans
        s = plans.summary(self.uid)
        self.assertEqual((s["plan"], s["trial_days_left"]), ("prueba", 14))

    def test_an_expired_trial_has_no_allowance_and_a_paid_plan_ignores_the_trial(self):
        from app import plans
        self.set_trial_end(-1)
        self.assertEqual(plans.summary(self.uid)["plan"], "vencida")
        with self.assertRaises(plans.PlanLimit):
            plans.reserve(self.uid, "bg", 1, "x")
        self.set_plan("arranque")
        self.assertEqual(plans.summary(self.uid)["plan"], "arranque")

    def test_the_gate_only_applies_when_billing_is_enforced_and_not_to_managed_accounts(self):
        from app import plans
        self.set_trial_end(-1)
        body = {"platforms": ["meta"], "product": "x", "language": "en"}
        self.assertNotEqual(self.client.post("/api/creatives/generate", json=body).status_code, 402)     # off by default
        with patch.dict(os.environ, {"BILLING_ENFORCED": "true"}):
            r = self.client.post("/api/creatives/generate", json=body)
            self.assertEqual(r.status_code, 402)
            self.assertIn("free trial has ended", r.json()["detail"])
            self.assertEqual(self.client.post("/api/chat", json={"message": "hi"}).status_code, 402)
            self.assertEqual(self.client.post("/api/campaigns/plan", json={}).status_code, 402)
            self.assertEqual(self.client.get("/api/billing").status_code, 200)       # the Plan page itself stays open
            self.set_plan("crece")
            self.assertNotEqual(self.client.post("/api/creatives/generate", json=body).status_code, 402)


class WebhookTests(BillingCase):
    def test_signature_rules(self):
        from app import billing
        body = b'{"a":1}'
        self.assertTrue(billing.verify(body, sign(body), SECRET))
        self.assertFalse(billing.verify(body, sign(body, secret="other"), SECRET))
        self.assertFalse(billing.verify(body + b" ", sign(body), SECRET))
        self.assertFalse(billing.verify(body, sign(body, t=time.time() - 3600), SECRET))      # replayed hours later
        self.assertFalse(billing.verify(body, "", SECRET))
        self.assertEqual(self.client.post("/api/billing/webhook", content=body).status_code, 400)

    def test_subscription_checkout_activates_the_plan_once(self):
        obj = {"id": "cs_1", "mode": "subscription", "client_reference_id": str(self.uid), "customer": "cus_1",
               "subscription": "sub_1", "metadata": {"user_id": str(self.uid), "plan": "crece"}}
        r = self.event("checkout.session.completed", obj, eid="evt_a")
        self.assertEqual((r.status_code, r.json()["duplicate"]), (200, False))
        self.assertEqual(self.row()["plan"], "crece")
        self.assertEqual((self.row()["stripe_customer_id"], self.row()["plan_status"]), ("cus_1", "active"))
        self.set_plan("pro")
        self.assertTrue(self.event("checkout.session.completed", obj, eid="evt_a").json()["duplicate"])
        self.assertEqual(self.row()["plan"], "pro")            # the replay changed nothing

    def test_a_forged_plan_name_is_ignored(self):
        obj = {"id": "cs_2", "mode": "subscription", "client_reference_id": str(self.uid), "customer": "cus_2",
               "subscription": "sub_2", "metadata": {"plan": "vencida"}}
        self.event("checkout.session.completed", obj)
        self.assertEqual(self.row()["plan"], "prueba")

    def test_subscription_lifecycle(self):
        sub = {"id": "sub_9", "customer": "cus_9", "status": "active", "current_period_end": 1900000000,
               "metadata": {"user_id": str(self.uid), "plan": "pro"}}
        self.event("customer.subscription.updated", sub)
        r = self.row()
        self.assertEqual((r["plan"], r["plan_status"], r["plan_period_end"]), ("pro", "active", "2030-03-17 17:46:40"))
        self.event("customer.subscription.updated", {**sub, "status": "past_due"})
        self.assertEqual((self.row()["plan"], self.row()["plan_status"]), ("pro", "past_due"))          # grace while Stripe retries
        with patch("app.billing.mailer.send") as send:
            self.event("invoice.payment_failed", {"id": "in_1", "subscription": "sub_9", "customer": "cus_9"})
            self.assertTrue(send.called)
        self.event("customer.subscription.deleted", sub)
        r = self.row()
        self.assertEqual((r["plan"], r["plan_status"], r["stripe_subscription_id"]), ("prueba", "canceled", None))

    def test_pack_payment_credits_video_seconds_once(self):
        from app import plans
        obj = {"id": "cs_p", "mode": "payment", "payment_status": "paid", "client_reference_id": str(self.uid),
               "customer": "cus_p", "metadata": {"user_id": str(self.uid), "pack": "video25"}}
        self.event("checkout.session.completed", obj, eid="evt_p1")
        self.event("checkout.session.completed", obj, eid="evt_p2")         # same payment under a new event id
        self.assertEqual(plans.summary(self.uid)["pack"]["video_s"], 25)
        self.event("checkout.session.completed", {**obj, "id": "cs_unpaid", "payment_status": "unpaid"})
        self.assertEqual(plans.summary(self.uid)["pack"]["video_s"], 25)

    def test_unknown_user_is_acknowledged_without_error(self):
        r = self.event("customer.subscription.deleted", {"id": "sub_x", "customer": "cus_x"})
        self.assertEqual(r.status_code, 200)


class CheckoutTests(BillingCase):
    def call(self, path, body=None):
        resp = MagicMock(status_code=200)
        resp.json.return_value = {"url": "https://checkout.stripe.test/s"}
        with stripe_env(), patch("app.billing.httpx.post", return_value=resp) as post:
            r = self.client.post(path, json=body or {})
        return r, post

    def test_not_configured_means_503(self):
        self.assertEqual(self.client.post("/api/billing/checkout", json={"plan": "pro"}).status_code, 503)
        self.assertFalse(self.client.get("/api/billing").json()["configured"])

    def test_subscription_checkout_sends_price_in_cop_centavos_and_metadata(self):
        r, post = self.call("/api/billing/checkout", {"plan": "crece"})
        self.assertEqual(r.json(), {"url": "https://checkout.stripe.test/s"})
        d = post.call_args.kwargs["data"]
        self.assertEqual((d["mode"], d["line_items[0][price_data][currency]"], d["line_items[0][price_data][unit_amount]"]),
                         ("subscription", "cop", "14900000"))
        self.assertEqual(d["line_items[0][price_data][recurring][interval]"], "month")
        self.assertEqual((d["metadata[plan]"], d["subscription_data[metadata][user_id]"], d["client_reference_id"]),
                         ("crece", str(self.uid), str(self.uid)))
        self.assertEqual(post.call_args.kwargs["auth"], ("sk_test_x", ""))

    def test_pack_checkout_and_bad_input(self):
        r, post = self.call("/api/billing/pack", {"pack": "video25"})
        d = post.call_args.kwargs["data"]
        self.assertEqual((d["mode"], d["line_items[0][price_data][unit_amount]"], d["metadata[pack]"]), ("payment", "5900000", "video25"))
        self.assertEqual(self.call("/api/billing/checkout", {"plan": "vencida"})[0].status_code, 400)
        self.assertEqual(self.call("/api/billing/pack", {"pack": "x"})[0].status_code, 400)

    def test_cannot_subscribe_twice_and_portal_needs_a_customer(self):
        self.assertEqual(self.call("/api/billing/portal")[0].status_code, 400)
        self.event("checkout.session.completed", {"id": "cs", "mode": "subscription", "client_reference_id": str(self.uid),
                                                   "customer": "cus_z", "subscription": "sub_z", "metadata": {"plan": "pro"}})
        self.assertEqual(self.call("/api/billing/checkout", {"plan": "crece"})[0].status_code, 409)
        r, post = self.call("/api/billing/portal")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(post.call_args.kwargs["data"]["customer"], "cus_z")

    def test_stripe_errors_are_not_leaked(self):
        resp = MagicMock(status_code=400, text="secret detail")
        with stripe_env(), patch("app.billing.httpx.post", return_value=resp):
            r = self.client.post("/api/billing/checkout", json={"plan": "pro"})
        self.assertEqual(r.status_code, 502)
        self.assertNotIn("secret detail", r.text)


class PackAllowanceTests(BillingCase):
    def grant(self, n):
        from app import plans
        from app.db import session_scope
        with session_scope() as s:
            plans.grant(s, self.uid, "video_s", n, f"t{time.time_ns()}")

    def test_monthly_allowance_is_used_before_the_pack_and_refunds_return_the_pack_first(self):
        from app import plans
        self.set_plan("arranque")           # 15 s a month
        self.grant(25)
        self.assertEqual(plans.summary(self.uid)["available"]["video_s"], 40)
        plans.reserve(self.uid, "video_s", 20, "a")          # 15 monthly + 5 from the pack
        s = plans.summary(self.uid)
        self.assertEqual((s["remaining"]["video_s"], s["pack"]["video_s"]), (0, 20))
        plans.refund(self.uid, "video_s", "a", 3)            # pack first
        s = plans.summary(self.uid)
        self.assertEqual((s["remaining"]["video_s"], s["pack"]["video_s"]), (0, 23))
        plans.refund(self.uid, "video_s", "a")
        s = plans.summary(self.uid)
        self.assertEqual((s["remaining"]["video_s"], s["pack"]["video_s"]), (15, 25))
        plans.refund(self.uid, "video_s", "a")               # idempotent
        self.assertEqual(plans.summary(self.uid)["available"]["video_s"], 40)

    def test_pack_carries_over_to_next_month_and_covers_what_the_plan_cannot(self):
        from app import plans
        self.set_plan("prueba")
        self.grant(25)
        plans.reserve(self.uid, "video_s", 25, "b")
        with self.assertRaises(plans.PlanLimit):
            plans.reserve(self.uid, "video_s", 1, "c")

    def test_a_pack_works_for_an_expired_trial(self):
        from app import plans
        self.set_trial_end(-1)
        self.grant(10)
        plans.reserve(self.uid, "video_s", 10, "d")


class HdTests(BillingCase):
    VID = {"platforms": ["meta"], "formats": ["meta:reel"], "product": "Shoes", "language": "en", "theme": "purple",
           "duration": 5, "subject_hint": "none"}

    def test_hd_uses_about_five_times_the_seconds_and_has_its_own_cap(self):
        from app import videos
        self.set_plan("pro")
        a, b = shared_key()
        with a, b:
            sd = self.client.post("/api/videos/estimate", json={**self.VID, "resolution": "480p"}).json()
            hd = self.client.post("/api/videos/estimate", json={**self.VID, "resolution": "1080p"}).json()
        self.assertEqual(sd["allowance"]["needed"], 5)
        self.assertTrue(26 <= hd["allowance"]["needed"] <= 30, hd["allowance"])
        self.assertEqual((sd["cap_usd"], hd["cap_usd"]), (3.0, 8.0))
        self.assertFalse(hd["hd_as_720p"])

    def test_hd_is_made_at_720p_for_a_photo_with_a_person_and_priced_that_way(self):
        from app import imagegen
        self.assertEqual(imagegen.estimate_avatar_usd("9:16", 5, "1080p"), imagegen.estimate_avatar_usd("9:16", 5, "720p"))
        self.assertEqual(imagegen._abody("p", "u", "9:16", 5, "1080p")["resolution"], "720p")

    def test_unknown_resolution_is_refused(self):
        a, b = shared_key()
        with a, b:
            r = self.client.post("/api/videos/estimate", json={**self.VID, "resolution": "4k"})
        self.assertEqual(r.status_code, 400)


class WatchTests(BillingCase):
    def setUp(self):
        super().setUp()
        self.env = patch.dict(os.environ, {"HIGGSFIELD_API_KEY": "id:secret", "STAFF_EMAILS": "boss@example.test"})
        self.flag = patch("app.config.SHARED_HIGGSFIELD", True)
        self.env.start(); self.flag.start()
        self.addCleanup(self.env.stop); self.addCleanup(self.flag.stop)
        from app import hfwatch
        hfwatch.clear_alert()

    def test_inactive_unless_the_server_key_is_shared(self):
        from app import hfwatch
        with patch("app.config.SHARED_HIGGSFIELD", False):
            self.assertFalse(hfwatch.active())
            self.assertIsNone(hfwatch.check())

    def test_estimated_balance_subtracts_ledger_spend_since_the_baseline(self):
        from app import hfwatch, plans
        self.set_plan("pro")
        self.assertIsNone(hfwatch.status()["estimated_usd"])
        with patch("app.hfwatch.mailer.send"):
            self.client.post(f"/api/staff/higgsfield-balance", json={"usd": 100})       # not staff
        with patch.dict(os.environ, {"STAFF_EMAILS": "one@example.test"}), patch("app.hfwatch.mailer.send"):
            r = self.client.post("/api/staff/higgsfield-balance", json={"usd": 100})
            self.assertEqual(r.status_code, 200)
            plans.reserve(self.uid, "video_s", 10, "w1")           # 10 s at $0.216
            plans.reserve(self.uid, "scene", 2, "w2")              # 2 scenes at $0.373
            self.assertAlmostEqual(hfwatch.status()["estimated_usd"], 100 - 2.16 - 0.746, places=2)
            plans.refund(self.uid, "video_s", "w1")
            self.assertAlmostEqual(hfwatch.status()["estimated_usd"], 100 - 0.746, places=2)

    def test_low_estimate_raises_one_alert_and_one_email_a_day_then_clears(self):
        from app import hfwatch
        with patch.dict(os.environ, {"STAFF_EMAILS": "one@example.test"}), patch("app.hfwatch.mailer.send") as send, \
                patch("app.health.check_higgsfield", return_value={"state": "ok"}):
            self.client.post("/api/staff/higgsfield-balance", json={"usd": 10})
            self.assertEqual(send.call_count, 1)
            self.assertIn("below", hfwatch.status()["alert"]["reason"])
            hfwatch.check(); hfwatch.check()
            self.assertEqual(send.call_count, 1)          # throttled to one email per day
            later = datetime.now(timezone.utc) + timedelta(hours=25)
            self.assertTrue(hfwatch.raise_alert("still low", later))
            self.assertEqual(send.call_count, 2)
            self.client.post("/api/staff/higgsfield-balance", json={"usd": 500})
            self.assertIsNone(hfwatch.status()["alert"])
            self.assertIsNone(hfwatch.check())

    def test_empty_balance_probe_and_a_refused_generation_both_alert_staff(self):
        from app import hfwatch
        with patch("app.hfwatch.mailer.send") as send, patch("app.health.check_higgsfield", return_value={"state": "no_balance"}):
            self.assertIn("empty", hfwatch.check())
            self.assertEqual(hfwatch.status()["alert"]["reason"], "Higgsfield reports that the account balance is empty.")
        hfwatch.clear_alert()
        with patch("app.hfwatch.mailer.send") as send:
            hfwatch.note_low_balance("someone:elses-key")           # a customer's own key: not our problem
            self.assertIsNone(hfwatch.status()["alert"])
            hfwatch.note_low_balance("id:secret")                   # the server key
            self.assertIn("refused", hfwatch.status()["alert"]["reason"])

    def test_imagegen_reports_balance_refusals_for_the_server_key(self):
        from app import imagegen
        resp = MagicMock(status_code=402, text="")
        with patch("app.hfwatch.note_low_balance") as note:
            with self.assertRaises(imagegen.ImageGenError):
                imagegen._check(resp, "id:secret")
            note.assert_called_once_with("id:secret")

    def test_staff_endpoints_need_staff(self):
        self.assertEqual(self.client.get("/api/staff/alerts").status_code, 403)
        with patch.dict(os.environ, {"STAFF_EMAILS": "one@example.test"}):
            r = self.client.get("/api/staff/alerts").json()["higgsfield"]
            self.assertTrue(r["active"])
            self.assertEqual(self.client.post("/api/staff/higgsfield-balance", json={"usd": "abc"}).status_code, 400)


if __name__ == "__main__":
    unittest.main()
