from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, HttpUrl
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user
from app.models import User
from app.schemas import RefreshResult, ScoredJobOut
from app.services.job_link import FetchError, add_job_by_hand, import_job_from_url
from app.services.jobs import has_scores, ranked_jobs, refresh_jobs, score_and_save, to_scored_out

router = APIRouter(prefix="/api/jobs", tags=["jobs"])


class JobLink(BaseModel):
    url: HttpUrl


class JobText(BaseModel):
    title: str = Field(min_length=2, max_length=300)
    company: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=50, max_length=20_000)
    url: HttpUrl | None = None


@router.post("/add-link", response_model=ScoredJobOut, status_code=201)
def add_link(body: JobLink, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        job, _ = import_job_from_url(db, user.id, str(body.url))
    except FetchError as exc:
        raise HTTPException(422, str(exc)) from exc
    return _scored(db, user.id, job)


@router.post("/add-text", response_model=ScoredJobOut, status_code=201)
def add_text(body: JobText, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    job = add_job_by_hand(db, user.id, body.title.strip(), body.company.strip(), body.description,
                          str(body.url) if body.url else None)
    return _scored(db, user.id, job)


def _scored(db: Session, user_id: int, job) -> ScoredJobOut:
    row = score_and_save(db, user_id, job)
    db.commit()
    return to_scored_out(job, row)


@router.post("/refresh", response_model=RefreshResult)
def refresh(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Fetch new jobs (throttled) and rescore all of them for the current user."""
    return refresh_jobs(db, user.id)


@router.get("/top", response_model=list[ScoredJobOut])
def top(
    limit: int = Query(10, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not has_scores(db, user.id):  # first visit: score automatically
        refresh_jobs(db, user.id)
    return ranked_jobs(db, user.id, limit=limit)


@router.get("/filtered", response_model=list[ScoredJobOut])
def filtered(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Jobs hidden by your hard filters, with the reason for each."""
    return ranked_jobs(db, user.id, limit=None, filtered=True)
