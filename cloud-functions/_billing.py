"""
Plan, promo-code, and usage-metering helpers for paid features.

Storage layout (blob storage via context.agent.store raw KV):
  promo:{CODE}                → JSON promo definition
  usage:{userId}:{YYYY-MM-DD} → JSON daily usage counters (UTC date key
                                gives natural day rollover; no TTL needed)

User record plan fields (on auth:user:{email}, see _auth.py):
  plan:          'free' | 'paid'          (missing → 'free', backward compatible)
  planSource:    'stripe' | 'promo' | 'manual'
  planExpiresAt: ms epoch | None          (None = lifetime)
  stripeCustomerId: str | None

Stripe is optional: checkout/webhook endpoints stay dormant until
STRIPE_SECRET_KEY (and STRIPE_WEBHOOK_SECRET) are set in the environment.
All Stripe calls use stdlib urllib — no new dependencies.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
import urllib.parse
import urllib.request

PLAN_FREE = "free"
PLAN_PAID = "paid"

PROMO_PREFIX = "promo:"
USAGE_PREFIX = "usage:"

FREE_DAILY_SEARCH_LIMIT = int(os.environ.get("USAGE_FREE_DAILY_LIMIT", "3"))


# ─── Plan resolution ───


def get_plan(record: dict | None) -> str:
    """Resolve the effective plan, honoring expiry. Missing plan → free."""
    if not record:
        return PLAN_FREE
    plan = record.get("plan") or PLAN_FREE
    if plan != PLAN_PAID:
        return PLAN_FREE
    expires = record.get("planExpiresAt")
    if isinstance(expires, (int, float)) and expires <= now_ms():
        return PLAN_FREE
    return PLAN_PAID


def upgrade_plan(record: dict, source: str, duration_days: int | None) -> dict:
    """Return an updated record with paid plan applied."""
    record["plan"] = PLAN_PAID
    record["planSource"] = source
    record["planExpiresAt"] = now_ms() + duration_days * 86_400_000 if duration_days else None
    return record


def plan_payload(record: dict) -> dict:
    """Plan fields exposed to the frontend."""
    return {
        "plan": get_plan(record),
        "planExpiresAt": record.get("planExpiresAt"),
    }


def now_ms() -> int:
    return int(time.time() * 1000)


# ─── Usage metering (daily, UTC) ───


def _today() -> str:
    return time.strftime("%Y-%m-%d", time.gmtime())


def _usage_key(user_id: str, day: str | None = None) -> str:
    return f"{USAGE_PREFIX}{user_id}:{day or _today()}"


def get_usage(store, user_id: str) -> int:
    raw = store.get(_usage_key(user_id))
    if not raw:
        return 0
    try:
        data = json.loads(raw)
        return int(data.get("searches", 0))
    except (TypeError, ValueError):
        return 0


def increment_usage(store, user_id: str) -> int:
    """Add one search to today's counter; returns the new count."""
    count = get_usage(store, user_id) + 1
    store.set(_usage_key(user_id), json.dumps({"searches": count}))
    return count


def usage_payload(store, user_id: str, plan: str) -> dict:
    """Usage summary for the frontend. Paid users get limit=None (unlimited)."""
    used = get_usage(store, user_id)
    return {
        "used": used,
        "limit": None if plan == PLAN_PAID else FREE_DAILY_SEARCH_LIMIT,
        "resetsAt": _next_midnight_ms(),
    }


def _next_midnight_ms() -> int:
    tomorrow = time.time() - (time.time() % 86_400) + 86_400
    return int(tomorrow * 1000)


# ─── Promo codes ───


def create_promo(store, code: str, duration_days: int | None, max_redemptions: int, note: str = "") -> dict:
    code = code.strip().upper()
    promo = {
        "code": code,
        "durationDays": duration_days,  # None = lifetime
        "maxRedemptions": max_redemptions,
        "redeemedCount": 0,
        "note": note,
        "createdAt": now_ms(),
    }
    store.set(PROMO_PREFIX + code, json.dumps(promo, ensure_ascii=False))
    return promo


def load_promo(store, code: str) -> dict | None:
    raw = store.get(PROMO_PREFIX + code.strip().upper())
    if not raw:
        return None
    try:
        promo = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return promo if isinstance(promo, dict) else None


def redeem_promo(store, promo: dict, record: dict) -> tuple[bool, str]:
    """
    Apply a promo to a user record. Returns (ok, error_message).
    Caller persists both the promo and the record on success.
    """
    redeemed = int(promo.get("redeemedCount", 0))
    max_redeem = promo.get("maxRedemptions")
    if isinstance(max_redeem, int) and max_redeem > 0 and redeemed >= max_redeem:
        return False, "This promo code has been fully redeemed."

    upgrade_plan(record, source="promo", duration_days=promo.get("durationDays"))
    promo["redeemedCount"] = redeemed + 1
    store.set(PROMO_PREFIX + promo["code"], json.dumps(promo, ensure_ascii=False))
    return True, ""


# ─── Stripe (dormant until configured) ───


def stripe_configured() -> bool:
    return bool(os.environ.get("STRIPE_SECRET_KEY", "").strip())


def _stripe_request(path: str, params: dict) -> dict:
    """Minimal Stripe API call via stdlib (form-encoded POST)."""
    key = os.environ["STRIPE_SECRET_KEY"].strip()
    body = urllib.parse.urlencode(params).encode("utf-8")
    req = urllib.request.Request(
        f"https://api.stripe.com{path}",
        data=body,
        headers={"Authorization": f"Bearer {key}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as res:  # noqa: S310 (fixed host)
        return json.loads(res.read().decode("utf-8"))


def create_checkout_session(email: str, user_id: str, success_url: str, cancel_url: str) -> dict:
    """Create a subscription Checkout Session; returns the Stripe response."""
    price_id = os.environ.get("STRIPE_PRICE_ID", "").strip()
    return _stripe_request("/v1/checkout/sessions", {
        "mode": "subscription",
        "customer_email": email,
        "line_items[0][price]": price_id,
        "line_items[0][quantity]": "1",
        "success_url": success_url,
        "cancel_url": cancel_url,
        "client_reference_id": user_id,
    })


def verify_webhook_signature(payload: bytes, sig_header: str, secret: str, tolerance_s: int = 300) -> bool:
    """Verify Stripe webhook signature (v1 HMAC-SHA256 scheme)."""
    try:
        parts = dict(item.split("=", 1) for item in sig_header.split(","))
        timestamp = parts["t"]
        signature = parts["v1"]
    except (KeyError, ValueError):
        return False
    if abs(time.time() - int(timestamp)) > tolerance_s:
        return False
    signed = f"{timestamp}.".encode("utf-8") + payload
    expected = hmac.new(secret.encode("utf-8"), signed, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)
