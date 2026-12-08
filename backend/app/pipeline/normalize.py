"""Turning what the model transcribed into what the rules can compute on.

The prompt forbids the model from reformatting anything — it returns the
document's own characters. All interpretation happens here, in deterministic
code, where it can be tested exhaustively and where an ambiguous input can say
so rather than guessing silently.

The pivotal case is ``12/03/2026``. That is either 12 March or 3 December
depending on where the invoice was written, and nothing in the document says
which. This module returns the more probable reading *and* an ``ambiguous``
flag; the confidence stage spends that flag, so a genuinely ambiguous date ends
up in front of a human instead of quietly entering the ledger.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

# ── Currency ────────────────────────────────────────────────────────────────

CURRENCY_SYMBOLS: dict[str, str] = {
    "৳": "BDT",
    "$": "USD",
    "€": "EUR",
    "£": "GBP",
    "¥": "JPY",
    "₹": "INR",
    "₩": "KRW",
    "₽": "RUB",
    "₺": "TRY",
    "₦": "NGN",
    "₱": "PHP",
    "₫": "VND",
    "฿": "THB",
    "₪": "ILS",
    "R$": "BRL",
    "kr": "SEK",
    "zł": "PLN",
    "Rp": "IDR",
    "RM": "MYR",
    "S$": "SGD",
    "HK$": "HKD",
    "A$": "AUD",
    "C$": "CAD",
    "CHF": "CHF",
    "Tk": "BDT",
}

ISO_CURRENCIES: frozenset[str] = frozenset(
    [
        "AED",
        "AUD",
        "BDT",
        "BRL",
        "CAD",
        "CHF",
        "CNY",
        "CZK",
        "DKK",
        "EGP",
        "EUR",
        "GBP",
        "HKD",
        "HUF",
        "IDR",
        "ILS",
        "INR",
        "JPY",
        "KES",
        "KRW",
        "LKR",
        "MAD",
        "MXN",
        "MYR",
        "NGN",
        "NOK",
        "NPR",
        "NZD",
        "PHP",
        "PKR",
        "PLN",
        "QAR",
        "RON",
        "RUB",
        "SAR",
        "SEK",
        "SGD",
        "THB",
        "TRY",
        "TWD",
        "UAH",
        "USD",
        "VND",
        "ZAR",
    ]
)

_SYMBOL_CHARS = "".join(c for c in CURRENCY_SYMBOLS if len(c) == 1)


def normalize_currency(raw: str | None) -> str | None:
    """Return an ISO-4217 code, or ``None`` if the input names no currency.

    ``$`` maps to USD. That is a real assumption — CAD, AUD, SGD and others all
    use it — and it is why ``currency`` is a reviewed field rather than a
    silently-trusted one.
    """
    if not raw:
        return None
    text = str(raw).strip()
    if not text:
        return None

    upper = re.sub(r"[^A-Z]", "", text.upper())
    if upper in ISO_CURRENCIES:
        return upper

    # Longest symbol first, so "R$" is not read as "$" and "HK$" not as "K$".
    for symbol in sorted(CURRENCY_SYMBOLS, key=len, reverse=True):
        if symbol in text or symbol.upper() in text.upper():
            return CURRENCY_SYMBOLS[symbol]

    for token in re.findall(r"[A-Za-z]{3}", text):
        if token.upper() in ISO_CURRENCIES:
            return token.upper()
    return None


def currency_symbol(code: str | None) -> str:
    if not code:
        return ""
    for symbol, iso in CURRENCY_SYMBOLS.items():
        if iso == code and len(symbol) <= 2:
            return symbol
    return code


# ── Numbers ─────────────────────────────────────────────────────────────────

_NUMERIC_NOISE = re.compile(rf"[\s  {re.escape(_SYMBOL_CHARS)}]")
_TRAILING_CODE = re.compile(r"\b[A-Za-z]{2,4}\b")


@dataclass(frozen=True, slots=True)
class ParsedNumber:
    value: Decimal | None
    ambiguous: bool = False
    negative: bool = False


def parse_number(raw: str | Decimal | int | float | None) -> ParsedNumber:
    """Parse a figure written in any of the conventions invoices actually use.

    Handles ``1,234.56``, ``1.234,56``, ``1 234,56``, ``1,23,456.78`` (Indian
    grouping), ``(1,234.56)`` and ``1234.56-`` for negatives, and figures with a
    currency symbol or code attached.

    The separator rule: when both ``.`` and ``,`` appear, the rightmost is the
    decimal point. When only one appears, three trailing digits mean it grouped
    thousands, anything else means it was a decimal point — ``1,234`` is one
    thousand two hundred and thirty four, and ``1,23`` is one and twenty-three
    hundredths.
    """
    if raw is None:
        return ParsedNumber(None)
    if isinstance(raw, Decimal):
        return ParsedNumber(raw, negative=raw < 0)
    if isinstance(raw, (int, float)):
        return ParsedNumber(Decimal(str(raw)), negative=raw < 0)

    text = unicodedata.normalize("NFKC", str(raw)).strip()
    if not text:
        return ParsedNumber(None)

    negative = False
    if text.startswith("(") and text.endswith(")"):
        negative = True
        text = text[1:-1]
    if text.endswith("-"):
        negative = True
        text = text[:-1]
    if text.startswith("-"):
        negative = True
        text = text[1:]
    if text.startswith("+"):
        text = text[1:]

    text = _TRAILING_CODE.sub("", text)
    text = _NUMERIC_NOISE.sub("", text)
    text = re.sub(r"[^\d.,'’]", "", text)
    text = text.replace("'", "").replace("’", "")  # Swiss grouping

    if not text or not any(c.isdigit() for c in text):
        return ParsedNumber(None)

    has_dot, has_comma = "." in text, "," in text
    ambiguous = False

    if has_dot and has_comma:
        decimal_sep = "." if text.rfind(".") > text.rfind(",") else ","
        thousands_sep = "," if decimal_sep == "." else "."
        text = text.replace(thousands_sep, "").replace(decimal_sep, ".")
    elif has_dot or has_comma:
        sep = "." if has_dot else ","
        parts = text.split(sep)
        tail = parts[-1]
        if len(parts) > 2:
            # Repeated separator can only be grouping: 1.234.567
            text = text.replace(sep, "")
        elif len(tail) == 3 and parts[0] and not parts[0].startswith("0"):
            # 1,234 / 1.234 — grouping by the common reading, but a figure like
            # "1.234" genuinely is 1.234 in some locales, so say it is ambiguous.
            #
            # The leading-zero guard matters: a thousands group never begins
            # with 0, so "0.125" is unambiguously an eighth and not 125.
            text = text.replace(sep, "")
            ambiguous = True
        else:
            text = text.replace(sep, ".")

    try:
        value = Decimal(text)
    except InvalidOperation:
        return ParsedNumber(None)

    if negative:
        value = -value
    return ParsedNumber(value, ambiguous=ambiguous, negative=negative)


def normalize_amount(raw: str | Decimal | int | float | None) -> Decimal | None:
    """A monetary figure as a Decimal, quantised to 2dp.

    Decimal throughout, never float — ``0.1 + 0.2`` costing a reconciliation
    check its correctness is not a hypothetical in accounting software.
    """
    parsed = parse_number(raw)
    if parsed.value is None:
        return None
    return parsed.value.quantize(Decimal("0.01"))


def normalize_quantity(raw: str | Decimal | int | float | None) -> Decimal | None:
    """Quantities keep up to 4dp — hours, weights and unit fractions are real."""
    parsed = parse_number(raw)
    if parsed.value is None:
        return None
    return parsed.value.normalize()


def format_amount(value: Decimal | None, currency: str | None = None) -> str:
    if value is None:
        return ""
    symbol = currency_symbol(currency)
    formatted = f"{value:,.2f}"
    if not symbol:
        return formatted
    if symbol.isalpha():
        return f"{symbol} {formatted}"
    return f"{symbol}{formatted}"


# ── Dates ───────────────────────────────────────────────────────────────────

_MONTHS: dict[str, int] = {}
for _i, _names in enumerate(
    [
        ("jan", "january"),
        ("feb", "february"),
        ("mar", "march"),
        ("apr", "april"),
        ("may",),
        ("jun", "june"),
        ("jul", "july"),
        ("aug", "august"),
        ("sep", "sept", "september"),
        ("oct", "october"),
        ("nov", "november"),
        ("dec", "december"),
    ],
    start=1,
):
    for _n in _names:
        _MONTHS[_n] = _i

_NUMERIC_DATE = re.compile(r"^(\d{1,4})[-/.](\d{1,2})[-/.](\d{1,4})$")
_TEXT_DAY_FIRST = re.compile(r"^(\d{1,2})\s*[-\s/]\s*([A-Za-z]{3,9})\.?\s*[-,\s]\s*(\d{2,4})$")
_TEXT_MONTH_FIRST = re.compile(
    r"^([A-Za-z]{3,9})\.?\s*[-\s]\s*(\d{1,2})(?:st|nd|rd|th)?\s*[-,\s]\s*(\d{2,4})$"
)
_COMPACT = re.compile(r"^(\d{4})(\d{2})(\d{2})$")


@dataclass(frozen=True, slots=True)
class ParsedDate:
    value: date | None
    ambiguous: bool = False
    reason: str = ""


def _expand_year(year: int) -> int:
    if year >= 100:
        return year
    # Two-digit years on invoices are recent, not 1970s.
    return 2000 + year if year <= 79 else 1900 + year


def _safe_date(y: int, m: int, d: int) -> date | None:
    try:
        return date(y, m, d)
    except ValueError:
        return None


def parse_date(raw: str | date | datetime | None) -> ParsedDate:
    """Parse a date, and say when the reading was a coin-flip.

    ``12/03/2026`` matches both DD/MM and MM/DD. This returns the day-first
    reading — the majority convention outside the United States, and the one
    matching this product's document set — with ``ambiguous=True``. The
    confidence stage penalises that flag, so the reviewer decides rather than
    the parser.
    """
    if raw is None:
        return ParsedDate(None)
    if isinstance(raw, datetime):
        return ParsedDate(raw.date())
    if isinstance(raw, date):
        return ParsedDate(raw)

    text = unicodedata.normalize("NFKC", str(raw)).strip()
    text = re.sub(r"^(?:date[d]?|issued|due|on)\s*[:\-]?\s*", "", text, flags=re.I).strip()
    text = re.sub(r"\s+", " ", text).strip(" ,.")
    if not text:
        return ParsedDate(None)

    if m := _COMPACT.match(text):
        y, mo, d = (int(g) for g in m.groups())
        return ParsedDate(_safe_date(y, mo, d))

    if m := _TEXT_DAY_FIRST.match(text):
        day, month_name, year = m.group(1), m.group(2).lower().rstrip("."), m.group(3)
        if (mo := _MONTHS.get(month_name)) is None:
            return ParsedDate(None)
        return ParsedDate(_safe_date(_expand_year(int(year)), mo, int(day)))

    if m := _TEXT_MONTH_FIRST.match(text):
        month_name, day, year = m.group(1).lower().rstrip("."), m.group(2), m.group(3)
        if (mo := _MONTHS.get(month_name)) is None:
            return ParsedDate(None)
        return ParsedDate(_safe_date(_expand_year(int(year)), mo, int(day)))

    if m := _NUMERIC_DATE.match(text):
        a, b, c = (int(g) for g in m.groups())

        # Four-digit leading group is unambiguously ISO.
        if len(m.group(1)) == 4:
            return ParsedDate(_safe_date(a, b, c))

        year = _expand_year(c)
        day_first = _safe_date(year, b, a)
        month_first = _safe_date(year, a, b)

        if day_first and not month_first:
            return ParsedDate(day_first)
        if month_first and not day_first:
            return ParsedDate(month_first)
        if day_first and month_first:
            if a == b:
                return ParsedDate(day_first)  # 03/03 reads the same either way
            return ParsedDate(
                day_first,
                ambiguous=True,
                reason=(
                    f"{text} could be {day_first.isoformat()} or {month_first.isoformat()} "
                    "depending on the date convention"
                ),
            )
        return ParsedDate(None)

    return ParsedDate(None)


def normalize_date(raw: str | date | datetime | None) -> date | None:
    return parse_date(raw).value


def format_date(value: date | None) -> str:
    return value.isoformat() if value else ""


# ── Text ────────────────────────────────────────────────────────────────────

_WS = re.compile(r"\s+")
_PUNCT = re.compile(r"[^\w\s]", re.UNICODE)
# Legal forms only. Words like "Trading", "Group" or "Holdings" are part of a
# supplier's actual name — stripping them would collapse "Kaneko Trading" and
# "Kaneko Shipping" onto one vendor record and merge two histories.
_COMPANY_SUFFIXES = re.compile(
    r"\b(?:co|inc|ltd|llc|llp|plc|gmbh|bv|nv|sa|ag|srl|pte|pty|kk|oy|corp|"
    r"corporation|company|limited|incorporated)\b\.?",
    re.I,
)


def normalize_ws(text: str | None) -> str:
    if not text:
        return ""
    return _WS.sub(" ", unicodedata.normalize("NFKC", str(text))).strip()


def normalize_vendor_name(name: str | None) -> str:
    """Lowercased, punctuation-stripped, legal suffixes removed.

    "Kaneko Trading Co., Ltd." and "KANEKO TRADING" collapse to the same key, so
    a supplier's history follows them across however their name was typed that
    day.
    """
    if not name:
        return ""
    text = unicodedata.normalize("NFKC", str(name)).lower()
    text = _COMPANY_SUFFIXES.sub(" ", text)
    text = _PUNCT.sub(" ", text)
    return _WS.sub(" ", text).strip()


def normalize_invoice_number(value: str | None) -> str:
    """Case-folded and stripped of separators, for duplicate matching only. The
    displayed value always stays as it appeared on the document."""
    if not value:
        return ""
    return re.sub(r"[^A-Za-z0-9]", "", str(value)).upper()


def normalize_field_value(value: str | None, data_type: str) -> str | None:
    """Dispatch to the right normaliser for a field's declared type."""
    if value is None or str(value).strip() == "":
        return None
    if data_type == "currency":
        amount = normalize_amount(value)
        return str(amount) if amount is not None else None
    if data_type == "number":
        number = normalize_quantity(value)
        return str(number) if number is not None else None
    if data_type == "date":
        parsed = parse_date(value)
        return parsed.value.isoformat() if parsed.value else None
    return normalize_ws(value)
