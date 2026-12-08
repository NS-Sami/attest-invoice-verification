"""Duplicate and anomaly detection.

These are statements about a document's relationship to *other* documents, so
they surface as banners above the field pane rather than as field errors. A
reviewer reading "Total: 4,820.00" flagged red would look for a wrong number;
the number is fine, and what is actually wrong is that this invoice was already
paid last month.

Every check here is deterministic. Not one asks a model whether two documents
look like the same document.
"""

from __future__ import annotations

import statistics
import uuid
from datetime import timedelta
from decimal import Decimal

from rapidfuzz import fuzz
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.db.models import Document, Field, Vendor
from app.db.models.enums import DocStatus
from app.pipeline.normalize import (
    normalize_amount,
    normalize_invoice_number,
    normalize_vendor_name,
    parse_date,
)
from app.pipeline.types import DocumentFlag
from app.services.vendor_memory import historical_totals

VENDOR_SIMILARITY_CUTOFF = 88


def _field_value(db: Session, document_id: uuid.UUID, name: str) -> str | None:
    row = db.execute(
        select(Field).where(Field.document_id == document_id, Field.field_name == name)
    ).scalar_one_or_none()
    return row.effective_value if row else None


def find_exact_duplicate(
    db: Session, *, org_id: uuid.UUID, file_hash: str, exclude_id: uuid.UUID | None = None
) -> Document | None:
    """Byte-identical file already in this organisation.

    Matched on hash across every status, not only approved ones: re-uploading a
    file that is already sitting in someone's review queue is exactly as much a
    duplicate as re-uploading one that was paid.
    """
    stmt = select(Document).where(
        Document.org_id == org_id,
        Document.file_hash == file_hash,
        Document.deleted_at.is_(None),
    )
    if exclude_id is not None:
        stmt = stmt.where(Document.id != exclude_id)
    return db.execute(stmt.order_by(Document.created_at)).scalars().first()


def find_resubmitted_invoice(
    db: Session,
    *,
    org_id: uuid.UUID,
    document_id: uuid.UUID,
    vendor: Vendor | None,
    invoice_number: str | None,
) -> Document | None:
    """Same supplier, same invoice number, different file.

    This is the expensive one to miss — a supplier re-sending an invoice as a
    fresh PDF is how the same amount gets paid twice.
    """
    key = normalize_invoice_number(invoice_number)
    if not key or vendor is None:
        return None

    candidates = (
        db.execute(
            select(Document).where(
                Document.org_id == org_id,
                Document.vendor_id == vendor.id,
                Document.id != document_id,
                Document.deleted_at.is_(None),
            )
        )
        .scalars()
        .all()
    )
    for candidate in candidates:
        other = _field_value(db, candidate.id, "invoice_number")
        if other and normalize_invoice_number(other) == key:
            return candidate
    return None


def find_near_duplicate(
    db: Session,
    *,
    org_id: uuid.UUID,
    document_id: uuid.UUID,
    vendor_name: str | None,
    total: Decimal | None,
    issue_date_raw: str | None,
) -> Document | None:
    """Similar supplier name, identical total, issue dates within a few days.

    Catches the case the invoice-number check misses: the same charge submitted
    twice under slightly different vendor spellings, or with no invoice number
    at all.
    """
    issued = parse_date(issue_date_raw).value
    normalized_vendor = normalize_vendor_name(vendor_name)
    if total is None or issued is None or not normalized_vendor:
        return None

    window = timedelta(days=settings.NEAR_DUPLICATE_DAYS)
    candidates = (
        db.execute(
            select(Document).where(
                Document.org_id == org_id,
                Document.id != document_id,
                Document.deleted_at.is_(None),
                Document.status.in_([DocStatus.needs_review, DocStatus.approved]),
            )
        )
        .scalars()
        .all()
    )

    for candidate in candidates:
        candidate_total = normalize_amount(_field_value(db, candidate.id, "total_amount"))
        if candidate_total is None or candidate_total != total:
            continue

        candidate_issued = parse_date(_field_value(db, candidate.id, "issue_date")).value
        if candidate_issued is None or abs(candidate_issued - issued) > window:
            continue

        candidate_vendor = normalize_vendor_name(
            candidate.vendor.name
            if candidate.vendor is not None
            else _field_value(db, candidate.id, "vendor_name")
        )
        if not candidate_vendor:
            continue
        if fuzz.ratio(normalized_vendor, candidate_vendor) >= VENDOR_SIMILARITY_CUTOFF:
            return candidate
    return None


def detect_amount_anomaly(vendor: Vendor | None, total: Decimal | None) -> DocumentFlag | None:
    """Flag a total more than 3σ from this supplier's historical mean.

    Requires a minimum history, because a standard deviation computed from two
    invoices flags the third one roughly every time and teaches reviewers to
    dismiss the banner without reading it.
    """
    if vendor is None or total is None:
        return None

    history = [normalize_amount(value) for value in historical_totals(vendor)]
    values = [float(v) for v in history if v is not None and v > 0]
    if len(values) < settings.ANOMALY_MIN_HISTORY:
        return None

    mean = statistics.fmean(values)
    stdev = statistics.pstdev(values)
    if stdev <= 0:
        return None

    deviations = abs(float(total) - mean) / stdev
    if deviations < settings.ANOMALY_SIGMA:
        return None

    direction = "higher" if float(total) > mean else "lower"
    return DocumentFlag(
        code="unusual_amount",
        severity="warning",
        message=(
            f"{total:,.2f} is well {direction} than this supplier's usual "
            f"{mean:,.2f} across {len(values)} previous invoices."
        ),
    )


def bank_change_flag(vendor: Vendor) -> DocumentFlag:
    return DocumentFlag(
        code="bank_details_changed",
        severity="warning",
        message=(
            f"The bank account on this invoice differs from the one recorded for "
            f"{vendor.name} across their previous {vendor.document_count} documents. "
            "Confirm the change with the supplier before paying."
        ),
    )


def duplicate_flag(original: Document, code: str, message: str) -> DocumentFlag:
    return DocumentFlag(
        code=code,
        severity="error" if code == "exact_duplicate" else "warning",
        message=message,
        related_document_id=str(original.id),
    )


def detect_all(
    db: Session,
    *,
    document: Document,
    vendor: Vendor | None,
    bank_changed: bool,
    values: dict[str, str | None],
) -> list[DocumentFlag]:
    """Run every check and return the banners for this document."""
    flags: list[DocumentFlag] = []
    total = normalize_amount(values.get("total_amount"))

    exact = find_exact_duplicate(
        db, org_id=document.org_id, file_hash=document.file_hash, exclude_id=document.id
    )
    if exact is not None:
        document.is_duplicate_of = exact.id
        flags.append(
            duplicate_flag(
                exact,
                "exact_duplicate",
                f"This is the same file as {exact.original_filename}, uploaded "
                f"{exact.created_at:%d %b %Y}. Approval is blocked until this is resolved.",
            )
        )
    else:
        resubmitted = find_resubmitted_invoice(
            db,
            org_id=document.org_id,
            document_id=document.id,
            vendor=vendor,
            invoice_number=values.get("invoice_number"),
        )
        if resubmitted is not None:
            document.is_duplicate_of = resubmitted.id
            flags.append(
                duplicate_flag(
                    resubmitted,
                    "resubmitted_invoice",
                    f"Invoice {values.get('invoice_number')} from this supplier was "
                    f"already uploaded on {resubmitted.created_at:%d %b %Y} as a "
                    "different file.",
                )
            )
        else:
            near = find_near_duplicate(
                db,
                org_id=document.org_id,
                document_id=document.id,
                vendor_name=values.get("vendor_name"),
                total=total,
                issue_date_raw=values.get("issue_date"),
            )
            if near is not None:
                flags.append(
                    duplicate_flag(
                        near,
                        "near_duplicate",
                        f"A document with the same total from a similarly-named "
                        f"supplier was uploaded on {near.created_at:%d %b %Y}.",
                    )
                )

    if bank_changed and vendor is not None:
        flags.append(bank_change_flag(vendor))

    if anomaly := detect_amount_anomaly(vendor, total):
        flags.append(anomaly)

    return flags
