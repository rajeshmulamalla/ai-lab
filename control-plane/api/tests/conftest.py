"""Test fixtures: sqlite in-memory control plane behind the FastAPI app."""

from __future__ import annotations

import os

os.environ["DATABASE_URL"] = "sqlite+pysqlite:///:memory:"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from ai_lab_control import db  # noqa: E402
from ai_lab_control.models import Base  # noqa: E402

# A single shared in-memory connection so all sessions see the same data.
db.engine = db.create_engine(
    os.environ["DATABASE_URL"],
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
    future=True,
)
db.SessionLocal = db.sessionmaker(
    bind=db.engine, autoflush=False, expire_on_commit=False
)
Base.metadata.create_all(db.engine)


@pytest.fixture()
def client() -> TestClient:
    from ai_lab_control.main import app

    with TestClient(app) as c:
        yield c
