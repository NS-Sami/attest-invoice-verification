"""Shared value types for the pipeline.

These are plain dataclasses rather than ORM objects: pipeline stages are pure
functions over a context, and keeping the database out of them is what makes the
validation and confidence rules unit-testable without fixtures.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Literal

Severity = Literal["error", "warning"]


@dataclass(frozen=True, slots=True)
class BBox:
    """Normalised to 0–1 against page dimensions.

    Normalised rather than absolute so the frontend can overlay a highlight at
    any zoom without asking the server to recompute anything.
    """

    page: int
    x: float
    y: float
    w: float
    h: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "page": self.page,
            "x": round(self.x, 5),
            "y": round(self.y, 5),
            "w": round(self.w, 5),
            "h": round(self.h, 5),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> BBox | None:
        if not data:
            return None
        return cls(
            page=int(data["page"]),
            x=float(data["x"]),
            y=float(data["y"]),
            w=float(data["w"]),
            h=float(data["h"]),
        )


@dataclass(frozen=True, slots=True)
class TextSpan:
    """One word from the document's text layer, with a normalised position."""

    text: str
    page: int
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def bbox(self) -> BBox:
        return BBox(page=self.page, x=self.x0, y=self.y0, w=self.x1 - self.x0, h=self.y1 - self.y0)


@dataclass(frozen=True, slots=True)
class ValidationError:
    """Attached to a field, not to the document as a whole.

    ``message`` is rendered verbatim in the review pane, so it states the numbers
    involved: "line items sum to 4,760.00 — off by 60.00", never "invalid".
    """

    field_name: str
    message: str
    severity: Severity = "error"
    rule: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "field_name": self.field_name,
            "message": self.message,
            "severity": self.severity,
            "rule": self.rule,
        }


@dataclass
class ExtractedField:
    """A field between extraction and persistence."""

    name: str
    value: str | None
    data_type: str = "string"
    source_snippet: str | None = None
    bbox: BBox | None = None
    grounded: bool = False
    # "exact" | "fuzzy" | "none" — a fuzzy match is weaker evidence than an
    # exact one and the confidence stage prices it accordingly.
    grounding_method: str = "none"
    value_normalized: str | None = None
    confidence: float = 0.0
    needs_review: bool = True
    errors: list[ValidationError] = field(default_factory=list)


@dataclass
class ExtractedLineItem:
    row_index: int
    description: str | None = None
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    amount: Decimal | None = None
    source_snippet: str | None = None
    bbox: BBox | None = None
    grounded: bool = False
    grounding_method: str = "none"
    confidence: float = 0.0
    needs_review: bool = False
    errors: list[ValidationError] = field(default_factory=list)


@dataclass
class DocumentFlag:
    """A document-level finding. Rendered as a banner above the field groups —
    never as a field error, because it is a statement about the document's
    relationship to other documents, not about a value being wrong."""

    code: str
    severity: Severity
    message: str
    related_document_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "severity": self.severity,
            "message": self.message,
            "related_document_id": self.related_document_id,
            "dismissed_at": None,
            "dismissed_by": None,
        }


@dataclass
class PipelineContext:
    """Carried through every stage. Stages read what they need and set what they
    produce; nothing reaches back into the database mid-pipeline except the
    persist stage."""

    document_id: uuid.UUID
    org_id: uuid.UUID
    filename: str
    local_path: str
    mime_type: str = "application/pdf"

    # Preprocess
    page_count: int = 0
    is_scanned: bool = False
    page_images: list[bytes] = field(default_factory=list)
    page_dimensions: list[tuple[float, float]] = field(default_factory=list)
    text_spans: list[TextSpan] = field(default_factory=list)
    full_text: str = ""

    # Classify / extract
    doc_type: str = "unknown"
    raw_response: dict[str, Any] = field(default_factory=dict)
    model_name: str = ""
    prompt_version: str = ""
    schema_version: str = ""
    token_usage: dict[str, Any] = field(default_factory=dict)
    unreadable_reason: str | None = None

    # Downstream
    fields: list[ExtractedField] = field(default_factory=list)
    line_items: list[ExtractedLineItem] = field(default_factory=list)
    errors: list[ValidationError] = field(default_factory=list)
    flags: list[DocumentFlag] = field(default_factory=list)
    vendor_id: uuid.UUID | None = None

    stage_timings: dict[str, float] = field(default_factory=dict)

    def field_by_name(self, name: str) -> ExtractedField | None:
        return next((f for f in self.fields if f.name == name), None)

    def errors_for(self, name: str) -> list[ValidationError]:
        return [e for e in self.errors if e.field_name == name]
