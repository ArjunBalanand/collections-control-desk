import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from control_desk import seed
from control_desk.app import app, get_session
from control_desk.db import Base
from control_desk.systems.settings import DeskSettings


@pytest.fixture
def session_maker():
    """A fresh in-memory bank for each test, at 11:00 in the morning."""
    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    maker = sessionmaker(engine)
    with maker.begin() as session:
        DeskSettings(session).set_demo_time("11:00")
        seed.fill(session)
    return maker


@pytest.fixture
def page(session_maker):
    def test_session():
        with session_maker.begin() as session:
            yield session

    app.dependency_overrides[get_session] = test_session
    # No "with": that would run the startup code against the real database file.
    yield TestClient(app)
    app.dependency_overrides.clear()
