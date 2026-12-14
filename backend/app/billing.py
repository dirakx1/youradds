"""Stripe billing: monthly subscriptions (Arranque, Crece, Pro) and the prepaid video pack, through Stripe Checkout.

No card data ever touches youradds. The browser is sent to Stripe's hosted pages, and Stripe tells us what happened
through a signed webhook (the only thing that changes a plan or credits a pack). Needs STRIPE_SECRET_KEY and
STRIPE_WEBHOOK_SECRET; without them the Plan page shows that payments are not enabled and nothing can be bought.
Prices are created inline (COP, IVA included) so no products have to be set up in the Stripe dashboard.
"""
import hashlib
import hmac
import json
import logging
import time
from datetime import datetime, timezone

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert

from . import mailer, notify, plans
from .auth import current_user
from .config import env
from .db import session_scope
from .models import BillingEvent, User

log = logging.getLogger("yourads.billing")
API = "https://api.stripe.com/v1"
TOLERANCE = 300                      # seconds a webhook signature stays valid

router = APIRouter(prefix="/api/billing")
public = APIRouter(prefix="/api/billing")      # Stripe calls this one: authenticated by signature


def configured() -> bool:
    return bool(env("STRIPE_SECRET_KEY").strip() and env("STRIPE_WEBHOOK_SECRET").strip())


def _post(path: str, data: dict) -> dict:
    if not configured():
        raise HTTPException(503, "Payments are not enabled yet")
    try:
        r = httpx.post(f"{API}/{path}", data=data, auth=(env("STRIPE_SECRET_KEY").strip(), ""), timeout=30)
    except httpx.HTTPError:
        raise HTTPException(502, "Could not reach the payment provider, try again") from None
    if r.status_code >= 400:
        log.error("stripe %s -> %s %s", path, r.status_code, r.text[:300])      # never returned to the browser
        raise HTTPException(502, "The payment provider refused the request")
    return r.json()


def _amount(cop: int) -> str:
    return str(cop * 100)             # Stripe counts Colombian pesos in centavos


def _back(path: str) -> str:
    return f"{notify._base()}/{path}"


def _line(name: str, cop: int, recurring: bool) -> dict:
    d = {"line_items[0][quantity]": "1", "line_items[0][price_data][currency]": "cop",
         "line_items[0][price_data][unit_amount]": _amount(cop), "line_items[0][price_data][product_data][name]": name}
    if recurring:
        d["line_items[0][price_data][recurring][interval]"] = "month"
    return d


def _who(user: dict, acc: dict) -> dict:
    return {"customer": acc["stripe_customer_id"]} if acc["stripe_customer_id"] else {"customer_email": user["email"]}


# ---------- signed-in endpoints ----------
@router.get("")
def state(user: dict = Depends(current_user)):
    s = plans.summary(user["id"])
    acc = plans.account(user["id"])
    return {"configured": configured(), "enforced": plans.enforced(), "plan": s["plan"], "stored_plan": s["stored_plan"],
            "status": acc["plan_status"], "trial_days_left": s["trial_days_left"], "trial_ends_at": acc["trial_ends_at"],
            "renews_at": acc["plan_period_end"], "subscribed": bool(acc["stripe_subscription_id"]),
            "limits": plans.PLANS, "prices_cop": plans.PRICES_COP, "packs": plans.PACKS,
            "used": s["used"], "remaining": s["remaining"], "pack": s["pack"], "metered": s["metered"]}


class CheckoutIn(BaseModel):
    plan: str


@router.post("/checkout")
def checkout(body: CheckoutIn, user: dict = Depends(current_user)):
    if body.plan not in plans.SELLABLE:
        raise HTTPException(400, "unknown plan")
    acc = plans.account(user["id"])
    if acc["stripe_subscription_id"]:
        raise HTTPException(409, "You already have a subscription: change or cancel it from Manage billing")
    meta = {"user_id": str(user["id"]), "plan": body.plan}
    data = {"mode": "subscription", "client_reference_id": str(user["id"]), "locale": "es",
            "success_url": _back("#plan?paid=1"), "cancel_url": _back("#plan"), **_who(user, acc),
            **_line(f"youradds {body.plan.capitalize()} (monthly)", plans.PRICES_COP[body.plan], True),
            **{f"metadata[{k}]": v for k, v in meta.items()}, **{f"subscription_data[metadata][{k}]": v for k, v in meta.items()}}
    return {"url": _post("checkout/sessions", data)["url"]}


class PackIn(BaseModel):
    pack: str = "video25"


@router.post("/pack")
def buy_pack(body: PackIn, user: dict = Depends(current_user)):
    pack = plans.PACKS.get(body.pack)
    if not pack:
        raise HTTPException(400, "unknown pack")
    acc = plans.account(user["id"])
    meta = {"user_id": str(user["id"]), "pack": body.pack}
    data = {"mode": "payment", "client_reference_id": str(user["id"]), "locale": "es",
            "success_url": _back("#plan?pack=1"), "cancel_url": _back("#plan"), **_who(user, acc),
            **_line(f"youradds video pack: {pack['amount']} s of video", pack["cop"], False),
            **({"customer_creation": "always"} if not acc["stripe_customer_id"] else {}),
            **{f"metadata[{k}]": v for k, v in meta.items()}, **{f"payment_intent_data[metadata][{k}]": v for k, v in meta.items()}}
    return {"url": _post("checkout/sessions", data)["url"]}


@router.post("/portal")
def portal(user: dict = Depends(current_user)):
    acc = plans.account(user["id"])
    if not acc["stripe_customer_id"]:
        raise HTTPException(400, "You have no billing account yet")
    return {"url": _post("billing_portal/sessions", {"customer": acc["stripe_customer_id"], "return_url": _back("#plan")})["url"]}


# ---------- webhook ----------
def verify(payload: bytes, header: str, secret: str, now: float | None = None) -> bool:
    """Stripe-Signature: t=<unix>,v1=<hmac sha256 of "<t>.<payload>">[,v1=...]. Constant-time compare, 5 minute window."""
    parts = [p.partition("=") for p in (header or "").split(",")]
    stamp = next((v for k, _, v in parts if k == "t"), "")
    sigs = [v for k, _, v in parts if k == "v1"]
    if not stamp.isdigit() or not sigs or abs((now or time.time()) - int(stamp)) > TOLERANCE:
        return False
    expected = hmac.new(secret.encode(), f"{stamp}.".encode() + payload, hashlib.sha256).hexdigest()
    return any(hmac.compare_digest(expected, s) for s in sigs)


def _ts(unix) -> str | None:
    try:
        return datetime.fromtimestamp(int(unix), timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError, OverflowError):
        return None


def _period_end(sub: dict):
    return sub.get("current_period_end") or next((i.get("current_period_end") for i in (sub.get("items") or {}).get("data", [])
                                                  if i.get("current_period_end")), None)


def _user_id(session, obj: dict) -> int | None:
    meta = obj.get("metadata") or {}
    for raw in (obj.get("client_reference_id"), meta.get("user_id")):
        if raw and str(raw).isdigit():
            return int(raw)
    for col, val in ((User.stripe_subscription_id, obj.get("subscription") or obj.get("id")), (User.stripe_customer_id, obj.get("customer"))):
        if val:
            found = session.scalar(select(User.id).where(col == val))
            if found:
                return found
    return None


def _apply(session, etype: str, obj: dict) -> list:
    """Change the account for one verified event. Returns emails to send after the transaction commits."""
    uid = _user_id(session, obj)
    if uid is None:
        return []
    mail = []
    if etype == "checkout.session.completed":
        meta = obj.get("metadata") or {}
        if obj.get("mode") == "subscription" and meta.get("plan") in plans.SELLABLE:
            session.execute(update(User).where(User.id == uid).values(
                plan=meta["plan"], plan_status="active", stripe_customer_id=obj.get("customer"),
                stripe_subscription_id=obj.get("subscription")))
        elif obj.get("mode") == "payment" and obj.get("payment_status") == "paid" and meta.get("pack") in plans.PACKS:
            pack = plans.PACKS[meta["pack"]]
            plans.grant(session, uid, pack["kind"], pack["amount"], f"stripe:{obj.get('id')}")
            if obj.get("customer"):
                session.execute(update(User).where(User.id == uid, User.stripe_customer_id.is_(None))
                                .values(stripe_customer_id=obj["customer"]))
    elif etype in ("customer.subscription.created", "customer.subscription.updated"):
        status, plan = obj.get("status"), (obj.get("metadata") or {}).get("plan")
        if status in ("active", "trialing") and plan in plans.SELLABLE:
            session.execute(update(User).where(User.id == uid).values(
                plan=plan, plan_status=status, stripe_subscription_id=obj.get("id"), stripe_customer_id=obj.get("customer"),
                plan_period_end=_ts(_period_end(obj))))
        elif status == "past_due":
            session.execute(update(User).where(User.id == uid).values(plan_status="past_due"))
        elif status in ("canceled", "unpaid", "incomplete_expired"):
            session.execute(update(User).where(User.id == uid).values(plan="prueba", plan_status=status, plan_period_end=None,
                                                                      stripe_subscription_id=None))
    elif etype == "customer.subscription.deleted":
        session.execute(update(User).where(User.id == uid).values(plan="prueba", plan_status="canceled", plan_period_end=None,
                                                                  stripe_subscription_id=None))
    elif etype == "invoice.paid":
        session.execute(update(User).where(User.id == uid, User.stripe_subscription_id.is_not(None)).values(plan_status="active"))
    elif etype == "invoice.payment_failed":
        session.execute(update(User).where(User.id == uid, User.stripe_subscription_id.is_not(None)).values(plan_status="past_due"))
        mail.append(uid)
    return mail


@public.post("/webhook")
async def webhook(request: Request):
    payload = await request.body()
    secret = env("STRIPE_WEBHOOK_SECRET").strip()
    if not secret or not verify(payload, request.headers.get("stripe-signature", ""), secret):
        raise HTTPException(400, "invalid signature")
    try:
        event = json.loads(payload)
        eid, etype, obj = event["id"], event["type"], event["data"]["object"]
    except (ValueError, KeyError, TypeError):
        raise HTTPException(400, "malformed event") from None
    with session_scope() as session:
        fresh = session.execute(insert(BillingEvent).values(id=eid, type=etype).on_conflict_do_nothing()
                                .returning(BillingEvent.id)).scalar_one_or_none() is not None
        mail = _apply(session, etype, obj) if fresh else []
    for uid in mail:
        _payment_failed_email(uid)
    return {"ok": True, "duplicate": not fresh}


def _payment_failed_email(uid: int) -> None:
    acc = notify._account(uid)
    if acc and acc.get("email"):
        mailer.send([acc["email"]], "No pudimos cobrar tu plan / We could not charge your plan",
                    f"No pudimos cobrar tu suscripción de youradds. Actualiza tu método de pago en {notify._base()}/#plan.\n\n"
                    f"We could not charge your youradds subscription. Update your payment method at {notify._base()}/#plan.")
