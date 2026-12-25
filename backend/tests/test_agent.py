"""
Agent loop tests: a scripted fake Claude drives the REAL loop against the REAL MCP server
(in-process), with the test database. No network, no tokens spent.
"""
import asyncio
import json
from types import SimpleNamespace as NS

import pytest
from sqlalchemy import select

import app.agent.loop as loop
import app.mcp_server as server
from app.agent import daily
from app.agent.keyword_agent import parse_request
from app.models import AgentRun, AgentStep, Job, User
from app.services import job_link

from .conftest import FIXTURES, TestingSession, register

PROFILE = {
    "full_name": "Test User", "headline": "Backend Engineer", "location": "Bengaluru", "total_experience_years": 2.7,
    "experience_level": "mid", "skills": ["Java", "Spring Boot", "React", "PostgreSQL", "Kafka", "Python", "FastAPI"],
    "job_titles": [], "preferred_roles": ["Backend Engineer"], "summary": "",
}


@pytest.fixture()
def agent_env(client, monkeypatch):
    auth = register(client, email="agent@example.com")
    client.post("/api/profile/resume", headers=auth,
                files={"file": ("r.pdf", (FIXTURES / "sample_resume.pdf").read_bytes(), "application/pdf")})
    client.put("/api/profile", headers=auth, json=PROFILE)
    db = TestingSession()
    uid = db.scalar(select(User.id).where(User.email == "agent@example.com"))
    db.close()
    monkeypatch.setattr(server, "session_factory", TestingSession)
    monkeypatch.setattr(loop, "session_factory", TestingSession)
    monkeypatch.setattr(loop, "mcp_server_params", lambda user_id: server.mcp)  # in-process MCP for tests
    monkeypatch.setenv("JOBAGENT_USER_ID", str(uid))
    monkeypatch.delenv("JOBAGENT_USER_EMAIL", raising=False)
    return NS(client=client, auth=auth, uid=uid)


# ------------------------------------------------------------------ fake Claude


def tool_use(name, args, id_):
    return NS(type="tool_use", id=id_, name=name, input=args)


def text(t):
    return NS(type="text", text=t)


class FakeClaude:
    """Scripted AsyncAnthropic stand-in. Each script item gets the request kwargs and returns content blocks."""

    def __init__(self, script):
        self.script, self.requests = list(script), []
        self.messages = self

    async def create(self, **kw):
        self.requests.append(json.loads(json.dumps(kw, default=lambda o: o.__dict__)))
        step = self.script.pop(0) if len(self.script) > 1 else self.script[0]
        blocks = step(kw) if callable(step) else step
        stop = "tool_use" if any(b.type == "tool_use" for b in blocks) else "end_turn"
        return NS(content=blocks, stop_reason=stop, usage=NS(input_tokens=1000, output_tokens=100))


def last_tool_result(kw) -> dict:
    content = kw["messages"][-1]["content"]
    return json.loads(content[-1]["content"])


def run(**kw):
    return asyncio.run(loop.run_agent(**kw))


# ------------------------------------------------------------------ the loop


def test_full_run_search_then_prepare(agent_env):
    fake = FakeClaude([
        [text("Let me check your profile."), tool_use("get_profile", {}, "t1")],
        [tool_use("search_jobs", {"query": "backend", "limit": 3}, "t2")],
        lambda kw: [tool_use("prepare_application", {"job_id": last_tool_result(kw)["jobs"][0]["job_id"]}, "t3")],
        [text("Top pick: SDE II - Backend at Finch Pay (score 96). Draft prepared; nothing submitted.")],
    ])
    r = run(user_id=agent_env.uid, prompt="find backend roles and prep the best one", anthropic_client=fake)

    assert r.status == "done" and r.mode == "claude" and "Finch Pay" in r.final_text
    assert (r.tool_calls, r.llm_calls) == (3, 4)
    assert (r.input_tokens, r.output_tokens) == (4000, 400)

    # tools were discovered from the MCP server and passed to Claude with their schemas
    sent = {t["name"]: t for t in fake.requests[0]["tools"]}
    assert len(sent) == 8 and "properties" in sent["search_jobs"]["input_schema"]
    assert "Nothing is ever submitted" in fake.requests[0]["system"]

    db = TestingSession()
    steps = db.scalars(select(AgentStep).where(AgentStep.run_id == r.id).order_by(AgentStep.index)).all()
    assert [s.type for s in steps] == ["model", "tool", "model", "tool", "model", "tool", "model"]
    assert [s.tool_name for s in steps if s.type == "tool"] == ["get_profile", "search_jobs", "prepare_application"]
    assert all(not s.is_error for s in steps) and '"cover_letter"' in steps[-2].result
    db.close()


def test_tool_errors_go_back_to_claude(agent_env):
    fake = FakeClaude([
        [tool_use("update_tracker", {"job_id": 1, "status": "Applied"}, "t1")],
        [text("I can't mark jobs as applied; that's your call in the app.")],
    ])
    r = run(user_id=agent_env.uid, prompt="mark job 1 applied", anthropic_client=fake)
    result = fake.requests[1]["messages"][-1]["content"][0]
    assert result["is_error"] is True and "only be set by you" in result["content"]
    assert r.status == "done"


def test_step_limit_stops_the_loop(agent_env):
    fake = FakeClaude([[tool_use("search_jobs", {"limit": 1}, "t")]])  # would loop forever
    fake.script = [[tool_use("search_jobs", {"limit": 1}, f"t{i}")] for i in range(3)] + [[text("Summary so far.")]]
    r = run(user_id=agent_env.uid, prompt="loop", anthropic_client=fake, max_steps=3)
    assert r.status == "max_steps" and r.tool_calls == 3 and r.final_text == "Summary so far."
    final_req = fake.requests[-1]["messages"][-1]["content"]
    assert any("used all 3 tool calls" in c.get("text", "") for c in final_req)


def test_events_are_streamed(agent_env):
    events = []

    async def on_event(e):
        events.append(e["type"])

    fake = FakeClaude([[tool_use("get_profile", {}, "t1")], [text("Done.")]])
    run(user_id=agent_env.uid, prompt="hi", anthropic_client=fake, on_event=on_event)
    assert events == ["start", "model", "tool_start", "tool", "model", "done"]


def test_broken_mcp_server_marks_run_error(agent_env, monkeypatch):
    monkeypatch.setattr(loop, "mcp_server_params", lambda uid: "http://127.0.0.1:9/mcp")  # nothing listening
    r = run(user_id=agent_env.uid, prompt="hi", anthropic_client=FakeClaude([[text("x")]]))
    assert r.status == "error" and r.error


# ------------------------------------------------------------------ keyword fallback


def test_parse_request():
    p = parse_request("find remote backend roles above 20 LPA and prep the top 2", "chat")
    assert p == {"query": "backend", "remote_only": True, "min_salary_lpa": 20.0, "prepare": True,
                 "top_n": 2, "queue": False}
    daily_plan = parse_request(daily.DAILY_PROMPT, "daily")
    assert daily_plan["queue"] is True and daily_plan["top_n"] == 2  # "top 5 jobs today" in the prompt is not a prep count


def test_keyword_agent_without_api_key(agent_env):
    r = run(user_id=agent_env.uid, prompt="find java roles above 20 LPA and prepare the top 2")
    assert r.mode == "keyword" and r.status == "done" and "Keyword mode" in r.final_text
    db = TestingSession()
    tools = db.scalars(select(AgentStep.tool_name).where(AgentStep.run_id == r.id, AgentStep.type == "tool")
                       .order_by(AgentStep.index)).all()
    db.close()
    assert tools == ["search_jobs", "prepare_application", "prepare_application"]


# ------------------------------------------------------------------ API + daily


def test_agent_api_and_run_logs(agent_env):
    c, auth = agent_env.client, agent_env.auth
    r = c.post("/api/agent/run", headers=auth, json={"prompt": "find backend jobs"})
    assert r.status_code == 200 and r.json()["steps"] and r.json()["mode"] == "keyword"
    runs = c.get("/api/agent/runs", headers=auth).json()
    assert runs[0]["id"] == r.json()["id"]
    assert c.get(f"/api/agent/runs/{runs[0]['id']}", headers=auth).json()["steps"][0]["tool_name"] == "search_jobs"

    other = register(c, email="other@example.com")
    assert c.get("/api/agent/runs", headers=other).json() == []
    assert c.get(f"/api/agent/runs/{runs[0]['id']}", headers=other).status_code == 404


def test_daily_due_once_per_day(agent_env, monkeypatch):
    monkeypatch.setattr(daily, "SessionLocal", TestingSession)
    monkeypatch.setattr(daily.settings, "daily_run_hour", 0)
    assert daily.users_due() == [agent_env.uid]
    r = agent_env.client.post("/api/agent/daily", headers=agent_env.auth).json()
    assert r["kind"] == "daily" and r["status"] == "done"
    prepared = [s for s in r["steps"] if s["tool_name"] == "prepare_application"]
    assert len(prepared) == 2
    assert daily.users_due() == []  # already ran today


def test_fetch_enriches_feed_job_in_place(agent_env):
    """The agent opening a listing's full posting updates THAT job instead of creating a duplicate."""
    db = TestingSession()
    from app.services.jobs import refresh_jobs
    refresh_jobs(db, agent_env.uid)
    job = db.scalar(select(Job).where(Job.external_id == "s12"))  # Quill Docs, salary not listed
    before = db.query(Job).count()
    html = (FIXTURES / "job_posting.html").read_text()
    enriched, _ = job_link.import_job_from_url(db, agent_env.uid, job.url, fetch=lambda u: (u, html))
    assert enriched.id == job.id and db.query(Job).count() == before
    assert enriched.source == "sample" and enriched.url == "https://example.com/jobs/s12"
    assert "Kafka" in enriched.skills  # richer skills from the full page
    db.close()
