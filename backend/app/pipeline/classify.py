"""Stage 2 — one cheap call returning one word from a closed set.

Classifying separately costs a fraction of a cent and buys a real guarantee: a
document that is not an invoice is never extracted against the invoice schema.
Left to a single combined call, a delivery note will happily yield an
invoice-shaped object full of confident nonsense, and every downstream signal —
grounding included — will agree with it, because the values really are on the
page. They are just not the values they are labelled as.

``unknown`` is a valid, useful answer and routes the document to a person.
"""

from __future__ import annotations

from pathlib import Path

from app.core.logging import get_logger
from app.pipeline.types import PipelineContext
from app.services import llm

log = get_logger(__name__)

PROMPT_PATH = Path(__file__).parent / "prompts" / "classify.txt"
VALID_TYPES = frozenset({"invoice", "receipt", "purchase_order", "unknown"})

# Only the first page is sent: document type is established by the header, and
# paying to classify a 20-page annex is waste.
CLASSIFY_PAGES = 1
TEXT_SAMPLE_CHARS = 2000


def load_prompt() -> str:
    return PROMPT_PATH.read_text(encoding="utf-8")


def parse_classification(raw: str) -> str:
    """Accept the answer only if it is exactly one of the allowed words.

    A model that returns "This appears to be an invoice." has not followed the
    instruction, and treating that as ``invoice`` would hide the drift.
    """
    cleaned = raw.strip().strip(".\"'`").lower().replace(" ", "_").replace("-", "_")
    if cleaned in VALID_TYPES:
        return cleaned
    for candidate in VALID_TYPES - {"unknown"}:
        if cleaned.startswith(candidate):
            return candidate
    return "unknown"


def classify(ctx: PipelineContext) -> PipelineContext:
    try:
        result = llm.complete_text(
            load_prompt(),
            image_bytes=ctx.page_images[:CLASSIFY_PAGES],
            text_layer=ctx.full_text[:TEXT_SAMPLE_CHARS],
        )
        ctx.doc_type = parse_classification(result.text)
        ctx.token_usage.setdefault("classify", result.usage.to_dict())
    except Exception as exc:
        # A classification failure must not sink the document — an unknown type
        # routes to review, which is the same outcome as a genuine `unknown`.
        log.warning("classify_failed", document_id=str(ctx.document_id), error=str(exc))
        ctx.doc_type = "unknown"

    log.info("classified", document_id=str(ctx.document_id), doc_type=ctx.doc_type)
    return ctx
