from .conftest import register

PROFILE = {
    "full_name": "Test User", "headline": "", "location": "Bengaluru", "total_experience_years": 2.7,
    "experience_level": "mid", "skills": ["Java", "Spring Boot", "React", "PostgreSQL", "Kafka", "Python", "FastAPI"],
    "job_titles": [], "preferred_roles": ["Backend Engineer"], "summary": "",
}


def setup_user(client, auth, min_ctc=18):
    client.put("/api/profile", headers=auth, json=PROFILE)
    prefs = client.get("/api/preferences", headers=auth).json()
    client.put("/api/preferences", headers=auth, json={**prefs, "min_ctc_lpa": min_ctc})


def test_refresh_loads_and_scores_30_sample_jobs(client, auth):
    setup_user(client, auth)
    r = client.post("/api/jobs/refresh", headers=auth).json()
    assert r["jobs_scanned"] == 30 and r["matches"] + r["filtered"] == 30 and r["filtered"] >= 5
    # idempotent: refreshing again doesn't duplicate jobs
    assert client.post("/api/jobs/refresh", headers=auth).json()["jobs_scanned"] == 30


def test_top_10_sorted_and_complete(client, auth):
    setup_user(client, auth)
    jobs = client.get("/api/jobs/top", headers=auth).json()  # auto-refreshes on first call
    assert len(jobs) == 10
    scores = [j["score"] for j in jobs]
    assert scores == sorted(scores, reverse=True)
    first = jobs[0]
    for key in ("company", "location", "posted_at", "reasons", "missing_skills", "score", "url"):
        assert key in first
    assert all(not j["filtered_out"] for j in jobs)
    assert all(not (j["exp_min"] or 0) >= 6 for j in jobs)  # 6+ year roles never shown


def test_filtered_list_has_reasons(client, auth):
    setup_user(client, auth)
    client.post("/api/jobs/refresh", headers=auth)
    hidden = client.get("/api/jobs/filtered", headers=auth).json()
    assert hidden and all(j["filtered_out"] and j["filter_reason"] for j in hidden)
    assert any("Needs" in j["filter_reason"] for j in hidden)


def test_changing_preferences_changes_results(client, auth):
    setup_user(client, auth, min_ctc=10)
    loose = client.post("/api/jobs/refresh", headers=auth).json()["matches"]
    setup_user(client, auth, min_ctc=30)
    strict = client.post("/api/jobs/refresh", headers=auth).json()["matches"]
    assert strict < loose


def test_scores_are_per_user(client, auth):
    setup_user(client, auth, min_ctc=30)
    client.post("/api/jobs/refresh", headers=auth)
    other = register(client, email="other@example.com")  # no profile, default prefs
    client.post("/api/jobs/refresh", headers=other)
    a = {j["id"]: j["score"] for j in client.get("/api/jobs/top?limit=30", headers=auth).json()}
    b = {j["id"]: j["score"] for j in client.get("/api/jobs/top?limit=30", headers=other).json()}
    assert a != b


def test_jobs_require_login(client):
    assert client.get("/api/jobs/top").status_code == 401
    assert client.post("/api/jobs/refresh").status_code == 401


def test_refresh_retries_after_concurrent_insert(client, auth, monkeypatch):
    """Simulates two refreshes racing: first attempt hits a duplicate-key error, retry succeeds."""
    from sqlalchemy.exc import IntegrityError

    import app.services.jobs as jobs_service

    real = jobs_service.upsert_jobs
    calls = {"n": 0}

    def flaky(db, source, jobs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise IntegrityError("INSERT", {}, Exception("duplicate key uq_job_source_external"))
        return real(db, source, jobs)

    monkeypatch.setattr(jobs_service, "upsert_jobs", flaky)
    r = client.post("/api/jobs/refresh", headers=auth)
    assert r.status_code == 200 and r.json()["jobs_scanned"] == 30 and calls["n"] == 2
