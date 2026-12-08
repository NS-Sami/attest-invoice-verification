"""CSV and JSON export.

Only approved documents leave the system. Exporting a document nobody has
checked would let unverified figures into a ledger through the side door, which
is precisely the failure the rest of the product exists to prevent.

Exports carry normalised values — ISO dates, plain decimal amounts, ISO currency
codes — because the destination is a spreadsheet or an accounting import, not a
person reading prose.
"""

from __future__ import annotations

import csv
import io
import json
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter
from fastapi.responses import Response, StreamingResponse
from sqlalchemy.orm import selectinload

from app.api import serializers
from app.core.errors import ValidationError
from app.db.models import Action, Document
from app.db.models.enums import DocStatus
from app.deps import CurrentScope, DbSession
from app.pipeline.orchestrator import build_subject
from app.pipeline.schema import FIELD_ORDER
from app.pipeline.validate import reconcile
from app.schemas.document import ExportRequest
from app.services import audit

router = APIRouter(prefix="/exports", tags=["exports"])

MAX_EXPORT_DOCUMENTS = 5000

CSV_COLUMNS = [
    "document_id",
    "filename",
    "doc_type",
    "vendor_name",
    "invoice_number",
    "purchase_order_number",
    "issue_date",
    "due_date",
    "currency",
    "subtotal",
    "tax_amount",
    "discount_amount",
    "shipping_amount",
    "total_amount",
    "line_items_sum",
    "balances",
    "line_item_count",
    "approved_at",
    "approved_by",
]


def _selected(scope: CurrentScope, db: DbSession, payload: ExportRequest) -> list[Document]:
    stmt = (
        scope.query(Document)
        .where(Document.deleted_at.is_(None), Document.status == DocStatus.approved)
        .options(
            selectinload(Document.fields),
            selectinload(Document.line_items),
            selectinload(Document.vendor),
        )
    )
    if payload.document_ids:
        stmt = stmt.where(Document.id.in_(payload.document_ids))
    if payload.doc_type is not None:
        stmt = stmt.where(Document.doc_type == payload.doc_type)
    if payload.vendor_id is not None:
        stmt = stmt.where(Document.vendor_id == payload.vendor_id)

    rows = (
        db.execute(stmt.order_by(Document.approved_at.desc()).limit(MAX_EXPORT_DOCUMENTS + 1))
        .unique()
        .scalars()
        .all()
    )
    if len(rows) > MAX_EXPORT_DOCUMENTS:
        raise ValidationError(
            f"That selection covers more than {MAX_EXPORT_DOCUMENTS} documents. "
            "Narrow it with a date range or a supplier."
        )
    if not rows:
        raise ValidationError(
            "Nothing to export. Only approved documents can be exported, and none "
            "in this selection are approved yet."
        )
    return rows


def _normalized(document: Document, name: str) -> str:
    for row in document.fields:
        if row.field_name == name:
            # value_normalized when a machine will read it; the raw transcription
            # is preserved in the JSON export for anyone auditing.
            return row.value_normalized or (row.effective_value or "")
    return ""


def _row(db: DbSession, document: Document) -> dict[str, Any]:
    result = reconcile(build_subject(document))
    approver = serializers._uploader_email(db, document.approved_by)
    return {
        "document_id": str(document.id),
        "filename": document.original_filename,
        "doc_type": document.doc_type.value,
        "vendor_name": document.vendor.name
        if document.vendor
        else _normalized(document, "vendor_name"),
        **{name: _normalized(document, name) for name in FIELD_ORDER if name != "vendor_name"},
        "line_items_sum": str(result.line_items_sum) if result.line_items_sum is not None else "",
        "balances": "yes" if result.balances else ("n/a" if not result.checkable else "no"),
        "line_item_count": len(document.line_items),
        "approved_at": document.approved_at.isoformat() if document.approved_at else "",
        "approved_by": approver or "",
    }


@router.post("/csv")
def export_csv(payload: ExportRequest, scope: CurrentScope, db: DbSession) -> StreamingResponse:
    documents = _selected(scope, db, payload)
    rows = [_row(db, d) for d in documents]

    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=CSV_COLUMNS, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    buffer.seek(0)

    audit.record(
        db,
        org_id=scope.org_id,
        actor=scope.user,
        action=Action.EXPORT_CSV,
        target=f"export:{len(documents)}",
        after={"document_count": len(documents), "ids": [str(d.id) for d in documents[:50]]},
    )
    db.commit()

    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M")
    return StreamingResponse(
        iter([buffer.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="attest-export-{stamp}.csv"'},
    )


@router.post("/json")
def export_json(payload: ExportRequest, scope: CurrentScope, db: DbSession) -> Response:
    documents = _selected(scope, db, payload)

    body = {
        "exported_at": datetime.now(UTC).isoformat(),
        "organization": scope.organization().name,
        "document_count": len(documents),
        "documents": [
            {
                "id": str(document.id),
                "filename": document.original_filename,
                "doc_type": document.doc_type.value,
                "approved_at": document.approved_at.isoformat() if document.approved_at else None,
                "vendor": document.vendor.name if document.vendor else None,
                "fields": {
                    row.field_name: {
                        "value": row.effective_value,
                        "normalized": row.value_normalized,
                        "confidence": float(row.confidence),
                        "corrected": row.was_corrected,
                    }
                    for row in document.fields
                },
                "line_items": [
                    {
                        "row_index": item.row_index,
                        "description": item.description,
                        "quantity": str(item.quantity) if item.quantity is not None else None,
                        "unit_price": str(item.unit_price) if item.unit_price is not None else None,
                        "amount": str(item.amount) if item.amount is not None else None,
                    }
                    for item in document.line_items
                ],
                "reconciliation": reconcile(build_subject(document)).to_dict(),
            }
            for document in documents
        ],
    }

    audit.record(
        db,
        org_id=scope.org_id,
        actor=scope.user,
        action=Action.EXPORT_JSON,
        target=f"export:{len(documents)}",
        after={"document_count": len(documents)},
    )
    db.commit()

    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M")
    return Response(
        content=json.dumps(body, indent=2),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="attest-export-{stamp}.json"'},
    )
