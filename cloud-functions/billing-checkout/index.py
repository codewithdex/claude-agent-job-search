"""
Billing checkout handler — EdgeOne Makers Python cloud function.

POST /billing-checkout
  Body:    { token, successUrl?, cancelUrl? }
  Returns: { url }            → redirect the user to Stripe Checkout
  Errors:  401 invalid session · 503 Stripe not configured

Dormant until these are set in the Makers console environment:
  STRIPE_SECRET_KEY   — Stripe secret API key
  STRIPE_PRICE_ID     — price ID of the subscription plan
The promo-code path works without any of this.
"""

import json
import os
import sys
from http.server import BaseHTTPRequestHandler

_PARENT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PARENT_DIR not in sys.path:
    sys.path.insert(0, _PARENT_DIR)

from _logger import create_logger  # noqa: E402
from _auth import load_user, resolve_session  # noqa: E402
from _billing import create_checkout_session, stripe_configured  # noqa: E402

logger = create_logger("billing-checkout")


def _read_body(rfile, headers) -> dict:
    length = int(headers.get("Content-Length") or 0)
    if length <= 0:
        return {}
    try:
        return json.loads(rfile.read(length).decode("utf-8")) or {}
    except (ValueError, UnicodeDecodeError):
        return {}


class handler(BaseHTTPRequestHandler):
    def _write_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=UTF-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        body = _read_body(self.rfile, self.headers)
        token = str(body.get("token") or "")

        if not stripe_configured():
            self._write_json(503, {
                "status": "error",
                "configured": False,
                "message": "Online payment is not available yet. Use a promo code instead.",
            })
            return

        store = self.context.agent.store

        try:
            session = resolve_session(store, token)
            if not session:
                self._write_json(401, {"status": "error", "message": "Sign in to upgrade."})
                return

            record = load_user(store, session["email"])
            if not record:
                self._write_json(401, {"status": "error", "message": "Session expired. Please sign in again."})
                return

            origin = str(body.get("successUrl") or "").strip()
            cancel = str(body.get("cancelUrl") or "").strip()
            result = create_checkout_session(record["email"], record["userId"], origin, cancel)
            url = result.get("url")
            if not url:
                raise RuntimeError(f"Stripe returned no checkout url: {result!r}")

            logger.log(f"checkout session created for {record['email']!r}")
            self._write_json(200, {"url": url})
        except Exception as e:  # noqa: BLE001
            logger.error(f"billing-checkout failed: err={e!r}")
            self._write_json(500, {"status": "error", "message": "Could not start checkout. Please try again."})
