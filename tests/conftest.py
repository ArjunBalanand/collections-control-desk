import json
import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from control_desk import seed
from control_desk.agent.model import ModelReply, ToolCall
from control_desk.app import app, get_model
from control_desk.db import Base, make_engine
from control_desk.systems.settings import DeskSettings
from control_desk.web import get_agent_session, get_session


class ScriptedModel:
    """Stands in for Sarvam's model. It gives the replies we list, in order.

    This tests our loop, tools and checks, and not how clever the model is. The evals do that.
    """

    def __init__(self):
        self.script = []
        self.seen = []  # what the loop sent each time

    def will(self, *replies):
        self.script = list(replies)

    def chat(self, messages, tools, call_id):
        self.seen.append(messages)
        reply = self.script.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def says(text: str) -> ModelReply:
    return ModelReply(text=text, tokens_in=1000, tokens_out=20)


def uses(name: str, **inputs) -> ModelReply:
    return ModelReply(text="", tool_calls=[ToolCall("t1", name, json.dumps(inputs))])


@pytest.fixture
def session_maker():
    """A fresh bank for each test, at 11:00 in the morning.

    It is normally in memory. Set TEST_DATABASE_URL to run the same tests on an empty Postgres.
    """
    if url := os.getenv("TEST_DATABASE_URL"):
        engine = make_engine(url)
        Base.metadata.drop_all(engine)
    else:
        engine = create_engine(
            "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
        )
    Base.metadata.create_all(engine)
    maker = sessionmaker(engine)
    with maker.begin() as session:
        DeskSettings(session).set_demo_time("11:00")
        seed.fill(session)
    yield maker
    engine.dispose()


@pytest.fixture
def model():
    return ScriptedModel()


@pytest.fixture
def page(session_maker, model):
    def test_session():
        with session_maker.begin() as session:
            yield session

    def test_agent_session():
        with session_maker() as session:
            yield session

    app.dependency_overrides[get_session] = test_session
    app.dependency_overrides[get_agent_session] = test_agent_session
    app.dependency_overrides[get_model] = lambda: model
    # No "with": that would run the startup code against the real database file.
    yield TestClient(app)
    app.dependency_overrides.clear()
