"""
Jobs sync handler — EdgeOne Makers Python cloud function (admin).

POST /jobs-sync
  Body:    { secret, backfill? }
  Returns: { stats per query set, catalog totals }
  Errors:  403 wrong secret · 503 provider not configured

The ONLY place provider APIs are called. Triggered twice daily
(09:00 + 21:00 Asia/Singapore) by the native Makers scheduled tasks
declared in edgeone.json (`schedules`), which POST {"secret": ...}.
Manual runs (e.g. backfill) can use curl with either secret.

  backfill=false (default): incremental — created_max_age=1d catches
    everything CleanJobData indexed since the last sync (their
    documented sync pattern; overlaps are deduped by job id).
  backfill=true: full 30-day window per query set (first run / recovery).

Sync configuration (Makers console env):
  CLEANJOBDATA_API_KEY  — provider key (required)
  JOB_SYNC_QUERIES      — semicolon-separated title queries
                          (default: product manager;software engineer;data analyst)
  SYNC_SECRET           — dedicated token used by the edgeone.json schedules
                          (single-purpose + rotatable; also committed in
                          edgeone.json as the schedule payload)
  ADMIN_SECRET          — shared admin secret (also accepted, for manual runs)
"""

import hmac
import json
import os
import sys
from http.server import BaseHTTPRequestHandler

_PARENT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PARENT_DIR not in sys.path:
    sys.path.insert(0, _PARENT_DIR)

from _logger import create_logger  # noqa: E402
from _jobcatalog import merge_and_write  # noqa: E402
from _providers import configured, fetch  # noqa: E402

logger = create_logger("jobs-sync")

DEFAULT_QUERIES = "product manager;software engineer;data analyst"
MAX_QUERY_LEN = 80


def _read_body(rfile, headers) -> dict:
    length = int(headers.get("Content-Length") or 0)
    if length <= 0:
        return {}
    try:
        return json.loads(rfile.read(length).decode("utf-8")) or {}
    except (ValueError, UnicodeDecodeError):
        return {}


def _sync_queries() -> list[str]:
    raw = os.environ.get("JOB_SYNC_QUERIES", DEFAULT_QUERIES)
    return [q.strip()[:MAX_QUERY_LEN] for q in raw.split(";") if q.strip()]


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

        valid_secrets = [
            s for s in (
                os.environ.get("SYNC_SECRET", "").strip(),
                os.environ.get("ADMIN_SECRET", "").strip(),
            ) if s
        ]
        provided = str(body.get("secret") or "").strip()
        if not valid_secrets or not any(
            hmac.compare_digest(provided, s) for s in valid_secrets
        ):
            self._write_json(403, {"status": "error", "message": "Forbidden."})
            return

        if not configured():
            self._write_json(503, {
                "status": "error",
                "message": "CLEANJOBDATA_API_KEY is not configured.",
            })
            return

        backfill = bool(body.get("backfill"))
        store = self.context.agent.store

        all_fetched: list[dict] = []
        per_query: list[dict] = []
        for query in _sync_queries():
            try:
                jobs = fetch(
                    query,
                    max_age="30d",
                    created_max_age=None if backfill else "1d",
                )
                per_query.append({"query": query, "fetched": len(jobs)})
                all_fetched.extend(jobs)
            except Exception as e:  # noqa: BLE001
                # One failing query set must not kill the whole sync.
                logger.error(f"sync fetch failed for {query!r}: {e!r}")
                per_query.append({"query": query, "error": str(e)})

        try:
            stats = merge_and_write(store, all_fetched)
        except Exception as e:  # noqa: BLE001
            logger.error(f"catalog write failed: {e!r}")
            self._write_json(500, {"status": "error", "message": "Catalog write failed.", "queries": per_query})
            return

        logger.log(f"sync done (backfill={backfill}): {stats} queries={per_query}")
        self._write_json(200, {
            "status": "ok",
            "backfill": backfill,
            "queries": per_query,
            "catalog": stats,
        })
