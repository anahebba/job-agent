from .conftest import FIXTURES, register


def upload(client, auth, name, content=None, mime="application/pdf"):
    data = content if content is not None else (FIXTURES / name).read_bytes()
    return client.post("/api/profile/resume", headers=auth, files={"file": (name, data, mime)})


def test_empty_profile_before_upload(client, auth):
    r = client.get("/api/profile", headers=auth)
    assert r.status_code == 200
    assert r.json()["has_resume"] is False and r.json()["skills"] == []


def test_upload_pdf_parses_and_saves(client, auth):
    r = upload(client, auth, "sample_resume.pdf")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["parsed_with"] == "keyword"  # no API key in tests
    assert "ANTHROPIC_API_KEY" in body["fallback_reason"]
    assert body["has_resume"] is True and body["resume_filename"] == "sample_resume.pdf"
    assert "Spring Boot" in body["skills"]
    assert "resume_text" not in body  # raw text never sent back to the browser

    assert client.get("/api/profile", headers=auth).json()["skills"] == body["skills"]


def test_upload_docx(client, auth):
    mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    r = upload(client, auth, "sample_resume.docx", mime=mime)
    assert r.status_code == 200 and "React" in r.json()["skills"]


def test_upload_rejects_bad_file(client, auth):
    r = upload(client, auth, "resume.txt", content=b"hello" * 100, mime="text/plain")
    assert r.status_code == 422 and "Only .pdf and .docx" in r.json()["detail"]


def test_edit_profile(client, auth):
    upload(client, auth, "sample_resume.pdf")
    current = client.get("/api/profile", headers=auth).json()
    edited = {**current, "total_experience_years": 3.0, "skills": ["Java", "Kafka"], "headline": "Backend Engineer"}
    r = client.put("/api/profile", headers=auth, json=edited)
    assert r.status_code == 200
    assert r.json()["skills"] == ["Java", "Kafka"] and r.json()["has_resume"] is True


def test_preferences_defaults_and_update(client, auth):
    d = client.get("/api/preferences", headers=auth).json()
    assert d["exp_min"] == 2 and d["exp_max"] == 5
    assert "SDE II" in d["role_keywords"] and "Bengaluru" in d["locations"]

    new = {**d, "min_ctc_lpa": 20, "work_modes": ["Remote"], "company_types": ["Product"]}
    r = client.put("/api/preferences", headers=auth, json=new)
    assert r.status_code == 200 and r.json()["min_ctc_lpa"] == 20
    assert client.get("/api/preferences", headers=auth).json()["work_modes"] == ["Remote"]


def test_preferences_validation(client, auth):
    d = client.get("/api/preferences", headers=auth).json()
    assert client.put("/api/preferences", headers=auth, json={**d, "exp_min": 6, "exp_max": 3}).status_code == 422
    assert client.put("/api/preferences", headers=auth, json={**d, "work_modes": ["Moon"]}).status_code == 422


def test_users_cannot_see_each_others_data(client, auth):
    upload(client, auth, "sample_resume.pdf")
    other = register(client, email="other@example.com")
    assert client.get("/api/profile", headers=other).json()["has_resume"] is False


def test_profile_requires_login(client):
    assert client.get("/api/profile").status_code == 401
    assert client.get("/api/preferences").status_code == 401
