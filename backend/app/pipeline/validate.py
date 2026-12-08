"""Stage 5 — deterministic checks, and the reconciliation the UI is built around.

Nothing in this module talks to a model, a database or a clock it was not
handed. Arithmetic, date ordering and format plausibility are bounded problems
with exactly one right answer, and asking a language model whether a column of
numbers adds up is both slower and less reliable than adding them up.

Every message is written to be read by the person fixing it. "Line items sum to
4,760.00 — off by 60.00" tells a reviewer where to look; "validation failed"
tells them to go and find out for themselves.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal

from app.config import settings
from app.pipeline.normalize import (
    ISO_CURRENCIES,
    normalize_amount,
    normalize_currency,
    parse_date,
    parse_number,
)
from app.pipeline.schema import REQUIRED_FIELDS, spec_for
from app.pipeline.types import ValidationError

ZERO = Decimal("0.00")


def _fmt(value: Decimal | None) -> str:
    """Group digits the way the reviewer sees them in the field, so the message
    and the input they are comparing it against read the same."""
    return "—" if value is None else f"{value:,.2f}"


@dataclass(slots=True)
class LineItemView:
    """A line item, decoupled from the ORM so rules stay unit-testable."""

    row_index: int
    description: str | None = None
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    amount: Decimal | None = None

    @property
    def is_blank(self) -> bool:
        return (
            not (self.description or "").strip()
            and self.quantity is None
            and self.unit_price is None
            and self.amount is None
        )


@dataclass(slots=True)
class ValidationSubject:
    """Everything the rules are allowed to see."""

    fields: dict[str, str | None] = field(default_factory=dict)
    line_items: list[LineItemView] = field(default_factory=list)
    tolerance: Decimal = Decimal(str(settings.AMOUNT_TOLERANCE))
    today: date = field(default_factory=lambda: datetime.now(UTC).date())
    # The document's own text layer, when available. Used only by
    # `value_may_be_missing`, which is why it is optional.
    document_text: str = ""

    def raw(self, name: str) -> str | None:
        value = self.fields.get(name)
        return value if value is not None and str(value).strip() else None

    def amount(self, name: str) -> Decimal | None:
        return normalize_amount(self.raw(name))

    def date(self, name: str) -> date | None:
        return parse_date(self.raw(name)).value


# ── reconciliation ──────────────────────────────────────────────────────────


@dataclass(slots=True)
class Reconciliation:
    """The document's arithmetic, as one object.

    Shared by the validation rules and the API so the number a reviewer sees in
    the reconciliation strip and the number a rule complains about can never
    disagree — they are computed once, here.
    """

    line_items_sum: Decimal | None = None
    subtotal: Decimal | None = None
    tax_amount: Decimal | None = None
    discount_amount: Decimal | None = None
    shipping_amount: Decimal | None = None
    total_amount: Decimal | None = None
    expected_total: Decimal | None = None
    difference: Decimal | None = None
    balances: bool = False
    # "subtotal" when the document states one, "line_items" when it does not,
    # "none" when there is nothing to check the total against.
    basis: str = "none"

    @property
    def checkable(self) -> bool:
        return self.basis != "none" and self.total_amount is not None

    def to_dict(self) -> dict[str, str | bool | None]:
        return {
            "line_items_sum": str(self.line_items_sum) if self.line_items_sum is not None else None,
            "subtotal": str(self.subtotal) if self.subtotal is not None else None,
            "tax_amount": str(self.tax_amount) if self.tax_amount is not None else None,
            "discount_amount": (
                str(self.discount_amount) if self.discount_amount is not None else None
            ),
            "shipping_amount": (
                str(self.shipping_amount) if self.shipping_amount is not None else None
            ),
            "total_amount": str(self.total_amount) if self.total_amount is not None else None,
            "expected_total": str(self.expected_total) if self.expected_total is not None else None,
            "difference": str(self.difference) if self.difference is not None else None,
            "balances": self.balances,
            "basis": self.basis,
            "checkable": self.checkable,
        }


def sum_line_items(items: list[LineItemView]) -> Decimal | None:
    """``None`` when no row states an amount — distinct from a sum of zero.

    A document with no line-item table and a document whose line items total
    nothing are different situations, and collapsing them would let the first
    silently "reconcile" against a subtotal of 0.
    """
    amounts = [item.amount for item in items if item.amount is not None]
    if not amounts:
        return None
    return sum(amounts, ZERO).quantize(Decimal("0.01"))


def reconcile(subject: ValidationSubject) -> Reconciliation:
    line_items_sum = sum_line_items(subject.line_items)
    subtotal = subject.amount("subtotal")
    tax = subject.amount("tax_amount")
    discount = subject.amount("discount_amount")
    shipping = subject.amount("shipping_amount")
    total = subject.amount("total_amount")

    result = Reconciliation(
        line_items_sum=line_items_sum,
        subtotal=subtotal,
        tax_amount=tax,
        discount_amount=discount,
        shipping_amount=shipping,
        total_amount=total,
    )

    # Prefer the line items. The reconciliation strip is labelled "line items +
    # tax = total" and recalculates as the reviewer edits a row — basing the
    # equation on the document's stated subtotal instead would leave the one
    # animated element in the product inert during the edit it exists to
    # respond to. Where the stated subtotal disagrees with the rows, that is a
    # finding in its own right and `line_items_sum_matches_subtotal` raises it.
    if line_items_sum is not None:
        base, result.basis = line_items_sum, "line_items"
    elif subtotal is not None:
        base, result.basis = subtotal, "subtotal"
    else:
        return result

    expected = base + (tax or ZERO) - (discount or ZERO) + (shipping or ZERO)
    result.expected_total = expected.quantize(Decimal("0.01"))

    if total is None:
        return result

    result.difference = (total - result.expected_total).quantize(Decimal("0.01"))
    result.balances = abs(result.difference) <= subject.tolerance
    return result


# ── rules ───────────────────────────────────────────────────────────────────

Rule = Callable[[ValidationSubject], list[ValidationError]]


def line_items_sum_matches_subtotal(subject: ValidationSubject) -> list[ValidationError]:
    line_sum = sum_line_items(subject.line_items)
    subtotal = subject.amount("subtotal")
    if line_sum is None or subtotal is None:
        return []

    difference = (line_sum - subtotal).quantize(Decimal("0.01"))
    if abs(difference) <= subject.tolerance:
        return []
    return [
        ValidationError(
            field_name="subtotal",
            message=(
                f"Line items sum to {_fmt(line_sum)} — off by "
                f"{_fmt(abs(difference))} from the subtotal of {_fmt(subtotal)}."
            ),
            severity="error",
            rule="line_items_sum_matches_subtotal",
        )
    ]


def subtotal_plus_tax_equals_total(subject: ValidationSubject) -> list[ValidationError]:
    result = reconcile(subject)
    if not result.checkable or result.balances or result.difference is None:
        return []

    parts = [_fmt(result.subtotal if result.basis == "subtotal" else result.line_items_sum)]
    if result.tax_amount:
        parts.append(f"tax {_fmt(result.tax_amount)}")
    if result.discount_amount:
        parts.append(f"less discount {_fmt(result.discount_amount)}")
    if result.shipping_amount:
        parts.append(f"shipping {_fmt(result.shipping_amount)}")

    return [
        ValidationError(
            field_name="total_amount",
            message=(
                f"{' plus '.join(parts)} comes to {_fmt(result.expected_total)} — "
                f"the total states {_fmt(result.total_amount)}, off by "
                f"{_fmt(abs(result.difference))}."
            ),
            severity="error",
            rule="subtotal_plus_tax_equals_total",
        )
    ]


def line_item_arithmetic(subject: ValidationSubject) -> list[ValidationError]:
    """quantity × unit price ≈ amount, per row.

    The tolerance scales with the row's own magnitude, because a supplier
    rounding each line to the cent produces a larger absolute drift on a
    ৳50,000 row than on a ৳5 one, and flagging that as an error would train
    reviewers to ignore the flag.
    """
    errors: list[ValidationError] = []
    for item in subject.line_items:
        if item.quantity is None or item.unit_price is None or item.amount is None:
            continue
        expected = (item.quantity * item.unit_price).quantize(Decimal("0.01"))
        difference = (item.amount - expected).quantize(Decimal("0.01"))
        allowed = max(subject.tolerance, (abs(expected) * Decimal("0.0001")))
        if abs(difference) <= allowed:
            continue
        label = (item.description or "").strip()
        label = f"“{label[:40]}”" if label else f"row {item.row_index + 1}"
        errors.append(
            ValidationError(
                field_name=f"line_item.{item.row_index}",
                message=(
                    f"{label}: {item.quantity:g} × {_fmt(item.unit_price)} is "
                    f"{_fmt(expected)}, but the amount states {_fmt(item.amount)}."
                ),
                severity="error",
                rule="line_item_arithmetic",
            )
        )
    return errors


def issue_date_not_future(subject: ValidationSubject) -> list[ValidationError]:
    issued = subject.date("issue_date")
    if issued is None or issued <= subject.today:
        return []
    return [
        ValidationError(
            field_name="issue_date",
            message=f"The issue date {issued.isoformat()} is in the future.",
            severity="error",
            rule="issue_date_not_future",
        )
    ]


def due_date_after_issue_date(subject: ValidationSubject) -> list[ValidationError]:
    issued, due = subject.date("issue_date"), subject.date("due_date")
    if issued is None or due is None or due >= issued:
        return []
    return [
        ValidationError(
            field_name="due_date",
            message=(
                f"The due date {due.isoformat()} falls before the issue date {issued.isoformat()}."
            ),
            severity="error",
            rule="due_date_after_issue_date",
        )
    ]


def date_is_unambiguous(subject: ValidationSubject) -> list[ValidationError]:
    """A warning, not an error — the value may well be right, but nothing in the
    document says whether ``12/03`` is 12 March or 3 December."""
    errors: list[ValidationError] = []
    for name in ("issue_date", "due_date"):
        raw = subject.raw(name)
        if raw is None:
            continue
        parsed = parse_date(raw)
        if parsed.value is not None and parsed.ambiguous:
            errors.append(
                ValidationError(
                    field_name=name,
                    message=(
                        parsed.reason
                        or f"{raw} could be read two ways depending on the date convention."
                    ),
                    severity="warning",
                    rule="date_is_unambiguous",
                )
            )
    return errors


def required_fields_present(subject: ValidationSubject) -> list[ValidationError]:
    return [
        ValidationError(
            field_name=name,
            message=f"{spec_for(name).label} was not found on this document.",
            severity="error",
            rule="required_fields_present",
        )
        for name in REQUIRED_FIELDS
        if subject.raw(name) is None
    ]


def currency_is_valid_iso_or_symbol(subject: ValidationSubject) -> list[ValidationError]:
    raw = subject.raw("currency")
    if raw is None:
        return []
    if normalize_currency(raw) is not None:
        return []
    return [
        ValidationError(
            field_name="currency",
            message=(
                f"“{raw}” is not a currency this system recognises. Enter a "
                "three-letter code such as USD or BDT."
            ),
            severity="error",
            rule="currency_is_valid_iso_or_symbol",
        )
    ]


def total_is_positive(subject: ValidationSubject) -> list[ValidationError]:
    total = subject.amount("total_amount")
    if total is None:
        return []
    if total > 0:
        return []
    if total == 0:
        return [
            ValidationError(
                field_name="total_amount",
                message="The total is zero. Confirm this is a nil invoice.",
                severity="warning",
                rule="total_is_positive",
            )
        ]
    return [
        ValidationError(
            field_name="total_amount",
            message=(
                f"The total is negative ({_fmt(total)}). If this is a credit "
                "note, record it as one."
            ),
            severity="error",
            rule="total_is_positive",
        )
    ]


def invoice_number_format_plausible(subject: ValidationSubject) -> list[ValidationError]:
    """Catches a specific, common failure: the model returning the *label*
    rather than the value, or a stray word from an adjacent cell."""
    raw = subject.raw("invoice_number")
    if raw is None:
        return []
    value = raw.strip()

    if len(value) > 40:
        return [
            ValidationError(
                field_name="invoice_number",
                message=f"“{value[:30]}…” is too long to be an invoice number.",
                severity="warning",
                rule="invoice_number_format_plausible",
            )
        ]
    if not any(ch.isdigit() for ch in value):
        return [
            ValidationError(
                field_name="invoice_number",
                message=(
                    f"“{value}” contains no digits — check it is the invoice "
                    "number and not a label."
                ),
                severity="warning",
                rule="invoice_number_format_plausible",
            )
        ]
    return []


def line_items_are_not_blank(subject: ValidationSubject) -> list[ValidationError]:
    """The prompt asks for unreadable rows to come back with null cells rather
    than being dropped. Those rows arrive here and must reach a human."""
    return [
        ValidationError(
            field_name=f"line_item.{item.row_index}",
            message=f"Row {item.row_index + 1} could not be read. Enter it from the document.",
            severity="error",
            rule="line_items_are_not_blank",
        )
        for item in subject.line_items
        if item.is_blank
    ]


def amounts_are_numeric(subject: ValidationSubject) -> list[ValidationError]:
    errors: list[ValidationError] = []
    for name, value in subject.fields.items():
        if spec_for(name).data_type != "currency":
            continue
        if value is None or not str(value).strip():
            continue
        if parse_number(value).value is None:
            errors.append(
                ValidationError(
                    field_name=name,
                    message=f"“{value}” is not a number.",
                    severity="error",
                    rule="amounts_are_numeric",
                )
            )
    return errors


OMISSION_RULE = "value_may_be_missing"

# Labels distinctive enough that their presence really does imply the field is
# stated. Deliberately narrow. "Delivery" and "Tax" were candidates and were
# dropped — both appear in line-item descriptions ("Delivery — two truckloads"),
# and a rule that fires on those would flag a correct null on most invoices.
OMISSION_LABELS: dict[str, tuple[str, ...]] = {
    "vendor_tax_id": ("tax id", "tax registration", "vat registration", "vat no", "gst no", "abn"),
    "purchase_order_number": ("po number", "purchase order no", "p.o. number"),
    "due_date": ("payment due", "due date"),
    "invoice_number": ("invoice no", "invoice number"),
    "subtotal": ("subtotal", "sub-total", "sub total"),
}


def value_may_be_missing(subject: ValidationSubject) -> list[ValidationError]:
    """The document appears to state this field, but nothing was extracted.

    This closes the one failure that grounding cannot see. Grounding checks
    whether a returned value is real; it says nothing about a value that was
    never returned. A dropped field looks identical to a field the document
    genuinely omits — unless you go back to the text layer and notice the label
    sitting there.
    """
    if not subject.document_text:
        return []

    haystack = " ".join(subject.document_text.split()).casefold()
    errors: list[ValidationError] = []
    for name, labels in OMISSION_LABELS.items():
        if subject.raw(name) is not None:
            continue
        matched = next((label for label in labels if label in haystack), None)
        if matched is None:
            continue
        errors.append(
            ValidationError(
                field_name=name,
                message=(
                    f"The document appears to show a “{matched}”, but no "
                    f"{spec_for(name).label.lower()} was read from it. Check the page."
                ),
                severity="warning",
                rule=OMISSION_RULE,
            )
        )
    return errors


RULES: list[Rule] = [
    required_fields_present,
    value_may_be_missing,
    amounts_are_numeric,
    line_items_sum_matches_subtotal,
    subtotal_plus_tax_equals_total,
    line_item_arithmetic,
    line_items_are_not_blank,
    issue_date_not_future,
    due_date_after_issue_date,
    date_is_unambiguous,
    currency_is_valid_iso_or_symbol,
    total_is_positive,
    invoice_number_format_plausible,
]


def validate(subject: ValidationSubject) -> list[ValidationError]:
    """Run every rule. Rules never short-circuit each other — a reviewer wants
    the whole list of what is wrong, not the first thing that was."""
    errors: list[ValidationError] = []
    for rule in RULES:
        errors.extend(rule(subject))
    return errors


def errors_for_field(errors: list[ValidationError], field_name: str) -> list[ValidationError]:
    return [e for e in errors if e.field_name == field_name]


__all__ = [
    "ISO_CURRENCIES",
    "LineItemView",
    "Reconciliation",
    "RULES",
    "ValidationSubject",
    "errors_for_field",
    "reconcile",
    "sum_line_items",
    "validate",
]
