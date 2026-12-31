"""The letter, your decision and the tracker, with a pretend Nexus."""
import json

import pytest

from app.config import settings
from app.models import Profile
from app.services import nexus

from .conftest import TestingSession, register

RESUME = "Asha Rao\nasha@example.com | +91 98765 43210\nJava engineer, Aug 2023 - Apr 2026, Spring Boot, Kafka"
LETTER = {"cover_letter": "Dear team, I built Kafka services.",
          "answers": [{"question": "Why?", "answer": "Because."}]}


@pytest.fixture()
def job_id(client, auth) -> int:
    client.post("/api/jobs/refresh", headers=auth)
    with TestingSession() as db:
        user_id = client.get("/api/auth/me", headers=auth).json()["id"]
        db.add(Profile(user_id=user_id, resume_text=RESUME, skills=["Java", "Kafka"], job_titles=[], preferred_roles=[]))
        db.commit()
    return client.get("/api/jobs/top", headers=auth).json()[0]["id"]


@pytest.fixture()
def sent(monkeypatch) -> list:
    """Turns Nexus on and remembers what the app sends to it."""
    calls = []
    monkeypatch.setattr(settings, "nexus_api_key", "nx_test")

    def answer(use_case, inputs, client=None):
        calls.append((use_case, inputs))
        if use_case == "jobs.interview_prep":
            return json.dumps({"questions": [{"topic": "Kafka", "question": "What is a topic?", "hint": "Think of a list"}]})
        return "```json\n" + json.dumps(LETTER) + "\n```"

    monkeypatch.setattr(nexus, "execute", answer)
    return calls


def post(client, auth, job_id, what, body=None):
    return client.post(f"/api/applications/{job_id}/{what}", headers=auth, json=body)


def test_letter_goes_through_nexus_without_contact_details(client, auth, job_id, sent):
    result = post(client, auth, job_id, "draft", {"wish": "shorter"}).json()

    application = result["application"]
    assert result["problem"] is None
    assert application["drafted_with"] == "nexus" and application["queue_state"] == "pending"
    use_case, inputs = sent[0]
    assert use_case == "jobs.cover_letter" and inputs["wish"] == "shorter"
    assert "asha@example.com" not in inputs["resume"] and "98765" not in inputs["resume"]
    assert "Aug 2023 - Apr 2026" in inputs["resume"]


def test_template_and_a_reason_when_nexus_refuses(client, auth, job_id, sent, monkeypatch):
    def refuse(*_, **__):
        raise nexus.NexusProblem("The monthly budget is used up")

    monkeypatch.setattr(nexus, "execute", refuse)
    result = post(client, auth, job_id, "draft", {}).json()
    assert result["problem"] == "The monthly budget is used up"
    assert result["application"]["drafted_with"] == "template"


def test_you_approve_apply_and_the_history_remembers_it(client, auth, job_id, sent):
    post(client, auth, job_id, "draft", {})
    edited = client.put(f"/api/applications/{job_id}", headers=auth, json={"cover_letter": "My own words"}).json()
    assert edited["cover_letter"] == "My own words" and edited["answers"]

    assert post(client, auth, job_id, "approve").json()["status"] == "Approved"
    assert post(client, auth, job_id, "approve").status_code == 409
    # An approved letter is never overwritten
    assert post(client, auth, job_id, "draft", {}).status_code == 409
    done = post(client, auth, job_id, "status", {"status": "Applied"}).json()
    assert [e["status"] for e in done["history"]] == ["Saved", "Approved", "Applied"]
    assert client.get(f"/api/applications/{job_id}", headers=auth).status_code == 405


def test_a_rejected_letter_can_be_written_again(client, auth, job_id, sent):
    post(client, auth, job_id, "draft", {})
    assert post(client, auth, job_id, "reject").json()["queue_state"] == "rejected"
    assert post(client, auth, job_id, "draft", {"wish": "warmer"}).json()["application"]["queue_state"] == "pending"


def test_interview_practice_is_kept(client, auth, job_id, sent):
    post(client, auth, job_id, "save")
    post(client, auth, job_id, "interview-prep")
    assert client.get("/api/applications", headers=auth).json()[0]["interview_questions"][0]["topic"] == "Kafka"


def test_interview_practice_needs_nexus(client, auth, job_id):
    post(client, auth, job_id, "save")
    assert post(client, auth, job_id, "interview-prep").status_code == 409


def test_nobody_sees_or_changes_the_list_of_somebody_else(client, auth, job_id, sent):
    post(client, auth, job_id, "save")
    other = register(client, "other@example.com")
    assert client.get("/api/applications", headers=other).json() == []
    assert client.delete(f"/api/applications/{job_id}", headers=other).status_code == 404
    assert client.delete(f"/api/applications/{job_id}", headers=auth).status_code == 204


def test_add_a_job_by_pasting_its_text(client, auth, job_id):
    text = {"title": "Java Developer", "company": "Acme", "description": "We need Java, Spring Boot and Kafka. " * 3}
    added = client.post("/api/jobs/add-text", headers=auth, json=text)
    assert added.status_code == 201 and "Kafka" in added.json()["skills"]
    assert client.post("/api/jobs/add-text", headers=auth, json=text).json()["id"] == added.json()["id"]
    other = register(client, "other@example.com")
    assert post(client, other, added.json()["id"], "save").status_code == 404


def test_refuses_a_link_into_the_own_network(client, auth):
    r = client.post("/api/jobs/add-link", headers=auth, json={"url": "http://127.0.0.1:8090/v1/usage"})
    assert r.status_code == 422 and "private" in r.json()["detail"]
