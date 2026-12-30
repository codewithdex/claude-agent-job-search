"""
Job search handler — EdgeOne Makers Python cloud function (gated).

POST /job-search
  Body:    { token, query, location?, resume? }
  Returns: { jobs, plan, usage }
  Errors:  401 sign-in required · 429 daily free limit reached · 500 failure

Access: registered users only. Free plan is metered (default 3 searches/day,
USAGE_FREE_DAILY_LIMIT); paid plan is unlimited. Match tiers and success
rates are computed server-side so limits can't be bypassed client-side.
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
from _billing import (  # noqa: E402
    FREE_DAILY_SEARCH_LIMIT,
    PLAN_PAID,
    get_plan,
    get_usage,
    increment_usage,
    usage_payload,
)
from _jobcatalog import catalog_search, load_meta  # noqa: E402
from _jobs import enrich_jobs, search_jobs, tokenize  # noqa: E402

logger = create_logger("job-search")

MAX_QUERY_LEN = 200
MAX_RESUME_LEN = 30_000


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
        query = str(body.get("query") or "")[:MAX_QUERY_LEN].strip()
        location = str(body.get("location") or "")[:MAX_QUERY_LEN].strip()
        resume = str(body.get("resume") or "")[:MAX_RESUME_LEN]

        store = self.context.agent.store

        try:
            session = resolve_session(store, token)
            if not session:
                self._write_json(401, {"status": "error", "message": "Sign in to search jobs."})
                return

            record = load_user(store, session["email"])
            if not record:
                self._write_json(401, {"status": "error", "message": "Session expired. Please sign in again."})
                return

            plan = get_plan(record)

            # Free plan: enforce the daily limit BEFORE doing the work.
            if plan != PLAN_PAID and get_usage(store, record["userId"]) >= FREE_DAILY_SEARCH_LIMIT:
                self._write_json(429, {
                    "status": "error",
                    "message": "Daily free search limit reached.",
                    "plan": plan,
                    "usage": usage_payload(store, record["userId"], plan),
                })
                return

            # Read the synced catalog — never a live provider API.
            # Mock provider is the dev fallback until the first sync runs.
            meta = load_meta(store)
            if meta:
                raw_jobs = catalog_search(store, set(tokenize(query)), location)
                source = "catalog"
            else:
                raw_jobs = search_jobs(query, location)
                source = "mock-fallback"
                logger.log("job-search: catalog empty, using mock provider fallback")

            jobs = enrich_jobs(raw_jobs, resume)

            # A completed search consumes one credit (free plan only).
            if plan != PLAN_PAID:
                increment_usage(store, record["userId"])

            logger.log(
                f"job-search: user={record['email']!r} plan={plan} source={source} "
                f"query={query!r} location={location!r} results={len(jobs)}"
            )
            self._write_json(200, {
                "jobs": jobs,
                "plan": plan,
                "usage": usage_payload(store, record["userId"], plan),
                "catalogUpdatedAt": (meta or {}).get("updatedAt"),
            })
        except Exception as e:  # noqa: BLE001
            logger.error(f"job-search failed: err={e!r}")
            self._write_json(500, {"status": "error", "message": "Job search failed. Please try again."})
