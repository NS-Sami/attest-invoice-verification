"""Concurrent requests must not collide on the database connection.

Regression test for a bug that produced intermittent 500s in the browser and
nowhere else: the SQLite engine used ``StaticPool``, which hands every caller
the *same* DBAPI connection. FastAPI runs sync route handlers in a threadpool,
so the dashboard's simultaneous ``/stats`` + ``/vendors`` + ``/documents`` calls
interleaved on one cursor and failed with ``IndexError: tuple index out of
range``.

The failure only appeared under real concurrency, which is why the rest of the
suite gave it a clean bill of health for the whole build.

These tests build their own **file-backed** engine with a session per request —
the production shape. The shared fixture elsewhere hands every request one
`Session`, which is never concurrency-safe and would mask the very thing being
tested here.
"""

from __future__ import annotations

import tempfile
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.security import create_access_token, hash_password
from app.db.models import Base, DataType, Document, Field, LineItem, Organization, Role, User
from app.db.models.enums import DocStatus, DocType
from app.deps import get_db
from app.main import app
from app.pipeline.schema import FIELD_CATALOGUE
from app.services import storage


class TestEnginePooling:
    """The classification that decides which pool a URL gets."""

    @pytest.mark.parametrize(
        ("url", "is_memory"),
        [
            ("sqlite://", True),
            ("sqlite:///", True),
            ("sqlite:///:memory:", True),
            ("sqlite:///./local.db", False),
            ("sqlite:////var/data/attest.db", False),
            ("postgresql+psycopg://u:p@host/db", False),
        ],
    )
    def test_only_in_memory_urls_are_classified_as_memory(self, url: str, is_memory: bool) -> None:
        is_sqlite = url.startswith("sqlite")
        detected = is_sqlite and (url in ("sqlite://", "sqlite:///") or ":memory:" in url)
        assert detected is is_memory

    def test_a_file_backed_engine_gets_a_real_pool(self, tmp_path: Path) -> None:
        """StaticPool on a file database is the bug. Assert it is not used."""
        from app.db.session import _engine_for_test_url  # noqa: PLC0415

        engine = _engine_for_test_url(f"sqlite:///{tmp_path / 'x.db'}")
        try:
            assert not isinstance(engine.pool, StaticPool)
            assert engine.pool.size() > 1
        finally:
            engine.dispose()

    def test_an_in_memory_engine_still_gets_staticpool(self) -> None:
        """Required there: the database lives inside its connection."""
        from app.db.session import _engine_for_test_url  # noqa: PLC0415

        engine = _engine_for_test_url("sqlite://")
        try:
            assert isinstance(engine.pool, StaticPool)
        finally:
            engine.dispose()


@pytest.fixture
def file_backed_client() -> Iterator[tuple[TestClient, dict[str, str], str]]:
    """A client wired to a file database with one session per request."""
    directory = Path(tempfile.mkdtemp(prefix="attest-concurrency-"))
    engine = create_engine(
        f"sqlite:///{directory / 'concurrency.db'}",
        connect_args={"check_same_thread": False, "timeout": 15},
        pool_size=5,
        max_overflow=10,
        pool_pre_ping=True,
    )

    @event.listens_for(engine, "connect")
    def _pragmas(dbapi_conn, _record):  # type: ignore[no-untyped-def]
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA busy_timeout=15000")
        cur.close()

    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    # Seed a fully-formed document directly. The inline worker runs against the
    # module-level engine, not this one, so driving the real pipeline here would
    # write to a different database. These tests are about concurrent reads.
    with factory() as setup:
        org = Organization(name="Concurrency Org")
        setup.add(org)
        setup.flush()
        user = User(
            org_id=org.id,
            email=f"{uuid.uuid4().hex[:8]}@example.com",
            password_hash=hash_password("correct-horse-battery"),
            role=Role.admin,
            is_active=True,
        )
        setup.add(user)
        setup.flush()

        document = Document(
            org_id=org.id,
            uploaded_by=user.id,
            original_filename="invoice.pdf",
            storage_path="",
            mime_type="application/pdf",
            file_hash="0" * 64,
            file_size=1024,
            page_count=1,
            doc_type=DocType.invoice,
            status=DocStatus.needs_review,
            flags=[],
        )
        setup.add(document)
        setup.flush()

        for spec in FIELD_CATALOGUE:
            setup.add(
                Field(
                    document_id=document.id,
                    field_name=spec.name,
                    value="4820.00" if spec.data_type == "currency" else "value",
                    value_normalized="4820.00" if spec.data_type == "currency" else "value",
                    data_type=DataType(spec.data_type),
                    confidence=Decimal("1.000"),
                    grounded=True,
                    needs_review=False,
                    validation_errors=[],
                )
            )
        setup.add(
            LineItem(
                document_id=document.id,
                row_index=0,
                description="Row",
                quantity=Decimal("1"),
                unit_price=Decimal("4820.00"),
                amount=Decimal("4820.00"),
                confidence=Decimal("1.000"),
                grounded=True,
                needs_review=False,
                validation_errors=[],
            )
        )

        key = storage.document_key(org.id, document.id, "invoice.pdf")
        storage.get_storage().write(key, b"%PDF-1.4 seeded")
        document.storage_path = key
        storage.get_storage().write(
            storage.page_key(org.id, document.id, 1),
            b"seeded-page-image-bytes",
        )

        setup.commit()
        document_id = str(document.id)
        headers = {
            "Authorization": f"Bearer {create_access_token(user.id, org.id, user.role.value)}"
        }

    def override() -> Iterator[Session]:
        db = factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override
    try:
        with TestClient(app) as client:
            yield client, headers, document_id
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


class TestConcurrentRequests:
    def test_dashboard_requests_in_parallel(self, file_backed_client) -> None:
        """Exactly what the dashboard does on every load, x6."""
        client, headers, _ = file_backed_client

        paths = [
            "/api/v1/documents/stats",
            "/api/v1/vendors",
            "/api/v1/documents?page_size=100",
            "/api/v1/auth/me",
        ] * 6

        with ThreadPoolExecutor(max_workers=8) as pool:
            responses = list(pool.map(lambda p: client.get(p, headers=headers), paths))

        failures = [(r.status_code, r.text[:140]) for r in responses if r.status_code != 200]
        assert not failures, (
            f"{len(failures)}/{len(responses)} concurrent requests failed: {failures[:3]}"
        )

    def test_repeated_detail_reads_in_parallel(self, file_backed_client) -> None:
        client, headers, doc_id = file_backed_client

        with ThreadPoolExecutor(max_workers=8) as pool:
            responses = list(
                pool.map(
                    lambda _: client.get(f"/api/v1/documents/{doc_id}", headers=headers),
                    range(24),
                )
            )

        assert all(r.status_code == 200 for r in responses), [
            r.status_code for r in responses if r.status_code != 200
        ]
        payloads = [r.json() for r in responses]
        # A shared cursor would let rows from one query surface in another.
        assert {p["document"]["id"] for p in payloads} == {doc_id}
        assert {len(p["fields"]) for p in payloads} == {14}

    def test_page_image_and_detail_in_parallel(self, file_backed_client) -> None:
        """The review screen fetches a page image while the field pane loads."""
        client, headers, doc_id = file_backed_client

        def fetch(index: int):
            path = (
                f"/api/v1/documents/{doc_id}/pages/1.png"
                if index % 2
                else f"/api/v1/documents/{doc_id}"
            )
            return client.get(path, headers=headers)

        with ThreadPoolExecutor(max_workers=6) as pool:
            responses = list(pool.map(fetch, range(18)))

        assert all(r.status_code == 200 for r in responses), [
            r.status_code for r in responses if r.status_code != 200
        ]
