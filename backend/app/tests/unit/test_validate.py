"""Validation rules, including the boundaries at exactly the tolerance."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.pipeline.validate import (
    LineItemView,
    ValidationSubject,
    currency_is_valid_iso_or_symbol,
    date_is_unambiguous,
    due_date_after_issue_date,
    invoice_number_format_plausible,
    issue_date_not_future,
    line_item_arithmetic,
    line_items_are_not_blank,
    line_items_sum_matches_subtotal,
    reconcile,
    required_fields_present,
    subtotal_plus_tax_equals_total,
    sum_line_items,
    total_is_positive,
    validate,
    value_may_be_missing,
)

TOLERANCE = Decimal("0.02")


def subject(**fields: str | None) -> ValidationSubject:
    base = {
        "vendor_name": "Kaneko Trading",
        "invoice_number": "KT-2026-0412",
        "issue_date": "2026-03-14",
        "currency": "USD",
        "total_amount": "4820.00",
    }
    base.update(fields)
    return ValidationSubject(fields=base, tolerance=TOLERANCE, today=date(2026, 6, 1))


def rows(*triples: tuple[str, str, str]) -> list[LineItemView]:
    return [
        LineItemView(
            row_index=i,
            description=d,
            quantity=Decimal(q),
            unit_price=Decimal(p),
            amount=(Decimal(q) * Decimal(p)).quantize(Decimal("0.01")),
        )
        for i, (d, q, p) in enumerate(triples)
    ]


class TestLineItemSum:
    def test_matching_sum_passes(self) -> None:
        s = subject(subtotal="300.00")
        s.line_items = rows(("A", "2", "100.00"), ("B", "1", "100.00"))
        assert line_items_sum_matches_subtotal(s) == []

    def test_mismatch_states_both_numbers(self) -> None:
        s = subject(subtotal="4820.00")
        s.line_items = rows(("A", "1", "4760.00"))
        errors = line_items_sum_matches_subtotal(s)
        assert len(errors) == 1
        assert "4,760.00" in errors[0].message
        assert "60.00" in errors[0].message
        assert errors[0].severity == "error"

    @pytest.mark.parametrize(
        ("subtotal", "should_pass"),
        [("100.00", True), ("100.02", True), ("99.98", True), ("100.03", False), ("99.97", False)],
    )
    def test_boundary_at_exactly_the_tolerance(self, subtotal: str, should_pass: bool) -> None:
        s = subject(subtotal=subtotal)
        s.line_items = rows(("A", "1", "100.00"))
        assert (line_items_sum_matches_subtotal(s) == []) is should_pass

    def test_no_line_items_means_nothing_to_check(self) -> None:
        assert line_items_sum_matches_subtotal(subject(subtotal="500.00")) == []

    def test_empty_rows_sum_to_none_not_zero(self) -> None:
        """A document with no line-item amounts must not "reconcile" against a
        subtotal of zero."""
        assert sum_line_items([]) is None
        assert sum_line_items([LineItemView(row_index=0, description="x")]) is None


class TestReconciliation:
    def test_balanced(self) -> None:
        s = subject(subtotal="4760.00", tax_amount="60.00", total_amount="4820.00")
        result = reconcile(s)
        assert result.balances is True
        assert result.difference == Decimal("0.00")
        assert result.basis == "subtotal"

    def test_unbalanced_reports_the_difference(self) -> None:
        s = subject(subtotal="4760.00", tax_amount="60.00", total_amount="4880.00")
        result = reconcile(s)
        assert result.balances is False
        assert result.difference == Decimal("60.00")

    def test_falls_back_to_line_items_when_no_subtotal(self) -> None:
        s = subject(tax_amount="10.00", total_amount="110.00")
        s.line_items = rows(("A", "1", "100.00"))
        result = reconcile(s)
        assert result.basis == "line_items"
        assert result.balances is True

    def test_nothing_to_reconcile_is_not_a_failure(self) -> None:
        result = reconcile(subject(total_amount="100.00"))
        assert result.basis == "none"
        assert result.checkable is False

    def test_discount_and_shipping_participate(self) -> None:
        s = subject(
            subtotal="1000.00",
            tax_amount="150.00",
            discount_amount="100.00",
            shipping_amount="50.00",
            total_amount="1100.00",
        )
        assert reconcile(s).balances is True

    def test_missing_total_is_not_balanced(self) -> None:
        s = subject(subtotal="100.00", total_amount=None)
        assert reconcile(s).balances is False

    def test_uses_decimal_not_float(self) -> None:
        """0.1 + 0.2 must equal 0.3 here."""
        s = subject(subtotal="0.10", tax_amount="0.20", total_amount="0.30")
        assert reconcile(s).balances is True


class TestSubtotalPlusTax:
    def test_reports_the_full_equation(self) -> None:
        s = subject(subtotal="4760.00", tax_amount="60.00", total_amount="4880.00")
        errors = subtotal_plus_tax_equals_total(s)
        assert len(errors) == 1
        assert "4,820.00" in errors[0].message
        assert "4,880.00" in errors[0].message
        assert "60.00" in errors[0].message

    def test_balanced_produces_nothing(self) -> None:
        s = subject(subtotal="4760.00", tax_amount="60.00", total_amount="4820.00")
        assert subtotal_plus_tax_equals_total(s) == []


class TestLineItemArithmetic:
    def test_correct_rows_pass(self) -> None:
        s = subject()
        s.line_items = rows(("Widget", "12", "184.00"))
        assert line_item_arithmetic(s) == []

    def test_wrong_amount_is_flagged_with_the_row_named(self) -> None:
        s = subject()
        s.line_items = [
            LineItemView(
                0, "Precision bearing", Decimal("12"), Decimal("184.00"), Decimal("2000.00")
            )
        ]
        errors = line_item_arithmetic(s)
        assert len(errors) == 1
        assert "Precision bearing" in errors[0].message
        assert "2,208.00" in errors[0].message
        assert errors[0].field_name == "line_item.0"

    def test_incomplete_rows_are_skipped(self) -> None:
        s = subject()
        s.line_items = [LineItemView(0, "X", Decimal("2"), None, Decimal("10.00"))]
        assert line_item_arithmetic(s) == []

    def test_tolerance_scales_with_magnitude(self) -> None:
        """A cent of rounding drift on a large row is not an error."""
        s = subject()
        s.line_items = [
            LineItemView(0, "Big", Decimal("1000"), Decimal("999.99"), Decimal("999990.05"))
        ]
        assert line_item_arithmetic(s) == []


class TestDates:
    def test_future_issue_date(self) -> None:
        assert len(issue_date_not_future(subject(issue_date="2027-01-01"))) == 1

    def test_today_is_allowed(self) -> None:
        assert issue_date_not_future(subject(issue_date="2026-06-01")) == []

    def test_due_before_issue(self) -> None:
        s = subject(issue_date="2026-03-14", due_date="2026-02-14")
        errors = due_date_after_issue_date(s)
        assert len(errors) == 1
        assert "2026-02-14" in errors[0].message

    def test_same_day_due_is_allowed(self) -> None:
        assert (
            due_date_after_issue_date(subject(issue_date="2026-03-14", due_date="2026-03-14")) == []
        )

    def test_ambiguous_date_raises_a_warning_not_an_error(self) -> None:
        errors = date_is_unambiguous(subject(issue_date="12/03/2026"))
        assert len(errors) == 1
        assert errors[0].severity == "warning"

    def test_unambiguous_date_is_silent(self) -> None:
        assert date_is_unambiguous(subject(issue_date="14/03/2026")) == []


class TestRequiredAndFormat:
    def test_missing_required_field(self) -> None:
        errors = required_fields_present(subject(total_amount=None))
        assert [e.field_name for e in errors] == ["total_amount"]

    def test_all_present(self) -> None:
        assert required_fields_present(subject()) == []

    @pytest.mark.parametrize("value", ["USD", "$", "৳", "EUR"])
    def test_valid_currencies(self, value: str) -> None:
        assert currency_is_valid_iso_or_symbol(subject(currency=value)) == []

    def test_invalid_currency(self) -> None:
        assert len(currency_is_valid_iso_or_symbol(subject(currency="DOLLARS!!"))) == 1

    def test_negative_total_is_an_error(self) -> None:
        errors = total_is_positive(subject(total_amount="-500.00"))
        assert errors[0].severity == "error"

    def test_zero_total_is_only_a_warning(self) -> None:
        errors = total_is_positive(subject(total_amount="0.00"))
        assert errors[0].severity == "warning"

    def test_invoice_number_without_digits_is_suspicious(self) -> None:
        errors = invoice_number_format_plausible(subject(invoice_number="Invoice Number"))
        assert len(errors) == 1
        assert errors[0].severity == "warning"

    def test_normal_invoice_number_passes(self) -> None:
        assert invoice_number_format_plausible(subject(invoice_number="KT-2026-0412")) == []

    def test_blank_line_item_is_flagged(self) -> None:
        s = subject()
        s.line_items = [LineItemView(row_index=0)]
        errors = line_items_are_not_blank(s)
        assert len(errors) == 1
        assert "Row 1" in errors[0].message


class TestOmissionDetection:
    def test_label_in_text_with_no_value_is_flagged(self) -> None:
        s = subject(vendor_tax_id=None)
        s.document_text = "ACME LTD  TAX ID  US-83-4471902  INVOICE NO. X-1"
        errors = value_may_be_missing(s)
        assert any(e.field_name == "vendor_tax_id" for e in errors)
        assert all(e.severity == "warning" for e in errors)

    def test_no_label_means_no_flag(self) -> None:
        s = subject(vendor_tax_id=None)
        s.document_text = "ACME LTD  INVOICE NO. X-1  TOTAL DUE 100.00"
        assert [e for e in value_may_be_missing(s) if e.field_name == "vendor_tax_id"] == []

    def test_present_value_is_never_flagged(self) -> None:
        s = subject(vendor_tax_id="US-83-4471902")
        s.document_text = "TAX ID US-83-4471902"
        assert [e for e in value_may_be_missing(s) if e.field_name == "vendor_tax_id"] == []

    def test_line_item_words_do_not_trigger_it(self) -> None:
        """`Delivery` in a line-item description must not imply a shipping
        field. This is why the label list is deliberately narrow."""
        s = subject(shipping_amount=None)
        s.document_text = "Delivery — two truckloads  950.00"
        assert [e for e in value_may_be_missing(s) if e.field_name == "shipping_amount"] == []

    def test_without_text_layer_the_rule_is_silent(self) -> None:
        assert value_may_be_missing(subject(vendor_tax_id=None)) == []


class TestValidateAll:
    def test_clean_document_produces_no_errors(self) -> None:
        s = subject(subtotal="4760.00", tax_amount="60.00", total_amount="4820.00")
        s.line_items = rows(("A", "1", "4760.00"))
        assert validate(s) == []

    def test_rules_do_not_short_circuit(self) -> None:
        """A reviewer wants everything that is wrong, not the first thing."""
        s = subject(
            invoice_number=None, currency="???", total_amount="-5.00", issue_date="2027-01-01"
        )
        names = {e.field_name for e in validate(s)}
        assert {"invoice_number", "currency", "total_amount", "issue_date"} <= names
