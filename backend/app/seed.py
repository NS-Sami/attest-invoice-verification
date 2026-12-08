"""Populate a demo organisation.

A reviewer opening the app for the first time should land on a table with
documents in every state — approved, needs review, failed, duplicate — not an
empty page with a "no data" illustration. An empty first run makes it
impossible to judge whether the product works.

Idempotent: running it twice does not duplicate the org or the users.
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.logging import configure_logging, get_logger
from app.core.security import hash_password
from app.db.models import Action, Document, Organization, Role, User
from app.db.models.enums import DocStatus, DocType
from app.db.session import session_scope
from app.services import audit, storage

log = get_logger(__name__)

DATASET = Path(__file__).resolve().parents[2] / "eval" / "dataset"

DEMO_ORG = "Northwind Accounts"
DEMO_PASSWORD = "attest-demo-2026"
DEMO_USERS = [
    ("admin@attest.demo", Role.admin),
    ("reviewer@attest.demo", Role.reviewer),
    ("viewer@attest.demo", Role.viewer),
]

# Which corpus documents to seed, and what each is there to demonstrate.
PLAN: list[tuple[str, str]] = [
    ("kaneko-0412", "approve"),  # clean, approved
    ("beacon-po", "approve"),  # clean, approved
    ("ferrara-italia", "approve"),  # European decimals, approved
    ("brightline-2211", "review"),  # transposed total → arithmetic fails
    ("northgate-long", "review"),  # dropped row → subtotal mismatch
    ("dhaka-textiles", "review"),  # hallucinated tax id → ungrounded
    ("lindqvist-nodue", "review"),  # inferred due date → ungrounded
    ("verdant-nosub", "review"),  # computed subtotal → ungrounded
    ("orion-multipage", "review"),  # 2 pages, 28 rows — exercises the pager
    ("meridian-scan", "review"),  # degraded scan
    ("calloway-ambiguous", "review"),  # ambiguous date
    ("harbourfront-discount", "review"),
    ("sakura-jpy", "review"),
    ("kaneko-0412", "duplicate"),  # re-upload of an approved document
    ("__corrupt__", "fail"),  # a document that cannot be read
]


def _get_or_create_org(db: Session) -> Organization:
    org = db.execute(select(Organization).where(Organization.name == DEMO_ORG)).scalar_one_or_none()
    if org is None:
        org = Organization(name=DEMO_ORG)
        db.add(org)
        db.flush()
        log.info("seed_org_created", org=DEMO_ORG)
    return org


def _get_or_create_users(db: Session, org: Organization) -> dict[Role, User]:
    users: dict[Role, User] = {}
    for email, role in DEMO_USERS:
        user = db.execute(select(User).where(func.lower(User.email) == email)).scalar_one_or_none()
        if user is None:
            user = User(
                org_id=org.id,
                email=email,
                password_hash=hash_password(DEMO_PASSWORD),
                role=role,
                is_active=True,
            )
            db.add(user)
            db.flush()
        users[role] = user
    return users


def _stage(db: Session, org: Organization, user: User, slug: str, name: str) -> Document | None:
    """Create the document row and store its bytes. Returns None if unavailable."""
    if slug == "__corrupt__":
        content = b"%PDF-1.4\nthis file is deliberately broken"
    else:
        pdf = DATASET / f"{slug}.pdf"
        if not pdf.is_file():
            return None
        content = pdf.read_bytes()

    document = Document(
        org_id=org.id,
        uploaded_by=user.id,
        original_filename=name,
        storage_path="",
        mime_type="application/pdf",
        file_hash=storage.sha256_bytes(content),
        file_size=len(content),
        status=DocStatus.uploaded,
        doc_type=DocType.unknown,
        flags=[],
    )
    db.add(document)
    db.flush()

    key = storage.document_key(org.id, document.id, name)
    storage.get_storage().write(key, content)
    document.storage_path = key

    audit.record(
        db,
        org_id=org.id,
        document_id=document.id,
        actor=user,
        action=Action.DOCUMENT_UPLOADED,
        target=f"document:{document.id}",
        after={"filename": name, "size": len(content)},
    )
    db.commit()
    return document


def _approve(db: Session, document: Document, reviewer: User) -> None:
    """Resolve every flag by accepting the extracted value, then approve.

    This mirrors what a reviewer does when the system got everything right: they
    confirm rather than retype. Recorded as corrections so the audit trail on
    the seeded documents is real rather than fabricated.
    """
    from app.pipeline.orchestrator import revalidate

    for field in document.fields:
        if field.needs_review and field.value:
            field.corrected_value = field.value
            field.corrected_by = reviewer.id
            field.corrected_at = datetime.now(UTC)
    for item in document.line_items:
        if item.needs_review:
            item.corrected_by = reviewer.id
            item.corrected_at = datetime.now(UTC)

    revalidate(db, document)
    db.flush()

    outstanding = sum(1 for f in document.fields if f.needs_review) + sum(
        1 for i in document.line_items if i.needs_review
    )
    if outstanding:
        log.info(
            "seed_approve_skipped",
            document=document.original_filename,
            outstanding=outstanding,
        )
        db.commit()
        return

    document.status = DocStatus.approved
    document.approved_at = datetime.now(UTC) - timedelta(days=1)
    document.approved_by = reviewer.id
    audit.record(
        db,
        org_id=document.org_id,
        document_id=document.id,
        actor=reviewer,
        action=Action.DOCUMENT_APPROVED,
        target=f"document:{document.id}",
        after={"seeded": True},
    )
    db.commit()


def seed(reset: bool = False) -> None:
    from app.config import settings
    from app.pipeline.orchestrator import process_document
    from app.services.llm import get_provider

    if settings.LLM_PROVIDER == "mock" and not DATASET.is_dir():
        print(
            "The evaluation dataset is missing. Run:\n  python eval/generate_dataset.py",
            file=sys.stderr,
        )
        raise SystemExit(1)

    with session_scope() as db:
        org = _get_or_create_org(db)
        users = _get_or_create_users(db, org)
        admin, reviewer = users[Role.admin], users[Role.reviewer]

        existing = db.execute(
            select(func.count()).select_from(Document).where(Document.org_id == org.id)
        ).scalar_one()

        if existing and not reset:
            print(f"{DEMO_ORG} already has {existing} documents. Use --reset to rebuild.")
            _print_credentials()
            return

        if reset and existing:
            for document in db.execute(select(Document).where(Document.org_id == org.id)).scalars():
                db.delete(document)
            db.commit()
            print(f"Removed {existing} existing documents.")

    provider = get_provider() if settings.LLM_PROVIDER == "mock" else None

    counter = 0
    for slug, intent in PLAN:
        counter += 1
        name = (
            f"invoice_{counter:04d}.pdf"
            if slug != "__corrupt__"
            else f"scan_{counter:04d}_damaged.pdf"
        )

        # Replay the recorded response for this document so the seeded data is
        # deterministic and needs no API key.
        if provider is not None and slug != "__corrupt__":
            response = DATASET / f"{slug}.response.json"
            if response.is_file():
                provider.set_default(response.read_text(encoding="utf-8"))
                provider.set_classification("invoice")

        with session_scope() as db:
            org = _get_or_create_org(db)
            users = _get_or_create_users(db, org)
            admin, reviewer = users[Role.admin], users[Role.reviewer]

            document = _stage(db, org, admin, slug, name)
            if document is None:
                print(f"  skipped {slug} — not in the dataset")
                continue

            document_id = document.id

        with session_scope() as db:
            process_document(db, document_id)

        with session_scope() as db:
            document = db.get(Document, document_id)
            if document is None:
                continue
            reviewer = db.execute(
                select(User).where(User.email == "reviewer@attest.demo")
            ).scalar_one()

            if intent == "approve" and document.status is DocStatus.needs_review:
                _approve(db, document, reviewer)

            status = document.status.value
            flagged = sum(1 for f in document.fields if f.needs_review)
            print(f"  {name:28} {status:14} {flagged:2} queried")

    _print_summary()
    _print_credentials()


def _print_summary() -> None:
    with session_scope() as db:
        org = _get_or_create_org(db)
        counts = dict(
            db.execute(
                select(Document.status, func.count())
                .where(Document.org_id == org.id)
                .group_by(Document.status)
            ).all()
        )
    print("\nSeeded:")
    for status, count in sorted(counts.items(), key=lambda kv: kv[0].value):
        print(f"  {status.value:14} {count}")


def _print_credentials() -> None:
    print(
        "\nDemo credentials\n"
        f"  organisation  {DEMO_ORG}\n"
        f"  admin         admin@attest.demo    / {DEMO_PASSWORD}\n"
        f"  reviewer      reviewer@attest.demo / {DEMO_PASSWORD}\n"
        f"  viewer        viewer@attest.demo   / {DEMO_PASSWORD}\n"
    )


def main() -> None:
    configure_logging(json_output=False)
    seed(reset="--reset" in sys.argv)


if __name__ == "__main__":
    main()
