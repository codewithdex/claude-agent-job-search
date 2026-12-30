"""
Saved jobs list handler — EdgeOne Makers Python cloud function.

POST /jobs-saved
  Body:    { token }
  Returns: { jobs: [...] }   (full postings, pruned listings skipped)
  Errors:  401 sign-in required

Hydrates the user's bookmarked job ids from the catalog. Listings that
have since expired are silently dropped from the response.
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

logger = create_logger("jobs-saved")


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

        store = self.context.agent.store

        try:
            session = resolve_session(store, token)
            if not session:
                self._write_json(401, {"status": "error", "message": "Sign in to view saved jobs."})
                return

            jobs = []
            for job_id in load_saved(store, session["userId"]):
                job = get_job(store, job_id)
                if job:
                    jobs.append(job)

            self._write_json(200, {"jobs": jobs})
        except Exception as e:  # noqa: BLE001
            logger.error(f"jobs-saved failed: err={e!r}")
            self._write_json(500, {"status": "error", "message": "Could not load saved jobs. Please try again."})
