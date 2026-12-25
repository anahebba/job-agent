"""
Daily run: once a day (after DAILY_RUN_HOUR in DAILY_RUN_TZ), for every user with a resume,
run the agent with DAILY_PROMPT. Runs inside the web app process (a background task started in
main.py's lifespan). Also runnable by hand / from cron:  python -m app.agent.daily --user you@example.com
"""
import asyncio
import logging
from datetime import datetime, time, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select

from app.agent.loop import run_agent
from app.config import settings
from app.db import SessionLocal
from app.models import AgentRun, Profile, User

log = logging.getLogger(__name__)
CHECK_EVERY_SECONDS = 600

DAILY_PROMPT = """Daily job run.
1. get_profile to recall my skills and preferences.
2. search_jobs with refresh=true, limit=10 to get today's best matches.
3. Many listings are short excerpts (salary/skills/experience missing). For up to 3 of the most promising
   jobs with thin details, call fetch_job_from_url with the job's url to read the full posting; it re-scores the job.
4. Pick the best 2 jobs that still pass my filters (prefer higher score and pay, product companies) and that
   aren't obviously senior/lead roles. For each: prepare_application, then add_to_approval_queue.
5. Summarise: top 5 jobs today with score + one-line why, what you queued, and anything I should double-check."""


def _today_start_utc() -> datetime:
    tz = ZoneInfo(settings.daily_run_tz)
    local_midnight = datetime.combine(datetime.now(tz).date(), time.min, tzinfo=tz)
    return local_midnight.astimezone(timezone.utc)


def users_due() -> list[int]:
    """Users with a resume and no daily run yet today (local time), if it's past the run hour."""
    if datetime.now(ZoneInfo(settings.daily_run_tz)).hour < settings.daily_run_hour:
        return []
    db = SessionLocal()
    try:
        with_resume = db.scalars(select(Profile.user_id).where(Profile.resume_text.is_not(None))).all()
        done_today = set(db.scalars(select(AgentRun.user_id).where(
            AgentRun.kind == "daily", AgentRun.started_at >= _today_start_utc())).all())
        return [u for u in with_resume if u not in done_today]
    finally:
        db.close()


async def run_due_daily() -> int:
    count = 0
    for user_id in users_due():
        log.info("daily run for user %s", user_id)
        await run_agent(user_id, DAILY_PROMPT, kind="daily")
        count += 1
    return count


async def scheduler_loop() -> None:
    """Background task: check every 10 minutes whether a daily run is due."""
    while True:
        try:
            await run_due_daily()
        except Exception:
            log.exception("daily scheduler tick failed")
        await asyncio.sleep(CHECK_EVERY_SECONDS)


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description="Run the daily agent now for one user")
    ap.add_argument("--user", required=True, help="login email")
    email = ap.parse_args().user.strip().lower()
    db = SessionLocal()
    user = db.scalar(select(User).where(User.email == email))
    db.close()
    if not user:
        raise SystemExit(f"No user {email}")
    logging.basicConfig(level=logging.INFO)
    run = asyncio.run(run_agent(user.id, DAILY_PROMPT, kind="daily"))
    print(f"\nRun #{run.id}: {run.status}, {run.tool_calls} tool calls, "
          f"{run.input_tokens}+{run.output_tokens} tokens, {run.latency_ms / 1000:.1f}s\n")
    print(run.final_text or run.error)
