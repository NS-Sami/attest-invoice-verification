"""Stage 6 — turn the accumulated signals into one number per field.

The score is a deliberately simple additive penalty model, not a learned one.
That is a design choice, not a shortcut: a reviewer who asks "why is this
flagged?" gets an answer made of sentences — *not found in the document text*,
*the arithmetic does not hold*, *this supplier's dates have been corrected
before* — rather than a weight vector. A calibrated model that nobody can
interrogate would be worse for this product even if it scored better.

The weights encode one judgement: **an ungrounded value is the single strongest
warning sign available.** A field whose snippet cannot be found in the document
loses nearly half its confidence on that basis alone, because a fabricated value
is the failure this system exists to prevent, and the cost of an unnecessary
review is a few seconds.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from app.config import settings
from app.pipeline.normalize import normalize_currency, parse_date, parse_number
from app.pipeline.schema import spec_for
from app.pipeline.types import ValidationError

# Penalties. Tuned against the eval set; changing one moves the auto-pass rate
# and the error-catch rate in opposite directions, so re-run `make eval`.
PENALTY_UNGROUNDED = 0.45
PENALTY_ERROR = 0.40
PENALTY_WARNING = 0.15
PENALTY_BAD_FORMAT = 0.20
# Must exceed 1.0 − CONFIDENCE_REVIEW_THRESHOLD (0.15), or a field this supplier
# has already fooled us on twice would land at exactly the threshold and pass —
# making vendor memory decorative. It has to be able to route a repeat offender
# to review on its own, with no other signal present.
PENALTY_VENDOR_HISTORY = 0.20
PENALTY_FUZZY_GROUNDING = 0.05
PENALTY_UNREADABLE_DOC = 0.30


@dataclass(slots=True)
class ConfidenceSignals:
    """Everything the score is allowed to depend on."""

    value: str | None
    data_type: str = "string"
    required: bool = False
    grounded: bool = False
    grounding_method: str = "none"
    errors: list[ValidationError] = field(default_factory=list)
    vendor_correction_count: int = 0
    document_unreadable: bool = False


@dataclass(slots=True)
class ConfidenceBreakdown:
    """The score with its reasons attached.

    Surfaced in the field's tooltip, so "0.62" is never the whole explanation a
    reviewer can get.
    """

    score: float
    needs_review: bool
    reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        return {"score": self.score, "needs_review": self.needs_review, "reasons": self.reasons}


def matches_expected_format(value: str | None, data_type: str) -> bool:
    """Does the value parse as the type the field is declared to be?

    Cheap, and it catches a real class of error: a date column read out of a
    reference column, or an amount that picked up a stray word.
    """
    if value is None or not str(value).strip():
        return False
    if data_type == "currency" or data_type == "number":
        return parse_number(value).value is not None
    if data_type == "date":
        return parse_date(value).value is not None
    return True


def score_field(signals: ConfidenceSignals) -> ConfidenceBreakdown:
    if signals.value is None or not str(signals.value).strip():
        # An absent *optional* field is a correct answer, not a gap. The prompt
        # instructs the model to return null for anything not on the page, and
        # flagging it would put an empty Discount row in front of a reviewer on
        # every invoice that simply has no discount — training them to dismiss
        # the flag that matters. A missing *required* field is a real problem,
        # and `required_fields_present` raises an error for it separately.
        if signals.required:
            return ConfidenceBreakdown(
                score=0.0,
                needs_review=True,
                reasons=["This field is required and was not found on the document."],
            )
        if signals.errors:
            # Something objected to the emptiness — most often the text layer
            # showing this field's label. A dropped value, not an absent one.
            return ConfidenceBreakdown(
                score=round(1.0 - PENALTY_UNGROUNDED, 3),
                needs_review=True,
                reasons=[e.message for e in signals.errors],
            )
        return ConfidenceBreakdown(
            score=1.0,
            needs_review=False,
            reasons=["Not stated on this document."],
        )

    score = 1.0
    reasons: list[str] = []

    if not signals.grounded:
        score -= PENALTY_UNGROUNDED
        reasons.append("This value was not found in the document's text.")
    elif signals.grounding_method == "fuzzy":
        score -= PENALTY_FUZZY_GROUNDING
        reasons.append("Matched the document text approximately, not exactly.")

    if any(e.severity == "error" for e in signals.errors):
        score -= PENALTY_ERROR
        reasons.append("A validation rule is violated.")
    if any(e.severity == "warning" for e in signals.errors):
        score -= PENALTY_WARNING
        reasons.append("A validation rule raised a warning.")

    if not matches_expected_format(signals.value, signals.data_type):
        score -= PENALTY_BAD_FORMAT
        reasons.append(f"This does not read as a {signals.data_type} value.")

    if signals.vendor_correction_count >= 2:
        score -= PENALTY_VENDOR_HISTORY
        reasons.append(
            f"This field has been corrected {signals.vendor_correction_count} times "
            "for this supplier."
        )

    if signals.document_unreadable:
        score -= PENALTY_UNREADABLE_DOC
        reasons.append("The document was reported as difficult to read.")

    score = max(0.0, round(score, 3))
    needs_review = score < settings.CONFIDENCE_REVIEW_THRESHOLD
    if not reasons:
        reasons.append("Found in the document text and consistent with every rule.")
    return ConfidenceBreakdown(score=score, needs_review=needs_review, reasons=reasons)


def score_line_item(
    *,
    has_values: bool,
    grounded: bool,
    grounding_method: str,
    errors: list[ValidationError],
    vendor_correction_count: int = 0,
) -> ConfidenceBreakdown:
    """Rows are scored on the same scale as fields so one threshold governs both,
    which is what lets the footer count a single "n need review" number.

    ``required=True``: unlike an optional field, a row with no readable cells is
    never a correct answer. The prompt asks for unreadable rows to be returned
    with null cells rather than dropped, precisely so they reach a person.
    """
    return score_field(
        ConfidenceSignals(
            value="present" if has_values else None,
            data_type="string",
            required=True,
            grounded=grounded,
            grounding_method=grounding_method,
            errors=errors,
            vendor_correction_count=vendor_correction_count,
        )
    )


def to_decimal(score: float) -> Decimal:
    """Fields store confidence as NUMERIC(4,3)."""
    return Decimal(str(round(score, 3)))


def field_signals(
    *,
    field_name: str,
    value: str | None,
    grounded: bool,
    grounding_method: str,
    errors: list[ValidationError],
    vendor_correction_count: int = 0,
    document_unreadable: bool = False,
) -> ConfidenceSignals:
    spec = spec_for(field_name)
    return ConfidenceSignals(
        value=value,
        data_type=spec.data_type,
        required=spec.required,
        grounded=grounded,
        grounding_method=grounding_method,
        errors=errors,
        vendor_correction_count=vendor_correction_count,
        document_unreadable=document_unreadable,
    )


def currency_is_recognised(value: str | None) -> bool:
    return normalize_currency(value) is not None
