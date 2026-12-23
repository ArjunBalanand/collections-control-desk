"""One database connection for the whole app.

Locally this is a SQLite file. Set DATABASE_URL to use Postgres instead.
Each simulated bank system keeps its own tables, named after the system.
"""

import os

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

# Read the .env file, if there is one, so secrets such as DATABASE_URL stay out of the code.
load_dotenv()


class Base(DeclarativeBase):
    """Every table in the project is a class that inherits from this one."""


def make_engine(url: str | None = None):
    # First choice: a URL passed in. Second: the environment. Last: a local SQLite file.
    url = url or os.getenv("DATABASE_URL") or "sqlite:///control_desk.db"
    # Hosts hand out "postgres://..." or "postgresql://..."; our driver needs its name in the URL.
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            url = url.replace(prefix, "postgresql+psycopg://", 1)
    # pool_pre_ping tests a connection before using it. Hosted databases drop idle ones.
    return create_engine(url, pool_pre_ping=True)


# The engine is the connection to the database. The app makes one and shares it.
# A session is one piece of work on it. SessionLocal() starts a new session.
engine = make_engine()
SessionLocal = sessionmaker(engine)
