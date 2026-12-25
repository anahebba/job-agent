"""
Adzuna job source (https://developer.adzuna.com) - real listings for India.

  GET https://api.adzuna.com/v1/api/jobs/in/search/{page}?app_id&app_key&what&where&results_per_page&max_days_old&sort_by

Things the API does that we handle on purpose:
  - descriptions are truncated excerpts -> skills/experience are parsed from what we get
  - salary_is_predicted = Adzuna's ESTIMATE, not the employer's -> ignored (treated as "not listed")
  - titles can contain <strong> highlight tags -> stripped
  - free tier is ~1,000 calls/month -> min interval between fetches + daily call cap (SourceRun table)
  - links go through redirect_url (Adzuna's terms: credit Adzuna when showing their jobs)

Live check on your machine:  python -m app.services.adzuna
"""
import html
import logging
import re
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import SourceRun
from app.services.company_types import company_type
from app.services.resume_parser import extract_skills

log = logging.getLogger(__name__)

API = "https://api.adzuna.com/v1/api/jobs/{country}/search/{page}"
CITY_FOR_ADZUNA = {"bengaluru": "Bangalore", "bangalore": "Bangalore", "gurugram": "Gurgaon", "mumbai": "Mumbai"}
MAX_ROLES = 4  # role keywords per fetch (x locations = API calls)


class AdzunaError(RuntimeError):
    """Message is safe to show in the UI."""


def enabled() -> bool:
    return bool(settings.adzuna_app_id and settings.adzuna_app_key)


# ------------------------------------------------------------------ queries + HTTP


def build_queries(prefs) -> list[tuple[str, str | None]]:
    """(what, where) pairs from preferences: each role keyword x each location."""
    roles = [r for r in (prefs.role_keywords or ["Software Engineer"])][:MAX_ROLES]
    out = []
    for loc in prefs.locations or ["Bengaluru"]:
        if "remote" in loc.lower():
            out += [(f"{r} remote", None) for r in roles]
        else:
            city = CITY_FOR_ADZUNA.get(loc.lower().strip(), loc.strip())
            out += [(r, city) for r in roles]
    return out


def search(what: str, where: str | None, client: httpx.Client, page: int = 1) -> list[dict]:
    params = {
        "app_id": settings.adzuna_app_id, "app_key": settings.adzuna_app_key,
        "what": what, "results_per_page": 50, "max_days_old": 14, "sort_by": "date",
        "content-type": "application/json",
    }
    if where:
        params["where"] = where
    try:
        r = client.get(API.format(country=settings.adzuna_country, page=page), params=params)
    except httpx.HTTPError as exc:
        raise AdzunaError(f"Couldn't reach Adzuna ({exc.__class__.__name__})") from exc
    if r.status_code in (401, 403):
        raise AdzunaError("Adzuna rejected the API keys - check ADZUNA_APP_ID / ADZUNA_APP_KEY in .env")
    if r.status_code == 429:
        raise AdzunaError("Adzuna rate limit reached - try again later")
    if r.status_code >= 400:
        raise AdzunaError(f"Adzuna returned HTTP {r.status_code}")
    return r.json().get("results", [])


# ------------------------------------------------------------------ mapping


def _clean(text: str | None) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", text or ""))).strip()


EXP_RANGE = re.compile(r"(\d{1,2})\s*\+?\s*(?:-|–|to)\s*(\d{1,2})\s*\+?\s*(?:years?|yrs?)", re.I)
EXP_MIN = re.compile(
    r"(?:(?:minimum|min\.?|at least|from|over)\s*(?:of\s*)?(\d{1,2})|(\d{1,2})\s*\+)\s*(?:years?|yrs?)"
    r"|(\d{1,2})\s*(?:years?|yrs?)\s*(?:of\s*)?(?:relevant\s*|professional\s*|hands-on\s*)?(?:experience|exp\b)",
    re.I,
)


def parse_experience(text: str) -> tuple[float | None, float | None]:
    if m := EXP_RANGE.search(text):
        lo, hi = float(m.group(1)), float(m.group(2))
        if lo <= hi <= 30:
            return lo, hi
    if m := EXP_MIN.search(text):
        return float(m.group(1) or m.group(2) or m.group(3)), None
    return None, None


def parse_work_mode(text: str) -> str | None:
    t = text.lower()
    if re.search(r"\bhybrid\b", t):
        return "Hybrid"
    if re.search(r"\b(remote|work from home|wfh)\b", t):
        return "Remote"
    if re.search(r"\b(on-?site|work from office|wfo)\b", t):
        return "Onsite"
    return None  # unknown - never filtered on


def _is_predicted(value) -> bool:
    return str(value).strip().lower() in ("1", "true")


def to_job(r: dict) -> dict:
    title = _clean(r.get("title"))[:300] or "Untitled role"
    description = _clean(r.get("description"))
    text = f"{title}\n{description}"
    company = _clean((r.get("company") or {}).get("display_name")) or "Unknown company"
    exp_min, exp_max = parse_experience(text)

    smin = smax = None
    if not _is_predicted(r.get("salary_is_predicted")):  # only employer-stated salaries
        if r.get("salary_min"):
            smin = round(float(r["salary_min"]) / 100_000, 1)  # INR/year -> LPA
        if r.get("salary_max"):
            smax = round(float(r["salary_max"]) / 100_000, 1)
        if smin and not smax:
            smax = smin

    created = (r.get("created") or "")[:10]
    return {
        "external_id": str(r.get("id")),
        "title": title,
        "company": company,
        "company_type": company_type(company),
        "location": _clean((r.get("location") or {}).get("display_name")) or None,
        "work_mode": parse_work_mode(text),
        "description": description,
        "skills": extract_skills(text),
        "exp_min": exp_min, "exp_max": exp_max,
        "salary_min_lpa": smin, "salary_max_lpa": smax,
        "posted_at": datetime.fromisoformat(created).date() if created else None,
        "url": r.get("redirect_url"),
    }


# ------------------------------------------------------------------ throttled fetch


def fetch_jobs(db: Session, prefs, client: httpx.Client | None = None, force: bool = False) -> dict:
    """
    Fetch real jobs for these preferences, respecting the min interval and daily cap.
    Returns {"jobs": [...], "calls": n, "skipped": reason|None, "error": msg|None}.
    """
    now = datetime.now(timezone.utc)
    last_ok = db.scalar(select(func.max(SourceRun.started_at))
                        .where(SourceRun.source == "adzuna", SourceRun.error.is_(None)))
    if last_ok and last_ok.tzinfo is None:
        last_ok = last_ok.replace(tzinfo=timezone.utc)
    if not force and last_ok and now - last_ok < timedelta(hours=settings.adzuna_min_interval_hours):
        mins = int((timedelta(hours=settings.adzuna_min_interval_hours) - (now - last_ok)).total_seconds() // 60)
        return {"jobs": [], "calls": 0, "skipped": f"fetched recently; next fetch in ~{mins} min", "error": None}

    calls_today = db.scalar(select(func.coalesce(func.sum(SourceRun.calls), 0))
                            .where(SourceRun.source == "adzuna", SourceRun.started_at >= now - timedelta(days=1)))
    queries = build_queries(prefs)
    budget = settings.adzuna_max_calls_per_day - int(calls_today or 0)
    if budget <= 0:
        return {"jobs": [], "calls": 0, "skipped": "daily Adzuna call limit reached", "error": None}
    queries = queries[:budget]

    run = SourceRun(source="adzuna", started_at=now, calls=0, jobs_fetched=0)
    db.add(run)
    own = client is None
    client = client or httpx.Client(timeout=20)
    jobs: dict[str, dict] = {}
    try:
        for what, where in queries:
            run.calls += 1
            for r in search(what, where, client):
                job = to_job(r)
                jobs.setdefault(job["external_id"], job)  # same job from two queries -> once
    except AdzunaError as exc:
        run.error = str(exc)[:500]
        log.warning("Adzuna fetch failed: %s", exc)
    finally:
        if own:
            client.close()
    run.jobs_fetched = len(jobs)
    db.commit()
    return {"jobs": list(jobs.values()), "calls": run.calls, "skipped": None, "error": run.error}


if __name__ == "__main__":  # python -m app.services.adzuna  -> live smoke test with your keys
    if not enabled():
        raise SystemExit("Set ADZUNA_APP_ID and ADZUNA_APP_KEY in .env first.")
    with httpx.Client(timeout=20) as c:
        results = search("Java Developer", "Bangalore", c)
    print(f"OK: {len(results)} results for 'Java Developer' in Bangalore (1 API call used)\n")
    for r in results[:5]:
        j = to_job(r)
        sal = f"{j['salary_min_lpa']}-{j['salary_max_lpa']} LPA" if j["salary_max_lpa"] else "salary not listed"
        print(f"- {j['title']} | {j['company']} ({j['company_type'] or 'type unknown'}) | {j['location']} | "
              f"{sal} | exp {j['exp_min']}-{j['exp_max']} | skills: {', '.join(j['skills'][:5])}")
