"""One database connection for the whole app.

Locally this is a SQLite file. Set DATABASE_URL to use Postgres instead.
Each simulated bank system keeps its own tables, named after the system.
"""

import os

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

load_dotenv()


class Base(DeclarativeBase):
    """Every table in the project is a class that inherits from this one."""


def make_engine(url: str | None = None):
    url = url or os.getenv("DATABASE_URL") or "sqlite:///control_desk.db"
    # Hosts hand out "postgres://..." or "postgresql://..."; our driver needs its name in the URL.
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            url = url.replace(prefix, "postgresql+psycopg://", 1)
    return create_engine(url, pool_pre_ping=True)


engine = make_engine()
SessionLocal = sessionmaker(engine)
