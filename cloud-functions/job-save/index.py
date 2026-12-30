"""
Save/unsave job handler — EdgeOne Makers Python cloud function.

POST /job-save
  Body:    { token, jobId, save }   (save=true → bookmark, false → remove)
  Returns: { saved: [jobId, ...] }
  Errors:  401 sign-in required · 410 listing unknown

Bookmarks are stored per user (saved:{userId}) in blob storage so they
follow the account across devices.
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
from _jobcatalog import get_job, set_saved  # noqa: E402

logger = create_logger("job-save")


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
        save = bool(body.get("save", True))

        if not job_id:
            self._write_json(400, {"status": "error", "message": "jobId is required."})
            return

        store = self.context.agent.store

        try:
            session = resolve_session(store, token)
            if not session:
                self._write_json(401, {"status": "error", "message": "Sign in to save jobs."})
                return

            if save and not get_job(store, job_id):
                self._write_json(410, {"status": "error", "message": "This listing has expired or been removed."})
                return

            ids = set_saved(store, session["userId"], job_id, save)
            logger.log(f"job-save: user={session['email']!r} job={job_id!r} save={save}")
            self._write_json(200, {"saved": ids})
        except Exception as e:  # noqa: BLE001
            logger.error(f"job-save failed: err={e!r}")
            self._write_json(500, {"status": "error", "message": "Could not update saved jobs. Please try again."})
