"""Normalisation across the formats invoices actually arrive in."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.pipeline.normalize import (
    format_amount,
    normalize_amount,
    normalize_currency,
    normalize_invoice_number,
    normalize_quantity,
    normalize_vendor_name,
    normalize_ws,
    parse_date,
    parse_number,
)


class TestNumbers:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("1,234.56", "1234.56"),
            ("1.234,56", "1234.56"),
            ("1 234,56", "1234.56"),
            ("1'234.56", "1234.56"),
            ("1,23,456.78", "123456.78"),  # Indian grouping
            ("1.234.567,89", "1234567.89"),
            ("4820", "4820"),
            ("0.05", "0.05"),
            ("12.5", "12.5"),
        ],
    )
    def test_separator_conventions(self, raw: str, expected: str) -> None:
        assert parse_number(raw).value == Decimal(expected)

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("৳1234", "1234"),
            ("$4,820.00", "4820.00"),
            ("€1.234,56", "1234.56"),
            ("USD 1,234.56", "1234.56"),
            ("1,234.56 EUR", "1234.56"),
            ("Tk 500", "500"),
        ],
    )
    def test_currency_marks_are_stripped(self, raw: str, expected: str) -> None:
        assert parse_number(raw).value == Decimal(expected)

    @pytest.mark.parametrize("raw", ["(1,234.56)", "1234.56-", "-1,234.56"])
    def test_negative_conventions(self, raw: str) -> None:
        assert parse_number(raw).value == Decimal("-1234.56")

    @pytest.mark.parametrize("raw", ["", "   ", "abc", None, "n/a", "--"])
    def test_non_numbers_return_none(self, raw: str | None) -> None:
        assert parse_number(raw).value is None

    def test_three_trailing_digits_are_ambiguous(self) -> None:
        """`1.234` is one thousand two hundred thirty-four in most of Europe and
        one-point-two-three-four elsewhere. Say so rather than guess silently."""
        result = parse_number("1.234")
        assert result.value == Decimal("1234")
        assert result.ambiguous is True

    def test_two_trailing_digits_are_not_ambiguous(self) -> None:
        assert parse_number("1.23").ambiguous is False

    def test_amounts_quantise_to_cents(self) -> None:
        assert normalize_amount("1234.5678") == Decimal("1234.57")
        assert normalize_amount(1234.5) == Decimal("1234.50")

    def test_quantities_keep_precision(self) -> None:
        assert normalize_quantity("2.5") == Decimal("2.5")
        assert normalize_quantity("0.125") == Decimal("0.125")

    def test_decimal_input_passes_through(self) -> None:
        assert normalize_amount(Decimal("99.99")) == Decimal("99.99")


class TestDates:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("2026-03-14", date(2026, 3, 14)),
            ("14/03/2026", date(2026, 3, 14)),
            ("14-03-2026", date(2026, 3, 14)),
            ("14.03.2026", date(2026, 3, 14)),
            ("March 14, 2026", date(2026, 3, 14)),
            ("14 March 2026", date(2026, 3, 14)),
            ("14-Mar-2026", date(2026, 3, 14)),
            ("Mar 14 2026", date(2026, 3, 14)),
            ("20260314", date(2026, 3, 14)),
            ("2026/3/14", date(2026, 3, 14)),
            ("Date: 14 Mar 2026", date(2026, 3, 14)),
        ],
    )
    def test_formats(self, raw: str, expected: date) -> None:
        assert parse_date(raw).value == expected

    def test_ambiguous_day_month_is_flagged(self) -> None:
        """The single most consequential ambiguity in the whole system."""
        result = parse_date("12/03/2026")
        assert result.value == date(2026, 3, 12)  # day-first reading
        assert result.ambiguous is True
        assert "2026-12-03" in result.reason

    def test_unambiguous_when_day_exceeds_twelve(self) -> None:
        assert parse_date("14/03/2026").ambiguous is False

    def test_same_day_and_month_is_not_ambiguous(self) -> None:
        assert parse_date("03/03/2026").ambiguous is False

    def test_iso_prefix_is_never_ambiguous(self) -> None:
        assert parse_date("2026-03-12").ambiguous is False

    @pytest.mark.parametrize("raw", ["31/02/2026", "45/13/2026", "not a date", "", None])
    def test_invalid_dates_return_none(self, raw: str | None) -> None:
        assert parse_date(raw).value is None

    def test_two_digit_years_are_recent(self) -> None:
        assert parse_date("14/03/26").value == date(2026, 3, 14)
        assert parse_date("14/03/95").value == date(1995, 3, 14)


class TestCurrency:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("৳", "BDT"),
            ("$", "USD"),
            ("€", "EUR"),
            ("£", "GBP"),
            ("¥", "JPY"),
            ("USD", "USD"),
            ("eur", "EUR"),
            ("Tk", "BDT"),
            ("$4,820.00", "USD"),
            ("R$", "BRL"),
            ("CHF", "CHF"),
        ],
    )
    def test_symbols_and_codes(self, raw: str, expected: str) -> None:
        assert normalize_currency(raw) == expected

    @pytest.mark.parametrize("raw", ["", None, "1234", "ZZZ", "hello"])
    def test_unrecognised(self, raw: str | None) -> None:
        assert normalize_currency(raw) is None

    def test_longest_symbol_wins(self) -> None:
        """`R$` must not be read as `$`."""
        assert normalize_currency("R$ 1.000,00") == "BRL"

    def test_formatting_places_symbol_correctly(self) -> None:
        assert format_amount(Decimal("4820"), "USD") == "$4,820.00"
        assert format_amount(Decimal("4820"), "BDT") == "৳4,820.00"
        assert format_amount(Decimal("4820"), "CHF") == "CHF 4,820.00"
        assert format_amount(None, "USD") == ""


class TestText:
    def test_vendor_normalisation_collapses_legal_forms(self) -> None:
        assert normalize_vendor_name("Kaneko Trading Co., Ltd.") == normalize_vendor_name(
            "KANEKO TRADING"
        )

    def test_vendor_normalisation_keeps_distinguishing_words(self) -> None:
        """`Trading` is part of the name, not a legal suffix. Stripping it would
        merge two suppliers' histories."""
        assert normalize_vendor_name("Kaneko Trading") != normalize_vendor_name("Kaneko Shipping")

    def test_invoice_number_matching_ignores_separators(self) -> None:
        assert normalize_invoice_number("KT-2026/0412") == normalize_invoice_number("kt20260412")

    def test_whitespace_collapse(self) -> None:
        assert normalize_ws("  Total   Due\n4,820.00 ") == "Total Due 4,820.00"
        assert normalize_ws(None) == ""
