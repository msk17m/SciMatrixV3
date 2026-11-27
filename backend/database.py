"""Database engine, session factory, and SQLite WAL / Foreign-Key enforcement."""

from typing import Any, Dict
from sqlalchemy import create_engine, event, inspect, text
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


def _ensure_incremental_columns(eng: Engine) -> None:
    """Idempotently adds new nullable/defaulted columns on existing SQLite/PostgreSQL tables."""
    migrations = {
        "papers": {
            "visual_assets_json": "TEXT",
        },
        "library_papers": {
            "visual_assets_json": "TEXT",
            "citation_count": "INTEGER",
        },
        "research_projects": {
            "batch_job_json": "TEXT",
            "ai_allocations_used": "INTEGER NOT NULL DEFAULT 0",
        },
        "manuscripts": {
            "orchestra_state_json": "TEXT",
        },
        "ai_usage_logs": {
            "provider_name": "VARCHAR(64)",
            "cached_tokens": "INTEGER NOT NULL DEFAULT 0",
            "reasoning_tokens": "INTEGER NOT NULL DEFAULT 0",
            "fallbacks_tried": "INTEGER NOT NULL DEFAULT 0",
            "healing_applied": "BOOLEAN NOT NULL DEFAULT 0",
        },
    }
    inspector = inspect(eng)
    existing_tables = set(inspector.get_table_names())
    with eng.begin() as conn:
        for table_name, cols in migrations.items():
            if table_name not in existing_tables:
                continue
            existing_cols = {c["name"] for c in inspector.get_columns(table_name)}
            for col_name, col_ddl in cols.items():
                if col_name not in existing_cols:
                    conn.execute(text(f"ALTER TABLE {table_name} ADD COLUMN {col_name} {col_ddl}"))


def init_db(target_engine: Engine | None = None) -> None:
    """Ensures all registered ORM tables and incremental columns exist."""
    from backend import models  # noqa: F401

    eng = target_engine or engine
    Base.metadata.create_all(bind=eng)
    _ensure_incremental_columns(eng)
