"""Corrections.

Every route here writes an audit entry in the same transaction as the change it
describes. A correction whose record failed to commit is a correction nobody can
account for, and in an accounting product that is the same as not having made
it.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal

from fastapi import APIRouter, status
from sqlalchemy import select

from app.api import serializers
from app.core.errors import ConflictError, NotFoundError, ValidationError
from app.db.models import Action, Document, Field, LineItem
from app.db.models.enums import DocStatus
from app.deps import DbSession, WriterScope
from app.pipeline.normalize import normalize_quantity
from app.pipeline.orchestrator import build_subject, revalidate
from app.pipeline.validate import reconcile
from app.schemas.document import (
    FieldPatch,
    FieldPatchResponse,
    LineItemCreate,
    LineItemPatch,
    LineItemResponse,
)
from app.services import audit, vendor_memory

router = APIRouter(tags=["fields"])


def _guard_editable(document: Document) -> None:
    if document.status is DocStatus.approved:
        raise ConflictError("This document is approved. Reopen it before changing anything.")
    if document.status in (DocStatus.uploaded, DocStatus.processing):
        raise ConflictError("This document is still being read.")


def _response_payload(db: DbSession, document: Document) -> dict:
    currency = serializers.document_currency(document)
    outstanding = serializers.fields_needing_review(document)
    return {
        "reconciliation": serializers.serialize_reconciliation(
            reconcile(build_subject(document)), currency
        ),
        "fields_needing_review": outstanding,
        "can_approve": serializers.approve_block_reason(document) is None,
        "currency": currency,
    }


# ── fields ──────────────────────────────────────────────────────────────────


@router.patch("/fields/{field_id}", response_model=FieldPatchResponse)
def patch_field(
    field_id: uuid.UUID, payload: FieldPatch, scope: WriterScope, db: DbSession
) -> FieldPatchResponse:
    """Correct one field, then revalidate the whole document.

    Whole-document revalidation is the point: changing the tax amount changes
    whether the total reconciles, which changes the confidence of a field the
    reviewer did not touch. Returning only the edited field would leave the
    interface showing arithmetic that is no longer true.
    """
    # Fields have no org_id of their own; reach them through their document so
    # the scope check still applies.
    row = db.get(Field, field_id)
    if row is None:
        raise NotFoundError("That field does not exist.")
    document = scope.get_document(row.document_id)
    _guard_editable(document)

    new_value = (payload.value or "").strip() or None
    old_value = row.effective_value
    if new_value == old_value:
        raise ValidationError("That is already the value of this field.")

    row.corrected_value = new_value
    row.corrected_by = scope.user.id
    row.corrected_at = datetime.now(UTC)

    correction_count = vendor_memory.record_correction(db, document.vendor, row.field_name)

    audit.record(
        db,
        org_id=scope.org_id,
        document_id=document.id,
        actor=scope.user,
        action=Action.FIELD_CORRECTED,
        target=f"field:{row.field_name}",
        before={"value": old_value, "confidence": str(row.confidence)},
        after={"value": new_value, "vendor_correction_count": correction_count},
    )

    revalidate(db, document)
    db.commit()
    db.refresh(document)

    payload_extra = _response_payload(db, document)
    currency = payload_extra.pop("currency")
    return FieldPatchResponse(
        field=serializers.serialize_field(row, currency, document.vendor),
        affected_fields=[
            serializers.serialize_field(f, currency, document.vendor) for f in document.fields
        ],
        line_items=[serializers.serialize_line_item(i, currency) for i in document.line_items],
        **payload_extra,
    )


# ── line items ──────────────────────────────────────────────────────────────


def _apply_cells(item: LineItem, payload: LineItemPatch) -> dict[str, str | None]:
    """Apply only the cells present on the request.

    Pydantic's ``exclude_unset`` distinguishes "clear this cell" from "leave it
    alone" — without it, editing a description would silently wipe the amount.
    """
    changes: dict[str, str | None] = {}
    provided = payload.model_dump(exclude_unset=True)

    if "description" in provided:
        changes["description"] = str(item.description) if item.description else None
        item.description = (provided["description"] or "").strip() or None

    for cell in ("quantity", "unit_price", "amount"):
        if cell not in provided:
            continue
        raw = provided[cell]
        changes[cell] = str(getattr(item, cell)) if getattr(item, cell) is not None else None
        if raw is None or not str(raw).strip():
            setattr(item, cell, None)
            continue
        parsed: Decimal | None = normalize_quantity(raw)
        if parsed is None:
            raise ValidationError(f"“{raw}” is not a number.", errors={cell: ["Enter a number."]})
        setattr(item, cell, parsed)
    return changes


@router.patch("/documents/{document_id}/line-items/{item_id}", response_model=LineItemResponse)
def patch_line_item(
    document_id: uuid.UUID,
    item_id: uuid.UUID,
    payload: LineItemPatch,
    scope: WriterScope,
    db: DbSession,
) -> LineItemResponse:
    document = scope.get_document(document_id)
    _guard_editable(document)

    item = db.get(LineItem, item_id)
    if item is None or item.document_id != document.id:
        raise NotFoundError("That line item does not exist on this document.")

    before = _apply_cells(item, payload)
    item.corrected_by = scope.user.id
    item.corrected_at = datetime.now(UTC)

    audit.record(
        db,
        org_id=scope.org_id,
        document_id=document.id,
        actor=scope.user,
        action=Action.LINE_ITEM_CORRECTED,
        target=f"line_item:{item.row_index}",
        before=before,
        after=payload.model_dump(exclude_unset=True),
    )

    revalidate(db, document)
    db.commit()
    db.refresh(document)
    return _line_item_response(db, document, item)


@router.post(
    "/documents/{document_id}/line-items",
    response_model=LineItemResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_line_item(
    document_id: uuid.UUID,
    payload: LineItemCreate,
    scope: WriterScope,
    db: DbSession,
) -> LineItemResponse:
    """A reviewer adds a row the model missed.

    Marked ``added_by_reviewer`` rather than blended in with extracted rows —
    the eval harness needs to tell "the model found this" from "a person had to
    type it", and so does anyone judging whether the system is working.
    """
    document = scope.get_document(document_id)
    _guard_editable(document)

    next_index = payload.row_index
    if next_index is None:
        existing = (
            db.execute(select(LineItem.row_index).where(LineItem.document_id == document.id))
            .scalars()
            .all()
        )
        next_index = (max(existing) + 1) if existing else 0

    item = LineItem(
        document_id=document.id,
        row_index=next_index,
        confidence=Decimal("1.000"),
        grounded=False,
        needs_review=False,
        validation_errors=[],
        added_by_reviewer=True,
        corrected_by=scope.user.id,
        corrected_at=datetime.now(UTC),
    )
    _apply_cells(item, payload)
    db.add(item)
    db.flush()

    audit.record(
        db,
        org_id=scope.org_id,
        document_id=document.id,
        actor=scope.user,
        action=Action.LINE_ITEM_ADDED,
        target=f"line_item:{item.row_index}",
        after=payload.model_dump(exclude_unset=True),
    )

    revalidate(db, document)
    db.commit()
    db.refresh(document)
    return _line_item_response(db, document, item)


@router.delete("/documents/{document_id}/line-items/{item_id}", response_model=LineItemResponse)
def delete_line_item(
    document_id: uuid.UUID, item_id: uuid.UUID, scope: WriterScope, db: DbSession
) -> LineItemResponse:
    """Remove a row the model invented or duplicated."""
    document = scope.get_document(document_id)
    _guard_editable(document)

    item = db.get(LineItem, item_id)
    if item is None or item.document_id != document.id:
        raise NotFoundError("That line item does not exist on this document.")

    audit.record(
        db,
        org_id=scope.org_id,
        document_id=document.id,
        actor=scope.user,
        action=Action.LINE_ITEM_DELETED,
        target=f"line_item:{item.row_index}",
        before={
            "description": item.description,
            "quantity": item.quantity,
            "unit_price": item.unit_price,
            "amount": item.amount,
        },
    )
    db.delete(item)
    db.flush()
    db.refresh(document)

    revalidate(db, document)
    db.commit()
    db.refresh(document)
    return _line_item_response(db, document, None)


def _line_item_response(
    db: DbSession, document: Document, item: LineItem | None
) -> LineItemResponse:
    extra = _response_payload(db, document)
    currency = extra.pop("currency")
    return LineItemResponse(
        line_item=serializers.serialize_line_item(item, currency) if item else None,
        line_items=[serializers.serialize_line_item(i, currency) for i in document.line_items],
        fields=[serializers.serialize_field(f, currency, document.vendor) for f in document.fields],
        **extra,
    )
