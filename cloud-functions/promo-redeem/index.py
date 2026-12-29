"""
Promo redemption handler — EdgeOne Makers Python cloud function.

POST /promo-redeem
  Body:    { token, code }
  Returns: { user, message }
  Errors:  401 invalid session · 404 unknown code · 409 fully redeemed

Redeems a business promo code (first-time user, special offer, …) and
upgrades the account to the paid plan.
"""

import json
import os
import sys
from http.server import BaseHTTPRequestHandler

_PARENT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PARENT_DIR not in sys.path:
    sys.path.insert(0, _PARENT_DIR)

from _logger import create_logger  # noqa: E402
from _auth import load_user, public_user, resolve_session, save_user  # noqa: E402
from _billing import load_promo, redeem_promo  # noqa: E402

logger = create_logger("promo-redeem")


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
        code = str(body.get("code") or "").strip()

        if not code:
            self._write_json(400, {"status": "error", "message": "Enter a promo code."})
            return

        store = self.context.agent.store

        try:
            session = resolve_session(store, token)
            if not session:
                self._write_json(401, {"status": "error", "message": "Sign in to redeem a code."})
                return

            record = load_user(store, session["email"])
            if not record:
                self._write_json(401, {"status": "error", "message": "Session expired. Please sign in again."})
                return

            promo = load_promo(store, code)
            if not promo:
                self._write_json(404, {"status": "error", "message": "This promo code is not valid."})
                return

            ok, error = redeem_promo(store, promo, record)
            if not ok:
                self._write_json(409, {"status": "error", "message": error})
                return

            save_user(store, record)
            logger.log(f"promo redeemed: code={promo['code']!r} user={record['email']!r}")
            self._write_json(200, {
                "user": public_user(record),
                "message": "Promo applied — your account is now on the paid plan.",
            })
        except Exception as e:  # noqa: BLE001
            logger.error(f"promo-redeem failed: err={e!r}")
            self._write_json(500, {"status": "error", "message": "Could not redeem the code. Please try again."})
