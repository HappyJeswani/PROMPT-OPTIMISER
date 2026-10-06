# database.py
# ---------------------------------------------------------------
# This file handles the database connection. Local development defaults to
# SQLite; deployments use the DATABASE_URL environment variable.
# ---------------------------------------------------------------

from pathlib import Path
import os

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.engine import URL
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker, declarative_base

load_dotenv()


def build_database_url(database_url: str | None = None) -> URL:
    """Use the configured database, defaulting to the persistent local SQLite path."""
    configured_url = database_url or os.getenv("DATABASE_URL")
    if not configured_url:
        if os.getenv("APP_ENV", "").lower() == "production":
            raise RuntimeError("DATABASE_URL must be configured in production.")
        return URL.create(
            "sqlite",
            database=str(Path(__file__).resolve().parent / "gateway.db"),
        )

    parsed_url = make_url(configured_url)
    if parsed_url.drivername in {"postgres", "postgresql"}:
        parsed_url = parsed_url.set(drivername="postgresql+psycopg")
    return parsed_url


SQLALCHEMY_DATABASE_URL = build_database_url()

if SQLALCHEMY_DATABASE_URL.get_backend_name() == "sqlite":
    engine = create_engine(
        SQLALCHEMY_DATABASE_URL,
        connect_args={"check_same_thread": False},
        pool_pre_ping=True,
    )
else:
    engine = create_engine(SQLALCHEMY_DATABASE_URL, pool_pre_ping=True)

# A "session" is like opening a drawer in the filing cabinet.
# You open it, do your work, then close it.
# SessionLocal is a factory that creates new sessions for us.
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# Base is the "blueprint" that all our database models will inherit from.
# When we say `class User(Base)`, it means User follows this blueprint.
Base = declarative_base()


def get_db():
    """
    FastAPI dependency function.

    This is a "generator" — it opens a database session, hands it to
    whoever needs it (like a bouncer handing a clipboard to a colleague),
    and then ALWAYS closes it when done — even if something crashes.
    
    The `yield` keyword is the magic here:
    - Everything before yield = setup (open the drawer)
    - yield = hand it over to be used
    - Everything after yield (in finally) = cleanup (close the drawer)
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
