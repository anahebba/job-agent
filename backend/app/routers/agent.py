from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.daily import DAILY_PROMPT
from app.agent.loop import run_agent
from app.db import get_db
from app.deps import get_current_user
from app.models import AgentRun, AgentStep, User

router = APIRouter(prefix="/api/agent", tags=["agent"])


class RunRequest(BaseModel):
    prompt: str = Field(min_length=3, max_length=2000)


class StepOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    index: int
    type: str
    tool_name: str | None
    arguments: dict | None
    result: str | None
    is_error: bool
    text: str | None
    input_tokens: int
    output_tokens: int
    latency_ms: int


class RunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    kind: str
    mode: str
    model: str | None
    prompt: str
    status: str
    final_text: str | None
    error: str | None
    tool_calls: int
    llm_calls: int
    input_tokens: int
    output_tokens: int
    latency_ms: int
    started_at: datetime
    finished_at: datetime | None


class RunDetail(RunOut):
    steps: list[StepOut]


def _detail(db: Session, run: AgentRun) -> RunDetail:
    steps = db.scalars(select(AgentStep).where(AgentStep.run_id == run.id).order_by(AgentStep.index)).all()
    return RunDetail(**RunOut.model_validate(run).model_dump(), steps=[StepOut.model_validate(s) for s in steps])


@router.post("/run", response_model=RunDetail)
async def run(body: RunRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Run the agent on a request and return the full run (Phase 6 adds live streaming)."""
    finished = await run_agent(user.id, body.prompt, kind="chat")
    return _detail(db, db.get(AgentRun, finished.id))


@router.post("/daily", response_model=RunDetail)
async def daily_now(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Trigger today's daily run now (normally automatic after DAILY_RUN_HOUR)."""
    finished = await run_agent(user.id, DAILY_PROMPT, kind="daily")
    return _detail(db, db.get(AgentRun, finished.id))


@router.get("/runs", response_model=list[RunOut])
def runs(limit: int = 20, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return db.scalars(select(AgentRun).where(AgentRun.user_id == user.id)
                      .order_by(AgentRun.started_at.desc()).limit(min(limit, 100))).all()


@router.get("/runs/{run_id}", response_model=RunDetail)
def run_detail(run_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    run = db.get(AgentRun, run_id)
    if run is None or run.user_id != user.id:
        raise HTTPException(404, "Run not found")
    return _detail(db, run)
