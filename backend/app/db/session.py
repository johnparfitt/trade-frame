from collections.abc import Generator

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings

settings = get_settings()

# check_same_thread=False is needed because FastAPI may access the SQLite
# connection from different threads.
engine = create_engine(
    settings.database_url,
    connect_args={"check_same_thread": False} if settings.database_url.startswith("sqlite") else {},
)

SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


class Base(DeclarativeBase):
    pass


def init_db() -> None:
    # Import models so they are registered on Base.metadata before create_all.
    from app.db import models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    _ensure_brief_score_columns()


def _ensure_brief_score_columns() -> None:
    """Add combined-score columns to a database created before they existed."""
    if "sec_filing_briefs" not in inspect(engine).get_table_names():
        return
    present = {col["name"] for col in inspect(engine).get_columns("sec_filing_briefs")}
    statements = []
    if "related" not in present:
        statements.append(
            "ALTER TABLE sec_filing_briefs ADD COLUMN related BOOLEAN NOT NULL DEFAULT 0"
        )
    if "score" not in present:
        statements.append("ALTER TABLE sec_filing_briefs ADD COLUMN score INTEGER")
    if "direction" not in present:
        statements.append("ALTER TABLE sec_filing_briefs ADD COLUMN direction VARCHAR(10)")
    if not statements:
        return
    with engine.begin() as conn:
        for statement in statements:
            conn.execute(text(statement))


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
