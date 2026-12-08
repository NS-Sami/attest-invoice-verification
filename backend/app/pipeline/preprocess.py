"""Stage 1 — turn a file into page images and a positioned text layer.

Two outputs, two purposes. The **page images** go to the model, because layout
carries meaning that a linearised text dump destroys: which column a figure sits
in, that a number is right-aligned under "Total", that two rows belong to the
same line item. The **text layer** is not sent as the primary input — it exists
so the grounding stage can check that what the model claims it read is actually
on the page.

Native text is used where the PDF has it and OCR fills in where it does not.
When neither yields usable text the document still processes; it simply cannot
ground anything, which the confidence stage reads as the strong negative signal
it is.
"""

from __future__ import annotations

import io
from dataclasses import dataclass

import fitz  # PyMuPDF

from app.config import settings
from app.core.errors import PipelineError
from app.core.logging import get_logger
from app.pipeline.types import PipelineContext, TextSpan

log = get_logger(__name__)

SUPPORTED_MIME_TYPES = frozenset(
    {
        "application/pdf",
        "image/png",
        "image/jpeg",
        "image/jpg",
        "image/tiff",
        "image/webp",
    }
)


@dataclass(frozen=True, slots=True)
class OcrStatus:
    available: bool
    reason: str = ""


def ocr_available() -> OcrStatus:
    """Tesseract is an optional system dependency.

    Its absence degrades scanned documents rather than failing them: the vision
    model still reads the page, but nothing can be grounded, so every field is
    routed to review. That is the correct behaviour — it is exactly the case
    where a human should look.
    """
    try:
        import pytesseract
    except ImportError:
        return OcrStatus(False, "pytesseract is not installed")
    try:
        pytesseract.get_tesseract_version()
    except Exception as exc:  # pragma: no cover — depends on the host
        return OcrStatus(False, f"the tesseract binary is not on PATH ({exc})")
    return OcrStatus(True)


def _normalize(x0: float, y0: float, x1: float, y1: float, w: float, h: float) -> tuple[float, ...]:
    """Clamp to 0–1. PyMuPDF occasionally reports glyph boxes a hair outside the
    page rect, and a negative coordinate becomes a highlight drawn off-screen."""
    if w <= 0 or h <= 0:
        return (0.0, 0.0, 0.0, 0.0)
    return (
        max(0.0, min(1.0, x0 / w)),
        max(0.0, min(1.0, y0 / h)),
        max(0.0, min(1.0, x1 / w)),
        max(0.0, min(1.0, y1 / h)),
    )


def native_spans_with_positions(doc: fitz.Document) -> list[TextSpan]:
    """Word-level spans from the PDF's own text layer."""
    spans: list[TextSpan] = []
    for page_index, page in enumerate(doc, start=1):
        rect = page.rect
        width, height = rect.width, rect.height
        for x0, y0, x1, y1, word, *_ in page.get_text("words"):
            text = word.strip()
            if not text:
                continue
            nx0, ny0, nx1, ny1 = _normalize(x0, y0, x1, y1, width, height)
            spans.append(TextSpan(text=text, page=page_index, x0=nx0, y0=ny0, x1=nx1, y1=ny1))
    return spans


def ocr_with_positions(page_images: list[bytes]) -> list[TextSpan]:
    """Word-level spans from OCR, with the same normalised coordinate space as
    the native path — the grounding stage must not care which produced them."""
    status = ocr_available()
    if not status.available:
        log.warning("ocr_unavailable", reason=status.reason)
        return []

    import pytesseract
    from PIL import Image

    spans: list[TextSpan] = []
    for page_index, image_bytes in enumerate(page_images, start=1):
        try:
            image = Image.open(io.BytesIO(image_bytes))
            width, height = image.size
            data = pytesseract.image_to_data(image, output_type=pytesseract.Output.DICT)
        except Exception as exc:  # pragma: no cover — host-dependent
            log.warning("ocr_page_failed", page=page_index, error=str(exc))
            continue

        for i, word in enumerate(data["text"]):
            text = (word or "").strip()
            # Tesseract's own confidence, on a 0–100 scale; -1 means no estimate.
            # Below 30 the "word" is usually noise and would pollute grounding.
            if not text or int(data["conf"][i]) < 30:
                continue
            x, y = data["left"][i], data["top"][i]
            nx0, ny0, nx1, ny1 = _normalize(
                x, y, x + data["width"][i], y + data["height"][i], width, height
            )
            spans.append(TextSpan(text=text, page=page_index, x0=nx0, y0=ny0, x1=nx1, y1=ny1))
    return spans


def preprocess(ctx: PipelineContext) -> PipelineContext:
    try:
        doc = fitz.open(ctx.local_path)
    except Exception as exc:
        raise PipelineError(
            "This file could not be opened. It may be corrupt or not a PDF."
        ) from exc

    with doc:
        ctx.page_count = doc.page_count
        if ctx.page_count == 0:
            raise PipelineError("This file contains no pages.")
        if ctx.page_count > settings.MAX_PAGES_PER_DOC:
            raise PipelineError(
                f"This document has {ctx.page_count} pages — the limit is "
                f"{settings.MAX_PAGES_PER_DOC}. Split it and upload the parts separately."
            )

        native_text = "".join(page.get_text() for page in doc)
        ctx.is_scanned = len(native_text.strip()) < settings.SCANNED_TEXT_THRESHOLD

        ctx.page_images = []
        ctx.page_dimensions = []
        for page in doc:
            ctx.page_dimensions.append((page.rect.width, page.rect.height))
            ctx.page_images.append(page.get_pixmap(dpi=settings.RENDER_DPI).tobytes("png"))

        if ctx.is_scanned:
            ocr_images = [page.get_pixmap(dpi=settings.OCR_DPI).tobytes("png") for page in doc]
            ctx.text_spans = ocr_with_positions(ocr_images)
        else:
            ctx.text_spans = native_spans_with_positions(doc)

    ctx.full_text = " ".join(span.text for span in ctx.text_spans)

    log.info(
        "preprocess_complete",
        document_id=str(ctx.document_id),
        pages=ctx.page_count,
        scanned=ctx.is_scanned,
        spans=len(ctx.text_spans),
    )
    return ctx


def page_text(spans: list[TextSpan], page: int) -> str:
    return " ".join(s.text for s in spans if s.page == page)
