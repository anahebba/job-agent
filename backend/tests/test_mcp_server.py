"""
MCP server tests: a real MCP client talks to the server in-process (same JSON-RPC protocol
Claude Desktop uses over stdio), against the test database.
"""
import asyncio
from types import SimpleNamespace

import pytest
from mcp import Client

import app.mcp_server as server
from app.services import applications as apps_service
from app.services import job_link

from .conftest import FIXTURES, TestingSession, register

PROFILE = {
    "full_name": "Test User", "headline": "Backend Engineer", "location": "Bengaluru", "total_experience_years": 2.7,
    "experience_level": "mid", "skills": ["Java", "Spring Boot", "React", "PostgreSQL", "Kafka", "Python", "FastAPI"],
    "job_titles": [], "preferred_roles": ["Backend Engineer"], "summary": "",
}


@pytest.fixture()
def mcp_env(client, monkeypatch):
    """A registered user with a resume + profile; the MCP server is configured to act as them."""
    auth = register(client, email="mcp@example.com")
    client.post("/api/profile/resume", headers=auth,
                files={"file": ("r.pdf", (FIXTURES / "sample_resume.pdf").read_bytes(), "application/pdf")})
    client.put("/api/profile", headers=auth, json=PROFILE)
    prefs = client.get("/api/preferences", headers=auth).json()
    client.put("/api/preferences", headers=auth, json={**prefs, "min_ctc_lpa": 18})

    monkeypatch.setattr(server, "session_factory", TestingSession)
    monkeypatch.setenv("JOBAGENT_USER_EMAIL", "mcp@example.com")
    monkeypatch.delenv("JOBAGENT_USER_ID", raising=False)
    return SimpleNamespace(client=client, auth=auth)


def call(name, args=None):
    async def go():
        async with Client(server.mcp) as c:
            return await c.call_tool(name, args or {})
    return asyncio.run(go())


def ok(name, args=None) -> dict:
    r = call(name, args)
    assert not r.is_error, r.content[0].text if r.content else r
    return r.structured_content


def err(name, args=None) -> str:
    r = call(name, args)
    assert r.is_error
    return r.content[0].text


# ------------------------------------------------------------------ discovery


def test_lists_exactly_the_8_tools_and_no_submit():
    async def go():
        async with Client(server.mcp) as c:
            return [t for t in (await c.list_tools()).tools]
    tools = asyncio.run(go())
    names = {t.name for t in tools}
    assert names == {"get_profile", "search_jobs", "fetch_job_from_url", "score_job", "save_job",
                     "prepare_application", "add_to_approval_queue", "update_tracker"}
    assert not any("submit" in n or "apply" in n for n in names)
    for t in tools:  # no tool lets the model choose the user
        assert "user_id" not in (t.input_schema.get("properties") or {})
        assert t.description
    by_name = {t.name: t for t in tools}
    assert by_name["get_profile"].annotations.read_only_hint is True


# ------------------------------------------------------------------ identity


def test_unconfigured_server_refuses(mcp_env, monkeypatch):
    monkeypatch.delenv("JOBAGENT_USER_EMAIL")
    assert "not configured" in err("get_profile")


def test_unknown_user_refused(mcp_env, monkeypatch):
    monkeypatch.setenv("JOBAGENT_USER_EMAIL", "nobody@example.com")
    assert "not found" in err("get_profile")


# ------------------------------------------------------------------ read tools


def test_get_profile(mcp_env):
    out = ok("get_profile")
    assert out["has_resume"] and out["profile"]["total_experience_years"] == 2.7
    assert out["preferences"]["min_ctc_lpa"] == 18


def test_search_jobs_filters(mcp_env):
    all_jobs = ok("search_jobs", {"limit": 25})
    assert all_jobs["count"] > 10
    scores = [j["score"] for j in all_jobs["jobs"]]
    assert scores == sorted(scores, reverse=True)

    remote = ok("search_jobs", {"remote_only": True, "limit": 25})["jobs"]
    assert remote and all(j["work_mode"] == "Remote" for j in remote)

    rich = ok("search_jobs", {"min_salary_lpa": 30, "limit": 25})["jobs"]
    assert rich and all(float(j["salary"].split("-")[-1].split()[0]) >= 30 for j in rich)

    backend = ok("search_jobs", {"query": "backend", "limit": 25})["jobs"]
    assert backend and all("backend" in j["title"].lower() for j in backend)


def test_score_job(mcp_env):
    job_id = ok("search_jobs", {"limit": 1})["jobs"][0]["job_id"]
    out = ok("score_job", {"job_id": job_id})
    assert 0 <= out["score"] <= 100 and set(out["breakdown"]) >= {"skills", "salary"}
    assert "not found" in err("score_job", {"job_id": 99999})


# ------------------------------------------------------------------ write tools + guard rails


def test_save_prepare_queue_flow(mcp_env):
    job_id = ok("search_jobs", {"limit": 1})["jobs"][0]["job_id"]

    assert ok("save_job", {"job_id": job_id, "notes": "looks great"})["status"] == "Saved"
    assert "prepare_application first" in err("add_to_approval_queue", {"job_id": job_id})

    draft = ok("prepare_application", {"job_id": job_id})  # no API key in tests -> template
    assert draft["drafted_with"] == "template" and draft["cover_letter"] and len(draft["answers"]) == 3

    queued = ok("add_to_approval_queue", {"job_id": job_id})
    assert queued["queue_state"] == "pending" and "Nothing has been submitted" in queued["message"]
    assert queued["status"] == "Saved"  # queueing never marks anything Applied


def test_agent_cannot_approve_or_mark_applied(mcp_env):
    job_id = ok("search_jobs", {"limit": 1})["jobs"][0]["job_id"]
    for status in ("Approved", "Applied"):
        assert "only be set by you" in err("update_tracker", {"job_id": job_id, "status": status})
    assert "Unknown status" in err("update_tracker", {"job_id": job_id, "status": "Hired!!"})
    out = ok("update_tracker", {"job_id": job_id, "status": "Interview", "notes": "HR call Mon"})
    assert out["status"] == "Interview" and "HR call" in out["notes"]


def test_cannot_touch_another_users_link_job(mcp_env, monkeypatch):
    """A job imported by user A is invisible to user B's MCP server."""
    html = (FIXTURES / "job_posting.html").read_text()
    monkeypatch.setattr(job_link, "fetch_html", lambda url: (url, html))
    monkeypatch.setattr(server, "import_job_from_url",
                        lambda db, uid, url: job_link.import_job_from_url(db, uid, url, fetch=lambda u: (u, html)))
    job_id = ok("fetch_job_from_url", {"url": "https://careers.example.com/jobs/123"})["job_id"]

    register(mcp_env.client, email="intruder@example.com")
    monkeypatch.setenv("JOBAGENT_USER_EMAIL", "intruder@example.com")
    for tool, args in [("score_job", {"job_id": job_id}), ("save_job", {"job_id": job_id}),
                       ("prepare_application", {"job_id": job_id})]:
        assert "not found" in err(tool, args).lower() or "resume" in err(tool, args).lower()
    assert all(j["job_id"] != job_id for j in ok("search_jobs", {"limit": 25})["jobs"])


def test_fetch_job_from_url_uses_jsonld(mcp_env, monkeypatch):
    html = (FIXTURES / "job_posting.html").read_text()
    monkeypatch.setattr(server, "import_job_from_url",
                        lambda db, uid, url: job_link.import_job_from_url(db, uid, url, fetch=lambda u: (u, html)))
    out = ok("fetch_job_from_url", {"url": "https://careers.example.com/jobs/123"})
    assert out["title"] == "Backend Engineer II" and out["company"] == "Example Fintech"
    assert out["extracted_with"] == "jsonld" and out["score"] > 0
    # importing the same URL twice doesn't duplicate it
    again = ok("fetch_job_from_url", {"url": "https://careers.example.com/jobs/123"})
    assert again["job_id"] == out["job_id"]


def test_fetch_blocks_internal_addresses():
    for url in ["http://localhost:8000/api/health", "http://127.0.0.1/", "http://10.0.0.5/x",
                "http://169.254.169.254/latest/meta-data/", "file:///etc/passwd"]:
        with pytest.raises(job_link.FetchError):
            job_link.fetch_html(url)


def test_prepare_with_claude_uses_structured_output(mcp_env):
    """Claude path, with a fake client: drafts come back as typed objects and are stored."""
    job_id = ok("search_jobs", {"limit": 1})["jobs"][0]["job_id"]

    class Fake:
        def __init__(self):
            self.messages = self
            self.kwargs = None

        def parse(self, **kw):
            self.kwargs = kw
            draft = kw["output_format"](cover_letter="Dear team, ...", answers=[
                {"question": q, "answer": "..."} for q in ["a", "b", "c"]])
            return SimpleNamespace(parsed_output=draft)

    fake = Fake()
    db = TestingSession()
    uid = db.scalar(__import__("sqlalchemy").select(__import__("app.models", fromlist=["User"]).User.id)
                    .where(__import__("app.models", fromlist=["User"]).User.email == "mcp@example.com"))
    out = apps_service.prepare_application(db, uid, job_id, client=fake)
    db.close()
    assert out["drafted_with"] == "claude" and out["cover_letter"].startswith("Dear team")
    assert fake.kwargs["output_format"] is apps_service.ApplicationDraft
    assert "<resume>" in fake.kwargs["messages"][0]["content"]
