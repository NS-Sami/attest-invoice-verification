"""Test fixtures.

The suite runs against in-memory SQLite with the queue in inline mode and the
LLM mocked. That combination means an "integration" test exercises the real
pipeline, the real routes and the real ORM — the only substituted component is
the model call, which is substituted with a *recorded* response rather than a
stub. Mocking the pipeline itself would leave the interesting code untested.
"""

from __future__ import annotations

import json
import os
import tempfile
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest

os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("DATABASE_URL", "sqlite://")
os.environ.setdefault("QUEUE_BACKEND", "inline")
os.environ.setdefault("LLM_PROVIDER", "mock")
os.environ.setdefault("SECRET_KEY", "test-secret-key-not-used-anywhere-real")
os.environ.setdefault("STORAGE_BACKEND", "local")
_STORAGE_ROOT = Path(tempfile.mkdtemp(prefix="attest-tests-"))
os.environ.setdefault("STORAGE_LOCAL_PATH", str(_STORAGE_ROOT))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.db.models import Base, Organization, Role, User  # noqa: E402
from app.db.session import SessionLocal, engine  # noqa: E402
from app.deps import get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.services.llm import get_provider, reset_provider  # noqa: E402
from app.services.storage import reset_storage  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"
DATASET = Path(__file__).resolve().parents[3] / "eval" / "dataset"


@pytest.fixture(scope="session", autouse=True)
def _schema() -> Iterator[None]:
    # The only place in the codebase that calls create_all. Production schema
    # changes go through Alembic; a migration test asserts the two agree.
    Base.metadata.create_all(engine)
    yield
    Base.metadata.drop_all(engine)


@pytest.fixture
def db() -> Iterator[Session]:
    session = SessionLocal()
    try:
        yield session
    finally:
        session.rollback()
        # StaticPool means one shared in-memory database; each test truncates
        # rather than recreating, which is both faster and keeps FK checks on.
        for table in reversed(Base.metadata.sorted_tables):
            session.execute(table.delete())
        session.commit()
        session.close()
    reset_storage()


@pytest.fixture
def client(db: Session) -> Iterator[TestClient]:
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture
def llm():
    reset_provider()
    provider = get_provider()
    provider.responses.clear()
    provider.set_default(json.loads((FIXTURES / "extraction.json").read_text(encoding="utf-8")))
    provider.set_classification("invoice")
    provider.calls.clear()
    provider.fail_next = None
    return provider


# ── org / user factories ────────────────────────────────────────────────────


def make_org(db: Session, name: str = "Acme Ltd") -> Organization:
    org = Organization(name=name)
    db.add(org)
    db.flush()
    return org


def make_user(
    db: Session, org: Organization, *, email: str | None = None, role: Role = Role.reviewer
) -> User:
    from app.core.security import hash_password

    user = User(
        org_id=org.id,
        email=email or f"{uuid.uuid4().hex[:8]}@example.com",
        password_hash=hash_password("correct-horse-battery"),
        role=role,
        is_active=True,
    )
    db.add(user)
    db.flush()
    return user


def auth_headers(user: User) -> dict[str, str]:
    from app.core.security import create_access_token

    token = create_access_token(user.id, user.org_id, user.role.value)
    return {"Authorization": f"Bearer {token}"}


class Actor:
    """A user plus their auth header — most tests need both together."""

    def __init__(self, db: Session, org: Organization, user: User) -> None:
        self.db = db
        self.org = org
        self.user = user
        self.headers = auth_headers(user)


@pytest.fixture
def org_a(db: Session) -> Actor:
    org = make_org(db, "Org A")
    user = make_user(db, org, email="a@example.com", role=Role.admin)
    db.commit()
    return Actor(db, org, user)


@pytest.fixture
def org_b(db: Session) -> Actor:
    org = make_org(db, "Org B")
    user = make_user(db, org, email="b@example.com", role=Role.admin)
    db.commit()
    return Actor(db, org, user)


@pytest.fixture
def viewer(db: Session, org_a: Actor) -> Actor:
    user = make_user(db, org_a.org, email="viewer@example.com", role=Role.viewer)
    db.commit()
    return Actor(db, org_a.org, user)


# ── document factories ──────────────────────────────────────────────────────


@pytest.fixture
def sample_pdf() -> bytes:
    pdf = DATASET / "kaneko-0412.pdf"
    if pdf.is_file():
        return pdf.read_bytes()
    pytest.skip("Run `python eval/generate_dataset.py` first.")


def upload(client: TestClient, actor: Actor, content: bytes, name: str = "invoice.pdf") -> dict:
    response = client.post(
        "/api/v1/documents",
        headers=actor.headers,
        files=[("files", (name, content, "application/pdf"))],
    )
    assert response.status_code == 202, response.text
    return response.json()["jobs"][0]


@pytest.fixture
def processed_document(client: TestClient, org_a: Actor, llm, sample_pdf: bytes) -> str:
    """An uploaded, fully-processed document in ``needs_review``."""
    job = upload(client, org_a, sample_pdf)
    return job["document_id"]
