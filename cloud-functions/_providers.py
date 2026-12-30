"""
Job provider implementations for /jobs-sync.

Provider interface: fetch(query, ...) -> list[normalized JobPosting].
Only the sync endpoint calls providers — user traffic reads the catalog.

CleanJobData (https://cleanjobdata.com/docs/api/jobs):
  GET https://api.cleanjobdata.com/jobs
  Auth: Authorization: Bearer CLEANJOBDATA_API_KEY
  Cursor pagination via pagination.next_page. Stdlib urllib — no deps.
"""

from __future__ import annotations

import json
import os
import time
import urllib.parse
import urllib.request

API_BASE = "https://api.cleanjobdata.com/jobs"
SOURCE_NAME = "CleanJobData"
SOURCE_PREFIX = "cjd:"

PAGE_LIMIT = 50          # API page size
MAX_PAGES_PER_QUERY = 8  # ≤ 400 jobs per query set per sync
REQUEST_TIMEOUT_S = 30


def configured() -> bool:
    return bool(os.environ.get("CLEANJOBDATA_API_KEY", "").strip())


def _get(params: dict) -> dict:
    key = os.environ["CLEANJOBDATA_API_KEY"].strip()
    url = f"{API_BASE}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {key}"})
    with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_S) as res:  # noqa: S310 (fixed host)
        return json.loads(res.read().decode("utf-8"))


def _iso_to_ms(value) -> int | None:
    """Parse an ISO-8601 date/datetime into ms epoch; None if unparsable."""
    if not value or not isinstance(value, str):
        return None
    try:
        text = value.strip().replace("Z", "+00:00")
        if len(text) == 10:  # date only
            return int(time.mktime(time.strptime(text, "%Y-%m-%d")) * 1000)
        from datetime import datetime
        return int(datetime.fromisoformat(text).timestamp() * 1000)
    except (ValueError, OverflowError):
        return None


def _normalize(raw: dict) -> dict | None:
    """Map a CleanJobData job to our normalized JobPosting shape."""
    job_id = raw.get("id")
    title = (raw.get("title") or "").strip()
    if not job_id or not title:
        return None

    company = raw.get("company")
    company_name = (company.get("name") if isinstance(company, dict) else str(company or "")).strip()

    location = raw.get("location") or ""
    if not location and isinstance(raw.get("locations"), list):
        location = ", ".join(str(loc) for loc in raw["locations"] if loc)

    salary = (raw.get("salary_text") or "").strip()
    if not salary and raw.get("salary_min") and raw.get("salary_max"):
        currency = raw.get("salary_currency") or ""
        salary = f"{currency} {raw['salary_min']}–{raw['salary_max']}".strip()

    published_ms = _iso_to_ms(raw.get("published"))
    expired_ms = _iso_to_ms(raw.get("expired_at"))

    return {
        "id": SOURCE_PREFIX + str(job_id),
        "source": SOURCE_NAME,
        "title": title,
        "company": company_name or "Unknown company",
        "location": str(location),
        "salaryRange": salary or None,
        "url": raw.get("application_url") or "",
        "postedAt": (raw.get("published") or "")[:10],
        "postedMs": published_ms,
        "applicantsCount": None,  # not provided by CleanJobData
        "description": raw.get("description") or "",
        "isActive": raw.get("is_active"),
        "expiredAt": expired_ms,
        "experienceLevel": raw.get("experience_level"),
        "employmentType": raw.get("employment_type"),
        "remoteType": raw.get("remote_type"),
    }


def fetch(query: str, max_age: str = "30d", created_max_age: str | None = None,
          remote: bool | None = None) -> list[dict]:
    """
    Fetch one query set from CleanJobData with cursor pagination.

    max_age:         rolling window on the employer's published date (backfill)
    created_max_age: rolling window on CleanJobData's indexed date — the
                     documented incremental-sync filter (misses nothing).
    """
    params: dict = {
        "title": query,
        "limit": str(PAGE_LIMIT),
        "sort_by": "published",
        "extra_fields": "description",
    }
    if created_max_age:
        params["created_max_age"] = created_max_age
    else:
        params["max_age"] = max_age
    if remote is not None:
        params["remote"] = "true" if remote else "false"

    jobs: list[dict] = []
    cursor: str | None = None
    for _ in range(MAX_PAGES_PER_QUERY):
        if cursor:
            params["cursor"] = cursor
        body = _get(params)
        for raw in body.get("data") or []:
            if isinstance(raw, dict):
                normalized = _normalize(raw)
                if normalized:
                    jobs.append(normalized)
        cursor = (body.get("pagination") or {}).get("next_page")
        if not cursor:
            break
    return jobs
