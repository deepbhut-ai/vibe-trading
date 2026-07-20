"""Pytest fixtures: in-memory SQLite override for fast tests."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.models import user  # noqa: F401  ensure model is registered


# In-memory SQLite for hermetic tests (overrides MySQL).
# StaticPool shares a single connection across all sessions so that
# `create_all` and the test session see the same in-memory database.
test_engine = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)


@pytest.fixture(scope="function")
def db():
    Base.metadata.create_all(bind=test_engine)
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=test_engine)


@pytest.fixture(scope="function")
def client(db):
    def override_get_db():
        try:
            yield db
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    # Plain TestClient (no `with`) so the app lifespan — which calls
    # init_db() against the real MySQL engine — does NOT run. Tests use
    # the in-memory SQLite engine set up in the `db` fixture instead.
    c = TestClient(app)
    yield c
    app.dependency_overrides.clear()