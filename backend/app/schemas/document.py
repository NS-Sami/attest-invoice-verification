from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from pydantic import Field as PField

from app.db.models.enums import DataType, DocStatus, DocType
from app.schemas.common import AttestModel


class BBoxOut(AttestModel):
    """Normalised 0–1 against page dimensions, so the frontend can overlay a
    highlight at any zoom without a server round-trip."""

    page: int
    x: float
    y: float
    w: float
    h: float


class ValidationErrorOut(AttestModel):
    field_name: str
    message: str
    severity: str
    rule: str = ""


class FieldOut(AttestModel):
    id: uuid.UUID
    field_name: str
    label: str
    group: str
    value: str | None
    display_value: str
    data_type: DataType
    confidence: float
    needs_review: bool
    grounded: bool
    was_corrected: bool
    source_snippet: str | None
    bbox: BBoxOut | None
    validation_errors: list[ValidationErrorOut] = PField(default_factory=list)
    corrected_value: str | None = None
    corrected_at: datetime | None = None
    # Human-readable reasons behind the score, shown on hover. A number alone
    # is not an explanation.
    confidence_reasons: list[str] = PField(default_factory=list)


class LineItemOut(AttestModel):
    id: uuid.UUID
    row_index: int
    description: str | None
    quantity: Decimal | None
    unit_price: Decimal | None
    amount: Decimal | None
    display_amount: str = ""
    confidence: float
    needs_review: bool
    grounded: bool
    was_corrected: bool
    added_by_reviewer: bool
    bbox: BBoxOut | None
    validation_errors: list[ValidationErrorOut] = PField(default_factory=list)


class ReconciliationOut(AttestModel):
    """Powers the reconciliation strip — the one loud element in the interface."""

    line_items_sum: str | None
    subtotal: str | None
    tax_amount: str | None
    discount_amount: str | None
    shipping_amount: str | None
    total_amount: str | None
    expected_total: str | None
    difference: str | None
    balances: bool
    basis: str
    checkable: bool
    currency: str | None = None


class FlagOut(AttestModel):
    code: str
    severity: str
    message: str
    related_document_id: str | None = None
    dismissed_at: datetime | None = None
    dismissed_by: str | None = None


class VendorOut(AttestModel):
    id: uuid.UUID
    name: str
    normalized_name: str
    address: str | None
    document_count: int
    first_seen: datetime
    last_seen: datetime


class DocumentSummary(AttestModel):
    id: uuid.UUID
    filename: str
    doc_type: DocType
    status: DocStatus
    vendor_name: str | None
    invoice_number: str | None
    issue_date: str | None
    total_amount: str | None
    display_total: str
    currency: str | None
    fields_needing_review: int
    is_duplicate: bool
    flag_count: int
    failure_reason: str | None
    page_count: int
    created_at: datetime
    approved_at: datetime | None


class DocumentOut(AttestModel):
    id: uuid.UUID
    filename: str
    mime_type: str
    doc_type: DocType
    status: DocStatus
    failure_reason: str | None
    page_count: int
    file_size: int
    is_duplicate_of: uuid.UUID | None
    processing_ms: int | None
    stage_timings: dict[str, Any] | None
    created_at: datetime
    processed_at: datetime | None
    approved_at: datetime | None
    approved_by_email: str | None = None
    uploaded_by_email: str | None = None


class DocumentDetail(AttestModel):
    document: DocumentOut
    fields: list[FieldOut]
    line_items: list[LineItemOut]
    vendor: VendorOut | None
    reconciliation: ReconciliationOut
    flags: list[FlagOut]
    page_images: list[str]
    fields_needing_review: int
    can_approve: bool
    approve_blocked_reason: str | None


class UploadJob(AttestModel):
    document_id: uuid.UUID
    filename: str
    status: str
    detail: str | None = None


class UploadResponse(AttestModel):
    jobs: list[UploadJob]


class AuditEntryOut(AttestModel):
    id: uuid.UUID
    action: str
    target: str
    actor_email: str | None
    before: dict[str, Any] | None
    after: dict[str, Any] | None
    created_at: datetime


# ── mutations ───────────────────────────────────────────────────────────────


class FieldPatch(AttestModel):
    value: str | None = PField(default=None, max_length=5000)


class FieldPatchResponse(AttestModel):
    field: FieldOut
    reconciliation: ReconciliationOut
    fields_needing_review: int
    can_approve: bool
    affected_fields: list[FieldOut] = PField(default_factory=list)
    line_items: list[LineItemOut] = PField(default_factory=list)


class LineItemPatch(AttestModel):
    description: str | None = PField(default=None, max_length=2000)
    quantity: str | None = None
    unit_price: str | None = None
    amount: str | None = None


class LineItemCreate(LineItemPatch):
    row_index: int | None = None


class LineItemResponse(AttestModel):
    line_item: LineItemOut | None
    line_items: list[LineItemOut]
    reconciliation: ReconciliationOut
    fields: list[FieldOut]
    fields_needing_review: int
    can_approve: bool


class ApproveResponse(AttestModel):
    document: DocumentOut
    approved_at: datetime


class DismissFlagRequest(AttestModel):
    code: str


class ExportRequest(AttestModel):
    document_ids: list[uuid.UUID] = PField(default_factory=list)
    status: DocStatus | None = None
    doc_type: DocType | None = None
    vendor_id: uuid.UUID | None = None
    date_from: str | None = None
    date_to: str | None = None
    q: str | None = None


class DashboardStats(AttestModel):
    """Four small factual figures. Not four cards."""

    processed: int
    awaiting_review: int
    passed_without_correction: int
    passed_without_correction_rate: float
    hours_saved: float
    failed: int
