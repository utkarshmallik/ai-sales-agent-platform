"""Database connection setup: one engine for the whole app, and a session per request."""

import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

# .env lives in the project root (two folders above this file: app/ -> backend/ -> root).
# Loading it by explicit path means it works no matter which folder we start uvicorn from.
load_dotenv(Path(__file__).resolve().parents[2] / ".env")

DATABASE_URL = os.environ["DATABASE_URL"]  # crash early with a clear KeyError if missing

# The engine manages a pool of connections to Postgres. Create it ONCE and reuse it.
# pool_pre_ping=True checks a connection is alive before using it (avoids stale-connection errors).
engine = create_engine(DATABASE_URL, pool_pre_ping=True)

# A "session" is one unit of work (a conversation with the DB). SessionLocal() makes a new one.
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    """All table classes in models.py inherit from this, so SQLAlchemy knows about them."""


def get_db():
    """FastAPI dependency: open a session for one request and always close it afterwards."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
