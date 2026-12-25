"""
Where jobs come from. Phase 3: a bundled JSON file of 30 sample jobs.
Phase 5 adds Adzuna behind the same `upsert_jobs` path, so scoring and the UI don't change.
"""
import json
from datetime import date, timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Job
from app.services.resume_parser import extract_skills

SAMPLE_FILE = Path(__file__).resolve().parents[1] / "data" / "sample_jobs.json"

JOB_FIELDS = ("title", "company", "company_type", "location", "work_mode", "description", "skills",
              "exp_min", "exp_max", "salary_min_lpa", "salary_max_lpa", "posted_at", "url")


def load_sample_jobs() -> list[dict]:
    raw = json.loads(SAMPLE_FILE.read_text())["jobs"]
    today = date.today()
    jobs = []
    for j in raw:
        j = dict(j)
        # stored as "days ago" so the sample always looks fresh
        j["posted_at"] = today - timedelta(days=j.pop("posted_days_ago", 0))
        jobs.append(j)
    return jobs


def upsert_jobs(db: Session, source: str, jobs: list[dict]) -> int:
    """Insert new jobs / update existing ones, keyed by (source, external_id). Returns count."""
    existing = {j.external_id: j for j in db.scalars(select(Job).where(Job.source == source))}
    for data in jobs:
        if not data.get("skills"):
            data["skills"] = extract_skills(f"{data.get('title', '')}\n{data.get('description', '')}")
        job = existing.get(data["external_id"]) or Job(source=source, external_id=data["external_id"])
        for f in JOB_FIELDS:
            if f in data:
                setattr(job, f, data[f])
        db.add(job)
    db.commit()
    return len(jobs)
