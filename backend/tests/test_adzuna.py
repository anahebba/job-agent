"""Adzuna integration, tested against a recorded response via httpx.MockTransport (no network)."""
import json
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest

from app.config import settings
from app.models import SourceRun
from app.schemas import PreferencesIn
from app.services import adzuna
from app.services.company_types import company_type
from app.services.scoring import score_job

from .conftest import FIXTURES, TestingSession

PAYLOAD = json.loads((FIXTURES / "adzuna_search.json").read_text())


def mock_client(status=200, payload=PAYLOAD, log=None):
    def handler(request: httpx.Request):
        if log is not None:
            log.append(request)
        return httpx.Response(status, json=payload)
    return httpx.Client(transport=httpx.MockTransport(handler))


@pytest.fixture()
def keys(monkeypatch):
    monkeypatch.setattr(settings, "adzuna_app_id", "id")
    monkeypatch.setattr(settings, "adzuna_app_key", "key")
    monkeypatch.setattr(settings, "adzuna_min_interval_hours", 6)
    monkeypatch.setattr(settings, "adzuna_max_calls_per_day", 30)


# ------------------------------------------------------------------ mapping


def test_mapping_handles_real_world_quirks():
    jobs = {j["external_id"]: j for j in map(adzuna.to_job, PAYLOAD["results"])}

    senior = jobs["4900000001"]
    assert senior["title"] == "Senior Java Developer"  # <strong> tags stripped
    assert senior["salary_max_lpa"] is None  # predicted salary ignored
    assert senior["location"] == "Bangalore, Karnataka" and senior["work_mode"] == "Hybrid"
    assert {"Java", "Spring Boot", "Kafka", "PostgreSQL"} <= set(senior["skills"])

    rzp = jobs["4900000002"]
    assert (rzp["salary_min_lpa"], rzp["salary_max_lpa"]) == (28.0, 40.0)  # INR/yr -> LPA
    assert (rzp["exp_min"], rzp["exp_max"]) == (3, 5) and rzp["company_type"] == "Product"
    assert str(rzp["posted_at"]) == "2026-11-07"

    assert jobs["4900000003"]["company_type"] == "Service"
    assert (jobs["4900000003"]["exp_min"], jobs["4900000003"]["exp_max"]) == (4, 8)
    assert jobs["4900000004"]["work_mode"] == "Remote" and jobs["4900000004"]["exp_min"] == 2
    assert jobs["4900000004"]["company_type"] is None  # unknown company -> neutral


def test_company_types():
    assert company_type("Infosys Limited") == "Service"
    assert company_type("Flipkart Internet Pvt Ltd") == "Product"
    assert company_type("JPMorgan Chase & Co.") == "MNC"
    assert company_type("Citizens Bank Labs") is None  # "citi" must not match inside "Citizens"
    assert company_type(None) is None


def test_queries_from_preferences():
    q = adzuna.build_queries(PreferencesIn())
    assert ("Software Engineer", "Bangalore") in q and ("Software Engineer remote", None) in q
    assert len(q) == 8  # 4 roles x 2 locations


# ------------------------------------------------------------------ throttling + errors


def test_fetch_dedupes_and_records_run(keys, client):
    db, calls = TestingSession(), []
    res = adzuna.fetch_jobs(db, PreferencesIn(), client=mock_client(log=calls))
    assert res["error"] is None and res["calls"] == 8 == len(calls)
    assert len(res["jobs"]) == 5  # same 5 results from 8 queries -> deduped
    req = calls[0]
    assert req.url.path == "/v1/api/jobs/in/search/1" and req.url.params["app_id"] == "id"
    assert db.query(SourceRun).one().jobs_fetched == 5
    db.close()


def test_min_interval_skips_refetch(keys, client):
    db = TestingSession()
    adzuna.fetch_jobs(db, PreferencesIn(), client=mock_client())
    calls = []
    res = adzuna.fetch_jobs(db, PreferencesIn(), client=mock_client(log=calls))
    assert calls == [] and "next fetch" in res["skipped"]
    assert adzuna.fetch_jobs(db, PreferencesIn(), client=mock_client(), force=True)["calls"] == 8
    db.close()


def test_daily_cap(keys, client, monkeypatch):
    monkeypatch.setattr(settings, "adzuna_max_calls_per_day", 10)
    db = TestingSession()
    db.add(SourceRun(source="adzuna", calls=7, error="old",
                     started_at=datetime.now(timezone.utc) - timedelta(hours=1)))
    db.commit()
    res = adzuna.fetch_jobs(db, PreferencesIn(), client=mock_client())
    assert res["calls"] == 3  # only the remaining budget is used
    db.close()


def test_bad_keys_reported_not_crashing(keys, client):
    db = TestingSession()
    res = adzuna.fetch_jobs(db, PreferencesIn(), client=mock_client(status=401, payload={}))
    assert res["jobs"] == [] and "rejected the API keys" in res["error"]
    db.close()


# ------------------------------------------------------------------ end to end via the API


def test_refresh_uses_adzuna_and_hides_samples(keys, client, auth, monkeypatch):
    # The saved example has old dates, and jobs older than 30 days are hidden
    fresh = [{**adzuna.to_job(r), "posted_at": date.today()} for r in PAYLOAD["results"]]
    monkeypatch.setattr(adzuna, "fetch_jobs", lambda db, prefs, force=False: {
        "jobs": fresh, "calls": 8, "skipped": None, "error": None})
    r = client.post("/api/jobs/refresh", headers=auth).json()
    assert r["source"] == "adzuna" and r["fetched"] == 5
    everything = client.get("/api/jobs/top?limit=50", headers=auth).json() + \
        client.get("/api/jobs/filtered", headers=auth).json()
    assert everything and all(j["source"] == "adzuna" for j in everything)  # no fictional jobs mixed in


def test_adzuna_error_surfaces_in_refresh(keys, client, auth, monkeypatch):
    monkeypatch.setattr(adzuna, "fetch_jobs", lambda db, prefs, force=False: {
        "jobs": [], "calls": 1, "skipped": None, "error": "Adzuna rate limit reached - try again later"})
    r = client.post("/api/jobs/refresh", headers=auth)
    assert r.status_code == 200 and "rate limit" in r.json()["source_note"]


# ------------------------------------------------------------------ scoring tweaks for real data


def test_scoring_on_real_shaped_jobs():
    from types import SimpleNamespace as NS
    profile = NS(total_experience_years=2.7, preferred_roles=["Backend Engineer"],
                 skills=["Java", "Spring Boot", "Kafka", "PostgreSQL", "AWS", "Redis", "Python", "FastAPI", "React"])
    prefs = PreferencesIn(min_ctc_lpa=25)
    jobs = {j["external_id"]: NS(**j) for j in map(adzuna.to_job, PAYLOAD["results"])}

    senior = score_job(profile, prefs, jobs["4900000001"])
    assert senior.reasons[0].startswith("Title suggests a senior role")

    rzp = score_job(profile, prefs, jobs["4900000002"])
    assert not rzp.filtered_out and "above your 25 LPA minimum" in " ".join(rzp.reasons)
    # 28-40 LPA vs a 30 LPA minimum: kept (top clears it) but worded honestly
    rzp30 = score_job(profile, PreferencesIn(min_ctc_lpa=30), jobs["4900000002"])
    assert not rzp30.filtered_out and "top of range clears your 30 LPA minimum" in " ".join(rzp30.reasons)

    assert score_job(profile, prefs, jobs["4900000003"]).filtered_out  # pays below min, Service company
    intern = score_job(profile, prefs, jobs["4900000005"])
    assert intern.filtered_out and "Internship" in intern.filter_reason
    assert rzp.score > senior.score


def test_experience_phrasings():
    cases = {
        "Senior Software Engineer - Java Full Stack, ReactJS & Networking from 8 Years (Open)": (8, None),
        "Need 3-5 years of experience in Java": (3, 5),
        "4 to 8 yrs": (4, 8),
        "5+ years with Spring Boot": (5, None),
        "minimum 2 years experience": (2, None),
        "3 years of relevant experience required": (3, None),
        "We have been around for 25 years": (None, None),  # company age, not a requirement
        "Java developer, Bangalore": (None, None),
    }
    for text, expected in cases.items():
        assert adzuna.parse_experience(text) == expected, text
