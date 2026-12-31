"""The approval queue and the tracker. Nothing here sends anything to a company: you apply yourself."""
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user
from app.models import Application, InterviewPrep, Job, JobScore, User
from app.services import applications as service
from app.services.applications import QA
from app.services.interview_prep import PrepQuestion, write_prep

router = APIRouter(prefix="/api/applications", tags=["applications"])


class JobBrief(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    title: str
    company: str
    location: str | None
    url: str | None


class ApplicationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    job_id: int
    status: str
    queue_state: str | None
    cover_letter: str | None
    answers: list[QA]
    drafted_with: str | None
    notes: str | None
    history: list[dict]
    updated_at: datetime
    job: JobBrief
    score: int | None = None
    interview_questions: list[PrepQuestion] = []


class DraftRequest(BaseModel):
    wish: str = Field("", max_length=300)  # e.g. "shorter, and more about Kafka"


class DraftResult(BaseModel):
    application: ApplicationOut
    problem: str | None = None  # why the AI was not used


class ApplicationEdit(BaseModel):
    cover_letter: str | None = Field(None, max_length=10_000)
    answers: list[QA] | None = Field(None, max_length=10)
    notes: str | None = Field(None, max_length=5_000)


class StatusChange(BaseModel):
    status: Literal["Saved", "Approved", "Applied", "Interview", "Offer", "Rejected"]


def _load(db: Session, user_id: int, job_id: int | None = None) -> list[ApplicationOut]:
    query = (select(Application, Job, JobScore.score, InterviewPrep.questions)
             .join(Job, Job.id == Application.job_id)
             .outerjoin(JobScore, (JobScore.job_id == Job.id) & (JobScore.user_id == user_id))
             .outerjoin(InterviewPrep, (InterviewPrep.job_id == Job.id) & (InterviewPrep.user_id == user_id))
             .where(Application.user_id == user_id).order_by(Application.updated_at.desc()))
    if job_id is not None:
        query = query.where(Application.job_id == job_id)
    return [ApplicationOut(**{name: getattr(app, name) for name in ApplicationOut.model_fields if hasattr(app, name)},
                           job=JobBrief.model_validate(job), score=score, interview_questions=questions or [])
            for app, job, score, questions in db.execute(query)]


def _one(db: Session, user_id: int, job_id: int) -> ApplicationOut:
    found = _load(db, user_id, job_id)
    if not found:
        raise HTTPException(404, "This job is not in your list")
    return found[0]


def _try(action):
    try:
        return action()
    except service.NotAllowed as exc:
        raise HTTPException(404 if "not found" in str(exc) else 409, str(exc)) from exc


@router.get("", response_model=list[ApplicationOut])
def all_applications(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return _load(db, user.id)


@router.post("/{job_id}/save", response_model=ApplicationOut)
def save(job_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _try(lambda: service.save_job(db, user.id, job_id))
    return _one(db, user.id, job_id)


@router.post("/{job_id}/draft", response_model=DraftResult)
def draft(job_id: int, body: DraftRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Writes the letter and puts it into the queue for your review."""
    result = _try(lambda: service.prepare_application(db, user.id, job_id, wish=body.wish))
    _try(lambda: service.add_to_queue(db, user.id, job_id))
    return DraftResult(application=_one(db, user.id, job_id), problem=result.get("problem"))


@router.put("/{job_id}", response_model=ApplicationOut)
def edit(job_id: int, body: ApplicationEdit, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _one(db, user.id, job_id)
    service.edit_application(db, user.id, job_id, **body.model_dump(exclude_unset=True))
    return _one(db, user.id, job_id)


@router.post("/{job_id}/approve", response_model=ApplicationOut)
def approve(job_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _try(lambda: service.decide(db, user.id, job_id, approved=True))
    return _one(db, user.id, job_id)


@router.post("/{job_id}/reject", response_model=ApplicationOut)
def reject(job_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _try(lambda: service.decide(db, user.id, job_id, approved=False))
    return _one(db, user.id, job_id)


@router.post("/{job_id}/status", response_model=ApplicationOut)
def change_status(job_id: int, body: StatusChange, user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    _try(lambda: service.update_status(db, user.id, job_id, body.status, by="user"))
    return _one(db, user.id, job_id)


@router.post("/{job_id}/interview-prep", response_model=ApplicationOut)
def interview_prep(job_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _one(db, user.id, job_id)
    _try(lambda: write_prep(db, user.id, job_id))
    return _one(db, user.id, job_id)


@router.delete("/{job_id}", status_code=204)
def remove(job_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _one(db, user.id, job_id)
    service.remove_application(db, user.id, job_id)
