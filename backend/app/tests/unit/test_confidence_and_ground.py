"""Grounding and confidence — the two stages that decide what reaches a human."""

from __future__ import annotations

import pytest

from app.pipeline.confidence import (
    PENALTY_ERROR,
    PENALTY_UNGROUNDED,
    ConfidenceSignals,
    matches_expected_format,
    score_field,
    score_line_item,
)
from app.pipeline.ground import Grounder, ground
from app.pipeline.types import TextSpan, ValidationError

THRESHOLD = 0.85


def spans(*words: str, page: int = 1) -> list[TextSpan]:
    """Lay words out left to right on one line, in normalised coordinates."""
    out: list[TextSpan] = []
    x = 0.05
    for word in words:
        width = 0.012 * max(len(word), 1)
        out.append(TextSpan(text=word, page=page, x0=x, y0=0.4, x1=x + width, y1=0.43))
        x += width + 0.008
    return out


PAGE = spans("Invoice", "No.", "KT-2026-0412", "Total", "Due", "4,820.00", "Kaneko", "Trading")


class TestGrounding:
    def test_exact_match(self) -> None:
        result = Grounder(PAGE).locate("Total Due 4,820.00")
        assert result.grounded is True
        assert result.method == "exact"
        assert result.bbox is not None
        assert result.bbox.page == 1

    def test_whitespace_variation_still_matches_exactly(self) -> None:
        assert Grounder(PAGE).locate("Total   Due\n4,820.00").method == "exact"

    def test_tokenisation_difference_still_matches(self) -> None:
        """The text layer may hold `4,` and `820.00` as separate words where the
        model wrote `4,820.00`."""
        split = spans("Total", "Due", "4,", "820.00")
        assert Grounder(split).locate("Total Due 4,820.00").grounded is True

    def test_case_insensitive(self) -> None:
        assert Grounder(PAGE).locate("total due 4,820.00").grounded is True

    def test_fuzzy_match_survives_light_ocr_noise(self) -> None:
        """One transposed character — an O read for a zero — should not condemn
        an otherwise correct value."""
        noisy = spans("Total", "Due", "4,82O.00")
        result = Grounder(noisy).locate("Total Due 4,820.00")
        assert result.grounded is True
        assert result.method == "fuzzy"

    def test_heavily_corrupted_text_is_not_matched(self) -> None:
        """The other side of the same threshold. Text this damaged is not
        evidence of anything, and treating it as a match would manufacture
        confidence out of noise."""
        noisy = spans("T0taI", "Duu", "4,82O.OO", "xx")
        assert Grounder(noisy).locate("Total Due 4,820.00").grounded is False

    def test_genuine_absence_is_not_grounded(self) -> None:
        result = Grounder(PAGE).locate("Bank Account 9928-11-4471")
        assert result.grounded is False
        assert result.bbox is None

    def test_short_snippets_are_rejected(self) -> None:
        """A two-character snippet matches almost anywhere; calling that
        'located' would be evidence-shaped noise."""
        assert Grounder(PAGE).locate("No").grounded is False

    def test_empty_snippet(self) -> None:
        assert Grounder(PAGE).locate("").grounded is False
        assert Grounder(PAGE).locate(None).grounded is False

    def test_no_text_layer_grounds_nothing(self) -> None:
        assert Grounder([]).locate("anything at all").grounded is False

    def test_bbox_is_normalised_within_unit_square(self) -> None:
        bbox = Grounder(PAGE).locate("Kaneko Trading").bbox
        assert bbox is not None
        assert 0.0 <= bbox.x <= 1.0 and 0.0 <= bbox.y <= 1.0
        assert 0.0 < bbox.w <= 1.0 and 0.0 < bbox.h <= 1.0

    def test_bbox_covers_only_the_matched_words(self) -> None:
        narrow = Grounder(PAGE).locate("Kaneko Trading").bbox
        wide = Grounder(PAGE).locate("Invoice No. KT-2026-0412").bbox
        assert narrow is not None and wide is not None
        assert narrow.x > wide.x

    def test_multi_page_match_reports_its_page(self) -> None:
        two_pages = spans("first", "page", "content") + spans("Total", "Due", "9,999.00", page=2)
        result = Grounder(two_pages).locate("Total Due 9,999.00")
        assert result.bbox is not None
        assert result.bbox.page == 2

    def test_locate_any_prefers_the_exact_hit(self) -> None:
        result = Grounder(PAGE).locate_any("a snippet that is not there", "Kaneko Trading")
        assert result.grounded is True
        assert result.method == "exact"

    def test_module_level_helper(self) -> None:
        grounded, bbox = ground("Total Due 4,820.00", PAGE)
        assert grounded is True and bbox is not None


class TestConfidence:
    def signals(self, **kwargs) -> ConfidenceSignals:
        base = {
            "value": "4820.00",
            "data_type": "currency",
            "grounded": True,
            "grounding_method": "exact",
            "required": True,
        }
        base.update(kwargs)
        return ConfidenceSignals(**base)

    def test_grounded_and_valid_scores_full(self) -> None:
        result = score_field(self.signals())
        assert result.score == 1.0
        assert result.needs_review is False

    def test_ungrounded_is_the_heaviest_penalty(self) -> None:
        result = score_field(self.signals(grounded=False))
        assert result.score == pytest.approx(1.0 - PENALTY_UNGROUNDED)
        assert result.needs_review is True
        assert "not found" in result.reasons[0].lower()

    def test_ungrounded_alone_falls_below_threshold(self) -> None:
        """The single most important calibration in the system: a value that
        cannot be located must reach a human on that basis alone."""
        assert score_field(self.signals(grounded=False)).score < THRESHOLD

    def test_fuzzy_grounding_costs_a_little(self) -> None:
        result = score_field(self.signals(grounding_method="fuzzy"))
        assert 0.9 < result.score < 1.0
        assert result.needs_review is False

    def test_validation_error(self) -> None:
        errors = [ValidationError("total_amount", "off by 60.00", "error")]
        result = score_field(self.signals(errors=errors))
        assert result.score == pytest.approx(1.0 - PENALTY_ERROR)
        assert result.needs_review is True

    def test_warning_is_lighter_than_an_error(self) -> None:
        warning = score_field(self.signals(errors=[ValidationError("f", "m", "warning")])).score
        error = score_field(self.signals(errors=[ValidationError("f", "m", "error")])).score
        assert warning > error

    def test_penalties_accumulate(self) -> None:
        result = score_field(
            self.signals(
                grounded=False,
                errors=[ValidationError("f", "m", "error"), ValidationError("f", "m2", "warning")],
            )
        )
        assert result.score == pytest.approx(1.0 - 0.45 - 0.40 - 0.15)
        assert len(result.reasons) >= 3

    def test_score_never_goes_negative(self) -> None:
        result = score_field(
            self.signals(
                value="not-a-number",
                grounded=False,
                errors=[ValidationError("f", "m", "error"), ValidationError("f", "m", "warning")],
                vendor_correction_count=5,
                document_unreadable=True,
            )
        )
        assert result.score == 0.0

    def test_vendor_history_below_threshold_does_nothing(self) -> None:
        assert score_field(self.signals(vendor_correction_count=1)).score == 1.0

    def test_vendor_history_alone_routes_a_repeat_offender_to_review(self) -> None:
        """Vendor memory has to be able to flag on its own signal. If the
        penalty only landed *on* the threshold it would never fire without
        help, and the feature would be decorative."""
        result = score_field(self.signals(vendor_correction_count=2))
        assert result.score < THRESHOLD
        assert result.needs_review is True
        assert "corrected 2 times" in " ".join(result.reasons)

    def test_bad_format_penalty(self) -> None:
        result = score_field(self.signals(value="not a number"))
        assert result.score < 1.0
        assert "does not read as a currency" in " ".join(result.reasons)

    # ── the absent-value cases, which the eval checkpoint corrected ─────────

    def test_missing_required_field_is_flagged(self) -> None:
        result = score_field(self.signals(value=None, required=True))
        assert result.score == 0.0
        assert result.needs_review is True

    def test_absent_optional_field_is_a_correct_answer(self) -> None:
        """The prompt instructs the model to return null for anything not on the
        page. Flagging that would put an empty Discount row in front of a
        reviewer on every invoice."""
        result = score_field(self.signals(value=None, required=False))
        assert result.score == 1.0
        assert result.needs_review is False
        assert result.reasons == ["Not stated on this document."]

    def test_absent_optional_field_with_an_objection_is_flagged(self) -> None:
        result = score_field(
            self.signals(
                value=None,
                required=False,
                errors=[ValidationError("vendor_tax_id", "label is on the page", "warning")],
            )
        )
        assert result.needs_review is True
        assert result.score < THRESHOLD

    def test_blank_string_counts_as_absent(self) -> None:
        assert score_field(self.signals(value="   ", required=False)).needs_review is False


class TestLineItemScoring:
    def test_clean_row(self) -> None:
        result = score_line_item(
            has_values=True, grounded=True, grounding_method="exact", errors=[]
        )
        assert result.needs_review is False

    def test_blank_row_always_needs_review(self) -> None:
        """A row with no readable cells is never a correct answer."""
        result = score_line_item(
            has_values=False, grounded=False, grounding_method="none", errors=[]
        )
        assert result.needs_review is True

    def test_arithmetic_error_flags_the_row(self) -> None:
        result = score_line_item(
            has_values=True,
            grounded=True,
            grounding_method="exact",
            errors=[ValidationError("line_item.0", "does not multiply", "error")],
        )
        assert result.needs_review is True


class TestFormatMatching:
    @pytest.mark.parametrize(
        ("value", "data_type", "expected"),
        [
            ("1,234.56", "currency", True),
            ("abc", "currency", False),
            ("2026-03-14", "date", True),
            ("not a date", "date", False),
            ("anything", "string", True),
            ("", "string", False),
            (None, "currency", False),
        ],
    )
    def test_matches(self, value: str | None, data_type: str, expected: bool) -> None:
        assert matches_expected_format(value, data_type) is expected
