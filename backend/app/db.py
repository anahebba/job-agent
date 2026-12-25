"""SQLAlchemy engine, session factory and the FastAPI dependency that hands out a session per request."""
from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings

engine = create_engine(settings.database_url, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    """Create tables that don't exist yet. (We'll switch to Alembic migrations once tables start changing.)"""
    from app import models  # noqa: F401  - registers models on Base.metadata

    Base.metadata.create_all(bind=engine)
