"""The Nexus client itself, with a pretend web server."""
import httpx
import pytest

from app.config import settings
from app.services import nexus


def server(status, body):
    return httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(status, json=body)))


def test_sends_the_key_and_only_the_inputs(monkeypatch):
    monkeypatch.setattr(settings, "nexus_api_key", "nx_test")
    seen = {}

    def answer(request):
        seen.update(url=str(request.url), key=request.headers["X-API-Key"], body=request.content)
        return httpx.Response(200, json={"output": "Hello", "truncated": False})

    client = httpx.Client(transport=httpx.MockTransport(answer))
    assert nexus.execute("jobs.cover_letter", {"title": "SDE"}, client) == "Hello"
    assert seen["url"].endswith("/v1/use-cases/jobs.cover_letter/execute") and seen["key"] == "nx_test"
    assert b"SDE" in seen["body"] and b"model" not in seen["body"]


def test_shows_the_reason_that_nexus_gives():
    with pytest.raises(nexus.NexusProblem, match="budget"):
        nexus.execute("a.b", {}, server(402, {"code": "BUDGET_USED_UP", "message": "The budget is used up"}))


def test_refuses_half_an_answer():
    with pytest.raises(nexus.NexusProblem, match="not complete"):
        nexus.execute("a.b", {}, server(200, {"output": "Dear te", "truncated": True}))


def test_removes_contact_details_but_keeps_dates():
    text = "me@mail.com, +91-98765-43210, 2021-2025, 08/2023 - 04/2026, 120000 users"
    clean = nexus.without_contact_details(text)
    assert clean == "[email], [phone], 2021-2025, 08/2023 - 04/2026, 120000 users"
