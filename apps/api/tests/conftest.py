import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "test.db"
os.environ["DATABASE_URL"] = os.getenv("NEWZZ_TEST_DATABASE_URL", "sqlite:///" + DB.as_posix())
os.environ.setdefault("ADMIN_API_KEY", "change-me-local-only")

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy.orm import Session

from app.db import SessionLocal, engine
from app.models import Base


@pytest.fixture(scope="session", autouse=True)
def migrated_db():
    # reuse migrated db if available
    pass
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", os.environ["DATABASE_URL"])
    command.upgrade(cfg, "head")
    yield
    engine.dispose()
    # reuse migrated db if available
    pass


@pytest.fixture()
def db() -> Session:
    session = SessionLocal()
    try:
        for table in reversed(Base.metadata.sorted_tables):
            if table.name == "editorial_history":
                continue
            session.execute(table.delete())
        session.commit()
    except Exception:
        session.rollback()
        session.close()
        raise
    try:
        yield session
    finally:
        try:
            session.rollback()
            for table in reversed(Base.metadata.sorted_tables):
                if table.name == "editorial_history":
                    continue
                session.execute(table.delete())
            session.commit()
        finally:
            session.close()
