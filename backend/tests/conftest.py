"""
Shared test setup. Uses TEST_DATABASE_URL if set (Postgres), else in-memory SQLite.
The Anthropic key is blanked so tests never call the real API or spend money.
"""
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import settings
from app.db import Base, get_db
from app.main import app

FIXTURES = Path(__file__).parent / "fixtures"

url = os.getenv("TEST_DATABASE_URL", "sqlite://")
kwargs = {"connect_args": {"check_same_thread": False}, "poolclass": StaticPool} if url.startswith("sqlite") else {}
engine = create_engine(url, **kwargs)
TestingSession = sessionmaker(bind=engine, expire_on_commit=False)


def override_get_db():
    db = TestingSession()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture(autouse=True)
def no_real_ai(monkeypatch):
    monkeypatch.setattr(settings, "anthropic_api_key", "")
    monkeypatch.setattr(settings, "nexus_api_key", "")
    monkeypatch.setattr(settings, "adzuna_app_id", "")
    monkeypatch.setattr(settings, "adzuna_app_key", "")


@pytest.fixture()
def client():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    app.dependency_overrides[get_db] = override_get_db
    # Not using `with TestClient(...)` skips the lifespan, which would touch the real DB
    yield TestClient(app)
    app.dependency_overrides.clear()


def register(client, email="user@example.com", password="supersecret1") -> dict:
    r = client.post("/api/auth/register", json={"email": email, "password": password})
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture()
def auth(client) -> dict:
    return register(client)
