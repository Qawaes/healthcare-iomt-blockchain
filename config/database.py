
import os

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker


# SQLite is the safe local default.
# PostgreSQL can be selected through DATABASE_URL.
DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "sqlite:///./healthcare_iomt.db",
)


class Base(DeclarativeBase):
    pass


engine_options = {"pool_pre_ping": True, "future": True}

if DATABASE_URL.startswith("sqlite"):
    from sqlalchemy.pool import NullPool

    engine_options["connect_args"] = {"check_same_thread": False}
    # Avoid holding pooled connections to temporary test databases.
    engine_options["poolclass"] = NullPool

engine = create_engine(DATABASE_URL, **engine_options)

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
)


def initialize_database():
    """Create tables explicitly when requested."""
    import models.healthcare  # noqa: F401

    Base.metadata.create_all(bind=engine)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
