"""Shared fixtures: every test gets a fresh temp SQLite DB, no scheduler, no network."""
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def fixtures_dir() -> Path:
    return FIXTURES


@pytest.fixture
def client(tmp_path, monkeypatch):
    """FastAPI TestClient against a fresh, seeded, offline database."""
    from app.config import settings
    from app import db

    monkeypatch.setattr(settings, "db_path", str(tmp_path / "test.db"))
    monkeypatch.setattr(settings, "enable_scheduler", False)
    monkeypatch.setattr(settings, "enable_fetchers", False)
    db.reset_engine()

    from fastapi.testclient import TestClient
    from app.main import create_app

    with TestClient(create_app()) as test_client:  # context manager runs lifespan (init + seed)
        yield test_client
    db.reset_engine()
