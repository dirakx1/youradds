"""Subscription plans and the monthly allowance for what youradds pays for.

Only generations made on the server's Higgsfield key are metered (creds.higgsfield_source == "shared"); a customer who
connects their own Higgsfield key spends their own balance and is not limited here. Allowances are reserved before a
generation starts and refunded when it fails, so a failed clip never costs the customer allowance.
Numbers come from docs/pricing-plans-draft.md (section 5); change them there and here together.

Free trial: 14 days from sign-up (users.trial_ends_at). When it ends without a paid plan the account is "vencida"
(expired): no allowance on the server key and, once BILLING_ENFORCED=true, no AI generation (require_active).
Top-up packs (credit_grants) add video seconds that do not reset monthly; the monthly plan allowance is used first.

Units:  video_s = standard video seconds (a 5 s 480p avatar clip = 5, priced at Higgsfield's rate: a dearer clip uses more),
        scene   = premium product scene images (one per aspect-ratio shape),
        bg      = standard scene backgrounds (one per aspect-ratio shape).
"""
import math
import sys
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select

from . import creds
from .auth import current_user, staff_user, audit
from .config import env
from .db import session_scope
from .models import CreditGrant, UsageEvent, User

PLANS = {
    #            video_s  scene  bg
    "prueba":    {"video_s": 0,  "scene": 0,  "bg": 10},
    "arranque":  {"video_s": 15, "scene": 0,  "bg": 40},
    "crece":     {"video_s": 25, "scene": 10, "bg": 150},
    "pro":       {"video_s": 50, "scene": 20, "bg": 500},
    "vencida":   {"video_s": 0,  "scene": 0,  "bg": 0},       # free trial ended, nothing paid (never assigned by hand)
}
SELLABLE = ("arranque", "crece", "pro")
PRICES_COP = {"arranque": 79000, "crece": 149000, "pro": 349000}      # per month, IVA included (docs/pricing-plans-draft.md)
PACKS = {"video25": {"kind": "video_s", "amount": 25, "cop": 59000}}  # 5 clips of 5 s
TRIAL_DAYS = 14
DEFAULT_PLAN = "prueba"
KINDS = ("video_s", "scene", "bg")
# USD per standard video second: a 5 s 480p 9:16 avatar clip is about $1.08 (the plan's "clip")
VIDEO_USD_PER_SECOND = 1.08 / 5


class PlanLimit(HTTPException):
    def __init__(self, detail: str):
        super().__init__(402, detail)


def period(now: datetime | None = None) -> str:
    return (now or datetime.now(timezone.utc)).strftime("%Y-%m")


def video_units(usd: float) -> int:
    """Allowance used by a video that Higgsfield bills at `usd`: seconds of a standard clip at the same price."""
    return max(1, math.ceil(usd / VIDEO_USD_PER_SECOND - 1e-9))


def _parse(ts: str | None) -> datetime | None:
    try:
        return datetime.strptime(ts, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc) if ts else None
    except ValueError:
        return None


def account(user_id: int) -> dict:
    with session_scope() as session:
        row = session.execute(select(User.plan, User.trial_ends_at, User.plan_status, User.plan_period_end,
                                     User.stripe_customer_id, User.stripe_subscription_id, User.mode)
                              .where(User.id == user_id)).mappings().one_or_none()
    return dict(row) if row else {"plan": DEFAULT_PLAN, "trial_ends_at": None, "plan_status": None, "plan_period_end": None,
                                   "stripe_customer_id": None, "stripe_subscription_id": None, "mode": "self"}


def effective(acc: dict, now: datetime | None = None) -> str:
    """The plan whose limits apply: the stored paid plan, the trial while it lasts, else 'vencida'."""
    plan = acc["plan"] if acc["plan"] in PLANS else DEFAULT_PLAN
    if plan != "prueba":
        return plan
    end = _parse(acc.get("trial_ends_at"))
    return "prueba" if end is None or (now or datetime.now(timezone.utc)) <= end else "vencida"


def trial_days_left(acc: dict, now: datetime | None = None) -> int | None:
    end = _parse(acc.get("trial_ends_at"))
    if acc["plan"] != "prueba" or end is None:
        return None
    return max(0, math.ceil((end - (now or datetime.now(timezone.utc))).total_seconds() / 86400))


def plan_of(user_id: int) -> str:
    return effective(account(user_id))


def enforced() -> bool:
    return env("BILLING_ENFORCED").lower() in ("1", "true", "yes")


def require_active(user: dict = Depends(current_user)) -> dict:
    """Dependency for the endpoints that spend our money (Claude, Higgsfield): an expired trial must choose a plan first.
    Off until BILLING_ENFORCED=true, and never applied to accounts youradds manages itself."""
    if enforced() and user.get("mode") != "managed" and plan_of(user["id"]) == "vencida":
        raise HTTPException(402, "Your free trial has ended. Choose a plan on the Plan page to keep creating.")
    return user


def metered(user_id: int) -> bool:
    """True when this user's generations run on youradds' Higgsfield account, so they use the plan allowance."""
    return creds.higgsfield_source(user_id) == "shared"


def used(session, user_id: int, now: datetime | None = None) -> dict:
    rows = session.execute(select(UsageEvent.kind, func.coalesce(func.sum(UsageEvent.amount), 0))
                           .where(UsageEvent.user_id == user_id, UsageEvent.period == period(now))
                           .group_by(UsageEvent.kind)).all()
    out = {k: 0 for k in KINDS}
    out.update({k: int(v) for k, v in rows})
    return out


def pack_balance(session, user_id: int, kind: str) -> int:
    granted = session.scalar(select(func.coalesce(func.sum(CreditGrant.amount), 0))
                             .where(CreditGrant.user_id == user_id, CreditGrant.kind == kind))
    taken = session.scalar(select(func.coalesce(func.sum(UsageEvent.amount), 0))
                           .where(UsageEvent.user_id == user_id, UsageEvent.kind == f"pack:{kind}"))
    return int(granted) - int(taken)


def summary(user_id: int) -> dict:
    acc = account(user_id)
    plan = effective(acc)
    with session_scope() as session:
        spent = used(session, user_id)
        packs = {k: max(0, pack_balance(session, user_id, k)) for k in KINDS}
    limits = PLANS[plan]
    remaining = {k: max(0, limits[k] - spent[k]) for k in KINDS}
    return {"plan": plan, "stored_plan": acc["plan"], "period": period(), "metered": metered(user_id),
            "trial_days_left": trial_days_left(acc), "limits": limits, "used": spent, "remaining": remaining,
            "pack": packs, "available": {k: remaining[k] + packs[k] for k in KINDS}}


NAMES = {"video_s": "video seconds", "scene": "premium product scenes", "bg": "scene backgrounds"}


def reserve(user_id: int, kind: str, amount: int, ref: str):
    """Take `amount` from this month's allowance (then from prepaid packs), all or nothing. Serialised per user so two
    requests at once cannot both pass the check. Raises PlanLimit (HTTP 402) when it does not fit."""
    if amount <= 0:
        return
    if kind not in KINDS:
        raise ValueError("unknown allowance kind")
    plan = plan_of(user_id)
    limit = PLANS[plan][kind]
    with session_scope() as session:
        session.execute(select(User.id).where(User.id == user_id).with_for_update()).scalar_one()
        plan_left = max(0, limit - used(session, user_id)[kind])
        pack = max(0, pack_balance(session, user_id, kind))
        if amount > plan_left + pack:
            extra = f" and {pack} in prepaid packs" if pack else ""
            raise PlanLimit(f"Your {plan.capitalize()} plan includes {limit} {NAMES[kind]} per month; {plan_left} are left "
                            f"this month{extra}, and this needs {amount}. Upgrade your plan, buy a top-up pack or connect "
                            "your own Higgsfield key.")
        from_plan = min(amount, plan_left)
        if from_plan:
            session.add(UsageEvent(user_id=user_id, kind=kind, amount=from_plan, period=period(), ref=ref))
        if amount - from_plan:
            session.add(UsageEvent(user_id=user_id, kind=f"pack:{kind}", amount=amount - from_plan, period=period(), ref=ref))


def refund(user_id: int, kind: str, ref: str, amount: int | None = None):
    """Give back a reservation (all of it, or `amount`; packs first, since they do not reset). Idempotent per
    reference: never refunds more than is still outstanding for it. Goes back to the month it was taken from."""
    with session_scope() as session:
        rows = session.execute(select(UsageEvent.kind, UsageEvent.amount, UsageEvent.period)
                               .where(UsageEvent.user_id == user_id, UsageEvent.kind.in_((kind, f"pack:{kind}")),
                                      UsageEvent.ref == ref)).all()
        pack = sum(a for k, a, _ in rows if k.startswith("pack:"))
        base = sum(a for k, a, _ in rows if not k.startswith("pack:"))
        give = pack + base if amount is None else min(amount, pack + base)
        if give <= 0:
            return
        period_ = rows[0][2]
        from_pack = min(give, pack)
        if from_pack:
            session.add(UsageEvent(user_id=user_id, kind=f"pack:{kind}", amount=-from_pack, period=period_, ref=ref))
        if give - from_pack:
            session.add(UsageEvent(user_id=user_id, kind=kind, amount=-(give - from_pack), period=period_, ref=ref))


def grant(session, user_id: int, kind: str, amount: int, ref: str) -> bool:
    """Credit a prepaid pack. False when this payment was already credited."""
    if session.scalar(select(CreditGrant.id).where(CreditGrant.ref == ref)):
        return False
    session.add(CreditGrant(user_id=user_id, kind=kind, amount=amount, ref=ref))
    return True


router = APIRouter(prefix="/api/plan")
staff_router = APIRouter(prefix="/api/staff")


@router.get("")
def my_plan(user: dict = Depends(current_user)):
    return summary(user["id"])


@staff_router.post("/accounts/{account_id}/plan")
def staff_set_plan(account_id: int, body: dict, user: dict = Depends(staff_user)):
    plan = (body or {}).get("plan")
    if plan not in PLANS or plan == "vencida":
        raise HTTPException(400, f"plan must be one of {', '.join(p for p in PLANS if p != 'vencida')}")
    with session_scope() as session:
        account = session.get(User, account_id)
        if not account:
            raise HTTPException(404, "account not found")
        account.plan = plan
    audit(user, account_id, f"set plan {plan}")
    return {"id": account_id, "plan": plan}


if __name__ == "__main__":      # python -m app.plans set <user id or email> <plan>
    if len(sys.argv) == 4 and sys.argv[1] == "set" and sys.argv[3] in PLANS and sys.argv[3] != "vencida":
        who = sys.argv[2]
        with session_scope() as session:
            account = (session.get(User, int(who)) if who.isdigit()
                       else session.scalar(select(User).where(func.lower(User.email) == who.lower())))
            if not account:
                sys.exit("no such account")
            account.plan = sys.argv[3]
            print(f"{account.email}: plan {sys.argv[3]}")
    else:
        sys.exit(f"usage: python -m app.plans set <user id or email> <{'|'.join(p for p in PLANS if p != 'vencida')}>")
