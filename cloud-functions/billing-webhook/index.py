"""Stripe webhook handler — EdgeOne Makers Python cloud function.

POST /billing-webhook  (called by Stripe, not by the frontend)
  Headers: Stripe-Signature
  Body:    raw Stripe event JSON

Handles checkout.session.completed → marks the account as paid.
Dormant until STRIPE_SECRET_KEY + STRIPE_WEBHOOK_SECRET are set in the
Makers console. Configure the webhook endpoint in the Stripe dashboard
pointing at https://<your-domain>/billing-webhook.
"""

import json
import os
import sys
from http.server import BaseHTTPRequestHandler

_PARENT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PARENT_DIR not in sys.path:
    sys.path.insert(0, _PARENT_DIR)

from _logger import create_logger  # noqa: E402
from _auth import load_user, save_user  # noqa: E402
from _billing import upgrade_plan, verify_webhook_signature  # noqa: E402

logger = create_logger("billing-webhook")


class handler(BaseHTTPRequestHandler):
    def _write_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=UTF-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        secret = os.environ.get("STRIPE_WEBHOOK_SECRET", "").strip()
        if not secret:
            self._write_json(503, {"status": "error", "message": "Webhook not configured."})
            return

        length = int(self.headers.get("Content-Length") or 0)
        payload = self.rfile.read(length) if length > 0 else b""
        sig_header = self.headers.get("Stripe-Signature", "")

        if not verify_webhook_signature(payload, sig_header, secret):
            logger.error("webhook signature verification failed")
            self._write_json(400, {"status": "error", "message": "Invalid signature."})
            return

        try:
            event = json.loads(payload.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            self._write_json(400, {"status": "error", "message": "Invalid payload."})
            return

        if event.get("type") == "checkout.session.completed":
            session_obj = (event.get("data") or {}).get("object") or {}
            email = str(session_obj.get("customer_email") or "").strip().lower()
            customer_id = session_obj.get("customer")

            if email:
                store = self.context.agent.store
                try:
                    record = load_user(store, email)
                    if record:
                        upgrade_plan(record, source="stripe", duration_days=None)
                        record["stripeCustomerId"] = customer_id
                        save_user(store, record)
                        logger.log(f"stripe checkout completed → paid: {email!r}")
                    else:
                        logger.error(f"checkout completed for unknown email: {email!r}")
                except Exception as e:  # noqa: BLE001
                    logger.error(f"webhook processing failed: err={e!r}")
                    # Still 200 — Stripe retries on non-2xx and the event is logged.
            else:
                logger.error("checkout.session.completed without customer_email")

        self._write_json(200, {"received": True})
