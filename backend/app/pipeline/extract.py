"""Stage 3 — the model call, and the parse of what comes back.

The images are the primary input and the text layer is supporting context. That
ordering matters: on documents where layout carries meaning — a figure's column,
a right-aligned total, a table that wraps — vision materially outperforms
reading a linearised text dump, and the text layer's real job starts one stage
later, in grounding.

On a parse failure the call is retried once with the parser's own complaint
appended. One retry, not a loop: a model that has produced malformed output
twice against a schema-constrained request is failing at something a third
attempt will not fix, and the document is better off in front of a person.
"""

from __future__ import annotations

import re
from pathlib import Path

from pydantic import ValidationError as PydanticValidationError

from app.config import settings
from app.core.errors import PipelineError
from app.core.logging import get_logger
from app.pipeline.normalize import normalize_quantity
from app.pipeline.schema import (
    FIELD_ORDER,
    SCHEMA_VERSION,
    ExtractedValue,
    InvoiceExtraction,
    strict_json_schema,
)
from app.pipeline.types import ExtractedField, ExtractedLineItem, PipelineContext
from app.services import llm

log = get_logger(__name__)

PROMPT_PATH = Path(__file__).parent / "prompts" / "extract_invoice.txt"
_VERSION_LINE = re.compile(r"^VERSION:\s*(\S+)", re.M)

# The text layer is context, not the payload. A 20-page annex would otherwise
# dominate the prompt and push the page images out of the model's attention.
MAX_TEXT_LAYER_CHARS = 20_000


def load_prompt() -> str:
    return PROMPT_PATH.read_text(encoding="utf-8")


def prompt_version(prompt: str | None = None) -> str:
    """Read from the prompt file itself, so it cannot drift from the text that
    actually produced a given extraction."""
    match = _VERSION_LINE.search(prompt if prompt is not None else load_prompt())
    return match.group(1) if match else "unversioned"


def _field(name: str, value: ExtractedValue) -> ExtractedField:
    from app.pipeline.schema import spec_for

    return ExtractedField(
        name=name,
        value=value.value,
        data_type=spec_for(name).data_type,
        source_snippet=value.source_snippet,
    )


def to_context(ctx: PipelineContext, parsed: InvoiceExtraction) -> PipelineContext:
    if parsed.unreadable:
        ctx.unreadable_reason = parsed.reason or "The model could not read this document."

    ctx.fields = [_field(name, getattr(parsed, name)) for name in FIELD_ORDER]
    ctx.line_items = [
        ExtractedLineItem(
            row_index=index,
            description=row.description,
            quantity=normalize_quantity(row.quantity),
            unit_price=normalize_quantity(row.unit_price),
            amount=normalize_quantity(row.amount),
            source_snippet=row.source_snippet,
        )
        for index, row in enumerate(parsed.line_items)
    ]
    return ctx


def extract(ctx: PipelineContext) -> PipelineContext:
    prompt = load_prompt()
    schema = strict_json_schema()
    text_layer = ctx.full_text[:MAX_TEXT_LAYER_CHARS]

    attempt_prompt = prompt
    last_error: str | None = None

    for attempt in (1, 2):
        raw, result = llm.extract_structured(
            image_bytes=ctx.page_images,
            text_layer=text_layer,
            schema=schema,
            prompt=attempt_prompt,
        )
        try:
            parsed = InvoiceExtraction.model_validate(raw)
        except PydanticValidationError as exc:
            last_error = str(exc)[:1500]
            log.warning(
                "extraction_parse_failed",
                document_id=str(ctx.document_id),
                attempt=attempt,
                error=last_error,
            )
            if attempt == 2:
                break
            attempt_prompt = (
                f"{prompt}\n\n"
                "═══════════════════════════════════════════════════════════\n"
                "YOUR PREVIOUS RESPONSE DID NOT MATCH THE SCHEMA\n"
                "═══════════════════════════════════════════════════════════\n\n"
                f"{last_error}\n\n"
                "Return the corrected JSON object and nothing else. Do not change "
                "any value you transcribed — only the structure was wrong."
            )
            continue

        ctx.raw_response = raw
        ctx.model_name = result.model
        ctx.prompt_version = prompt_version(prompt)
        ctx.schema_version = SCHEMA_VERSION
        ctx.token_usage["extract"] = result.usage.to_dict()
        ctx.token_usage["extract_attempts"] = attempt
        return to_context(ctx, parsed)

    raise PipelineError(
        "The extraction service returned a response this system could not read, "
        "twice. The document has not been changed — try reprocessing it."
    )


def extraction_model_name() -> str:
    return settings.LLM_EXTRACTION_MODEL
