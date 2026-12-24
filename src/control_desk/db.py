"""One database connection for the whole app.

Locally this is a SQLite file, control_desk.db, in the project folder. Set DATABASE_URL to use
Postgres instead. Each simulated bank system keeps its own tables, named after the system.

Three words used everywhere in this project:
- engine:  the connection to the database. The app makes one and shares it.
- session: one piece of work on the database. Either everything in it is saved, or nothing is.
- Base:    the parent of every table class. It is how one command can create all the tables.
"""

import os

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

# Read the .env file, if there is one, so secrets such as DATABASE_URL stay out of the code.
# After this line, os.getenv("NAME") can read any value written in .env.
load_dotenv()


class Base(DeclarativeBase):
    """Every table in the project is a class that inherits from this one.

    For example, "class Customer(Base)" in systems/crm.py describes the crm_customer table.
    Because every table class comes from Base, Base.metadata knows the full list of tables,
    and Base.metadata.create_all(engine) can create them all at once.
    """


def make_engine(url: str | None = None):
    """Make the connection to the database.

    url is where the database is. Most of the time nobody passes one, and it is worked out below.
    The tests pass their own url, so they use a separate database that lives only in memory.
    """
    # Work out where the database is. There are three choices, tried in order.
    # First choice: a url passed in by whoever called this function.
    # Second choice: DATABASE_URL from the environment or the .env file.
    if not url:
        url = os.getenv("DATABASE_URL")
    # Last choice: a SQLite file called control_desk.db, in the folder the app is started from.
    if not url:
        url = "sqlite:///control_desk.db"

    # Hosts hand out urls that start "postgres://" or "postgresql://". The library that talks to
    # Postgres for us is called psycopg, and SQLAlchemy needs its name in the url.
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            # The 1 means: replace only the first time it appears.
            url = url.replace(prefix, "postgresql+psycopg://", 1)

    # pool_pre_ping tests a connection before using it. Hosted databases drop idle ones.
    return create_engine(url, pool_pre_ping=True)


# These two lines run once, when any file first imports db.py.
# engine is the one shared connection to the database.
engine = make_engine()
# SessionLocal is a session maker. Each call of SessionLocal() starts a new session on the engine.
# Most code uses "with SessionLocal.begin() as session:", which saves at the end if all went well,
# and undoes everything if something failed.
SessionLocal = sessionmaker(engine)
