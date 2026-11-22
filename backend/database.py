"""Database engine, session factory, and SQLite WAL / Foreign-Key enforcement."""

from typing import Any, Dict
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import declarative_base, sessionmaker

from backend.config import DATABASE_URL


def _attach_sqlite_pragmas(eng: Engine) -> None:
    """Enforces foreign keys, WAL concurrency, and busy timeout on SQLite connections."""
    @event.listens_for(eng, "connect")
    def _set_sqlite_pragma(dbapi_connection, connection_record):  # noqa: ANN001, ARG001
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON;")
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA synchronous=NORMAL;")
        cursor.execute("PRAGMA busy_timeout=30000;")
        cursor.close()


def create_db_engine(db_url: str) -> Engine:
    """Creates a configured SQLAlchemy Engine for PostgreSQL or SQLite."""
    is_sqlite = db_url.startswith("sqlite")
    kwargs: Dict[str, Any] = {"pool_pre_ping": True}
    if is_sqlite:
        kwargs["connect_args"] = {"check_same_thread": False, "timeout": 30}
    else:
        kwargs["pool_size"] = 10
        kwargs["max_overflow"] = 20

    eng = create_engine(db_url, **kwargs)
    if is_sqlite:
        _attach_sqlite_pragmas(eng)
    return eng


engine = create_db_engine(DATABASE_URL)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    """FastAPI dependency yielding a transactional SQLAlchemy session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db(target_engine: Engine | None = None) -> None:
    """Ensures all registered ORM tables exist."""
    from backend import models  # noqa: F401

    Base.metadata.create_all(bind=target_engine or engine)
