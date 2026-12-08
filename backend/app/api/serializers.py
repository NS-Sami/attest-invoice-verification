"""ORM → API translation.

Kept in one module because the review screen, the dashboard and the export all
have to agree on what a field's display value is. A `total` formatted one way in
the review pane and another in the CSV is the kind of inconsistency that makes
users stop trusting the numbers.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.db.models import Document, Field, LineItem, User, Vendor
from app.db.models.enums import DocStatus
from app.pipeline.normalize import format_amount, normalize_currency
from app.pipeline.schema import spec_for
from app.pipeline.validate import Reconciliation, reconcile
from app.schemas.document import (
    BBoxOut,
    DocumentDetail,
    DocumentOut,
    DocumentSummary,
    FieldOut,
    FlagOut,
    LineItemOut,
    ReconciliationOut,
    ValidationErrorOut,
    VendorOut,
)
from app.services import vendor_memory


def document_currency(document: Document) -> str | None:
    for row in document.fields:
        if row.field_name == "currency":
            return normalize_currency(row.effective_value)
    return None


def field_value(document: Document, name: str) -> str | None:
    for row in document.fields:
        if row.field_name == name:
            return row.effective_value
    return None


def _display_value(row: Field, currency: str | None) -> str:
    value = row.effective_value
    if value is None or not str(value).strip():
        return ""
    if row.data_type.value == "currency":
        from app.pipeline.normalize import normalize_amount

        amount = normalize_amount(value)
        return format_amount(amount, currency) if amount is not None else str(value)
    if row.data_type.value == "date":
        return row.value_normalized or str(value)
    return str(value)


def _bbox(raw: dict[str, Any] | None) -> BBoxOut | None:
    return BBoxOut(**raw) if raw else None


def _errors(raw: list[Any] | None) -> list[ValidationErrorOut]:
    return [ValidationErrorOut(**item) for item in (raw or [])]


def _confidence_reasons(row: Field, vendor: Vendor | None = None) -> list[str]:
    """Reconstructed from stored state rather than persisted.

    Storing the reasons would mean a field's explanation could drift from its
    score after a revalidation; deriving them keeps the two in step. Every
    signal the confidence stage spends must be reproduced here — a flagged field
    whose tooltip reads "consistent with every rule" tells the reviewer the
    system is broken, which is worse than saying nothing.
    """
    if row.was_corrected:
        return ["Corrected by a reviewer."]
    if row.effective_value is None or not str(row.effective_value).strip():
        if spec_for(row.field_name).required:
            return ["This field is required and was not found on the document."]
        stored = row.validation_errors or []
        return [e["message"] for e in stored] or ["Not stated on this document."]

    reasons: list[str] = []
    if not row.grounded:
        reasons.append("This value was not found in the document's text.")
    errors = row.validation_errors or []
    if any(e.get("severity") == "error" for e in errors):
        reasons.append("A validation rule is violated.")
    if any(e.get("severity") == "warning" for e in errors):
        reasons.append("A validation rule raised a warning.")

    corrections = vendor_memory.correction_count(vendor, row.field_name)
    if corrections >= vendor_memory.CORRECTION_THRESHOLD:
        reasons.append(f"This field has been corrected {corrections} times for this supplier.")

    if not reasons:
        reasons.append("Found in the document text and consistent with every rule.")
    return reasons


def serialize_field(
    row: Field, currency: str | None = None, vendor: Vendor | None = None
) -> FieldOut:
    spec = spec_for(row.field_name)
    return FieldOut(
        id=row.id,
        field_name=row.field_name,
        label=spec.label,
        group=spec.group,
        value=row.effective_value,
        display_value=_display_value(row, currency),
        data_type=row.data_type,
        confidence=float(row.confidence),
        needs_review=row.needs_review,
        grounded=row.grounded,
        was_corrected=row.was_corrected,
        source_snippet=row.source_snippet,
        bbox=_bbox(row.bbox),
        validation_errors=_errors(row.validation_errors),
        corrected_value=row.corrected_value,
        corrected_at=row.corrected_at,
        confidence_reasons=_confidence_reasons(row, vendor),
    )


def serialize_line_item(row: LineItem, currency: str | None = None) -> LineItemOut:
    return LineItemOut(
        id=row.id,
        row_index=row.row_index,
        description=row.description,
        quantity=row.quantity,
        unit_price=row.unit_price,
        amount=row.amount,
        display_amount=format_amount(row.amount, currency) if row.amount is not None else "",
        confidence=float(row.confidence),
        needs_review=row.needs_review,
        grounded=row.grounded,
        was_corrected=row.was_corrected,
        added_by_reviewer=row.added_by_reviewer,
        bbox=_bbox(row.bbox),
        validation_errors=_errors(row.validation_errors),
    )


def serialize_reconciliation(
    result: Reconciliation, currency: str | None = None
) -> ReconciliationOut:
    return ReconciliationOut(**result.to_dict(), currency=currency)


def serialize_vendor(vendor: Vendor | None) -> VendorOut | None:
    return VendorOut.model_validate(vendor) if vendor else None


def serialize_flags(document: Document) -> list[FlagOut]:
    return [FlagOut(**flag) for flag in (document.flags or [])]


def fields_needing_review(document: Document) -> int:
    return sum(1 for f in document.fields if f.needs_review) + sum(
        1 for i in document.line_items if i.needs_review
    )


def approve_block_reason(document: Document) -> str | None:
    """The tooltip on a disabled Approve button. States the reason, never just
    that the button is unavailable."""
    if document.status is DocStatus.approved:
        return "This document is already approved."
    if document.status is DocStatus.failed:
        return "This document failed to process. Reprocess it before approving."
    if document.status in (DocStatus.uploaded, DocStatus.processing):
        return "This document is still being read."

    blocking = [
        flag
        for flag in (document.flags or [])
        if flag.get("severity") == "error" and not flag.get("dismissed_at")
    ]
    if blocking:
        return blocking[0].get("message", "A document-level check is unresolved.")

    outstanding = fields_needing_review(document)
    if outstanding:
        subject = "field still needs" if outstanding == 1 else "fields still need"
        return f"{outstanding} {subject} checking."
    return None


def _uploader_email(db: Session, user_id: uuid.UUID | None) -> str | None:
    if user_id is None:
        return None
    user = db.get(User, user_id)
    return user.email if user else None


def serialize_document(db: Session, document: Document) -> DocumentOut:
    return DocumentOut(
        id=document.id,
        filename=document.original_filename,
        mime_type=document.mime_type,
        doc_type=document.doc_type,
        status=document.status,
        failure_reason=document.failure_reason,
        page_count=document.page_count,
        file_size=document.file_size,
        is_duplicate_of=document.is_duplicate_of,
        processing_ms=document.processing_ms,
        stage_timings=document.stage_timings,
        created_at=document.created_at,
        processed_at=document.processed_at,
        approved_at=document.approved_at,
        approved_by_email=_uploader_email(db, document.approved_by),
        uploaded_by_email=_uploader_email(db, document.uploaded_by),
    )


def serialize_summary(document: Document) -> DocumentSummary:
    currency = document_currency(document)
    total_raw = field_value(document, "total_amount")
    from app.pipeline.normalize import normalize_amount

    total = normalize_amount(total_raw)
    issue = next(
        (
            f.value_normalized or f.effective_value
            for f in document.fields
            if f.field_name == "issue_date"
        ),
        None,
    )
    return DocumentSummary(
        id=document.id,
        filename=document.original_filename,
        doc_type=document.doc_type,
        status=document.status,
        vendor_name=document.vendor.name
        if document.vendor
        else field_value(document, "vendor_name"),
        invoice_number=field_value(document, "invoice_number"),
        issue_date=issue,
        total_amount=str(total) if total is not None else None,
        display_total=format_amount(total, currency) if total is not None else "",
        currency=currency,
        fields_needing_review=fields_needing_review(document),
        is_duplicate=document.is_duplicate_of is not None,
        flag_count=len([f for f in (document.flags or []) if not f.get("dismissed_at")]),
        failure_reason=document.failure_reason,
        page_count=document.page_count,
        created_at=document.created_at,
        approved_at=document.approved_at,
    )


def page_image_urls(document: Document) -> list[str]:
    """Relative paths, deliberately.

    An absolute URL would pin the frontend to whatever host the API thinks it
    is on — which breaks the dev proxy, and breaks again behind a reverse proxy
    where the public origin differs from the one the API sees. Relative paths
    resolve correctly in both.
    """
    return [
        f"/api/v1/documents/{document.id}/pages/{n}.png"
        for n in range(1, max(document.page_count, 0) + 1)
    ]


def serialize_detail(db: Session, document: Document) -> DocumentDetail:
    from app.pipeline.orchestrator import build_subject

    currency = document_currency(document)
    outstanding = fields_needing_review(document)
    blocked = approve_block_reason(document)

    return DocumentDetail(
        document=serialize_document(db, document),
        fields=[serialize_field(f, currency, document.vendor) for f in document.fields],
        line_items=[serialize_line_item(i, currency) for i in document.line_items],
        vendor=serialize_vendor(document.vendor),
        reconciliation=serialize_reconciliation(reconcile(build_subject(document)), currency),
        flags=serialize_flags(document),
        page_images=page_image_urls(document),
        fields_needing_review=outstanding,
        can_approve=blocked is None,
        approve_blocked_reason=blocked,
    )
