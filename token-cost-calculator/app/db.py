"""Database engine and session management (SQLModel over SQLite)."""
from sqlmodel import Session, SQLModel, create_engine

from .config import settings

_engine = None


def get_engine():
    global _engine
    if _engine is None:
        _engine = create_engine(settings.db_url, connect_args={"check_same_thread": False})
    return _engine


def reset_engine() -> None:
    """Used by tests to point at a fresh temp database."""
    global _engine
    _engine = None


def init_db() -> None:
    from . import models  # noqa: F401 — register tables

    SQLModel.metadata.create_all(get_engine())


def get_session():
    with Session(get_engine()) as session:
        yield session
