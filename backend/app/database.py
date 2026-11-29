"""SQLAlchemy database engine and request-scoped sessions."""

import logging

from sqlalchemy import create_engine, event
from sqlalchemy.orm import declarative_base, sessionmaker
from sqlalchemy.pool import NullPool

from app.core.config import settings

logger = logging.getLogger(__name__)
is_sqlite = settings.DATABASE_URL.startswith("sqlite")

engine_options = {"pool_pre_ping": True}
if is_sqlite:
    engine_options.update(
        connect_args={"check_same_thread": False},
        poolclass=NullPool,
    )
else:
    engine_options.update(pool_size=10, max_overflow=20, pool_recycle=3600)

engine = create_engine(settings.DATABASE_URL, **engine_options)

if is_sqlite:
    @event.listens_for(engine, "connect")
    def enable_sqlite_foreign_keys(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    """Yield a database session and roll back failed requests."""
    db = SessionLocal()
    try:
        yield db
    except Exception:
        logger.exception("Database session failed; rolling back")
        db.rollback()
        raise
    finally:
        db.close()
