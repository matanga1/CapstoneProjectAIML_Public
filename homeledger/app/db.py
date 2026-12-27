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


def _add_missing_indexes() -> None:
    """Same reasoning and same limits as _add_missing_columns() above, but
    for indexes: a column marked index=True on a model only gets a real
    index on a table create_all() creates fresh. On a table that already
    existed (persistent Postgres surviving a redeploy), an index=True added
    to the model later needs this to actually land. CREATE INDEX IF NOT
    EXISTS is itself the concurrency-safety story here (no CONCURRENTLY,
    so this does briefly lock the table -- acceptable for an occasional
    index addition at startup at this project's scale, not for a hot table
    under real write load at a bigger one)."""
    inspector = inspect(engine)
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            if not inspector.has_table(table.name):
                continue
            existing_index_columns = set()
            for index in inspector.get_indexes(table.name):
                cols = index.get("column_names") or []
                if len(cols) == 1:
                    existing_index_columns.add(cols[0])
            for column in table.columns:
                if not column.index or column.name in existing_index_columns:
                    continue
                index_name = f"ix_{table.name}_{column.name}"
                conn.execute(text(f'CREATE INDEX IF NOT EXISTS "{index_name}" ON "{table.name}" ("{column.name}")'))


def _backfill_home_kind() -> None:
    """Gives every home that predates the `kind` column a kind. Idempotent,
    and runs at every startup so a home written by an older instance during a
    rolling deploy is caught on the next restart. Anything that isn't
    recognizable as the seeded demo home or a sample home is a user home.
    (A real home whose address happens to end in "(sample home)" would be
    mislabeled once, here; new homes get their kind when they're created.)"""
    from app import home_kinds

    with engine.begin() as conn:
        conn.execute(
            text("UPDATE homes SET kind = :kind WHERE kind IS NULL AND address = :address"),
            {"kind": home_kinds.SEED, "address": home_kinds.SEED_ADDRESS},
        )
        conn.execute(
            text("UPDATE homes SET kind = :kind WHERE kind IS NULL AND address LIKE :pattern"),
            {"kind": home_kinds.SAMPLE, "pattern": "%" + home_kinds.SAMPLE_ADDRESS_SUFFIX},
        )
        conn.execute(text("UPDATE homes SET kind = :kind WHERE kind IS NULL"), {"kind": home_kinds.USER})


def init_db():
    from app import models  # noqa: F401 -- ensure models are registered on Base

    Base.metadata.create_all(bind=engine)
    _add_missing_columns()
    _add_missing_indexes()
    _backfill_home_kind()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
