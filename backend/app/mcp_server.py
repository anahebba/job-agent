"""
Job Hunt Agent - MCP server (MCP Python SDK v2, `MCPServer`, formerly FastMCP).

Exposes the app's capabilities as MCP tools so ANY MCP client can use them:
Claude Desktop, MCP Inspector, or our own agent loop (Phase 5).

Security model
  - Identity comes from the server process, never from the model: the user is fixed by the
    JOBAGENT_USER_ID / JOBAGENT_USER_EMAIL env var the host sets when it launches this server.
    No tool takes a user_id argument, so a prompt-injected model can't act as someone else.
  - Every job_id is checked for ownership (shared jobs or your own added-by-link jobs).
  - There is deliberately NO submit/apply tool. The most the agent can do is queue a draft
    for your review; approval and "Applied" are human-only actions in the UI.

Transport: stdio (the host launches this as a subprocess and talks JSON-RPC over stdin/stdout).
So: never print() here - stdout belongs to the protocol. Logs go to stderr.
"""
import logging
from typing import Any
import os
import sys
from contextlib import contextmanager

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from sqlalchemy import select

from app.db import SessionLocal, init_db
from app.models import Profile, User
from app.services import applications as apps
from app.services.job_link import FetchError, import_job_from_url
from app.services.jobs import (get_profile_and_prefs, has_scores, ranked_jobs, refresh_jobs, score_and_save,
                               to_scored_out)

logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
log = logging.getLogger("job-agent-mcp")

session_factory = SessionLocal  # tests swap this for a test DB

INSTRUCTIONS = """Tools for an Indian software engineer's job search (Bengaluru / remote India, ~3 yrs exp).
Typical flow: get_profile -> search_jobs -> score_job / fetch_job_from_url -> prepare_application -> add_to_approval_queue.
Nothing is ever submitted: queued drafts wait for the user's approval in the app. Salaries are in LPA (INR lakhs/yr).
Always pass job_id values returned by search_jobs or fetch_job_from_url."""

mcp = MCPServer(name="job-hunt-agent", title="Job Hunt Agent", version="0.4.0", instructions=INSTRUCTIONS)

READ = ToolAnnotations(read_only_hint=True, open_world_hint=False)
WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=False)


# ------------------------------------------------------------------ identity + db


def current_user_id(db) -> int:
    """The user this server acts for - from the launching process's environment only."""
    if uid := os.getenv("JOBAGENT_USER_ID"):
        user = db.get(User, int(uid))
    elif email := os.getenv("JOBAGENT_USER_EMAIL"):
        user = db.scalar(select(User).where(User.email == email.strip().lower()))
    else:
        raise ToolError("Server not configured: set JOBAGENT_USER_EMAIL (or JOBAGENT_USER_ID) for this MCP server.")
    if user is None:
        raise ToolError("Configured user not found. Register in the web app first.")
    return user.id


@contextmanager
def user_session():
    db = session_factory()
    try:
        yield db, current_user_id(db)
    except (apps.NotAllowed, FetchError) as exc:
        db.rollback()
        raise ToolError(str(exc)) from exc
    finally:
        db.close()


def _brief(j) -> dict[str, Any]:
    """Compact job view - keeps tool results small, which saves the model's tokens."""
    salary = f"{j.salary_min_lpa:g}-{j.salary_max_lpa:g} LPA" if j.salary_min_lpa and j.salary_max_lpa else (
        f"up to {j.salary_max_lpa:g} LPA" if j.salary_max_lpa else "not listed")
    return {
        "job_id": j.id, "title": j.title, "company": j.company, "company_type": j.company_type,
        "location": j.location, "work_mode": j.work_mode, "salary": salary,
        "experience": f"{j.exp_min:g}-{j.exp_max:g} yrs" if j.exp_min is not None and j.exp_max is not None else None,
        "posted": j.posted_at.isoformat() if j.posted_at else None,
        "score": j.score, "reasons": j.reasons, "missing_skills": j.missing_skills, "url": j.url,
    }


# ------------------------------------------------------------------ tools


@mcp.tool(annotations=READ)
def get_profile() -> dict[str, Any]:
    """Get the user's resume profile (skills, experience, roles) and job preferences (roles, years, locations, minimum CTC in LPA, company types)."""
    with user_session() as (db, uid):
        profile, prefs = get_profile_and_prefs(db, uid)
        p = {k: getattr(profile, k, None) for k in (
            "full_name", "headline", "location", "total_experience_years", "experience_level",
            "skills", "job_titles", "preferred_roles", "summary")}
        has_resume = isinstance(profile, Profile) and bool(profile.resume_text)
        return {
            "profile": p, "has_resume": has_resume,
            "preferences": {k: getattr(prefs, k) for k in (
                "role_keywords", "exp_min", "exp_max", "locations", "work_modes", "min_ctc_lpa", "company_types")},
        }


@mcp.tool(annotations=READ)
def search_jobs(
    query: str = "",
    remote_only: bool = False,
    min_salary_lpa: float | None = None,
    min_score: int = 0,
    limit: int = 10,
    refresh: bool = False,
) -> dict[str, Any]:
    """Search jobs already ranked for this user (best first). Jobs failing the user's hard filters are excluded.

    Args:
        query: words to match in title, company or skills, e.g. "backend java". Empty = all.
        remote_only: only Remote roles.
        min_salary_lpa: only jobs whose listed max salary is at least this (unlisted salaries are excluded when set).
        min_score: only jobs scoring at least this (0-100).
        limit: max results (1-25).
        refresh: re-fetch and re-score jobs first.
    """
    with user_session() as (db, uid):
        if refresh or not has_scores(db, uid):
            refresh_jobs(db, uid)
        words = [w for w in query.lower().split() if w]
        results = []
        for j in ranked_jobs(db, uid, limit=None):
            hay = f"{j.title} {j.company} {' '.join(j.skills)}".lower()
            if words and not all(w in hay for w in words):
                continue
            if remote_only and j.work_mode != "Remote":
                continue
            if min_salary_lpa is not None and (j.salary_max_lpa or 0) < min_salary_lpa:
                continue
            if j.score < min_score:
                continue
            results.append(_brief(j))
        limit = max(1, min(limit, 25))
        return {"count": len(results), "jobs": results[:limit]}


@mcp.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=True))
def fetch_job_from_url(url: str) -> dict[str, Any]:
    """Import a job posting from a URL (company careers page, job board): fetch the page, extract title, company, skills, experience and salary, save it to the user's jobs and score it."""
    with user_session() as (db, uid):
        job, how = import_job_from_url(db, uid, url)
        row = score_and_save(db, uid, job)
        db.commit()
        scored = to_scored_out(job, row)
        out = _brief(scored)
        out.update(extracted_with=how, filtered_out=scored.filtered_out, filter_reason=scored.filter_reason)
        return out


@mcp.tool(annotations=WRITE)
def score_job(job_id: int) -> dict[str, Any]:
    """Score one job against the user's resume and preferences: 0-100 score, reasons, matched and missing skills, per-part breakdown, and whether a hard filter excludes it."""
    with user_session() as (db, uid):
        job = apps.get_job_for_user(db, uid, job_id)
        s = score_and_save(db, uid, job)
        db.commit()
        return {"job_id": job.id, "title": job.title, "company": job.company, "score": s.score,
                "reasons": s.reasons, "matched_skills": s.matched_skills, "missing_skills": s.missing_skills,
                "breakdown": s.breakdown, "filtered_out": s.filtered_out, "filter_reason": s.filter_reason}


@mcp.tool(annotations=WRITE)
def save_job(job_id: int, notes: str | None = None) -> dict[str, Any]:
    """Save a job to the user's tracker (status 'Saved'), optionally with a note."""
    with user_session() as (db, uid):
        return apps.save_job(db, uid, job_id, notes)


@mcp.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False))
def prepare_application(job_id: int, questions: list[str] | None = None) -> dict[str, Any]:
    """Draft a tailored cover letter and short answers for a job using the user's resume. Stored as an editable draft; nothing is sent.

    Args:
        job_id: the job to prepare for.
        questions: optional application questions; defaults to why-this-company, most relevant project, notice period/CTC.
    """
    with user_session() as (db, uid):
        return apps.prepare_application(db, uid, job_id, questions)


@mcp.tool(annotations=WRITE)
def add_to_approval_queue(job_id: int) -> dict[str, Any]:
    """Put a prepared application in the user's review queue. The user approves, edits or rejects it in the app. This does NOT submit anything. Call prepare_application first."""
    with user_session() as (db, uid):
        return apps.add_to_queue(db, uid, job_id)


@mcp.tool(annotations=WRITE)
def update_tracker(job_id: int, status: str, notes: str | None = None) -> dict[str, Any]:
    """Update a job's tracker status and/or add a note. Allowed: Saved, Interview, Offer, Rejected. ('Approved' and 'Applied' can only be set by the user in the app.)"""
    with user_session() as (db, uid):
        return apps.update_status(db, uid, job_id, status, notes, by="agent")


def main() -> None:
    init_db()  # make sure tables exist if the web app hasn't run yet
    log.info("Job Hunt Agent MCP server starting (stdio)")
    mcp.run()  # stdio transport by default


if __name__ == "__main__":
    main()
