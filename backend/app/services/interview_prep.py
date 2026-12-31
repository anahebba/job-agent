"""Practice questions for one job, written by the AI through Nexus and kept until you ask for new ones."""
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import InterviewPrep, Profile
from app.services import nexus
from app.services.applications import NotAllowed, get_job_for_user


class PrepQuestion(BaseModel):
    topic: str
    question: str
    hint: str


class PrepQuestions(BaseModel):
    questions: list[PrepQuestion] = Field(min_length=1, max_length=12)


def find_prep(db: Session, user_id: int, job_id: int) -> InterviewPrep | None:
    return db.scalar(select(InterviewPrep).where(InterviewPrep.user_id == user_id, InterviewPrep.job_id == job_id))


def write_prep(db: Session, user_id: int, job_id: int) -> InterviewPrep:
    job = get_job_for_user(db, user_id, job_id)
    profile = db.scalar(select(Profile).where(Profile.user_id == user_id))
    if profile is None:
        raise NotAllowed("Upload your resume on the Profile page first.")
    if not nexus.enabled():
        raise NotAllowed("Interview practice needs AI Nexus. Add NEXUS_API_KEY to .env first.")
    try:
        answer = nexus.execute_as("jobs.interview_prep", {
            "title": job.title, "company": job.company, "skills": ", ".join(job.skills or []) or "not stated",
            "description": job.description[:6000], "mySkills": ", ".join(profile.skills or []) or "not stated",
            "myYears": f"{profile.total_experience_years or 0:g}",
        }, PrepQuestions)
    except nexus.NexusProblem as exc:
        raise NotAllowed(str(exc)) from exc
    prep = find_prep(db, user_id, job_id)
    if prep is None:
        prep = InterviewPrep(user_id=user_id, job_id=job_id)
        db.add(prep)
    prep.questions = [q.model_dump() for q in answer.questions]
    db.commit()
    return prep
