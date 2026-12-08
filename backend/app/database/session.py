
from collections.abc import Generator

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import get_settings


class Base(DeclarativeBase):
    pass


settings = get_settings()

connect_args = {}

if settings.database_url.startswith("sqlite"):
    connect_args["check_same_thread"] = False

database_url = settings.database_url

# Use psycopg 3 for PostgreSQL connections (e.g. Neon).
if database_url.startswith("postgresql://"):
    database_url = database_url.replace(
        "postgresql://",
        "postgresql+psycopg://",
        1,
    )

engine = create_engine(
    database_url,
    connect_args=connect_args,
    pool_pre_ping=True,
)

if settings.database_url.startswith("sqlite"):

    @event.listens_for(engine, "connect")
    def enable_sqlite_foreign_keys(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


SessionLocal = sessionmaker(
    bind=engine,
    class_=Session,
    autoflush=False,
    expire_on_commit=False,
)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()

    try:
        yield db
    finally:
        db.close()


def create_tables() -> None:
    # Import models so SQLAlchemy registers all tables.
    import app.models.entities  # noqa: F401

    Base.metadata.create_all(bind=engine)

    # create_all is intentionally not relied on to alter existing tables.
    # These additive migrations preserve old run data and can be rerun safely.
    from app.database.migrations import migrate_schema

    migrate_schema(engine)
