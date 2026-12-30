"""
Job catalog storage layer — blob KV layout for ingested job listings.

The catalog is the ONLY thing user-facing endpoints read; provider APIs
are called exclusively by /jobs-sync. The blob store supports get/set/
delete but NOT key listing, so we maintain explicit indexes:

  jobs:meta            → { updatedAt, totalJobs, pageCount, sources }
  jobs:page:{n}        → JSON array of ≤ PAGE_SIZE full postings (newest first)
  job:{source}:{id}    → one full posting (O(1) detail lookup)
  saved:{userId}       → JSON array of job ids (bookmarks)

Pruning uses real expiry data from providers (is_active / expired_at)
plus a max-age fallback — never guesses.
"""

from __future__ import annotations

import json
import os
import time

META_KEY = "jobs:meta"
PAGE_PREFIX = "jobs:page:"
JOB_PREFIX = "job:"
SAVED_PREFIX = "saved:"

PAGE_SIZE = 100
MAX_CATALOG_DAYS = int(os.environ.get("JOB_CATALOG_MAX_DAYS", "45"))


def now_ms() -> int:
    return int(time.time() * 1000)


# ─── Read ───


def load_meta(store) -> dict | None:
    raw = store.get(META_KEY)
    if not raw:
        return None
    try:
        meta = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return meta if isinstance(meta, dict) and "pageCount" in meta else None


def load_all_jobs(store) -> list[dict]:
    """Read every posting from the page index (a few gets, not hundreds)."""
    meta = load_meta(store)
    if not meta:
        return []
    jobs: list[dict] = []
    for n in range(int(meta.get("pageCount", 0))):
        raw = store.get(f"{PAGE_PREFIX}{n}")
        if not raw:
            continue
        try:
            page = json.loads(raw)
        except (TypeError, ValueError):
            continue
        if isinstance(page, list):
            jobs.extend(j for j in page if isinstance(j, dict))
    return jobs


def get_job(store, job_id: str) -> dict | None:
    raw = store.get(JOB_PREFIX + job_id)
    if not raw:
        return None
    try:
        job = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return job if isinstance(job, dict) else None


# ─── Write (sync only) ───


def _is_expired(job: dict, now: int) -> bool:
    """Real expiry signals first, max-age fallback last."""
    if job.get("isActive") is False:
        return True
    expired_at = job.get("expiredAt")
    if isinstance(expired_at, (int, float)) and expired_at <= now:
        return True
    posted_ms = job.get("postedMs")
    if isinstance(posted_ms, (int, float)):
        return (now - posted_ms) > MAX_CATALOG_DAYS * 86_400_000
    return False  # unknown age → keep (better a stale job than a missing one)


def merge_and_write(store, fetched: list[dict]) -> dict:
    """
    Upsert fetched postings into the catalog, prune expired, rewrite
    pages + meta. Returns sync stats.
    """
    now = now_ms()
    existing = {j["id"]: j for j in load_all_jobs(store) if j.get("id")}
    before = len(existing)

    added = 0
    for job in fetched:
        if not job.get("id"):
            continue
        if job["id"] not in existing:
            added += 1
        existing[job["id"]] = job  # upsert (fresh data wins)

    kept = [j for j in existing.values() if not _is_expired(j, now)]
    pruned = len(existing) - len(kept)

    # Newest first; unknown dates sink to the bottom.
    kept.sort(key=lambda j: j.get("postedMs") or 0, reverse=True)

    old_page_count = (load_meta(store) or {}).get("pageCount", 0)
    pages = [kept[i:i + PAGE_SIZE] for i in range(0, len(kept), PAGE_SIZE)] or [[]]
    for n, page in enumerate(pages):
        store.set(f"{PAGE_PREFIX}{n}", json.dumps(page, ensure_ascii=False))
    # Clear leftover pages if the catalog shrank.
    for n in range(len(pages), int(old_page_count)):
        store.delete_key(f"{PAGE_PREFIX}{n}")

    for job in kept:
        store.set(JOB_PREFIX + job["id"], json.dumps(job, ensure_ascii=False))

    sources = sorted({j.get("source", "?") for j in kept})
    store.set(META_KEY, json.dumps({
        "updatedAt": now,
        "totalJobs": len(kept),
        "pageCount": len(pages),
        "sources": sources,
    }, ensure_ascii=False))

    return {
        "fetched": len(fetched),
        "added": added,
        "updated": len(fetched) - added,
        "pruned": pruned,
        "totalJobs": len(kept),
        "catalogBefore": before,
    }


# ─── Search over the catalog (in-memory filter) ───


def catalog_search(store, query_terms: set[str], location: str) -> list[dict]:
    location_lower = location.strip().lower()
    results = []
    for job in load_all_jobs(store):
        if query_terms:
            haystack = f"{job.get('title', '')} {job.get('company', '')} {job.get('description', '')}".lower()
            if not any(term in haystack for term in query_terms):
                continue
        if location_lower and location_lower not in str(job.get("location", "")).lower():
            continue
        results.append(job)
    return results


# ─── Saved jobs (bookmarks) ───


def load_saved(store, user_id: str) -> list[str]:
    raw = store.get(SAVED_PREFIX + user_id)
    if not raw:
        return []
    try:
        ids = json.loads(raw)
    except (TypeError, ValueError):
        return []
    return [str(i) for i in ids] if isinstance(ids, list) else []


def set_saved(store, user_id: str, job_id: str, save: bool) -> list[str]:
    ids = load_saved(store, user_id)
    if save and job_id not in ids:
        ids.append(job_id)
    elif not save and job_id in ids:
        ids.remove(job_id)
    store.set(SAVED_PREFIX + user_id, json.dumps(ids, ensure_ascii=False))
    return ids
