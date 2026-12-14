"""Plan allowances for what youradds pays for (Higgsfield on the server key): reserve, refund, month boundary,
metering only on the shared key, and the video and scene endpoints."""
import base64
import io
import os
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from PIL import Image

from tests.support import ApiTestCase


def shared_key():
    return patch.multiple("app.creds", SHARED_HIGGSFIELD=True), patch.dict(os.environ, {"HIGGSFIELD_API_KEY": "id:secret"})


class UnitsTests(unittest.TestCase):
    def test_a_standard_clip_is_five_seconds(self):
        from app import plans
        self.assertEqual(plans.video_units(1.08), 5)
        self.assertEqual(plans.video_units(0.01), 1)
        self.assertGreater(plans.video_units(2.43), 10)        # a dearer clip uses more of the allowance

    def test_plans_match_the_pricing_draft(self):
        from app import plans
        self.assertEqual({k: v["video_s"] for k, v in plans.PLANS.items()},
                         {"prueba": 0, "arranque": 15, "crece": 25, "pro": 50, "vencida": 0})
        self.assertEqual({k: v["scene"] for k, v in plans.PLANS.items()},
                         {"prueba": 0, "arranque": 0, "crece": 10, "pro": 20, "vencida": 0})


class PlanCase(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.uid = self.user_ids["user_one"]

    def set_plan(self, plan):
        from app.db import session_scope
        from app.models import User
        with session_scope() as session:
            session.get(User, self.uid).plan = plan

    def left(self, kind="video_s"):
        from app import plans
        return plans.summary(self.uid)["remaining"][kind]


class LedgerTests(PlanCase):
    def test_new_accounts_start_on_prueba_with_no_video(self):
        from app import plans
        self.assertEqual(plans.plan_of(self.uid), "prueba")
        self.assertEqual(self.left(), 0)

    def test_reserve_refund_and_the_limit(self):
        from app import plans
        self.set_plan("arranque")
        plans.reserve(self.uid, "video_s", 10, "a")
        self.assertEqual(self.left(), 5)
        with self.assertRaises(plans.PlanLimit) as c:
            plans.reserve(self.uid, "video_s", 6, "b")
        self.assertEqual(c.exception.status_code, 402)
        self.assertEqual(self.left(), 5)                       # a refused reservation takes nothing
        plans.reserve(self.uid, "video_s", 5, "c")
        self.assertEqual(self.left(), 0)
        plans.refund(self.uid, "video_s", "a")
        plans.refund(self.uid, "video_s", "a")                 # idempotent
        self.assertEqual(self.left(), 10)
        plans.refund(self.uid, "video_s", "c", 2)              # partial
        self.assertEqual(self.left(), 12)
        plans.refund(self.uid, "video_s", "c", 99)             # never more than was taken
        self.assertEqual(self.left(), 15)

    def test_kinds_are_separate_and_other_users_are_not_affected(self):
        from app import plans
        self.set_plan("crece")
        plans.reserve(self.uid, "scene", 10, "s")
        self.assertEqual((self.left("scene"), self.left("video_s")), (0, 25))
        with self.assertRaises(plans.PlanLimit):
            plans.reserve(self.uid, "scene", 1, "s2")
        other = self.user_ids["user_two"]
        self.assertEqual(plans.summary(other)["used"]["scene"], 0)

    def test_usage_resets_each_month(self):
        from app import plans
        from app.db import session_scope
        from app.models import UsageEvent
        self.set_plan("arranque")
        with session_scope() as session:
            session.add(UsageEvent(user_id=self.uid, kind="video_s", amount=15, period="2020-01", ref="old"))
        self.assertEqual(self.left(), 15)
        plans.reserve(self.uid, "video_s", 15, "now")
        self.assertEqual(self.left(), 0)

    def test_a_refund_goes_back_to_the_month_it_was_taken_from(self):
        from app import plans
        from app.db import session_scope
        from app.models import UsageEvent
        self.set_plan("arranque")
        with session_scope() as session:
            session.add(UsageEvent(user_id=self.uid, kind="video_s", amount=5, period="2020-01", ref="old"))
        plans.refund(self.uid, "video_s", "old")
        self.assertEqual(self.left(), 15)
        with session_scope() as session:
            from sqlalchemy import select
            periods = [p for p, in session.execute(select(UsageEvent.period).where(UsageEvent.ref == "old"))]
        self.assertEqual(periods, ["2020-01", "2020-01"])

    def test_metered_only_on_the_server_key(self):
        from app import creds, plans
        a, b = shared_key()
        with a, b:
            self.assertTrue(plans.metered(self.uid))
            self.assertEqual(creds.higgsfield_source(self.uid), "shared")
            creds._save(self.uid, "higgsfield", {"api_key": "own:key"})
            self.assertEqual(creds.higgsfield_source(self.uid), "own")
            self.assertFalse(plans.metered(self.uid))           # their own balance, their own limits
            self.assertEqual(creds.higgsfield_key(self.uid), "own:key")
        self.assertEqual(creds.higgsfield_source(self.user_ids["user_two"]), "")     # sharing off, no key

    def test_plan_endpoint_and_staff_can_change_the_plan(self):
        r = self.client.get("/api/plan").json()
        self.assertEqual((r["plan"], r["limits"]["video_s"], r["metered"]), ("prueba", 0, False))
        r = self.client.post(f"/api/staff/accounts/{self.uid}/plan", json={"plan": "pro"})
        self.assertEqual(r.status_code, 403)                    # not staff
        with patch.dict(os.environ, {"STAFF_EMAILS": "one@example.test"}):
            self.assertEqual(self.client.post(f"/api/staff/accounts/{self.uid}/plan", json={"plan": "nope"}).status_code, 400)
            self.assertEqual(self.client.post(f"/api/staff/accounts/{self.uid}/plan", json={"plan": "pro"}).json()["plan"], "pro")
        self.assertEqual(self.client.get("/api/plan").json()["limits"]["video_s"], 50)


def png_b64():
    buf = io.BytesIO()
    Image.new("RGBA", (240, 320), (200, 0, 0, 255)).save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()


class VideoAllowanceTests(PlanCase):
    VID = {"platforms": ["meta"], "formats": ["meta:reel"], "product": "Shoes", "language": "en", "theme": "purple",
           "duration": 5, "resolution": "480p", "subject_hint": "none"}

    def gen(self):
        with patch("app.videos.run_job"):
            return self.client.post("/api/videos/generate", json=self.VID)

    def test_prueba_cannot_make_video_on_the_server_key(self):
        a, b = shared_key()
        with a, b:
            r = self.gen()
        self.assertEqual(r.status_code, 402)
        self.assertIn("Prueba plan includes 0 video seconds", r.json()["detail"])

    def test_three_standard_clips_on_arranque_then_the_limit(self):
        self.set_plan("arranque")
        a, b = shared_key()
        with a, b:
            est = self.client.post("/api/videos/estimate", json=self.VID).json()
            self.assertEqual((est["metered"], est["allowance"]["needed"], est["allowance"]["remaining"]), (True, 5, 15))
            self.assertEqual([self.gen().status_code for _ in range(3)], [202, 202, 202])
            self.assertEqual(self.left(), 0)
            r = self.gen()
            self.assertEqual(r.status_code, 402)
        from app.db import session_scope
        from app.models import Video
        from sqlalchemy import func, select
        with session_scope() as session:
            self.assertEqual(session.scalar(select(func.count()).select_from(Video)), 3)      # the refused one made no rows

    def test_own_key_is_not_limited(self):
        from app import creds
        creds._save(self.uid, "higgsfield", {"api_key": "own:key"})
        a, b = shared_key()
        with a, b:
            self.assertEqual(self.gen().status_code, 202)         # prueba plan, but their own balance
            est = self.client.post("/api/videos/estimate", json=self.VID).json()
        self.assertFalse(est["metered"])
        self.assertEqual(self.left(), 0)

    def test_a_failed_clip_gives_the_seconds_back(self):
        from app import imagegen, videos
        self.set_plan("arranque")
        a, b = shared_key()
        with a, b:
            self.assertEqual(self.gen().status_code, 202)
            self.assertEqual(self.left(), 10)
            with patch.object(imagegen, "submit", side_effect=imagegen.ImageGenError("Higgsfield balance too low")), \
                    patch.object(videos, "_prepare_overlays", return_value=({}, {}, {})):
                from app.db import session_scope
                from app.models import Video
                from sqlalchemy import select
                with session_scope() as session:
                    ids = list(session.scalars(select(Video.id)))
                videos.run_job(ids)
        self.assertEqual(self.left(), 15)

    def test_a_timed_out_clip_keeps_its_seconds_until_it_ends(self):
        from app import imagegen, videos
        self.set_plan("arranque")
        a, b = shared_key()
        with a, b:
            self.gen()
            with patch.object(imagegen, "submit", return_value={"request_id": "r", "status_url": "u", "cancel_url": "c"}), \
                    patch.object(imagegen, "wait", side_effect=imagegen.ImageGenError("timed out")), \
                    patch.object(videos, "_prepare_overlays", return_value=({}, {}, {})):
                from app.db import session_scope
                from app.models import Video
                from sqlalchemy import select
                with session_scope() as session:
                    ids = list(session.scalars(select(Video.id)))
                videos.run_job(ids)
        self.assertEqual(self.left(), 10)                     # still may finish at Higgsfield

    def test_cancel_refunds(self):
        from app import imagegen
        self.set_plan("arranque")
        a, b = shared_key()
        with a, b:
            vid = self.gen().json()["videos"][0]
            from app.db import session_scope
            from app.models import Video
            with session_scope() as session:
                session.get(Video, vid).cancel_url = "c"
            with patch.object(imagegen, "cancel", return_value=True):
                self.assertEqual(self.client.post(f"/api/videos/{vid}/cancel").status_code, 200)
        self.assertEqual(self.left(), 15)


class SceneAllowanceTests(PlanCase):
    BASE = {"product": "Café 500 g", "language": "es", "headline": "Mi anuncio", "subheadline": "Texto", "cta": "Pídelo",
            "platforms": ["meta"], "product_scene": True}

    def post(self):
        return self.client.post("/api/creatives/generate", json={**self.BASE, "product_image": png_b64()})

    def test_premium_scenes_use_the_allowance_and_failures_are_refunded(self):
        from app import productscene
        a, b = shared_key()
        with a, b:
            self.set_plan("prueba")
            self.assertEqual(self.post().status_code, 402)
            self.set_plan("crece")
            with patch.object(productscene, "make", return_value=({}, 0.0, ["rejected"])) as make:
                self.assertEqual(self.post().status_code, 200)
                self.assertEqual(self.left("scene"), 10)       # no scene came back, nothing used
            ratios = {}
            def fake(photo, product, style, rs, key, limit=None):
                ratios["n"] = len(rs)
                return {r: Image.new("RGB", (100, 100)) for r in rs}, 0.0, []
            with patch.object(productscene, "make", side_effect=fake):
                self.assertEqual(self.post().status_code, 200)
            self.assertEqual(self.left("scene"), 10 - ratios["n"])

    def test_options_show_the_allowance(self):
        a, b = shared_key()
        with a, b:
            self.set_plan("pro")
            o = self.client.get("/api/creatives/options").json()
        self.assertEqual((o["allowance"]["plan"], o["allowance"]["metered"], o["allowance"]["remaining"]["scene"]), ("pro", True, 20))


if __name__ == "__main__":
    unittest.main()
