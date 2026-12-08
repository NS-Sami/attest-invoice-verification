"""Stage 4 — locate each extracted value's source snippet in the document.

This is the closest thing to a hallucination detector available without model
logprobs, and it is the reason the extraction prompt insists on verbatim
snippets. A model asked for a number will nearly always produce a plausible one;
a model asked to also quote the text it read that number from has to produce
something that either is or is not on the page. Checking that claim is cheap,
deterministic, and catches the failure mode that matters: a confident,
well-formatted, entirely invented figure.

Two passes. Exact match against a whitespace-squashed index catches the common
case, including tokenisation differences — the text layer may hold ``4,`` and
``820.00`` as separate words where the model wrote ``4,820.00``. Fuzzy match
then covers OCR noise, where an ``0``/``O`` or ``1``/``l`` confusion should not
condemn an otherwise correct value.

A snippet that survives neither is not proof of fabrication — the text layer may
simply be poor — so the result is a confidence penalty, not a rejection.
"""

from __future__ import annotations

import unicodedata
from bisect import bisect_right
from dataclasses import dataclass
from typing import Literal

from rapidfuzz import fuzz, process

from app.config import settings
from app.pipeline.types import BBox, TextSpan

Method = Literal["exact", "fuzzy", "none"]

# A one- or two-character snippet matches something almost everywhere on a page;
# "locating" it would be noise dressed as evidence.
MIN_SNIPPET_CHARS = 3
# Cap how far a fuzzy window may differ in length from the snippet's own token
# count, so a 3-word snippet cannot "match" half a page.
WINDOW_SLACK = 3
MAX_WINDOW_TOKENS = 60


@dataclass(frozen=True, slots=True)
class GroundingResult:
    grounded: bool
    bbox: BBox | None
    score: float = 0.0
    method: Method = "none"
    matched_text: str = ""


NOT_FOUND = GroundingResult(grounded=False, bbox=None)


def normalize_ws(text: str | None) -> str:
    if not text:
        return ""
    return " ".join(unicodedata.normalize("NFKC", str(text)).split())


def _squash(text: str) -> str:
    """Casefolded with every space removed.

    Comparing on this form means the match does not care whether the text layer
    split a figure across tokens or the model joined two cells with a space.
    """
    return "".join(unicodedata.normalize("NFKC", str(text)).split()).casefold()


def union_bbox(spans: list[TextSpan]) -> BBox | None:
    """The smallest box containing every matched span.

    Restricted to the first page any span lands on: a snippet that appears to
    straddle a page break is a matching artefact, and a box spanning two pages
    cannot be drawn on either.
    """
    if not spans:
        return None
    page = spans[0].page
    on_page = [s for s in spans if s.page == page]
    x0 = min(s.x0 for s in on_page)
    y0 = min(s.y0 for s in on_page)
    x1 = max(s.x1 for s in on_page)
    y1 = max(s.y1 for s in on_page)
    return BBox(page=page, x=x0, y=y0, w=max(0.0, x1 - x0), h=max(0.0, y1 - y0))


class _PageIndex:
    """Per-page structures built once and reused for every field on the document.

    ``squashed`` is the page's whole text with spaces removed; ``starts`` records
    where each span begins inside it, so a character offset from ``str.find``
    maps back to the spans that produced it.
    """

    __slots__ = ("page", "spans", "squashed", "starts", "words")

    def __init__(self, page: int, spans: list[TextSpan]) -> None:
        self.page = page
        self.spans = spans
        self.words = [_squash(s.text) for s in spans]
        self.starts: list[int] = []
        cursor = 0
        for word in self.words:
            self.starts.append(cursor)
            cursor += len(word)
        self.squashed = "".join(self.words)

    def spans_covering(self, start: int, end: int) -> list[TextSpan]:
        """Every span whose squashed characters overlap ``[start, end)``."""
        first = max(0, bisect_right(self.starts, start) - 1)
        matched: list[TextSpan] = []
        for i in range(first, len(self.spans)):
            span_start = self.starts[i]
            span_end = span_start + len(self.words[i])
            if span_start >= end:
                break
            if span_end > start:
                matched.append(self.spans[i])
        return matched


class Grounder:
    """Indexes a document's text layer once, then answers many lookups.

    Built as an object rather than a function because a single invoice grounds
    fifteen fields plus every line-item row, and rebuilding the index each time
    would dominate the stage's runtime.
    """

    def __init__(self, spans: list[TextSpan], *, fuzz_cutoff: int | None = None) -> None:
        self.spans = spans
        self.cutoff = fuzz_cutoff if fuzz_cutoff is not None else settings.GROUNDING_FUZZ_CUTOFF
        pages: dict[int, list[TextSpan]] = {}
        for span in spans:
            pages.setdefault(span.page, []).append(span)
        self.pages = [_PageIndex(page, pages[page]) for page in sorted(pages)]

    # ── exact ───────────────────────────────────────────────────────────────

    def _exact(self, needle: str) -> GroundingResult | None:
        for index in self.pages:
            position = index.squashed.find(needle)
            if position == -1:
                continue
            matched = index.spans_covering(position, position + len(needle))
            bbox = union_bbox(matched)
            if bbox is None:
                continue
            return GroundingResult(
                grounded=True,
                bbox=bbox,
                score=100.0,
                method="exact",
                matched_text=" ".join(s.text for s in matched),
            )
        return None

    # ── fuzzy ───────────────────────────────────────────────────────────────

    def _windows(self, token_count: int) -> tuple[list[str], list[tuple[_PageIndex, int, int]]]:
        low = max(1, token_count - WINDOW_SLACK)
        high = min(MAX_WINDOW_TOKENS, token_count + WINDOW_SLACK)

        candidates: list[str] = []
        locations: list[tuple[_PageIndex, int, int]] = []
        for index in self.pages:
            total = len(index.spans)
            for size in range(low, high + 1):
                if size > total:
                    break
                for start in range(0, total - size + 1):
                    end = start + size
                    candidates.append(" ".join(s.text for s in index.spans[start:end]).casefold())
                    locations.append((index, start, end))
        return candidates, locations

    def _fuzzy(self, snippet: str) -> GroundingResult | None:
        token_count = len(snippet.split())
        candidates, locations = self._windows(token_count)
        if not candidates:
            return None

        match = process.extractOne(
            snippet.casefold(),
            candidates,
            scorer=fuzz.ratio,
            score_cutoff=self.cutoff,
        )
        if match is None:
            return None

        _, score, position = match
        index, start, end = locations[position]
        matched = index.spans[start:end]
        bbox = union_bbox(matched)
        if bbox is None:
            return None
        return GroundingResult(
            grounded=True,
            bbox=bbox,
            score=float(score),
            method="fuzzy",
            matched_text=" ".join(s.text for s in matched),
        )

    # ── public ──────────────────────────────────────────────────────────────

    def locate(self, snippet: str | None) -> GroundingResult:
        normalized = normalize_ws(snippet)
        if len(normalized) < MIN_SNIPPET_CHARS or not self.pages:
            return NOT_FOUND

        if exact := self._exact(_squash(normalized)):
            return exact
        if fuzzy := self._fuzzy(normalized):
            return fuzzy
        return NOT_FOUND

    def locate_any(self, *snippets: str | None) -> GroundingResult:
        """Try several snippets and keep the best.

        Used for line items, where the row's own snippet may be absent but the
        cell values are still individually locatable.
        """
        best = NOT_FOUND
        for snippet in snippets:
            result = self.locate(snippet)
            if result.grounded and result.score > best.score:
                best = result
                if result.method == "exact":
                    break
        return best


def ground(snippet: str, spans: list[TextSpan]) -> tuple[bool, BBox | None]:
    """Single-shot convenience wrapper matching the spec's signature."""
    result = Grounder(spans).locate(snippet)
    return result.grounded, result.bbox
