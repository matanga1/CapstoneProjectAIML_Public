from sqlalchemy import Boolean, create_engine, inspect, text
from sqlalchemy.orm import declarative_base, sessionmaker

from app.config import settings

connect_args = {"check_same_thread": False} if settings.DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(settings.DATABASE_URL, connect_args=connect_args)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def _add_missing_columns() -> None:
    """`create_all()` only creates tables that don't exist yet -- it never
    alters a table that's already there, so a column added to a model after
    a database was first created (e.g. on persistent Postgres, where the
    schema now survives redeploys instead of resetting) would otherwise
    silently break every query touching it. This is a lightweight,
    no-Alembic stand-in: for each known table, add whatever columns the
    models declare that the live database doesn't have yet. New columns are
    added nullable regardless of the model's own nullable setting (adding a
    NOT NULL column to a table with existing rows requires backfilling
    those rows first) -- fine at this project's scale; reach for a real
    migration tool at any bigger one."""
    inspector = inspect(engine)
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            if not inspector.has_table(table.name):
                continue
            existing_columns = {col["name"] for col in inspector.get_columns(table.name)}
            for column in table.columns:
                if column.name in existing_columns:
                    continue
                ddl_type = column.type.compile(dialect=engine.dialect)
                stmt = f'ALTER TABLE "{table.name}" ADD COLUMN "{column.name}" {ddl_type}'
                if isinstance(column.type, Boolean) and column.default is not None and column.default.arg is False:
                    stmt += " DEFAULT FALSE"
                conn.execute(text(stmt))


def init_db():
    from app import models  # noqa: F401 -- ensure models are registered on Base

    Base.metadata.create_all(bind=engine)
    _add_missing_columns()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
