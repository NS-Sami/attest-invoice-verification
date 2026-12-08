"""Stage sequencing, persistence, and the promise that nothing gets stuck.

The single hard guarantee: **a document never remains in ``processing``.** Every
path out of this module ends with the row in a terminal state. A document stuck
mid-pipeline is worse than a failed one — a reviewer sees a spinner, assumes the
system is working, and the invoice quietly never gets paid.

Approval is never automatic. A document whose every field is verified still
lands in ``needs_review`` with zero flagged fields, and a person clicks Approve.
That is not caution for its own sake: the value of this system is that a human
is accountable for what enters the ledger, and a machine that approves its own
work removes exactly that.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.config import settings
from app.core.errors import PipelineError
from app.core.logging import get_logger
from app.db.models import Action, Document, Extraction, Field, LineItem
from app.db.models.enums import DataType, DocStatus, DocType
from app.pipeline import classify as classify_stage
from app.pipeline import extract as extract_stage
from app.pipeline import preprocess as preprocess_stage
from app.pipeline.confidence import (
    ConfidenceBreakdown,
    field_signals,
    score_field,
    score_line_item,
    to_decimal,
)
from app.pipeline.ground import Grounder
from app.pipeline.normalize import normalize_field_value
from app.pipeline.schema import spec_for
from app.pipeline.types import DocumentFlag, PipelineContext
from app.pipeline.types import ValidationError as ValidationErrorType
from app.pipeline.validate import (
    OMISSION_RULE,
    LineItemView,
    ValidationSubject,
    errors_for_field,
    validate,
)
from app.services import audit, storage, vendor_memory
from app.services import duplicates as duplicate_service

log = get_logger(__name__)


@contextmanager
def _timed(ctx: PipelineContext, stage: str) -> Iterator[None]:
    started = time.perf_counter()
    try:
        yield
    finally:
        ctx.stage_timings[stage] = round((time.perf_counter() - started) * 1000, 2)


# ── grounding + scoring ─────────────────────────────────────────────────────


def ground_and_score(ctx: PipelineContext, *, vendor=None) -> PipelineContext:
    """Stages 4–6, run together because validation depends on grounding's output
    and confidence depends on both."""
    grounder = Grounder(ctx.text_spans)

    with _timed(ctx, "ground"):
        for extracted in ctx.fields:
            if extracted.value is None:
                continue
            # Fall back to matching the value itself when the model's snippet
            # cannot be found — a correct value with a paraphrased snippet
            # should not be punished as though it were invented.
            result = grounder.locate_any(extracted.source_snippet, extracted.value)
            extracted.grounded = result.grounded
            extracted.bbox = result.bbox
            extracted.grounding_method = getattr(result, "method", "none")

        for row in ctx.line_items:
            result = grounder.locate_any(row.source_snippet, row.description)
            row.grounded = result.grounded
            row.bbox = result.bbox
            row.grounding_method = getattr(result, "method", "none")

    with _timed(ctx, "validate"):
        subject = ValidationSubject(
            fields={f.name: f.value for f in ctx.fields},
            line_items=[
                LineItemView(
                    row_index=row.row_index,
                    description=row.description,
                    quantity=row.quantity,
                    unit_price=row.unit_price,
                    amount=row.amount,
                )
                for row in ctx.line_items
            ],
            tolerance=Decimal(str(settings.AMOUNT_TOLERANCE)),
            document_text=ctx.full_text,
        )
        ctx.errors = validate(subject)

    with _timed(ctx, "confidence"):
        for extracted in ctx.fields:
            extracted.value_normalized = normalize_field_value(extracted.value, extracted.data_type)
            extracted.errors = errors_for_field(ctx.errors, extracted.name)
            breakdown = score_field(
                field_signals(
                    field_name=extracted.name,
                    value=extracted.value,
                    grounded=extracted.grounded,
                    grounding_method=getattr(extracted, "grounding_method", "none"),
                    errors=extracted.errors,
                    vendor_correction_count=vendor_memory.correction_count(vendor, extracted.name),
                    document_unreadable=ctx.unreadable_reason is not None,
                )
            )
            extracted.confidence = breakdown.score
            extracted.needs_review = breakdown.needs_review

        for row in ctx.line_items:
            row.errors = errors_for_field(ctx.errors, f"line_item.{row.row_index}")
            breakdown = score_line_item(
                has_values=not LineItemView(
                    row_index=row.row_index,
                    description=row.description,
                    quantity=row.quantity,
                    unit_price=row.unit_price,
                    amount=row.amount,
                ).is_blank,
                grounded=row.grounded,
                grounding_method=getattr(row, "grounding_method", "none"),
                errors=row.errors,
            )
            row.confidence = breakdown.score
            row.needs_review = breakdown.needs_review

    return ctx


# ── persistence ─────────────────────────────────────────────────────────────


def persist(db: Session, document: Document, ctx: PipelineContext) -> Document:
    """Stage 7. Raw response first, then normalised rows, then cross-document
    checks. Runs inside the caller's transaction."""
    db.add(
        Extraction(
            document_id=document.id,
            model_name=ctx.model_name or settings.LLM_EXTRACTION_MODEL,
            prompt_version=ctx.prompt_version or "unknown",
            schema_version=ctx.schema_version or "unknown",
            raw_response=ctx.raw_response,
            token_usage=ctx.token_usage,
            processing_ms=int(sum(ctx.stage_timings.values())),
        )
    )

    # Reprocessing replaces the derived rows but never the extraction history.
    db.execute(delete(Field).where(Field.document_id == document.id))
    db.execute(delete(LineItem).where(LineItem.document_id == document.id))
    db.flush()

    for extracted in ctx.fields:
        db.add(
            Field(
                document_id=document.id,
                field_name=extracted.name,
                value=extracted.value,
                value_normalized=extracted.value_normalized,
                data_type=DataType(spec_for(extracted.name).data_type),
                confidence=to_decimal(extracted.confidence),
                source_snippet=extracted.source_snippet,
                bbox=extracted.bbox.to_dict() if extracted.bbox else None,
                grounded=extracted.grounded,
                needs_review=extracted.needs_review,
                validation_errors=[e.to_dict() for e in extracted.errors],
            )
        )

    for row in ctx.line_items:
        db.add(
            LineItem(
                document_id=document.id,
                row_index=row.row_index,
                description=row.description,
                quantity=row.quantity,
                unit_price=row.unit_price,
                amount=row.amount,
                confidence=to_decimal(row.confidence),
                source_snippet=row.source_snippet,
                bbox=row.bbox.to_dict() if row.bbox else None,
                grounded=row.grounded,
                needs_review=row.needs_review,
                validation_errors=[e.to_dict() for e in row.errors],
            )
        )

    values = {f.name: f.value for f in ctx.fields}
    vendor, bank_changed = vendor_memory.upsert_vendor(
        db,
        org_id=document.org_id,
        name=values.get("vendor_name"),
        address=values.get("vendor_address"),
        bank_account=values.get("vendor_bank_account"),
    )
    document.vendor_id = vendor.id if vendor else None
    document.doc_type = (
        DocType(ctx.doc_type) if ctx.doc_type in DocType.__members__ else DocType.unknown
    )
    document.page_count = ctx.page_count

    flags: list[DocumentFlag] = list(ctx.flags)
    flags.extend(
        duplicate_service.detect_all(
            db,
            document=document,
            vendor=vendor,
            bank_changed=bank_changed,
            values=values,
        )
    )
    if ctx.unreadable_reason:
        flags.insert(
            0,
            DocumentFlag(
                code="unreadable",
                severity="warning",
                message=ctx.unreadable_reason,
            ),
        )
    document.flags = [flag.to_dict() for flag in flags]

    # Always needs_review, never approved. See the module docstring.
    document.status = DocStatus.needs_review
    document.failure_reason = None
    document.processed_at = datetime.now(UTC)
    document.processing_ms = int(sum(ctx.stage_timings.values()))
    document.stage_timings = ctx.stage_timings

    db.flush()
    return document


# ── page images ─────────────────────────────────────────────────────────────


def store_page_images(ctx: PipelineContext) -> None:
    backend = storage.get_storage()
    for index, image in enumerate(ctx.page_images, start=1):
        backend.write(storage.page_key(ctx.org_id, ctx.document_id, index), image)


# ── entry point ─────────────────────────────────────────────────────────────


def build_context(document: Document, local_path: str) -> PipelineContext:
    return PipelineContext(
        document_id=document.id,
        org_id=document.org_id,
        filename=document.original_filename,
        local_path=local_path,
        mime_type=document.mime_type,
    )


def read_stages(ctx: PipelineContext) -> PipelineContext:
    """Bytes → transcribed fields. No database, no scoring."""
    with _timed(ctx, "preprocess"):
        preprocess_stage.preprocess(ctx)
    with _timed(ctx, "classify"):
        classify_stage.classify(ctx)
    with _timed(ctx, "extract"):
        extract_stage.extract(ctx)
    return ctx


def run_stages(ctx: PipelineContext, *, vendor=None) -> PipelineContext:
    """Full run for callers that already know the vendor, or have none."""
    return ground_and_score(read_stages(ctx), vendor=vendor)


def process_document(db: Session, document_id: uuid.UUID) -> Document:
    """Run the full pipeline for one document and commit the result.

    Every exception path writes a terminal status. The bare ``except Exception``
    is the point of this function, not an oversight.
    """
    document = db.get(Document, document_id)
    if document is None:
        raise PipelineError(f"Document {document_id} no longer exists.")

    if document.status is DocStatus.approved:
        raise PipelineError("Approved documents cannot be reprocessed.")

    document.status = DocStatus.processing
    document.failure_reason = None
    db.commit()

    started = time.perf_counter()
    local_path: str | None = None
    ctx: PipelineContext | None = None

    try:
        local_path = storage.materialize(document.storage_path, suffix=document.original_filename)
        ctx = build_context(document, local_path)
        read_stages(ctx)

        # The vendor has to be resolved *after* extraction: on a first upload
        # nothing on the document row says who the supplier is, and looking it
        # up before the model has read the page means the accumulated
        # corrections for that supplier never reach the confidence stage.
        extracted_vendor = next((f.value for f in ctx.fields if f.name == "vendor_name"), None)
        vendor = vendor_memory.find_vendor(db, document.org_id, extracted_vendor)
        ground_and_score(ctx, vendor=vendor)
        store_page_images(ctx)
        persist(db, document, ctx)

        audit.record(
            db,
            org_id=document.org_id,
            document_id=document.id,
            action=Action.DOCUMENT_PROCESSED,
            target=f"document:{document.id}",
            after={
                "doc_type": document.doc_type.value,
                "fields_needing_review": sum(1 for f in ctx.fields if f.needs_review),
                "processing_ms": document.processing_ms,
            },
        )
        db.commit()
        log.info(
            "document_processed",
            document_id=str(document.id),
            doc_type=document.doc_type.value,
            flagged=sum(1 for f in ctx.fields if f.needs_review),
            ms=document.processing_ms,
        )
        return document

    except PipelineError as exc:
        _fail(db, document, str(exc), started, ctx)
        return document
    except Exception as exc:
        log.error("pipeline_crashed", document_id=str(document.id), exc_info=exc)
        _fail(
            db,
            document,
            "This document could not be processed. The failure has been logged; "
            "try reprocessing it, and contact support if it recurs.",
            started,
            ctx,
        )
        return document
    finally:
        if local_path:
            storage.cleanup(local_path)


def _fail(
    db: Session,
    document: Document,
    reason: str,
    started: float,
    ctx: PipelineContext | None,
) -> None:
    db.rollback()
    document = db.get(Document, document.id)  # type: ignore[assignment]
    if document is None:  # pragma: no cover
        return
    document.status = DocStatus.failed
    document.failure_reason = reason[:1000]
    document.processed_at = datetime.now(UTC)
    document.processing_ms = int((time.perf_counter() - started) * 1000)
    if ctx is not None and ctx.stage_timings:
        document.stage_timings = ctx.stage_timings
    audit.record(
        db,
        org_id=document.org_id,
        document_id=document.id,
        action=Action.DOCUMENT_FAILED,
        target=f"document:{document.id}",
        after={"failure_reason": document.failure_reason},
    )
    db.commit()
    log.warning("document_failed", document_id=str(document.id), reason=reason)


def revalidate(db: Session, document: Document) -> tuple[list[Field], list[LineItem]]:
    """Re-run validation and confidence after a human correction.

    Grounding is deliberately not re-run: a corrected value came from a person
    reading the document, and demanding that it also appear in an OCR text layer
    would flag the reviewer's own correction as suspicious. The stored grounding
    describes what the *model* produced, and that record stays as it was.
    """
    subject = ValidationSubject(
        fields={f.field_name: f.effective_value for f in document.fields},
        line_items=[
            LineItemView(
                row_index=row.row_index,
                description=row.description,
                quantity=row.quantity,
                unit_price=row.unit_price,
                amount=row.amount,
            )
            for row in document.line_items
        ],
        tolerance=Decimal(str(settings.AMOUNT_TOLERANCE)),
    )
    errors = validate(subject)
    vendor = document.vendor

    # `value_may_be_missing` needs the document's text layer, which is not
    # persisted. Its findings are, so they are carried forward for any field
    # still empty rather than silently vanishing on the first correction.
    carried: dict[str, list[ValidationErrorType]] = {}
    for row in document.fields:
        if row.effective_value:
            continue
        carried[row.field_name] = [
            ValidationErrorType(
                field_name=stored.get("field_name", row.field_name),
                message=stored.get("message", ""),
                severity=stored.get("severity", "warning"),
                rule=OMISSION_RULE,
            )
            for stored in (row.validation_errors or [])
            if stored.get("rule") == OMISSION_RULE
        ]

    for row in document.fields:
        row_errors = errors_for_field(errors, row.field_name) + carried.get(row.field_name, [])
        row.validation_errors = [e.to_dict() for e in row_errors]
        if row.was_corrected:
            # A human stood behind this value. It is verified unless a rule
            # still objects to it — in which case they need to see that.
            breakdown = ConfidenceBreakdown(
                score=0.0 if any(e.severity == "error" for e in row_errors) else 1.0,
                needs_review=any(e.severity == "error" for e in row_errors),
                reasons=["Corrected by a reviewer."],
            )
        else:
            breakdown = score_field(
                field_signals(
                    field_name=row.field_name,
                    value=row.effective_value,
                    grounded=row.grounded,
                    grounding_method="exact" if row.grounded else "none",
                    errors=row_errors,
                    vendor_correction_count=vendor_memory.correction_count(vendor, row.field_name),
                )
            )
        row.confidence = to_decimal(breakdown.score)
        row.needs_review = breakdown.needs_review
        row.value_normalized = normalize_field_value(
            row.effective_value, spec_for(row.field_name).data_type
        )

    for item in document.line_items:
        item_errors = errors_for_field(errors, f"line_item.{item.row_index}")
        item.validation_errors = [e.to_dict() for e in item_errors]
        has_error = any(e.severity == "error" for e in item_errors)
        if item.was_corrected or item.added_by_reviewer:
            item.confidence = to_decimal(0.0 if has_error else 1.0)
            item.needs_review = has_error
        else:
            breakdown = score_line_item(
                has_values=not LineItemView(
                    row_index=item.row_index,
                    description=item.description,
                    quantity=item.quantity,
                    unit_price=item.unit_price,
                    amount=item.amount,
                ).is_blank,
                grounded=item.grounded,
                grounding_method="exact" if item.grounded else "none",
                errors=item_errors,
            )
            item.confidence = to_decimal(breakdown.score)
            item.needs_review = breakdown.needs_review

    db.flush()
    return list(document.fields), list(document.line_items)


def build_subject(document: Document) -> ValidationSubject:
    return ValidationSubject(
        fields={f.field_name: f.effective_value for f in document.fields},
        line_items=[
            LineItemView(
                row_index=row.row_index,
                description=row.description,
                quantity=row.quantity,
                unit_price=row.unit_price,
                amount=row.amount,
            )
            for row in document.line_items
        ],
        tolerance=Decimal(str(settings.AMOUNT_TOLERANCE)),
    )
