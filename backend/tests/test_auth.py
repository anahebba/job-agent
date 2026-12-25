CREDS = {"email": "Ananya@Example.com", "password": "supersecret1"}


def test_register_login_me(client):
    r = client.post("/api/auth/register", json=CREDS)
    assert r.status_code == 201
    token = r.json()["access_token"]

    r = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    assert r.json()["email"] == "ananya@example.com"  # normalised to lowercase

    r = client.post("/api/auth/login", json={**CREDS, "email": "ananya@example.com"})
    assert r.status_code == 200 and r.json()["access_token"]


def test_duplicate_email_rejected(client):
    client.post("/api/auth/register", json=CREDS)
    assert client.post("/api/auth/register", json=CREDS).status_code == 409


def test_wrong_password_and_unknown_user_same_error(client):
    client.post("/api/auth/register", json=CREDS)
    bad_pw = client.post("/api/auth/login", json={**CREDS, "password": "wrongpass1"})
    no_user = client.post("/api/auth/login", json={"email": "nobody@example.com", "password": "whatever12"})
    assert bad_pw.status_code == no_user.status_code == 401
    assert bad_pw.json() == no_user.json()


def test_me_requires_valid_token(client):
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization": "Bearer garbage"}).status_code == 401


def test_short_password_rejected(client):
    assert client.post("/api/auth/register", json={"email": "a@b.com", "password": "short"}).status_code == 422
