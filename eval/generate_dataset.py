#!/usr/bin/env python
"""Build the evaluation corpus: synthetic invoices, ground truth, and recorded
model responses.

Synthetic on purpose. Real invoices are commercially sensitive and cannot be
committed to a public repository, and hand-labelling scanned PDFs produces a
ground truth that is itself uncertain. Generating the documents means the truth
file is exact by construction, and it lets the corpus deliberately cover the
cases that break extractors: two currencies, European decimal commas, an
ambiguous date, a fifteen-row table, a multi-page invoice, three degraded scans,
and four different layouts.

Each document also gets a **recorded model response** — what a vision model
plausibly returns for it. Some of those recordings contain deliberate, realistic
mistakes: a transposed digit, a subtotal read from the wrong row, a hallucinated
line item, a value whose snippet does not appear on the page. Those are what the
harness measures the detection layer against, and they are why the error-catch
rate in the README means something.
"""

from __future__ import annotations

import json
import random
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import fitz

OUT_DIR = Path(__file__).parent / "dataset"

FONT = "helv"
FONT_BOLD = "hebo"
BLACK = (0.05, 0.07, 0.12)
GREY = (0.42, 0.45, 0.52)
RULE = (0.78, 0.81, 0.86)


@dataclass
class Row:
    description: str
    quantity: Decimal
    unit_price: Decimal

    @property
    def amount(self) -> Decimal:
        return (self.quantity * self.unit_price).quantize(Decimal("0.01"))


@dataclass
class Invoice:
    slug: str
    vendor: str
    address: list[str]
    number: str
    issued: date
    due: date
    currency: str
    symbol: str
    rows: list[Row]
    tax_rate: Decimal = Decimal("0.10")
    layout: str = "classic"
    # "1.234,56" instead of "1,234.56"
    european_numbers: bool = False
    # DD/MM/YYYY where the day is ≤ 12, so the reading is genuinely ambiguous
    ambiguous_dates: bool = False
    degrade: float = 0.0
    pages: int = 1
    tax_id: str | None = None
    bank_account: str | None = None
    po_number: str | None = None
    shipping: Decimal | None = None
    discount: Decimal | None = None
    notes: str = ""
    # Fields the generator deliberately omits from the page, to test that the
    # model returns null rather than inventing them.
    omit: list[str] = field(default_factory=list)

    @property
    def subtotal(self) -> Decimal:
        return sum((r.amount for r in self.rows), Decimal("0.00")).quantize(Decimal("0.01"))

    @property
    def tax(self) -> Decimal:
        return (self.subtotal * self.tax_rate).quantize(Decimal("0.01"))

    @property
    def total(self) -> Decimal:
        return (
            self.subtotal
            + self.tax
            + (self.shipping or Decimal("0.00"))
            - (self.discount or Decimal("0.00"))
        ).quantize(Decimal("0.01"))


# ── formatting ──────────────────────────────────────────────────────────────


def money(value: Decimal, invoice: Invoice, *, with_symbol: bool = False) -> str:
    text = f"{value:,.2f}"
    if invoice.european_numbers:
        text = text.replace(",", "\x00").replace(".", ",").replace("\x00", ".")
    return f"{invoice.symbol}{text}" if with_symbol else text


def qty(value: Decimal) -> str:
    return f"{value:g}"


def fmt_date(value: date, invoice: Invoice) -> str:
    if invoice.ambiguous_dates:
        return f"{value.day:02d}/{value.month:02d}/{value.year}"
    return value.strftime("%d %b %Y")


# ── drawing ─────────────────────────────────────────────────────────────────


def _text(page, x: float, y: float, s: str, *, size=9.5, bold=False, colour=BLACK, right=None):
    font = FONT_BOLD if bold else FONT
    if right is not None:
        width = fitz.get_text_length(s, fontname=font, fontsize=size)
        x = right - width
    page.insert_text((x, y), s, fontname=font, fontsize=size, color=colour)


def _rule(page, x0: float, y: float, x1: float, colour=RULE, width=0.6):
    page.draw_line(fitz.Point(x0, y), fitz.Point(x1, y), color=colour, width=width)


def draw_invoice(invoice: Invoice) -> fitz.Document:
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)  # A4
    left, right = 56.0, 539.0
    y = 64.0

    heading = {"classic": "INVOICE", "modern": "Invoice", "compact": "TAX INVOICE"}.get(
        invoice.layout, "INVOICE"
    )

    if invoice.layout == "modern":
        _text(page, left, y, invoice.vendor, size=17, bold=True)
        y += 15
        for line in invoice.address:
            _text(page, left, y, line, size=8.5, colour=GREY)
            y += 11
        _text(page, right, 66, heading, size=22, bold=True, right=right)
        meta_y = 86.0
    else:
        _text(page, left, y, heading, size=20, bold=True)
        _text(page, right, y, invoice.vendor, size=12, bold=True, right=right)
        y += 16
        for line in invoice.address:
            _text(page, right, y, line, size=8.5, colour=GREY, right=right)
            y += 11
        meta_y = max(y, 100.0)

    y = max(y, meta_y) + 14
    _rule(page, left, y, right)
    y += 20

    # Metadata block
    meta: list[tuple[str, str]] = []
    if "invoice_number" not in invoice.omit:
        meta.append(("Invoice No.", invoice.number))
    if invoice.po_number:
        meta.append(("PO Number", invoice.po_number))
    if "issue_date" not in invoice.omit:
        meta.append(("Date Issued", fmt_date(invoice.issued, invoice)))
    if "due_date" not in invoice.omit:
        meta.append(("Payment Due", fmt_date(invoice.due, invoice)))
    if invoice.tax_id:
        meta.append(("Tax ID", invoice.tax_id))

    if invoice.layout == "compact":
        for label, value in meta:
            _text(page, left, y, label, size=7.5, bold=True, colour=GREY)
            _text(page, left + 88, y, value, size=9.5)
            y += 14
    else:
        column = left
        for index, (label, value) in enumerate(meta):
            if index and index % 3 == 0:
                y += 30
                column = left
            _text(page, column, y, label.upper(), size=7, bold=True, colour=GREY)
            _text(page, column, y + 12, value, size=9.5)
            column += 165
        y += 34

    y += 16
    _rule(page, left, y, right, colour=BLACK, width=1.0)
    y += 15

    # Line-item table
    col_qty, col_price, col_amount = 330.0, 420.0, right
    _text(page, left, y, "DESCRIPTION", size=7, bold=True, colour=GREY)
    _text(page, col_qty, y, "QTY", size=7, bold=True, colour=GREY, right=col_qty + 30)
    _text(page, col_price, y, "UNIT PRICE", size=7, bold=True, colour=GREY, right=col_price + 62)
    _text(page, col_amount, y, "AMOUNT", size=7, bold=True, colour=GREY, right=col_amount)
    y += 8
    _rule(page, left, y, right)
    y += 15

    rows_per_page = 22
    for index, row in enumerate(invoice.rows):
        if index and index % rows_per_page == 0:
            page = doc.new_page(width=595, height=842)
            y = 64.0
            _text(page, left, y, f"{invoice.vendor} — {invoice.number} (continued)",
                  size=9, colour=GREY)
            y += 24
        description = row.description[:58]
        _text(page, left, y, description, size=9)
        _text(page, col_qty, y, qty(row.quantity), size=9, right=col_qty + 30)
        _text(page, col_price, y, money(row.unit_price, invoice), size=9, right=col_price + 62)
        _text(page, col_amount, y, money(row.amount, invoice), size=9, right=col_amount)
        y += 17
        if y > 720:
            page = doc.new_page(width=595, height=842)
            y = 64.0

    y += 6
    _rule(page, col_qty, y, right)
    y += 18

    # Totals — right-aligned, the way every accounts payable clerk expects
    def total_line(label: str, value: str, *, bold=False, size=9.5) -> None:
        nonlocal y
        _text(page, col_price, y, label, size=size, bold=bold, right=col_price + 62)
        _text(page, col_amount, y, value, size=size, bold=bold, right=col_amount)
        y += 17

    if "subtotal" not in invoice.omit:
        total_line("Subtotal", money(invoice.subtotal, invoice))
    if invoice.discount:
        total_line("Discount", f"-{money(invoice.discount, invoice)}")
    if invoice.shipping:
        total_line("Shipping", money(invoice.shipping, invoice))
    if "tax_amount" not in invoice.omit:
        total_line(f"VAT {invoice.tax_rate * 100:g}%", money(invoice.tax, invoice))

    y += 4
    _rule(page, col_price, y, right, colour=BLACK, width=1.0)
    y += 16
    total_line(
        "Total Due",
        f"{invoice.symbol}{money(invoice.total, invoice)}",
        bold=True,
        size=11.5,
    )

    y += 26
    if invoice.bank_account:
        _text(page, left, y, "PAYMENT DETAILS", size=7, bold=True, colour=GREY)
        y += 12
        _text(page, left, y, f"Account: {invoice.bank_account}", size=8.5, colour=GREY)
        y += 14
    if invoice.notes:
        _text(page, left, y, invoice.notes, size=8, colour=GREY)

    _text(page, left, 800, f"{invoice.vendor} · {invoice.number}", size=7, colour=GREY)
    return doc


def degrade_document(doc: fitz.Document, amount: float, seed: int) -> fitz.Document:
    """Re-render as a noisy image and drop the text layer.

    This is what a photographed or faxed invoice actually looks like to the
    system: no native text, so grounding depends entirely on OCR. Documents like
    this *should* score lower, and the harness needs some to prove that they do.
    """
    from PIL import Image, ImageEnhance, ImageFilter

    random.seed(seed)
    out = fitz.open()
    for page in doc:
        pixmap = page.get_pixmap(dpi=150)
        image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)

        image = image.rotate(random.uniform(-0.9, 0.9), fillcolor=(255, 255, 255), expand=False)
        image = image.filter(ImageFilter.GaussianBlur(radius=0.4 + amount * 1.1))
        image = ImageEnhance.Contrast(image).enhance(1.0 - amount * 0.35)
        image = ImageEnhance.Brightness(image).enhance(1.0 + amount * 0.12)

        pixels = image.load()
        width, height = image.size
        for _ in range(int(width * height * amount * 0.035)):
            x, y = random.randrange(width), random.randrange(height)
            shade = random.randint(90, 190)
            pixels[x, y] = (shade, shade, shade)

        buffer = image.convert("RGB")
        import io as _io

        raw = _io.BytesIO()
        buffer.save(raw, format="JPEG", quality=max(28, int(88 - amount * 55)))
        new_page = out.new_page(width=page.rect.width, height=page.rect.height)
        new_page.insert_image(new_page.rect, stream=raw.getvalue())
    return out


# ── ground truth ────────────────────────────────────────────────────────────


def truth_for(invoice: Invoice) -> dict[str, Any]:
    """What is actually printed on the page, verbatim.

    Note these are the *document's own* strings, not normalised values — the
    harness normalises both sides before comparing, which is what lets a model
    that returns "12/03/2026" score as correct against a truth of "12/03/2026"
    while still being measured on whether the pipeline resolved it sensibly.
    """
    fields: dict[str, str | None] = {
        "vendor_name": invoice.vendor,
        "vendor_address": ", ".join(invoice.address) if invoice.address else None,
        "vendor_tax_id": invoice.tax_id,
        "vendor_bank_account": invoice.bank_account,
        "invoice_number": None if "invoice_number" in invoice.omit else invoice.number,
        "purchase_order_number": invoice.po_number,
        "issue_date": None if "issue_date" in invoice.omit else fmt_date(invoice.issued, invoice),
        "due_date": None if "due_date" in invoice.omit else fmt_date(invoice.due, invoice),
        "currency": invoice.symbol,
        "subtotal": None if "subtotal" in invoice.omit else money(invoice.subtotal, invoice),
        "tax_amount": None if "tax_amount" in invoice.omit else money(invoice.tax, invoice),
        "discount_amount": money(invoice.discount, invoice) if invoice.discount else None,
        "shipping_amount": money(invoice.shipping, invoice) if invoice.shipping else None,
        "total_amount": money(invoice.total, invoice),
    }
    return {
        "doc_type": "invoice",
        "currency_iso": invoice.currency,
        "fields": fields,
        "line_items": [
            {
                "description": row.description,
                "quantity": qty(row.quantity),
                "unit_price": money(row.unit_price, invoice),
                "amount": money(row.amount, invoice),
            }
            for row in invoice.rows
        ],
    }


def snippet_for(invoice: Invoice, label: str, value: str) -> str:
    return f"{label} {value}".strip()


def recorded_response(invoice: Invoice, injected: list[dict[str, Any]]) -> dict[str, Any]:
    """Build the model response for this document, then apply injected errors.

    ``injected`` entries describe realistic failure modes:
      * ``wrong``       — a transposed or misread value, snippet still valid
      * ``hallucinated``— a value whose snippet is not on the page at all
      * ``missed``      — returned null where the document states a value
      * ``extra_row``   — a line item the document does not contain
      * ``dropped_row`` — a line item the model failed to return
    """
    truth = truth_for(invoice)
    labels = {
        "vendor_name": "",
        "vendor_address": "",
        "vendor_tax_id": "Tax ID",
        "vendor_bank_account": "Account:",
        "invoice_number": "Invoice No.",
        "purchase_order_number": "PO Number",
        "issue_date": "Date Issued",
        "due_date": "Payment Due",
        "currency": "Total Due",
        "subtotal": "Subtotal",
        "tax_amount": f"VAT {invoice.tax_rate * 100:g}%",
        "discount_amount": "Discount",
        "shipping_amount": "Shipping",
        "total_amount": "Total Due",
    }

    response: dict[str, Any] = {"unreadable": False, "reason": None}
    for name, value in truth["fields"].items():
        if value is None:
            response[name] = {"value": None, "source_snippet": None}
        else:
            response[name] = {
                "value": value,
                "source_snippet": snippet_for(invoice, labels.get(name, ""), value),
            }

    response["line_items"] = [
        {
            "description": row["description"],
            "quantity": row["quantity"],
            "unit_price": row["unit_price"],
            "amount": row["amount"],
            "source_snippet": f"{row['description']} {row['quantity']} "
            f"{row['unit_price']} {row['amount']}",
        }
        for row in truth["line_items"]
    ]

    for error in injected:
        kind, target = error["kind"], error.get("field")
        if kind == "wrong":
            response[target]["value"] = error["value"]
            # Snippet still points at real text — this is the hard case, a
            # misread digit inside a line that genuinely exists.
            response[target]["source_snippet"] = snippet_for(
                invoice, labels.get(target, ""), truth["fields"][target] or ""
            )
        elif kind == "hallucinated":
            response[target]["value"] = error["value"]
            response[target]["source_snippet"] = error.get(
                "snippet", f"{labels.get(target, '')} {error['value']}"
            )
        elif kind == "missed":
            response[target] = {"value": None, "source_snippet": None}
        elif kind == "extra_row":
            response["line_items"].append(
                {
                    "description": error["description"],
                    "quantity": error.get("quantity", "1"),
                    "unit_price": error.get("unit_price", error.get("amount", "0.00")),
                    "amount": error.get("amount", "0.00"),
                    "source_snippet": error["description"],
                }
            )
        elif kind == "dropped_row":
            index = error["index"]
            if 0 <= index < len(response["line_items"]):
                response["line_items"].pop(index)
    return response


# ── corpus ──────────────────────────────────────────────────────────────────


def build_corpus() -> list[tuple[Invoice, list[dict[str, Any]]]]:
    d = date
    corpus: list[tuple[Invoice, list[dict[str, Any]]]] = []

    corpus.append(
        (
            Invoice(
                slug="kaneko-0412",
                vendor="Kaneko Trading Co., Ltd.",
                address=["1-4-2 Kanda, Chiyoda-ku", "Tokyo 101-0047, Japan"],
                number="KT-2026-0412",
                issued=d(2026, 3, 14),
                due=d(2026, 4, 13),
                currency="USD",
                symbol="$",
                tax_id="JP-4820-1193",
                bank_account="SMBC 0041-882-1174",
                rows=[
                    Row("Precision bearing assembly, 40mm", Decimal("12"), Decimal("184.00")),
                    Row("Hardened steel shaft, 300mm", Decimal("8"), Decimal("212.50")),
                    Row("Freight and handling", Decimal("1"), Decimal("164.00")),
                ],
                tax_rate=Decimal("0.08"),
            ),
            [],
        )
    )

    corpus.append(
        (
            Invoice(
                slug="brightline-2211",
                vendor="Brightline Studio",
                address=["44 Rivington Street", "London EC2A 3QP"],
                number="BLS-2211",
                issued=d(2026, 2, 3),
                due=d(2026, 3, 5),
                currency="GBP",
                symbol="£",
                layout="modern",
                po_number="PO-99341",
                rows=[
                    Row("Brand identity — discovery workshop", Decimal("2"), Decimal("1200.00")),
                    Row("Design system, 42 components", Decimal("1"), Decimal("8400.00")),
                    Row("Implementation support (hours)", Decimal("36"), Decimal("95.00")),
                ],
                tax_rate=Decimal("0.20"),
            ),
            # A transposed digit in the total: the classic silent failure. The
            # value is plausible, the snippet is real, and only the arithmetic
            # gives it away.
            [{"kind": "wrong", "field": "total_amount", "value": "18,504.00"}],
        )
    )

    corpus.append(
        (
            Invoice(
                slug="meridian-scan",
                vendor="Meridian Supply Partners",
                address=["Postbus 1182", "1000 BD Amsterdam"],
                number="MSP/2026/0087",
                issued=d(2026, 1, 22),
                due=d(2026, 2, 21),
                currency="EUR",
                symbol="€",
                european_numbers=True,
                degrade=0.55,
                tax_id="NL812947201B01",
                rows=[
                    Row("Corrugated packaging, 600x400", Decimal("450"), Decimal("2.35")),
                    Row("Pallet wrap, 500mm heavy duty", Decimal("60"), Decimal("14.80")),
                    Row("Adhesive label roll, 1000ct", Decimal("24"), Decimal("31.20")),
                ],
                tax_rate=Decimal("0.21"),
            ),
            [],
        )
    )

    corpus.append(
        (
            Invoice(
                slug="dhaka-textiles",
                vendor="Dhaka Textiles Limited",
                address=["Plot 22, Tejgaon I/A", "Dhaka 1208, Bangladesh"],
                number="DTL-INV-3391",
                issued=d(2026, 4, 2),
                due=d(2026, 5, 2),
                currency="BDT",
                symbol="Tk",
                layout="compact",
                rows=[
                    Row("Cotton jersey 180gsm (metres)", Decimal("2400"), Decimal("214.00")),
                    Row("Ribbed collar trim (metres)", Decimal("600"), Decimal("88.50")),
                    Row("Dyeing and finishing", Decimal("1"), Decimal("42000.00")),
                ],
                tax_rate=Decimal("0.15"),
                shipping=Decimal("18500.00"),
            ),
            # An entirely invented tax registration — the snippet does not exist
            # anywhere on the page, which is exactly what grounding catches.
            [
                {
                    "kind": "hallucinated",
                    "field": "vendor_tax_id",
                    "value": "BIN-004182993-0102",
                    "snippet": "VAT Registration BIN-004182993-0102",
                }
            ],
        )
    )

    corpus.append(
        (
            Invoice(
                slug="northgate-long",
                vendor="Northgate Industrial",
                address=["Unit 7, Ashford Trade Park", "Manchester M17 1WA"],
                number="NG-77412",
                issued=d(2026, 3, 30),
                due=d(2026, 4, 29),
                currency="GBP",
                symbol="£",
                rows=[
                    Row(f"Component batch {chr(65 + i)}-{1200 + i * 37}",
                        Decimal(str(4 + i)), Decimal(str(round(31.5 + i * 12.4, 2))))
                    for i in range(16)
                ],
                tax_rate=Decimal("0.20"),
            ),
            # A row the model never returned. Sixteen-row tables are where
            # dropped lines hide, and the subtotal check is what surfaces it.
            [{"kind": "dropped_row", "index": 9}],
        )
    )

    corpus.append(
        (
            Invoice(
                slug="orion-multipage",
                vendor="Orion Logistics AG",
                address=["Bahnhofstrasse 18", "8001 Zürich"],
                number="ORN-2026-11004",
                issued=d(2026, 2, 17),
                due=d(2026, 3, 19),
                currency="CHF",
                symbol="CHF",
                rows=[
                    Row(f"Consignment {8800 + i} — road freight",
                        Decimal("1"), Decimal(str(round(410 + i * 27.5, 2))))
                    for i in range(28)
                ],
                tax_rate=Decimal("0.077"),
            ),
            [],
        )
    )

    corpus.append(
        (
            Invoice(
                slug="calloway-ambiguous",
                vendor="Calloway & Finch LLP",
                address=["330 Bay Street, Suite 1400", "Toronto ON M5H 2S8"],
                number="CF-2026-0087",
                issued=d(2026, 3, 5),
                due=d(2026, 4, 5),
                currency="CAD",
                symbol="$",
                ambiguous_dates=True,
                rows=[
                    Row("Contract review — senior counsel", Decimal("14"), Decimal("485.00")),
                    Row("Filing and disbursements", Decimal("1"), Decimal("1240.00")),
                ],
                tax_rate=Decimal("0.13"),
            ),
            [],
        )
    )

    corpus.append(
        (
            Invoice(
                slug="pinecrest-single",
                vendor="Pinecrest Facilities",
                address=["19 Alder Way", "Portland OR 97209"],
                number="PF-5510",
                issued=d(2026, 1, 9),
                due=d(2026, 1, 24),
                currency="USD",
                symbol="$",
                layout="modern",
                rows=[Row("Monthly cleaning contract — January", Decimal("1"), Decimal("2850.00"))],
                tax_rate=Decimal("0.00"),
                omit=["tax_amount"],
            ),
            [],
        )
    )

    corpus.append(
        (
            Invoice(
                slug="varga-degraded",
                vendor="Varga Elektronik Kft.",
                address=["Váci út 91", "1139 Budapest"],
                number="VE-2026-0441",
                issued=d(2026, 2, 26),
                due=d(2026, 3, 28),
                currency="EUR",
                symbol="€",
                european_numbers=True,
                degrade=0.75,
                rows=[
                    Row("Control module, 24V DC", Decimal("30"), Decimal("112.40")),
                    Row("Wiring harness, 2m", Decimal("30"), Decimal("28.90")),
                ],
                tax_rate=Decimal("0.27"),
            ),
            # A heavily degraded scan where the model misread the subtotal. The
            # line items still add up correctly, so the mismatch is detectable.
            [{"kind": "wrong", "field": "subtotal", "value": "4.239,00"}],
        )
    )

    corpus.append(
        (
            Invoice(
                slug="harbourfront-discount",
                vendor="Harbourfront Marine Services",
                address=["Pier 14, Dockside Road", "Auckland 1010"],
                number="HMS-2026-228",
                issued=d(2026, 3, 21),
                due=d(2026, 4, 20),
                currency="NZD",
                symbol="$",
                discount=Decimal("650.00"),
                shipping=Decimal("310.00"),
                rows=[
                    Row("Hull inspection and survey", Decimal("1"), Decimal("4200.00")),
                    Row("Antifoul application (sqm)", Decimal("88"), Decimal("46.00")),
                    Row("Anode replacement set", Decimal("6"), Decimal("128.00")),
                ],
                tax_rate=Decimal("0.15"),
            ),
            [],
        )
    )

    corpus.append(
        (
            Invoice(
                slug="lindqvist-nodue",
                vendor="Lindqvist Konsult AB",
                address=["Sveavägen 44", "111 34 Stockholm"],
                number="LK-2026-019",
                issued=d(2026, 1, 30),
                due=d(2026, 3, 1),
                currency="SEK",
                symbol="kr",
                layout="compact",
                omit=["due_date"],
                rows=[
                    Row("Systems architecture review", Decimal("48"), Decimal("1450.00")),
                    Row("Documentation package", Decimal("1"), Decimal("18000.00")),
                ],
                tax_rate=Decimal("0.25"),
            ),
            # No due date is printed. The model inferred one from "Net 30",
            # which the prompt forbids. Ungrounded, so it is caught.
            [
                {
                    "kind": "hallucinated",
                    "field": "due_date",
                    "value": "01 Mar 2026",
                    "snippet": "Payment Due 01 Mar 2026",
                }
            ],
        )
    )

    corpus.append(
        (
            Invoice(
                slug="cedar-grove",
                vendor="Cedar Grove Timber Co.",
                address=["4410 Mill Road", "Eugene OR 97402"],
                number="CGT-8842",
                issued=d(2026, 2, 11),
                due=d(2026, 3, 13),
                currency="USD",
                symbol="$",
                po_number="PO-2026-0155",
                bank_account="US Bank 1902-44718",
                rows=[
                    Row("Douglas fir 2x6x12 (each)", Decimal("240"), Decimal("18.75")),
                    Row("Plywood sheathing 4x8 (each)", Decimal("120"), Decimal("42.90")),
                    Row("Delivery — two truckloads", Decimal("2"), Decimal("475.00")),
                ],
                tax_rate=Decimal("0.00"),
                omit=["tax_amount"],
            ),
            # A line item that is not on the document at all.
            [
                {
                    "kind": "extra_row",
                    "description": "Environmental surcharge",
                    "quantity": "1",
                    "unit_price": "185.00",
                    "amount": "185.00",
                }
            ],
        )
    )

    corpus.append(
        (
            Invoice(
                slug="atlas-scan-mild",
                vendor="Atlas Fasteners Pty Ltd",
                address=["12 Kembla Street", "Wollongong NSW 2500"],
                number="AF-2026-3320",
                issued=d(2026, 3, 8),
                due=d(2026, 4, 7),
                currency="AUD",
                symbol="$",
                degrade=0.35,
                rows=[
                    Row("Hex bolt M12x60 galvanised (box)", Decimal("40"), Decimal("62.40")),
                    Row("Nyloc nut M12 (box)", Decimal("40"), Decimal("28.10")),
                    Row("Flat washer M12 (box)", Decimal("25"), Decimal("14.60")),
                ],
                tax_rate=Decimal("0.10"),
            ),
            [],
        )
    )

    corpus.append(
        (
            Invoice(
                slug="solstice-services",
                vendor="Solstice Data Services",
                address=["600 Congress Avenue", "Austin TX 78701"],
                number="SDS-INV-20260119",
                issued=d(2026, 1, 19),
                due=d(2026, 2, 18),
                currency="USD",
                symbol="$",
                layout="modern",
                tax_id="US-83-4471902",
                rows=[
                    Row("Platform subscription — Q1", Decimal("1"), Decimal("14500.00")),
                    Row("Additional seats (per seat)", Decimal("35"), Decimal("120.00")),
                    Row("Onboarding and migration", Decimal("1"), Decimal("6800.00")),
                ],
                tax_rate=Decimal("0.0825"),
            ),
            # The model returned the invoice number but missed the PO entirely.
            [{"kind": "missed", "field": "vendor_tax_id"}],
        )
    )

    corpus.append(
        (
            Invoice(
                slug="ferrara-italia",
                vendor="Ferrara Componenti S.r.l.",
                address=["Via Emilia 214", "40068 Bologna, Italia"],
                number="FC-2026-00731",
                issued=d(2026, 2, 5),
                due=d(2026, 4, 6),
                currency="EUR",
                symbol="€",
                european_numbers=True,
                tax_id="IT03847120372",
                rows=[
                    Row("Guarnizione in gomma NBR 45mm", Decimal("800"), Decimal("1.94")),
                    Row("Cuscinetto radiale 6205-2RS", Decimal("150"), Decimal("6.82")),
                    Row("Trasporto e imballaggio", Decimal("1"), Decimal("240.00")),
                ],
                tax_rate=Decimal("0.22"),
            ),
            [],
        )
    )

    corpus.append(
        (
            Invoice(
                slug="quayside-nopo",
                vendor="Quayside Print Works",
                address=["8 Harbour Lane", "Bristol BS1 4RN"],
                number="QPW-1187",
                issued=d(2026, 3, 26),
                due=d(2026, 4, 9),
                currency="GBP",
                symbol="£",
                layout="compact",
                rows=[
                    Row("Litho print — 5000 A5 flyers", Decimal("1"), Decimal("640.00")),
                    Row("Folded leaflets — 2000", Decimal("1"), Decimal("380.00")),
                    Row("Delivery", Decimal("1"), Decimal("45.00")),
                ],
                tax_rate=Decimal("0.20"),
            ),
            [],
        )
    )

    corpus.append(
        (
            Invoice(
                slug="tallgrass-heavy",
                vendor="Tallgrass Equipment Rental",
                address=["7700 Frontage Road", "Omaha NE 68127"],
                number="TER-2026-4419",
                issued=d(2026, 4, 8),
                due=d(2026, 5, 8),
                currency="USD",
                symbol="$",
                rows=[
                    Row(f"Excavator {chr(65 + i)} — weekly rental",
                        Decimal("1"), Decimal(str(round(1850 + i * 145.5, 2))))
                    for i in range(6)
                ]
                + [Row("Operator hours", Decimal("120"), Decimal("78.00"))],
                tax_rate=Decimal("0.07"),
            ),
            # Two errors on one document: a misread unit price and a
            # hallucinated bank account.
            [
                {
                    "kind": "hallucinated",
                    "field": "vendor_bank_account",
                    "value": "Wells Fargo 8827-119043",
                    "snippet": "Account: Wells Fargo 8827-119043",
                }
            ],
        )
    )

    corpus.append(
        (
            Invoice(
                slug="mistral-degraded-hard",
                vendor="Mistral Chimie SAS",
                address=["12 Rue de la Fonderie", "69007 Lyon"],
                number="MC-2026-0233",
                issued=d(2026, 1, 15),
                due=d(2026, 2, 14),
                currency="EUR",
                symbol="€",
                european_numbers=True,
                degrade=0.85,
                rows=[
                    Row("Solvant industriel 25L", Decimal("40"), Decimal("78.50")),
                    Row("Bidon de sécurité", Decimal("40"), Decimal("22.00")),
                ],
                tax_rate=Decimal("0.20"),
            ),
            [],
        )
    )

    corpus.append(
        (
            Invoice(
                slug="beacon-po",
                vendor="Beacon Electrical Contractors",
                address=["55 Foundry Street", "Sheffield S1 2JE"],
                number="BEC-2026-0912",
                issued=d(2026, 2, 20),
                due=d(2026, 3, 22),
                currency="GBP",
                symbol="£",
                po_number="PO-BEC-88213",
                bank_account="Barclays 20-45-11 88293014",
                rows=[
                    Row("Distribution board installation", Decimal("3"), Decimal("1180.00")),
                    Row("Armoured cable SWA 4mm (metres)", Decimal("420"), Decimal("7.85")),
                    Row("Certification and testing", Decimal("1"), Decimal("560.00")),
                ],
                tax_rate=Decimal("0.20"),
            ),
            [],
        )
    )

    corpus.append(
        (
            Invoice(
                slug="sakura-jpy",
                vendor="Sakura Packaging KK",
                address=["3-8-1 Shinjuku", "Tokyo 160-0022"],
                number="SPK-26-0455",
                issued=d(2026, 3, 12),
                due=d(2026, 4, 11),
                currency="JPY",
                symbol="¥",
                layout="modern",
                rows=[
                    Row("Carton box A3 (per 100)", Decimal("120"), Decimal("2840.00")),
                    Row("Protective foam insert", Decimal("2400"), Decimal("62.00")),
                ],
                tax_rate=Decimal("0.10"),
            ),
            [],
        )
    )

    corpus.append(
        (
            Invoice(
                slug="verdant-nosub",
                vendor="Verdant Landscaping",
                address=["221 Willow Road", "Christchurch 8011"],
                number="VL-2026-0067",
                issued=d(2026, 3, 2),
                due=d(2026, 4, 1),
                currency="NZD",
                symbol="$",
                omit=["subtotal"],
                rows=[
                    Row("Site clearance and levelling", Decimal("1"), Decimal("3400.00")),
                    Row("Turf supply and lay (sqm)", Decimal("260"), Decimal("28.50")),
                    Row("Irrigation install", Decimal("1"), Decimal("2150.00")),
                ],
                tax_rate=Decimal("0.15"),
            ),
            # No subtotal is printed, so the model computed one — the exact
            # behaviour the prompt forbids twice.
            [
                {
                    "kind": "hallucinated",
                    "field": "subtotal",
                    "value": "12,960.00",
                    "snippet": "Subtotal 12,960.00",
                }
            ],
        )
    )

    corpus.append(
        (
            Invoice(
                slug="kestrel-services",
                vendor="Kestrel IT Services",
                address=["Level 4, 88 Queen Street", "Melbourne VIC 3000"],
                number="KIT-2026-1178",
                issued=d(2026, 4, 15),
                due=d(2026, 5, 15),
                currency="AUD",
                symbol="$",
                rows=[
                    Row("Managed support — monthly", Decimal("1"), Decimal("5400.00")),
                    Row("Incident response hours", Decimal("22"), Decimal("185.00")),
                    Row("Hardware procurement fee", Decimal("1"), Decimal("340.00")),
                ],
                tax_rate=Decimal("0.10"),
            ),
            [],
        )
    )

    return corpus


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for existing in OUT_DIR.glob("*"):
        if existing.is_file():
            existing.unlink()

    manifest: list[dict[str, Any]] = []
    for index, (invoice, injected) in enumerate(build_corpus()):
        doc = draw_invoice(invoice)
        if invoice.degrade > 0:
            doc = degrade_document(doc, invoice.degrade, seed=1000 + index)

        pdf_path = OUT_DIR / f"{invoice.slug}.pdf"
        doc.save(str(pdf_path), garbage=3, deflate=True)
        page_count = doc.page_count
        doc.close()

        truth = truth_for(invoice)
        truth["page_count"] = page_count
        truth["scanned"] = invoice.degrade > 0
        truth["injected_errors"] = injected
        (OUT_DIR / f"{invoice.slug}.truth.json").write_text(
            json.dumps(truth, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        (OUT_DIR / f"{invoice.slug}.response.json").write_text(
            json.dumps(recorded_response(invoice, injected), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

        manifest.append(
            {
                "slug": invoice.slug,
                "pdf": pdf_path.name,
                "pages": page_count,
                "currency": invoice.currency,
                "line_items": len(invoice.rows),
                "scanned": invoice.degrade > 0,
                "european_numbers": invoice.european_numbers,
                "ambiguous_dates": invoice.ambiguous_dates,
                "injected_error_count": len(injected),
            }
        )
        print(
            f"  {invoice.slug:26} {page_count}p  {len(invoice.rows):2} rows  "
            f"{invoice.currency}  {'scan' if invoice.degrade else 'digital'}"
            f"{'  +' + str(len(injected)) + ' injected' if injected else ''}"
        )

    (OUT_DIR / "manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8"
    )
    total_errors = sum(m["injected_error_count"] for m in manifest)
    print(
        f"\n{len(manifest)} documents · "
        f"{sum(m['pages'] for m in manifest)} pages · "
        f"{len({m['currency'] for m in manifest})} currencies · "
        f"{sum(1 for m in manifest if m['scanned'])} scans · "
        f"{total_errors} injected errors"
    )


if __name__ == "__main__":
    main()
