"""
Job workflows shared by the REST API now and the MCP tools / agent later.
Every function takes user_id from the caller (the session), never from user/model input.
"""
from datetime import date, timedelta

from sqlalchemy import and_, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Job, JobScore, Preferences, Profile
from app.schemas import PreferencesIn, ResumeProfile, ScoredJobOut
from app.services import adzuna
from app.services.job_sources import load_sample_jobs, upsert_jobs

MAX_AGE_DAYS = 30  # hide listings older than this
from app.services.scoring import score_job


def get_profile_and_prefs(db: Session, user_id: int):
    profile = db.scalar(select(Profile).where(Profile.user_id == user_id)) or ResumeProfile()
    prefs = db.scalar(select(Preferences).where(Preferences.user_id == user_id)) or PreferencesIn()
    return profile, prefs


def feed_source() -> str:
    """Real jobs when Adzuna keys are set; otherwise the fictional sample set (never both)."""
    return "adzuna" if adzuna.enabled() else "sample"


def _visible(user_id: int):
    """SQL condition: jobs from the active feed (recent) + this user's own added-by-link jobs."""
    cutoff = date.today() - timedelta(days=MAX_AGE_DAYS)
    feed = and_(Job.source == feed_source(), Job.owner_user_id.is_(None),
                or_(Job.posted_at.is_(None), Job.posted_at >= cutoff))
    return or_(feed, Job.owner_user_id == user_id)


def visible_jobs(db: Session, user_id: int) -> list[Job]:
    return list(db.scalars(select(Job).where(_visible(user_id))))


def score_and_save(db: Session, user_id: int, job: Job, profile=None, prefs=None) -> JobScore:
    if profile is None or prefs is None:
        profile, prefs = get_profile_and_prefs(db, user_id)
    r = score_job(profile, prefs, job)
    row = db.scalar(select(JobScore).where(JobScore.user_id == user_id, JobScore.job_id == job.id))
    if row is None:
        row = JobScore(user_id=user_id, job_id=job.id)
        db.add(row)
    row.score, row.reasons, row.breakdown = r.score, r.reasons, r.breakdown
    row.matched_skills, row.missing_skills = r.matched_skills, r.missing_skills
    row.filtered_out, row.filter_reason, row.scored_with = r.filtered_out, r.filter_reason, r.scored_with
    return row


def refresh_jobs(db: Session, user_id: int, attempts: int = 3, force_fetch: bool = False) -> dict:
    """
    Pull jobs from sources, then (re)score every visible job for this user.
    Concurrency-safe: if two requests refresh at once, one hits a unique-constraint error
    (same job / same score row inserted twice). We roll back and retry; on retry the rows
    exist, so it becomes an update.
    """
    for attempt in range(attempts):
        try:
            return _refresh_once(db, user_id, force_fetch)
        except IntegrityError:
            db.rollback()
            if attempt == attempts - 1:
                raise


def _refresh_once(db: Session, user_id: int, force_fetch: bool = False) -> dict:
    profile, prefs = get_profile_and_prefs(db, user_id)
    source, fetched, note = feed_source(), 0, None
    if source == "adzuna":
        res = adzuna.fetch_jobs(db, prefs, force=force_fetch)
        if res["jobs"]:
            fetched = upsert_jobs(db, "adzuna", res["jobs"])
        note = res["error"] or res["skipped"]
    else:
        fetched = upsert_jobs(db, "sample", load_sample_jobs())

    jobs = visible_jobs(db, user_id)
    rows = [score_and_save(db, user_id, job, profile, prefs) for job in jobs]
    db.commit()
    filtered = sum(r.filtered_out for r in rows)
    return {"jobs_scanned": len(rows), "matches": len(rows) - filtered, "filtered": filtered,
            "source": source, "fetched": fetched, "source_note": note}


def ranked_jobs(db: Session, user_id: int, limit: int | None = 10, filtered: bool = False) -> list[ScoredJobOut]:
    """Best first: score, then higher pay, then newest."""
    rows = db.execute(
        select(Job, JobScore)
        .join(JobScore, JobScore.job_id == Job.id)
        .where(JobScore.user_id == user_id, JobScore.filtered_out.is_(filtered), _visible(user_id))
    ).all()
    rows.sort(key=lambda r: (-r.JobScore.score, -(r.Job.salary_max_lpa or 0),
                             -(r.Job.posted_at.toordinal() if r.Job.posted_at else 0)))
    out = [to_scored_out(job, s) for job, s in rows]
    return out[:limit] if limit else out


def has_scores(db: Session, user_id: int) -> bool:
    """Any scores for jobs in the current feed? (Switching sample -> Adzuna triggers a fresh refresh.)"""
    q = select(JobScore.id).join(Job, Job.id == JobScore.job_id).where(JobScore.user_id == user_id, _visible(user_id))
    return db.scalar(q.limit(1)) is not None


def to_scored_out(job: Job, s: JobScore) -> ScoredJobOut:
    data = {c: getattr(job, c) for c in ScoredJobOut.model_fields if hasattr(job, c)}
    data.update(score=s.score, reasons=s.reasons, matched_skills=s.matched_skills, missing_skills=s.missing_skills,
                breakdown=s.breakdown, filtered_out=s.filtered_out, filter_reason=s.filter_reason,
                scored_with=s.scored_with)
    return ScoredJobOut(**data)
