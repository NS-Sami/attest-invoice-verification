"""Engine and session factory.

``create_all`` is never called from application code — schema changes go through
Alembic only. The test-suite is the sole exception and says so explicitly.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import settings

_is_sqlite = settings.DATABASE_URL.startswith("sqlite")
# An in-memory database lives inside its connection, so every connection would
# see a different, empty database. File-backed SQLite has no such problem.
_is_memory_sqlite = _is_sqlite and (
    settings.DATABASE_URL in ("sqlite://", "sqlite:///") or ":memory:" in settings.DATABASE_URL
)

_engine_kwargs: dict = {"pool_pre_ping": True, "future": True}
if _is_memory_sqlite:
    # StaticPool is *required* here: it keeps the one connection that holds the
    # database alive for the whole process. Only the test-suite uses this.
    _engine_kwargs.update(
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
elif _is_sqlite:
    # A real pool, not StaticPool.
    #
    # StaticPool hands every caller the *same* DBAPI connection. FastAPI runs
    # sync route handlers in a threadpool, so the dashboard's concurrent
    # /stats + /vendors + /documents calls would interleave on one cursor and
    # fail with "IndexError: tuple index out of range" — intermittently, and
    # only under concurrency, which is the worst way for a bug to present.
    _engine_kwargs.update(
        connect_args={"check_same_thread": False, "timeout": 15},
        pool_size=5,
        max_overflow=10,
    )
else:
    _engine_kwargs.update(pool_size=10, max_overflow=20, pool_recycle=1800)

engine: Engine = create_engine(settings.DATABASE_URL, **_engine_kwargs)


def _engine_for_test_url(url: str) -> Engine:
    """Build an engine for ``url`` using the same pooling rules as above.

    Exists so the pooling decision — the thing that broke — can be asserted
    directly, rather than inferred from whichever URL the suite happens to run
    against.
    """
    memory = url.startswith("sqlite") and (url in ("sqlite://", "sqlite:///") or ":memory:" in url)
    if memory:
        return create_engine(url, connect_args={"check_same_thread": False}, poolclass=StaticPool)
    if url.startswith("sqlite"):
        return create_engine(
            url,
            connect_args={"check_same_thread": False, "timeout": 15},
            pool_size=5,
            max_overflow=10,
            pool_pre_ping=True,
        )
    return create_engine(url, pool_size=10, max_overflow=20, pool_recycle=1800)


SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


if _is_sqlite:

    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(dbapi_conn, _record):  # type: ignore[no-untyped-def]
        cur = dbapi_conn.cursor()
        # SQLite disables FK enforcement by default; without this the org-isolation
        # tests would pass for the wrong reason.
        cur.execute("PRAGMA foreign_keys=ON")
        if not _is_memory_sqlite:
            # WAL lets readers run while a writer holds the file, which is what
            # the review screen does constantly: a PATCH commits while the
            # dashboard is still polling. Meaningless for :memory:.
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA busy_timeout=15000")
        cur.close()


def get_db() -> Iterator[Session]:
    """FastAPI dependency. Commits are the route's responsibility; this only
    guarantees rollback-on-exception and close."""
    db = SessionLocal()
    try:
        yield db
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@contextmanager
def session_scope() -> Iterator[Session]:
    """For workers, the seed script and the eval harness — anything outside the
    request lifecycle."""
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
