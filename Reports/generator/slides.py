"""Builds the 8-minute M5 presentation from the report's figures and numbers."""
from __future__ import annotations

import sys
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN
from pptx.util import Cm, Pt

from calc import compute
from calc import Q

HERE = Path(__file__).parent
FIGS = HERE / "figures"
SHOTS = HERE.parents[1] / "docs" / "screenshots"
OUT = sys.argv[1]
R = compute()
A, B, D = R["A"], R["B"], R["delivery"]
NAVY = RGBColor(0x1C, 0x45, 0x87)
INK = RGBColor(0x1A, 0x1A, 0x1A)
GREY = RGBColor(0x66, 0x66, 0x66)

prs = Presentation()
prs.slide_width, prs.slide_height = Cm(33.867), Cm(19.05)
BLANK = prs.slide_layouts[6]


def n(x):
    return f"{x:,.0f}" if x >= 0 else f"−{abs(x):,.0f}"


def text(slide, x, y, w, h, lines, size=18, color=INK, bold_first=False, align=None):
    tb = slide.shapes.add_textbox(Cm(x), Cm(y), Cm(w), Cm(h))
    tf = tb.text_frame
    tf.word_wrap = True
    for i, line in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        bold = False
        if line.startswith("**"):
            line, bold = line.strip("*"), True
        p.text = line
        p.space_after = Pt(8)
        if align:
            p.alignment = align
        for r in p.runs:
            r.font.size, r.font.name, r.font.color.rgb = Pt(size), "Calibri", color
            r.font.bold = bold or (bold_first and i == 0)
    return tb


def slide(title, presenter, notes):
    s = prs.slides.add_slide(BLANK)
    text(s, 1.5, 0.8, 30, 1.8, [title], size=30, color=NAVY, bold_first=True)
    bar = s.shapes.add_shape(1, Cm(1.5), Cm(2.7), Cm(30.8), Cm(0.08))
    bar.fill.solid()
    bar.fill.fore_color.rgb = NAVY
    bar.line.fill.background()
    text(s, 1.5, 17.7, 30.8, 0.9, [f"Presenter: {presenter}"], size=11, color=GREY)
    s.notes_slide.notes_text_frame.text = notes
    return s


def bullets(s, items, x=1.5, y=3.3, w=30.8, h=13.5, size=20):
    return text(s, x, y, w, h, ["• " + i if not i.startswith("**") else i for i in items], size=size)


def pic(s, path, x, y, w=None, h=None):
    s.shapes.add_picture(str(path), Cm(x), Cm(y), width=Cm(w) if w else None, height=Cm(h) if h else None)


# 1 Title
s = prs.slides.add_slide(BLANK)
pic(s, HERE / "ewu_logo.png", 9.4, 1.0, w=15)
text(s, 2, 5.6, 29.9, 3.2, ["AI-Based Invoice Data Extraction and Verification System for Businesses"],
     size=34, color=NAVY, bold_first=True, align=PP_ALIGN.CENTER)
text(s, 2, 9.0, 29.9, 1.2, ["CSE495 Final Presentation · Group 01 (T01)"], size=20, align=PP_ALIGN.CENTER)
text(s, 2, 10.8, 29.9, 6, [
    "Md. Asif Hossain – Project Manager", "G M Mota-Tahrin Tayef – Finance Lead",
    "Mantasha Rahman Mahi – Customer and Stakeholder Lead", "Nabil Subhan – Technical Lead",
    "Sabiha Nusrat – Sustainability Lead", "Submitted to: Asraf Ullah Rahat, Lecturer, Department of CSE",
], size=16, align=PP_ALIGN.CENTER)
s.notes_slide.notes_text_frame.text = "Asif (15 s): introduce the team and roles."

# 2 Problem
s = slide("The problem", "Mantasha Rahman Mahi",
          "Mahi (50 s): present process and the three consequences; cite desk research B.4.")
bullets(s, [
    "Bangladeshi SMEs and accounting firms type supplier invoices into Excel or Tally by hand.",
    "Invoices arrive as paper, WhatsApp photos and PDFs, in Bangla and English.",
    "**Three consequences:**",
    "Lost staff time on repetitive typing.",
    "Silent errors: a transposed digit reaches the books and the VAT return.",
    "Duplicate payments when the same invoice is entered twice.",
    "General AI tools read invoices but are wrong with the same confidence as right.",
])

# 3 Stakeholders and evidence
s = slide("Stakeholders and evidence", "Mantasha Rahman Mahi",
          "Mahi (45 s): stakeholder groups and what each needs; evidence base is desk research plus interviews; "
          "state clearly that no interviews were completed by the deadline and that the profiles are illustrative.")
bullets(s, [
    "Accountants (users): faster, trustworthy entry.",
    "SME owners and accounting firms (payers): accuracy, low cost, no double payment.",
    "Suppliers: correct, timely payment. NBR: correct VAT records.",
    "Venture: sustainable revenue at low operating cost.",
    "**Evidence**",
    "Desk research on how Bangladeshi SMEs keep records (B.4).",
    "Illustrative profiles S01–S03 (not interviews): high-volume users want duplicate checks and Excel; a small Bangla-only SME needs Phase 2 and a lower price.",
    "15 interviews scheduled after submission (B.3, B.7).",
], size=19)

# 4 Solution
s = slide("Our solution: AI reads, rules verify", "Nabil Subhan",
          "Nabil (60 s): AI transcribes, deterministic checks decide; grounding, arithmetic, duplicates, "
          "confidence < 0.85 goes to review; a person approves every invoice.")
bullets(s, [
    "AI extracts each value with the exact text it read it from.",
    "Grounding: is that text really on the page?",
    "Arithmetic: items = subtotal; subtotal + VAT = total.",
    "Duplicates: file hash, invoice number, fuzzy match.",
    "Only flagged values go to a reviewer; a person approves every invoice.",
], w=15.5, size=19)
pic(s, FIGS / "architecture.png", 17.3, 3.6, w=15.5)

# 5 Evidence it works
s = slide("Does it work? Prototype results", "Nabil Subhan",
          "Nabil (40 s): replay-mode results on 22 invoices with injected errors; be clear these are not live-model "
          "or pilot figures.")
bullets(s, [
    "6 of 6 injected wrong values flagged (100% error catch rate).",
    "2.4% false-flag rate on digital PDFs.",
    "55.6% of digital invoices needed no correction.",
    "276 automated tests pass.",
    "Replay-mode results: live-model and pilot measurement still to do.",
], w=14.5, size=19)
pic(s, SHOTS / "review.png", 16.5, 3.6, w=16)

# 6 Options and finance
s = slide("Two options compared", "G M Mota-Tahrin Tayef",
          "Tayef (60 s): delivery cost, break-even, 3-year position; Option B only cheaper above ~32,000 pages a month; "
          "sensitivity: single shocks still recover, combined price and adoption drop does not.")
rows = [("", "Option A: cloud AI", "Option B: self-hosted"),
        ("Delivery cash (BDT)", n(D["cash_a"]), n(D["cash_b"])),
        ("Volunteer hours", str(D["hours_a"]), str(D["hours_b"])),
        ("Break-even (organisations)", f"{A['breakeven']:.0f}", f"{B['breakeven']:.0f}"),
        ("3-year cumulative (BDT)", n(A["three_year"]), n(B["three_year"])),
        ("Privacy", "Data processed by provider", "Data stays with venture")]
tbl = s.shapes.add_table(len(rows), 3, Cm(1.5), Cm(3.5), Cm(30.8), Cm(8)).table
for r, row in enumerate(rows):
    for c, val in enumerate(row):
        cell = tbl.cell(r, c)
        cell.text = val or " "
        para = cell.text_frame.paragraphs[0]
        para.runs[0].font.size = Pt(18)
        para.runs[0].font.bold = r == 0 or c == 0
        cell.fill.solid()
        cell.fill.fore_color.rgb = RGBColor(0xF2, 0xF2, 0xF2) if r == 0 else RGBColor(0xFF, 0xFF, 0xFF)
        para.runs[0].font.color.rgb = INK
text(s, 1.5, 12.3, 30.8, 5, [
    f"Price BDT {Q['price']:,}/month; AI cost about BDT {Q['ai_cost_a']:.2f}/page (target < BDT 2).",
    "Price −20% or adoption −30% alone: still recovers in about 2.3 years. Both together: not within 3 years.",
], size=18)

# 7 Plan
s = slide("Project plan: WBS, PERT and critical path", "Md. Asif Hossain",
          "Asif (60 s): 8 work packages, 500 h; PERT te = (a+4m+b)/6; critical path A-B-D-E-F-G-H, 39.7 days; "
          "only C has float (10.5 days); 85% chance of finishing within 42 days.")
pic(s, FIGS / "gantt.png", 1.5, 3.3, w=30.8)
text(s, 1.5, 14.6, 30.8, 3, [
    f"Critical path A–B–D–E–F–G–H: {R['pert']['duration']:.1f} working days; σ = {R['pert']['sd']:.1f} days; "
    f"P(≤ 42 days) ≈ {R['pert']['prob'] * 100:.0f}%. Delivery budget BDT {n(D['cash_a'])} cash + {D['hours_a']} volunteer hours.",
], size=17)

# 8 Risk and control
s = slide("Risks and change control", "Md. Asif Hossain",
          "Asif (40 s): top risks R1–R4 and responses; five change requests including CR-01 deferring Bangla.")
bullets(s, [
    "R1 Live AI cost above BDT 2/page → measure early, cheaper model tier.",
    "R2 Businesses unwilling to share invoices → consent, masked data.",
    "R3 Fewer than 15 interviews → materialised; 12 more scheduled.",
    "R4 English-only Phase 1 too narrow → Phase 2 Bangla first.",
    "Change control: request → impact → team vote → instructor; CR-01 to CR-05.",
], w=17.5, size=18)
pic(s, FIGS / "risk_heatmap.png", 19.8, 3.3, w=12.8)

# 9 Impact and ethics
s = slide("Impact, ethics and the sustainable choice", "Sabiha Nusrat",
          "Sabiha (60 s): societal (staff work, trust, language exclusion until Phase 2, privacy), environmental "
          "(GPU always on vs per-request energy), ethics (honest reporting, conflicts register, fair procurement, "
          "accountability) and why Option A is the sustainable choice.")
bullets(s, [
    "Society: fewer silent errors; staff move from typing to checking; Bangla-only users excluded until Phase 2.",
    "Privacy: Option B keeps data in-house; Option A needs consent and strict provider terms.",
    "Environment: Option B's GPU runs all month (~219 kWh); Option A uses energy only per page.",
    "Ethics: honest status reporting, conflict-of-interest register, fair provider selection, a person approves every invoice.",
    "**Choice: Option A for the pilot, Option B kept for privacy-sensitive clients.**",
], size=19)

# 10 Future work and contributions
s = slide("Future work and team contributions", "Md. Asif Hossain",
          "Asif (40 s): what was deferred and why; Phase 2 and 3 roadmap; who led each part. Close and invite questions.")
bullets(s, [
    "**Phase 2:** Bangla OCR and digits, bilingual interface, Mushak 6.3, Excel export, encryption at rest.",
    "**Phase 3:** read handwritten Bangla invoices with a trained handwriting model.",
    "**Who led what:** Asif – A, E, H · Mahi – B · Nabil – C · Tayef – D · Sabiha – F, G.",
    "Thank you. Questions?",
], size=20)

prs.save(OUT)
print("saved", OUT)
