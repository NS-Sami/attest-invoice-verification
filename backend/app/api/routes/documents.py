from __future__ import annotations

import uuid
from datetime import UTC, date, datetime

from fastapi import APIRouter, Query, Response, UploadFile, status
from fastapi.responses import StreamingResponse
from sqlalchemy import func, or_, select
from sqlalchemy.orm import selectinload

from app.api import serializers
from app.config import settings
from app.core.errors import (
    ConflictError,
    NotFoundError,
    PayloadTooLargeError,
    UnsupportedMediaTypeError,
    ValidationError,
)
from app.core.logging import get_logger
from app.db.models import Action, Document, Field, Vendor
from app.db.models.enums import DocStatus, DocType
from app.deps import CurrentScope, DbSession, WriterScope
from app.pipeline.preprocess import SUPPORTED_MIME_TYPES
from app.schemas.common import Page
from app.schemas.document import (
    ApproveResponse,
    AuditEntryOut,
    DashboardStats,
    DismissFlagRequest,
    DocumentDetail,
    DocumentSummary,
    UploadJob,
    UploadResponse,
)
from app.services import audit, storage
from app.services.duplicates import find_exact_duplicate
from app.workers.queue import enqueue_document

router = APIRouter(prefix="/documents", tags=["documents"])
log = get_logger(__name__)

MAX_FILES_PER_UPLOAD = 20
# Minutes a reviewer is assumed to spend keying one document by hand. Used for
# the "hours saved" figure, and stated in the README so it reads as an estimate
# rather than a measurement.
MANUAL_ENTRY_MINUTES = 4


def _base_query(scope: CurrentScope):
    return (
        scope.query(Document)
        .where(Document.deleted_at.is_(None))
        .options(
            selectinload(Document.fields),
            selectinload(Document.line_items),
            selectinload(Document.vendor),
        )
    )


# ── upload ──────────────────────────────────────────────────────────────────


@router.post("", response_model=UploadResponse, status_code=status.HTTP_202_ACCEPTED)
async def upload_documents(
    scope: WriterScope, db: DbSession, files: list[UploadFile]
) -> UploadResponse:
    """Accept up to 20 files, validate each, and queue them.

    A rejected file does not fail the batch. Each row reports its own outcome
    with the reason stated in full, because the alternative — one 422 for the
    whole upload — makes the user guess which of twenty files was the problem.
    """
    if not files:
        raise ValidationError("Choose at least one file to upload.")
    if len(files) > MAX_FILES_PER_UPLOAD:
        raise ValidationError(
            f"{len(files)} files at once — the limit is {MAX_FILES_PER_UPLOAD}. "
            "Upload them in smaller batches."
        )

    jobs: list[UploadJob] = []
    for upload in files:
        filename = (upload.filename or "untitled").strip()[:500]
        try:
            content = await upload.read()
            job = _accept_file(scope, db, filename, content, upload.content_type)
        except (
            UnsupportedMediaTypeError,
            PayloadTooLargeError,
            ValidationError,
        ) as exc:
            jobs.append(
                UploadJob(
                    document_id=uuid.uuid4(),
                    filename=filename,
                    status="rejected",
                    detail=exc.detail,
                )
            )
            continue
        finally:
            await upload.close()
        jobs.append(job)

    db.commit()

    for job in jobs:
        if job.status in ("uploaded", "duplicate"):
            enqueue_document(job.document_id)

    return UploadResponse(jobs=jobs)


def _accept_file(
    scope: CurrentScope, db: DbSession, filename: str, content: bytes, content_type: str | None
) -> UploadJob:
    if not content:
        raise ValidationError(f"{filename} is empty.")

    size_mb = len(content) / (1024 * 1024)
    if len(content) > settings.max_upload_bytes:
        raise PayloadTooLargeError(f"{size_mb:.0f} MB — the limit is {settings.MAX_UPLOAD_MB} MB.")

    mime = (content_type or "").split(";")[0].strip().lower()
    if mime not in SUPPORTED_MIME_TYPES:
        raise UnsupportedMediaTypeError(
            f"{mime or 'This file type'} is not supported. Upload a PDF or an image."
        )

    # Sniff the magic bytes too: a .exe renamed to .pdf arrives with a
    # browser-supplied content type that says whatever the client wants it to.
    if mime == "application/pdf" and not content.startswith(b"%PDF"):
        raise ValidationError(f"{filename} claims to be a PDF but does not contain one.")

    file_hash = storage.sha256_bytes(content)
    existing = find_exact_duplicate(db, org_id=scope.org_id, file_hash=file_hash)

    document = Document(
        org_id=scope.org_id,
        uploaded_by=scope.user.id,
        original_filename=filename,
        storage_path="",
        mime_type=mime,
        file_hash=file_hash,
        file_size=len(content),
        status=DocStatus.uploaded,
        doc_type=DocType.unknown,
        flags=[],
        is_duplicate_of=existing.id if existing else None,
    )
    db.add(document)
    db.flush()

    key = storage.document_key(scope.org_id, document.id, filename)
    storage.get_storage().write(key, content)
    document.storage_path = key

    audit.record(
        db,
        org_id=scope.org_id,
        document_id=document.id,
        actor=scope.user,
        action=Action.DOCUMENT_UPLOADED,
        target=f"document:{document.id}",
        after={"filename": filename, "size": len(content), "hash": file_hash},
    )

    # Stored regardless of duplication — the reviewer needs to compare the two.
    if existing is not None:
        return UploadJob(
            document_id=document.id,
            filename=filename,
            status="duplicate",
            detail=(
                f"The same file was uploaded on {existing.created_at:%d %b %Y} as "
                f"{existing.original_filename}. It will still be read."
            ),
        )
    return UploadJob(document_id=document.id, filename=filename, status="uploaded")


# ── read ────────────────────────────────────────────────────────────────────


@router.get("", response_model=Page[DocumentSummary])
def list_documents(
    scope: CurrentScope,
    db: DbSession,
    status_filter: DocStatus | None = Query(default=None, alias="status"),
    doc_type: DocType | None = None,
    vendor_id: uuid.UUID | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    q: str | None = Query(default=None, max_length=200),
    ids: str | None = Query(default=None, description="Comma-separated ids, for upload polling"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
) -> Page[DocumentSummary]:
    stmt = _base_query(scope)

    if status_filter is not None:
        stmt = stmt.where(Document.status == status_filter)
    if doc_type is not None:
        stmt = stmt.where(Document.doc_type == doc_type)
    if vendor_id is not None:
        stmt = stmt.where(Document.vendor_id == vendor_id)
    if date_from is not None:
        stmt = stmt.where(
            Document.created_at >= datetime.combine(date_from, datetime.min.time(), UTC)
        )
    if date_to is not None:
        stmt = stmt.where(
            Document.created_at <= datetime.combine(date_to, datetime.max.time(), UTC)
        )
    if ids:
        parsed = _parse_ids(ids)
        stmt = stmt.where(Document.id.in_(parsed)) if parsed else stmt.where(False)

    if q:
        term = f"%{q.strip().lower()}%"
        # Search filename and vendor directly, plus any indexed field value —
        # a reviewer looking for "KT-2026-0412" is searching for the invoice
        # number, not the filename it happened to be saved under.
        matching = (
            select(Field.document_id)
            .where(
                Field.field_name.in_(["invoice_number", "vendor_name", "purchase_order_number"]),
                func.lower(Field.value).like(term),
            )
            .scalar_subquery()
        )
        stmt = stmt.outerjoin(Vendor, Document.vendor_id == Vendor.id).where(
            or_(
                func.lower(Document.original_filename).like(term),
                func.lower(Vendor.name).like(term),
                Document.id.in_(matching),
            )
        )

    total = db.execute(
        select(func.count()).select_from(stmt.order_by(None).subquery())
    ).scalar_one()

    rows = (
        db.execute(
            stmt.order_by(Document.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        .unique()
        .scalars()
        .all()
    )
    return Page[DocumentSummary](
        items=[serializers.serialize_summary(d) for d in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


def _parse_ids(raw: str) -> list[uuid.UUID]:
    parsed: list[uuid.UUID] = []
    for chunk in raw.split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        try:
            parsed.append(uuid.UUID(chunk))
        except ValueError:
            continue
    return parsed


@router.get("/stats", response_model=DashboardStats)
def dashboard_stats(scope: CurrentScope, db: DbSession) -> DashboardStats:
    counts = dict(
        db.execute(
            select(Document.status, func.count())
            .where(Document.org_id == scope.org_id, Document.deleted_at.is_(None))
            .group_by(Document.status)
        ).all()
    )
    approved = counts.get(DocStatus.approved, 0)
    awaiting = counts.get(DocStatus.needs_review, 0)
    failed = counts.get(DocStatus.failed, 0)
    processed = sum(counts.values())

    # Approved with no corrected field: the system got the whole document right
    # and a person only had to agree. That is the number worth reporting.
    corrected_docs = db.execute(
        select(func.count(func.distinct(Field.document_id)))
        .join(Document, Document.id == Field.document_id)
        .where(
            Document.org_id == scope.org_id,
            Document.status == DocStatus.approved,
            Field.corrected_at.is_not(None),
        )
    ).scalar_one()
    clean = max(0, approved - corrected_docs)

    return DashboardStats(
        processed=processed,
        awaiting_review=awaiting,
        passed_without_correction=clean,
        passed_without_correction_rate=round(clean / approved, 4) if approved else 0.0,
        hours_saved=round(approved * MANUAL_ENTRY_MINUTES / 60, 1),
        failed=failed,
    )


@router.get("/{document_id}", response_model=DocumentDetail)
def get_document(document_id: uuid.UUID, scope: CurrentScope, db: DbSession) -> DocumentDetail:
    return serializers.serialize_detail(db, scope.get_document(document_id))


@router.get("/{document_id}/file")
def get_document_file(document_id: uuid.UUID, scope: CurrentScope) -> StreamingResponse:
    document = scope.get_document(document_id)
    return StreamingResponse(
        storage.get_storage().stream(document.storage_path),
        media_type=document.mime_type,
        headers={
            # inline, not attachment: this is opened in the review pane, not saved.
            "Content-Disposition": f'inline; filename="{document.original_filename}"',
            "Cache-Control": "private, max-age=3600",
        },
    )


@router.get("/{document_id}/pages/{page_number}.png")
def get_page_image(page_number: int, document_id: uuid.UUID, scope: CurrentScope) -> Response:
    document = scope.get_document(document_id)
    if page_number < 1 or page_number > document.page_count:
        raise NotFoundError(f"This document has {document.page_count} pages.")

    key = storage.page_key(document.org_id, document.id, page_number)
    backend = storage.get_storage()
    if not backend.exists(key):
        raise NotFoundError("That page image has not been rendered yet.")
    return Response(
        content=backend.read(key),
        media_type="image/png",
        # Page images are immutable once rendered; reprocessing writes new bytes
        # under the same key, and the review pane reloads on status change.
        headers={"Cache-Control": "private, max-age=86400"},
    )


@router.get("/{document_id}/audit", response_model=list[AuditEntryOut])
def get_audit_trail(
    document_id: uuid.UUID, scope: CurrentScope, db: DbSession
) -> list[AuditEntryOut]:
    from app.db.models import AuditLog

    document = scope.get_document(document_id)
    rows = (
        db.execute(
            select(AuditLog)
            .where(AuditLog.org_id == scope.org_id, AuditLog.document_id == document.id)
            .order_by(AuditLog.created_at.asc())
        )
        .scalars()
        .all()
    )
    return [AuditEntryOut.model_validate(row) for row in rows]


# ── mutate ──────────────────────────────────────────────────────────────────


@router.post("/{document_id}/reprocess", status_code=status.HTTP_202_ACCEPTED)
def reprocess_document(document_id: uuid.UUID, scope: WriterScope, db: DbSession) -> dict[str, str]:
    document = scope.get_document(document_id)
    if document.status is DocStatus.approved:
        raise ConflictError(
            "This document is approved. Reprocessing it would discard a decision "
            "someone already signed off."
        )
    if document.status is DocStatus.processing:
        raise ConflictError("This document is already being read.")

    audit.record(
        db,
        org_id=scope.org_id,
        document_id=document.id,
        actor=scope.user,
        action=Action.DOCUMENT_REPROCESSED,
        target=f"document:{document.id}",
        before={"status": document.status.value},
    )
    document.status = DocStatus.uploaded
    document.failure_reason = None
    db.commit()

    enqueue_document(document.id)
    return {"document_id": str(document.id), "status": "queued"}


@router.post("/{document_id}/approve", response_model=ApproveResponse)
def approve_document(document_id: uuid.UUID, scope: WriterScope, db: DbSession) -> ApproveResponse:
    """Approve, or explain precisely why it cannot be approved.

    The guard is enforced here rather than only in the UI. A disabled button is
    a courtesy; this is the rule.
    """
    document = scope.get_document(document_id)
    if reason := serializers.approve_block_reason(document):
        raise ConflictError(reason)

    document.status = DocStatus.approved
    document.approved_at = datetime.now(UTC)
    document.approved_by = scope.user.id

    from app.pipeline.normalize import normalize_amount
    from app.services import vendor_memory

    vendor_memory.record_total(
        db, document.vendor, normalize_amount(serializers.field_value(document, "total_amount"))
    )

    audit.record(
        db,
        org_id=scope.org_id,
        document_id=document.id,
        actor=scope.user,
        action=Action.DOCUMENT_APPROVED,
        target=f"document:{document.id}",
        after={
            "total_amount": serializers.field_value(document, "total_amount"),
            "vendor": document.vendor.name if document.vendor else None,
            "invoice_number": serializers.field_value(document, "invoice_number"),
        },
    )
    db.commit()
    return ApproveResponse(
        document=serializers.serialize_document(db, document),
        approved_at=document.approved_at,
    )


@router.post("/{document_id}/flags/dismiss", response_model=DocumentDetail)
def dismiss_flag(
    document_id: uuid.UUID, payload: DismissFlagRequest, scope: WriterScope, db: DbSession
) -> DocumentDetail:
    """Dismissal is allowed, and it is recorded. Someone decided this banner was
    not a problem, and that decision is part of the document's history."""
    document = scope.get_document(document_id)
    flags = [dict(flag) for flag in (document.flags or [])]
    target = next((f for f in flags if f.get("code") == payload.code), None)
    if target is None:
        raise NotFoundError("That flag is not on this document.")
    if target.get("dismissed_at"):
        raise ConflictError("That flag has already been dismissed.")

    target["dismissed_at"] = datetime.now(UTC).isoformat()
    target["dismissed_by"] = scope.user.email
    document.flags = flags

    audit.record(
        db,
        org_id=scope.org_id,
        document_id=document.id,
        actor=scope.user,
        action=Action.FLAG_DISMISSED,
        target=f"flag:{payload.code}",
        before={"code": payload.code, "message": target.get("message")},
        after={"dismissed_by": scope.user.email},
    )
    db.commit()
    return serializers.serialize_detail(db, document)


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document(document_id: uuid.UUID, scope: WriterScope, db: DbSession) -> Response:
    """Soft delete. The row and its audit trail stay — an accounting record that
    can be made to disappear is not a record."""
    document = scope.get_document(document_id)
    if document.status is DocStatus.approved:
        raise ConflictError("Approved documents cannot be deleted.")

    document.deleted_at = datetime.now(UTC)
    audit.record(
        db,
        org_id=scope.org_id,
        document_id=document.id,
        actor=scope.user,
        action=Action.DOCUMENT_DELETED,
        target=f"document:{document.id}",
        before={"filename": document.original_filename, "status": document.status.value},
    )
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
