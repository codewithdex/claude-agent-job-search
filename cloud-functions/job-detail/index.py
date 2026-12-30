"""
Job detail handler — EdgeOne Makers Python cloud function.

POST /job-detail
  Body:    { token, jobId }
  Returns: { job, saved }
  Errors:  401 sign-in required · 410 listing expired/unknown

Reads the catalog (blob storage) — never a provider API. A job that was
pruned from the catalog returns 410 so the UI can show a friendly
"listing expired" state instead of a hard error.
"""

import json
import os
import sys
from http.server import BaseHTTPRequestHandler

_PARENT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PARENT_DIR not in sys.path:
    sys.path.insert(0, _PARENT_DIR)

from _logger import create_logger  # noqa: E402
from _auth import resolve_session  # noqa: E402
from _jobcatalog import get_job, load_saved  # noqa: E402

logger = create_logger("job-detail")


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
        job_id = str(body.get("jobId") or "").strip()

        if not job_id:
            self._write_json(400, {"status": "error", "message": "jobId is required."})
            return

        store = self.context.agent.store

        try:
            session = resolve_session(store, token)
            if not session:
                self._write_json(401, {"status": "error", "message": "Sign in to view job details."})
                return

            job = get_job(store, job_id)
            if not job:
                self._write_json(410, {"status": "error", "message": "This listing has expired or been removed."})
                return

            saved = job_id in load_saved(store, session["userId"])
            self._write_json(200, {"job": job, "saved": saved})
        except Exception as e:  # noqa: BLE001
            logger.error(f"job-detail failed: err={e!r}")
            self._write_json(500, {"status": "error", "message": "Could not load the job. Please try again."})
