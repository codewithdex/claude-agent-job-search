"""
Job provider layer + match/success scoring for the paid job-search feature.

Architecture:
  - Normalized JobPosting dict shape (see MOCK_JOBS entries).
  - Provider interface: search(query, location) -> list[JobPosting].
    The mock provider ships realistic listings now; real sources
    (LinkedIn, Jobstreet, aggregators) become drop-in providers later.
  - Scoring is deterministic and server-side: keyword match → tier,
    tier + seniority alignment → success rate. Platform data (applicant
    counts, posting age) plugs into estimate_success() later without
    changing its interface.
"""

from __future__ import annotations

import re
from collections import Counter

# ─── Keyword scoring (ported from .claude/skills/job-search/scripts/resume_tools.py) ───

STOPWORDS = {
    "a", "an", "the", "and", "or", "but", "in", "on", "at", "to", "for", "of", "with",
    "by", "from", "as", "is", "are", "was", "were", "be", "been", "being", "have", "has",
    "had", "do", "does", "did", "will", "would", "could", "should", "may", "might", "must",
    "that", "this", "these", "those", "it", "its", "we", "you", "your", "our", "they", "their",
    "he", "she", "his", "her", "them", "who", "which", "what", "when", "where", "why", "how",
    "all", "each", "every", "both", "few", "more", "most", "other", "some", "such", "no", "nor",
    "not", "only", "own", "same", "so", "than", "too", "very", "can", "just", "about", "into",
    "through", "during", "before", "after", "above", "below", "up", "down", "out", "off", "over",
    "under", "again", "further", "then", "once", "here", "there", "any", "if", "while", "also",
    "etc", "eg", "ie", "per", "via", "including", "include", "required", "preferred", "experience",
    "years", "year", "work", "working", "role", "position", "team", "ability", "skills", "skill",
}


def tokenize(text: str) -> list[str]:
    tokens = re.findall(r"[a-z0-9+#./-]+", text.lower())
    return [t for t in tokens if len(t) > 2 and t not in STOPWORDS]


def keyword_match_score(resume: str, job_description: str) -> dict:
    resume_tokens = set(tokenize(resume))
    jd_counts = Counter(tokenize(job_description))
    if not jd_counts:
        return {"score": 0.0, "matched": [], "missing": []}

    jd_keywords = [word for word, _ in jd_counts.most_common(30)]
    matched = [word for word in jd_keywords if word in resume_tokens]
    missing = [word for word in jd_keywords if word not in resume_tokens]
    score = round(len(matched) / max(len(jd_keywords), 1) * 100, 1)

    return {"score": score, "matched": matched, "missing": missing[:10]}


# ─── Match tiers ───

TIER_STRONG = "strong"
TIER_PARTIAL = "partial"
TIER_LOWER = "lower"

TIER_THRESHOLDS = ((70.0, TIER_STRONG), (40.0, TIER_PARTIAL))


def match_tier(score: float) -> str:
    for threshold, tier in TIER_THRESHOLDS:
        if score >= threshold:
            return tier
    return TIER_LOWER


# ─── Seniority alignment ───

_SENIORITY_SIGNALS = {
    "senior": ("senior", "lead", "principal", "staff", "head", "director", "manager"),
    "mid": ("executive", "specialist", "analyst", "engineer", "consultant"),
    "junior": ("junior", "associate", "intern", "graduate", "entry"),
}


def _seniority_of(text: str) -> str | None:
    lowered = text.lower()
    for level in ("senior", "mid", "junior"):
        if any(signal in lowered for signal in _SENIORITY_SIGNALS[level]):
            return level
    return None


# ─── Success rate estimation ───

RATE_HIGH = "high"
RATE_MEDIUM = "medium"
RATE_LOW = "low"


def estimate_success(resume: str, job: dict, match: dict) -> dict:
    """
    Estimate application success rate. v1 factors:
      - keyword match score (dominant signal)
      - seniority alignment between the job title and the resume
    v2 (when platform data arrives): weight in applicantsCount and
    posting age as competition-density signals. Interface unchanged.

    Returns { rate, factors } — factors are human-readable reasons so
    the UI never shows a bare label (avoids false precision).
    """
    factors: list[str] = []
    score = match["score"]

    job_seniority = _seniority_of(job.get("title", ""))
    resume_seniority = _seniority_of(resume)
    seniority_aligned = job_seniority is None or resume_seniority is None or job_seniority == resume_seniority

    if match["matched"]:
        factors.append(f"{len(match['matched'])} of the job's top keywords appear in your resume")
    if match["missing"]:
        factors.append(f"Missing keywords: {', '.join(match['missing'][:5])}")
    if job_seniority and resume_seniority:
        factors.append(
            "Seniority aligns with the role" if seniority_aligned
            else f"Role reads {job_seniority}-level; your resume reads {resume_seniority}-level"
        )

    effective = score if seniority_aligned else score * 0.8
    if effective >= 60:
        rate = RATE_HIGH
    elif effective >= 35:
        rate = RATE_MEDIUM
    else:
        rate = RATE_LOW

    return {"rate": rate, "factors": factors}


# ─── Provider: mock (swap for real APIs later) ───

MOCK_JOBS: list[dict] = [
    {
        "id": "mock-001",
        "source": "Jobstreet",
        "title": "Senior Product Manager",
        "company": "Tencent",
        "location": "Shenzhen",
        "salaryRange": "CNY 45k–70k · 14 months",
        "url": "https://www.jobstreet.com.cn/",
        "postedAt": "2026-12-22",
        "applicantsCount": None,
        "description": (
            "Lead cross-functional teams to ship consumer platform products. Own the roadmap, "
            "OKRs and stakeholder management across engineering, design and operations. "
            "Drive agile delivery, A/B testing, data-driven decisions with SQL and Tableau. "
            "5+ years product management, experience with cloud platforms and go-to-market."
        ),
    },
    {
        "id": "mock-002",
        "source": "LinkedIn",
        "title": "Senior Manager, Engineering",
        "company": "Shopee",
        "location": "Singapore",
        "salaryRange": "SGD 140k–190k / year",
        "url": "https://www.linkedin.com/jobs/",
        "postedAt": "2026-12-26",
        "applicantsCount": 87,
        "description": (
            "Manage 2–3 engineering teams (15+ engineers). Responsible for delivery, hiring, "
            "coaching and org design. Drive CI/CD, observability and platform reliability. "
            "Strong stakeholder management and budget ownership. Experience with agile, "
            "microservices, cloud (AWS/GCP) and risk management."
        ),
    },
    {
        "id": "mock-003",
        "source": "Jobstreet",
        "title": "Product Manager (Growth)",
        "company": "Grab",
        "location": "Kuala Lumpur",
        "salaryRange": "MYR 12k–18k / month",
        "url": "https://www.jobstreet.com.my/",
        "postedAt": "2026-12-20",
        "applicantsCount": 203,
        "description": (
            "Own growth funnels and experimentation cadence. Run A/B tests, analyze conversion "
            "with SQL, define OKRs with the growth lead. Work with marketing on go-to-market "
            "and commercialization. 3+ years in product or growth roles."
        ),
    },
    {
        "id": "mock-004",
        "source": "LinkedIn",
        "title": "Data Analyst",
        "company": "ByteDance",
        "location": "Singapore",
        "salaryRange": "SGD 70k–95k / year",
        "url": "https://www.linkedin.com/jobs/",
        "postedAt": "2026-12-27",
        "applicantsCount": 412,
        "description": (
            "Build dashboards and analyses for product teams. Strong SQL, Tableau or Power BI, "
            "A/B testing and statistics. Python for data processing a plus. "
            "2+ years analytics experience in tech or e-commerce."
        ),
    },
    {
        "id": "mock-005",
        "source": "Jobstreet",
        "title": "Senior Software Engineer (Platform)",
        "company": "Sea",
        "location": "Singapore",
        "salaryRange": "SGD 110k–150k / year",
        "url": "https://www.jobstreet.sg/",
        "postedAt": "2026-12-24",
        "applicantsCount": 156,
        "description": (
            "Design and build platform services at scale. Strong in Go or Java, microservices, "
            "CI/CD, Kubernetes, observability and cloud infrastructure. Mentor junior engineers, "
            "drive technical roadmap and release management. 5+ years backend experience."
        ),
    },
    {
        "id": "mock-006",
        "source": "LinkedIn",
        "title": "Program Manager, Operations",
        "company": "Lazada",
        "location": "Jakarta",
        "salaryRange": "IDR 35m–50m / month",
        "url": "https://www.linkedin.com/jobs/",
        "postedAt": "2026-12-18",
        "applicantsCount": 64,
        "description": (
            "Run cross-functional programs across logistics and commercial teams. Dependency "
            "management, resource planning, risk management and executive reporting. "
            "PMP or agile certification preferred. 4+ years program management."
        ),
    },
    {
        "id": "mock-007",
        "source": "Jobstreet",
        "title": "Junior Product Executive",
        "company": "AirAsia",
        "location": "Kuala Lumpur",
        "salaryRange": "MYR 5k–7k / month",
        "url": "https://www.jobstreet.com.my/",
        "postedAt": "2026-12-28",
        "applicantsCount": 321,
        "description": (
            "Support product managers with backlog grooming, user research notes and sprint "
            "rituals. Learn agile delivery, Jira, Confluence and basic SQL. "
            "1–2 years experience or strong internship record."
        ),
    },
    {
        "id": "mock-008",
        "source": "LinkedIn",
        "title": "Engineering Director, Cloud Platform",
        "company": "Alibaba Cloud",
        "location": "Hangzhou",
        "salaryRange": "CNY 90k–130k · 16 months",
        "url": "https://www.linkedin.com/jobs/",
        "postedAt": "2026-12-15",
        "applicantsCount": 41,
        "description": (
            "Lead multiple senior managers and 40+ engineers across cloud platform teams. "
            "Own org design, budget, P&L and multi-year roadmap. Drive operational excellence, "
            "security/compliance and vendor management. 10+ years with 5+ in senior leadership."
        ),
    },
]


def search_jobs(query: str, location: str = "") -> list[dict]:
    """
    Mock provider: filter MOCK_JOBS by keyword + location.
    Real providers (LinkedIn, Jobstreet, aggregators) implement the same
    signature and normalized output; the endpoint won't change.
    """
    query_terms = set(tokenize(query))
    location_lower = location.strip().lower()

    results = []
    for job in MOCK_JOBS:
        haystack = f"{job['title']} {job['company']} {job['description']}".lower()
        if query_terms and not any(term in haystack for term in query_terms):
            continue
        if location_lower and location_lower not in job["location"].lower():
            continue
        results.append(job)
    return results


def enrich_jobs(jobs: list[dict], resume: str) -> list[dict]:
    """Attach match tier + success rate to each job (server-side scoring)."""
    enriched = []
    for job in jobs:
        match = keyword_match_score(resume, job["description"]) if resume.strip() else {
            "score": 0.0, "matched": [], "missing": [],
        }
        success = estimate_success(resume, job, match) if resume.strip() else {
            "rate": None, "factors": ["Paste your resume in the brief to see your match"],
        }
        enriched.append({
            **job,
            "matchScore": match["score"] if resume.strip() else None,
            "tier": match_tier(match["score"]) if resume.strip() else None,
            "success": success,
        })
    return enriched
