"""Low-balance watch for the Higgsfield account youradds pays with (the server key).

Higgsfield has no balance endpoint, so three signals are combined:
  1. a generation on the server key was refused for balance (note_low_balance, called by imagegen),
  2. an hourly probe says the balance is empty (the same status check the Connections page uses),
  3. an estimate: the balance staff last entered, minus what the usage ledger has spent since (USD_PER_UNIT).
Any of them raises one alert: an email to staff (at most one per day while it lasts) and a banner for staff in the app.
Only active while SHARED_HIGGSFIELD is on and the server key is set.
"""
import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select

from . import config, creds, mailer, notify, plans
from .auth import audit, staff_user
from .config import env
from .db import session_scope
from .models import Setting, UsageEvent

log = logging.getLogger("yourads.hfwatch")
EVERY = 3600
EMAIL_EVERY = timedelta(hours=24)
# what one unit of each allowance costs us at Higgsfield (video second: $1.08 per 5 s clip; scene: measured 2K price;
# background: ASSUMED, not measured)
USD_PER_UNIT = {"video_s": plans.VIDEO_USD_PER_SECOND, "scene": 0.373, "bg": 0.05}
BALANCE, ALERT = "hf_balance", "hf_alert"

router = APIRouter(prefix="/api/staff")


def threshold() -> float:
    try:
        return float(env("HIGGSFIELD_LOW_USD") or 25)
    except ValueError:
        return 25.0


def active() -> bool:
    return bool(config.SHARED_HIGGSFIELD and creds._server_higgsfield_key())


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _get(session, key: str) -> dict | None:
    raw = session.scalar(select(Setting.value).where(Setting.key == key))
    try:
        return json.loads(raw) if raw else None
    except ValueError:
        return None


def _put(session, key: str, value: dict | None):
    row = session.get(Setting, key)
    if value is None:
        if row:
            session.delete(row)
    elif row:
        row.value = json.dumps(value)
    else:
        session.add(Setting(key=key, value=json.dumps(value)))


def spent_since(session, since: str) -> float:
    rows = session.execute(select(UsageEvent.kind, UsageEvent.amount).where(UsageEvent.created_at >= since)).all()
    return round(sum(a * USD_PER_UNIT.get(k.removeprefix("pack:"), 0) for k, a in rows), 4)


def estimated_balance(session) -> float | None:
    base = _get(session, BALANCE)
    return None if not base else round(base["usd"] - spent_since(session, base["at"]), 2)


def status() -> dict:
    with session_scope() as session:
        base, alert = _get(session, BALANCE), _get(session, ALERT)
        est = estimated_balance(session)
    return {"active": active(), "threshold_usd": threshold(), "baseline": base, "estimated_usd": est, "alert": alert}


def raise_alert(reason: str, now: datetime | None = None) -> bool:
    """Record the alert and email staff unless they were already emailed in the last 24 h. Returns whether it emailed."""
    now = now or datetime.now(timezone.utc)
    with session_scope() as session:
        cur = _get(session, ALERT) or {}
        last = cur.get("emailed_at")
        due = not last or now - datetime.strptime(last, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc) >= EMAIL_EVERY
        _put(session, ALERT, {"reason": reason, "since": cur.get("since") or _now(), "updated": _now(),
                              "emailed_at": now.strftime("%Y-%m-%d %H:%M:%S") if due else last})
    if due:
        to = sorted(config.staff_emails())
        if to:
            mailer.send(to, "Saldo de Higgsfield bajo / Higgsfield balance low",
                        f"{reason}\n\nSin saldo, los videos y escenas de los clientes fallan. Recarga la cuenta de Higgsfield y actualiza el saldo en {notify._base()}/#staff.\n\n"
                        f"Without balance, customers' videos and scenes fail. Top up the Higgsfield account and update the balance at {notify._base()}/#staff.")
    return due


def clear_alert():
    with session_scope() as session:
        _put(session, ALERT, None)


def note_low_balance(key: str) -> None:
    """Called when Higgsfield refuses a generation for balance. Only the server key is our business."""
    try:
        if active() and key == creds._server_higgsfield_key():
            raise_alert("Higgsfield refused a generation: the account balance is too low.")
    except Exception:
        log.exception("could not record the low-balance alert")


def check() -> str | None:
    """One pass of the watch. Returns the reason raised, or None when everything looks fine."""
    if not active():
        return None
    reason = None
    try:
        from . import health
        if health.check_higgsfield({"api_key": creds._server_higgsfield_key()}).get("state") == "no_balance":
            reason = "Higgsfield reports that the account balance is empty."
    except Exception:
        log.exception("balance probe failed")
    if reason is None:
        with session_scope() as session:
            est = estimated_balance(session)
        if est is not None and est < threshold():
            reason = f"Estimated Higgsfield balance is ${max(est, 0):.2f}, below the ${threshold():.0f} alert level."
    if reason:
        raise_alert(reason)
    else:
        clear_alert()
    return reason


async def loop():
    while True:
        await asyncio.sleep(EVERY)
        try:
            await asyncio.to_thread(check)
        except Exception:
            log.exception("higgsfield watch failed")


@router.get("/alerts")
def alerts(user: dict = Depends(staff_user)):
    return {"higgsfield": status()}


@router.post("/higgsfield-balance")
def set_balance(body: dict, user: dict = Depends(staff_user)):
    try:
        usd = round(float((body or {}).get("usd")), 2)
    except (TypeError, ValueError):
        raise HTTPException(400, "usd must be a number") from None
    if not 0 <= usd <= 1_000_000:
        raise HTTPException(400, "usd out of range")
    with session_scope() as session:
        _put(session, BALANCE, {"usd": usd, "at": _now()})
    audit(user, user["id"], f"set higgsfield balance {usd}")
    if usd >= threshold():
        clear_alert()
    else:
        raise_alert(f"Higgsfield balance set to ${usd:.2f}, below the ${threshold():.0f} alert level.")
    return status()
