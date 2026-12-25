from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user
from app.models import Preferences, Profile, User
from app.schemas import PreferencesIn, PreferencesOut, ProfileOut, ProfileUpdate
from app.services.resume_parser import parse_resume
from app.services.resume_text import MAX_BYTES, ResumeTextError, extract_text

router = APIRouter(prefix="/api", tags=["profile"])


def _get_or_create_profile(db: Session, user_id: int) -> Profile:
    profile = db.scalar(select(Profile).where(Profile.user_id == user_id))
    if profile is None:
        profile = Profile(user_id=user_id, skills=[], job_titles=[], preferred_roles=[])
        db.add(profile)
    return profile


def _profile_out(profile: Profile | None) -> ProfileOut:
    if profile is None:
        return ProfileOut()
    out = ProfileOut.model_validate(profile, from_attributes=True)
    out.has_resume = bool(profile.resume_text)
    return out


# ---------------- Profile ----------------


@router.get("/profile", response_model=ProfileOut)
def get_profile(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return _profile_out(db.scalar(select(Profile).where(Profile.user_id == user.id)))


@router.post("/profile/resume", response_model=ProfileOut)
async def upload_resume(
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    data = await file.read(MAX_BYTES + 1)
    try:
        text = extract_text(file.filename or "", data)
    except ResumeTextError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc

    # Claude call is blocking network I/O -> run it off the event loop
    parsed, parsed_with, reason = await run_in_threadpool(parse_resume, text)

    profile = _get_or_create_profile(db, user.id)
    for field, value in parsed.model_dump().items():
        setattr(profile, field, value)
    profile.resume_filename = file.filename
    profile.resume_text = text
    profile.parsed_with = parsed_with
    db.commit()
    db.refresh(profile)
    out = _profile_out(profile)
    out.fallback_reason = reason  # shown in the UI when Claude couldn't be used
    return out


@router.put("/profile", response_model=ProfileOut)
def update_profile(body: ProfileUpdate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    profile = _get_or_create_profile(db, user.id)
    for field, value in body.model_dump().items():
        setattr(profile, field, value)
    db.commit()
    db.refresh(profile)
    return _profile_out(profile)


# ---------------- Preferences ----------------


@router.get("/preferences", response_model=PreferencesOut)
def get_preferences(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    prefs = db.scalar(select(Preferences).where(Preferences.user_id == user.id))
    return PreferencesOut.model_validate(prefs) if prefs else PreferencesOut()  # defaults until first save


@router.put("/preferences", response_model=PreferencesOut)
def update_preferences(body: PreferencesIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    prefs = db.scalar(select(Preferences).where(Preferences.user_id == user.id))
    if prefs is None:
        prefs = Preferences(user_id=user.id)
        db.add(prefs)
    for field, value in body.model_dump().items():
        setattr(prefs, field, value)
    db.commit()
    db.refresh(prefs)
    return PreferencesOut.model_validate(prefs)
