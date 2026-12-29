"""
Promo creation handler — EdgeOne Makers Python cloud function (admin).

POST /promo-create
  Body:    { secret, code, durationDays?, maxRedemptions?, note? }
  Returns: { promo }   (201 on success)
  Errors:  403 wrong secret · 400 invalid input · 409 code exists

Admin endpoint for the business to mint promo codes. Protected by the
ADMIN_SECRET environment variable — set it in the Makers console.
  durationDays:   null/0 = lifetime plan, N = paid for N days
  maxRedemptions: 0 = unlimited, N = first N users
"""

import json
import os
import sys
from http.server import BaseHTTPRequestHandler

_PARENT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PARENT_DIR not in sys.path:
    sys.path.insert(0, _PARENT_DIR)

from _logger import create_logger  # noqa: E402
from _billing import create_promo, load_promo  # noqa: E402

logger = create_logger("promo-create")

MAX_CODE_LEN = 40


def _read_body(rfile, headers) -> dict:
    length = int(headers.get("Content-Length") or 0)
    if length <= 0:
        return {}
    try:
        return json.loads(rfile.read(length).decode("utf-8")) or {}
    except (ValueError, UnicodeDecodeError):
        return {}


def _to_int(value, default=None):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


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

        expected = os.environ.get("ADMIN_SECRET", "").strip()
        provided = str(body.get("secret") or "").strip()
        if not expected or provided != expected:
            self._write_json(403, {"status": "error", "message": "Forbidden."})
            return

        code = str(body.get("code") or "").strip().upper()
        if not code or len(code) > MAX_CODE_LEN or not code.replace("-", "").isalnum():
            self._write_json(400, {"status": "error", "message": "Code must be alphanumeric (dashes allowed), up to 40 chars."})
            return

        duration_days = _to_int(body.get("durationDays"))
        if duration_days is not None and duration_days <= 0:
            duration_days = None  # 0/negative = lifetime
        max_redemptions = _to_int(body.get("maxRedemptions"), default=0) or 0
        note = str(body.get("note") or "")[:200]

        store = self.context.agent.store

        try:
            if load_promo(store, code):
                self._write_json(409, {"status": "error", "message": "This code already exists."})
                return
            promo = create_promo(store, code, duration_days, max_redemptions, note)
        except Exception as e:  # noqa: BLE001
            logger.error(f"promo-create failed: err={e!r}")
            self._write_json(500, {"status": "error", "message": "Could not create the promo."})
            return

        logger.log(f"promo created: code={code!r} days={duration_days} max={max_redemptions}")
        self._write_json(201, {"promo": promo})
