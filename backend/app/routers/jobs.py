from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user
from app.models import User
from app.schemas import RefreshResult, ScoredJobOut
from app.services.jobs import has_scores, ranked_jobs, refresh_jobs

router = APIRouter(prefix="/api/jobs", tags=["jobs"])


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
