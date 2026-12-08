"""Builds CSE495_T01_M4_Report.docx. Figures come from calc.compute()."""
from __future__ import annotations

import sys
from pathlib import Path

from calc import CASH, FX, LOW_ADOPTION, PERT, Q, U, WBS, compute
from docxkit import Doc

ROOT = Path(sys.argv[1])  # project root
OUT = Path(sys.argv[2])
SHOTS = ROOT / "docs" / "screenshots"
R = compute()
FIGS = Path(__file__).with_name("figures")
A, Bo, DLV, PT = R["A"], R["B"], R["delivery"], R["pert"]


def n(x, dp=0):
    s = f"{abs(x):,.{dp}f}"
    return ("−" + s) if x < 0 else s


def bdt(x):
    return n(x)


d = Doc()
d.page_numbers()

# ═════════════════════════════ Title page ═════════════════════════════
# Mirrors the cover of the Group 01 project proposal.
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Cm, Pt, RGBColor
from docxkit import shade


def cover_line(parts, size, after=6, before=0):
    par = d.d.add_paragraph()
    par.alignment = WD_ALIGN_PARAGRAPH.CENTER
    par.paragraph_format.space_after = Pt(after)
    par.paragraph_format.space_before = Pt(before)
    for text, bold, color in parts:
        r = par.add_run(text)
        r.font.name, r.font.size, r.bold = "Times New Roman", Pt(size), bold
        r.font.color.rgb = RGBColor.from_string(color)
    return par


logo = d.d.add_paragraph()
logo.alignment = WD_ALIGN_PARAGRAPH.CENTER
logo.add_run().add_picture(str(Path(__file__).with_name("ewu_logo.png")), width=Cm(16.0))
cover_line([("AI-Based Invoice Data Extraction and Verification System for Businesses", True, "1C4587")], 21, after=14, before=30)
cover_line([("Final Report", True, "171717")], 15, after=8)
cover_line([("Course Code: ", True, "171717"), ("CSE-495", False, "171717")], 14, after=4)
cover_line([("Team ID: ", True, "171717"), ("T01", False, "171717")], 14, after=40)
cover_line([("Submitted To:", True, "171717")], 14, after=4)
cover_line([("Asraf Ullah Rahat", False, "000000")], 14, after=4)
cover_line([("Lecturer", False, "182E59")], 14, after=4)
cover_line([("Department of Computer Science & Engineering", False, "171717")], 14, after=24)
cover_line([("Submitted By:", True, "171717")], 14, after=10)

members = [
    ("Nabil Subhan", "2022-3-60-063", "Technical Lead"),
    ("Md. Asif Hossain", "2022-3-60-007", "Project Manager"),
    ("G M Mota-Tahrin Tayef", "2022-1-60-109", "Finance Lead"),
    ("Mantasha Rahman Mahi", "2022-3-60-194", "Customer and Stakeholder Lead"),
    ("Sabiha Nusrat", "2022-1-60-303", "Sustainability Lead"),
]
ct = d.d.add_table(rows=1, cols=3)
ct.style = "Table Grid"
ct.alignment = WD_TABLE_ALIGNMENT.CENTER
for i, txt in enumerate(["Name", "Student ID", "Role"]):
    cell = ct.rows[0].cells[i]
    par = cell.paragraphs[0]
    par.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = par.add_run(txt)
    r.font.name, r.font.size, r.bold = "Times New Roman", Pt(12), True
    r.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
    shade(cell, "666666")
for k, row in enumerate(members):
    cells = ct.add_row().cells
    for i, txt in enumerate(row):
        par = cells[i].paragraphs[0]
        par.alignment = WD_ALIGN_PARAGRAPH.CENTER
        par.paragraph_format.space_before = Pt(4)
        par.paragraph_format.space_after = Pt(4)
        r = par.add_run(txt)
        r.font.name, r.font.size = "Times New Roman", Pt(12)
        if k % 2 == 0:
            shade(cells[i], "F3F3F3")
for row in ct.rows:
    for i, w in enumerate([5.6, 4.2, 5.8]):
        row.cells[i].width = Cm(w)
d.page_break()

d.p("**Table of Contents**", size=13)
d.toc()
d.page_break()

# ═════════════════════════════ Part A ═════════════════════════════
d.p("**AI-Based Invoice Data Extraction and Verification System for Businesses**", size=16, align="center", after=10)
d.h("Part A: Summary and recommendation", 1)
d.lead("Md. Asif Hossain", "all members")
d.p("**Problem.** Small and medium enterprises (SMEs) and small accounting firms in Bangladesh still type supplier "
    "invoices into Excel or accounting software by hand. The present process costs staff time, lets mistyped figures "
    "enter the books unnoticed, and allows the same invoice to be paid twice. General AI tools can read invoices, but "
    "they return a wrong value with the same confidence as a right one, so staff must still re-check everything.")
d.p("**Chosen solution.** A web service that reads each invoice with a vision AI model and then **verifies every "
    "extracted value with deterministic checks**: the value must be found in the invoice's own text, the arithmetic "
    "must balance, and the invoice must not duplicate an earlier one. Only values that fail a check are shown to a "
    "reviewer, beside the highlighted part of the page; a person approves every invoice before it is exported. "
    "A working prototype (Attest) demonstrates the full pipeline for printed and digital invoices in English, "
    "including BDT amounts and lakh-style digit grouping.")
d.p("**Key evidence.**")
d.bullets([
    "Stakeholders: desk research on how Bangladeshi SMEs keep invoice records "
    "(B.4) and three illustrative stakeholder profiles (S01–S03, B.5) that show how different users' needs map to "
    "the design. No interviews were completed by the deadline; the 15 planned interviews "
    "are the first task after submission, so stakeholder figures are desk-based estimates.",
    "Technical feasibility: on a 22-invoice test set with 9 deliberately injected realistic errors, the verification "
    "layer flagged **6 of 6** genuinely wrong values (100%) with a **2.4%** false-flag rate on digital PDFs; 276 "
    "automated tests pass (Part C, Appendix E). These are replay-mode results, not a live-model or pilot measurement.",
    f"Finance: Option A needs BDT {bdt(DLV['cash_a'])} cash to deliver (plus {DLV['hours_a']} volunteer hours, worth "
    f"BDT {bdt(DLV['labour_a'])}). Under the stated assumptions it breaks even at about "
    f"{A['breakeven']:.0f} paying organisations a year and recovers its spending in about {A['payback']:.1f} years; "
    f"Option B (self-hosted model) is still BDT {bdt(-Bo['three_year'])} short after three years (Part D).",
])
d.p("**Recommendation.** Implement **Option A: cloud AI extraction with an in-house verification layer** for a "
    "limited pilot with 3–5 businesses. It has the lowest cash need and operating cost at pilot volume, needs no new "
    "hardware, and its privacy risk can be reduced by consent, data-handling terms and the provider-switching layer "
    "already built (Parts C, F). Option B only becomes cheaper above roughly "
    f"{n(R['crossover'][1])} pages a month (about {R['crossover'][1] / Q['pages']:.0f} client organisations) and is "
    "kept as the route for privacy-sensitive clients.")
d.p("**What changed from the proposal.** For lack of time, the team could not deliver **Bangla-language reading** "
    "(Bangla OCR, Bangla digits and dates), the **bilingual interface**, **Mushak 6.3** recognition and **Excel (.xlsx)** "
    "export within the semester. These were moved to a Phase 2 release through change request CR-01 (Part E.11), and "
    "reading **handwritten Bangla invoices** is recorded as Phase 3 research. Part C.7 sets out this future work. "
    "The objectives are restated accordingly: Phase 1 covers English-language printed and digital invoices.")
d.p("**Conditions on the recommendation.** Before scaling, the team must (1) measure the live per-page AI cost against "
    "the BDT 2 target, (2) confirm the price with interview and pilot evidence, because labour savings alone barely "
    "cover a BDT 1,500 fee at 200 invoices a month (Part D.6), and (3) deliver Bangla reading, without which many "
    "Bangladeshi SMEs cannot use the product (Part F).")

# ═════════════════════════════ Part B ═════════════════════════════
d.h("Part B: Problem and stakeholders", 1)
d.lead("Mantasha Rahman Mahi", "Sabiha Nusrat, Md. Asif Hossain")
d.h("B.1 Problem and present process", 2)
d.p("SMEs receive supplier invoices on paper, as PDFs, or as phone photos sent through messaging apps. An accounts "
    "assistant copies the supplier name, invoice number, dates, line items, VAT and total into Excel or accounting "
    "software; a manager or owner approves payment; VAT records are later built from the same entries. The present "
    "process has three consequences:")
d.bullets([
    "**Lost staff time:** repetitive typing that could go to higher-value accounting work.",
    "**Silent errors:** a transposed digit in a price or total enters the books and surfaces later as a payment "
    "dispute or audit finding.",
    "**Duplicate payments:** the same invoice is entered and paid twice when staff work under pressure.",
])
d.p("Published sources on how Bangladeshi SMEs keep records (B.4) indicate how "
    "large each effect is.")

d.h("B.2 Stakeholder groups", 2)
d.table("Stakeholder groups, needs and effects", ["Stakeholder group", "Main need", "Gains", "Bears costs or risks", "Evidence"], [
    ["Accountants and accounts assistants (primary users)", "Faster, less tiring data entry they can trust", "Time saved; fewer corrections", "Learning a new tool; reviewing flags; possible job-content change", "B.4; B.5"],
    ["SME owners and managers (payers)", "Accurate records, low cost, no duplicate payments", "Fewer payment errors and disputes", "Subscription fee; sharing financial documents", "B.4; B.5"],
    ["Accounting firms (payers, multi-client users)", "Serve more clients per staff member", "Higher productivity", "Responsibility for client data", "B.4; B.5"],
    ["Suppliers", "Correct and timely payment", "Fewer payment mistakes", "None directly", "Desk analysis"],
    ["Venture (our team)", "Sustainable revenue and low operating cost", "Subscription revenue", "Development, AI and hosting costs", "Part D"],
    ["Regulators: NBR, data-protection authority", "Correct VAT records; lawful data handling", "Better VAT compliance (Phase 2 Mushak)", "None directly", "Part G"],
    ["AI and cloud providers", "Paying, policy-compliant usage", "Revenue", "None; holds processed data under its terms", "Provider terms"],
], widths=[3.6, 3.4, 3.0, 3.6, 2.0], size=9)

d.h("B.3 Evidence method", 2)
d.p("The guide requires 15 interviews with distinct relevant participants (Guide §5). The proposal planned 8; the "
    "plan was raised to 15 (change CR-03), which also makes the interview-logistics budget line (15 × BDT 300) "
    "consistent with the sample. **No interviews were completed by the submission deadline**, so risk R3 "
    "materialised; the 15 interviews, using the guide and record sheets in Appendix B1, are the first task after "
    "submission. Part B therefore relies on published sources on Bangladeshi SMEs (B.4), which the guide accepts as "
    "evidence for an assumption, and uses three illustrative stakeholder profiles (B.5) to show how the needs of "
    "different users map to the requirements. The profiles are constructed examples, not real participants, and are "
    "not counted as interview evidence.")
d.table("Interview sample (planned and achieved by the deadline)", ["Group", "Planned", "Achieved", "Why this group"], [
    ["Accountants / accounts assistants who enter supplier invoices", "7", "0", "Primary users; time and error data"],
    ["SME owners / managers who approve payments", "4", "0", "Payers; price and privacy"],
    ["Partners / managers of small accounting firms", "3", "0", "Multi-client volume; data responsibility"],
    ["VAT consultant or tax practitioner", "1", "0", "Mushak 6.3 and record-keeping rules"],
    ["Total", "15", "0", ""],
], widths=[6.8, 1.8, 1.8, 6.0], bold_last=True)
d.p("Participants will be recruited through team members' family and business networks, EWU alumni in accounts roles "
    "and wholesale and retail markets in Dhaka, with voluntary consent and anonymised IDs I01–I15. As stated in the "
    "proposal (§2), the requirements were drafted from the problem analysis and are to be confirmed through these "
    "interviews; any answer that contradicts a requirement or design decision will be reported as such.")

d.h("B.4 Desk research: how Bangladeshi SMEs keep invoice records", 2)
d.table("Published evidence on the present process in Bangladesh", ["Theme", "Finding", "Source"], [
    ["Size of the sector", "Roughly 7–8 million cottage, micro, small and medium enterprises, most informal or semi-formal; often cited as about a quarter of GDP", "BBS Economic Census; SME Foundation"],
    ["Record keeping", "Micro and small traders keep hand-written ledgers (khata) and paper cash memos, mostly in Bangla; mid-sized firms type invoices into Excel or Tally ERP", "SME Foundation; Tally Solutions (Bangladesh)"],
    ["Digital tools", "Digital khata apps are spreading among micro shops but record sales and dues; they do not read supplier invoices", "Product information: TallyKhata, Hishabee"],
    ["Invoice formats", "Paper, WhatsApp/Messenger photos and PDFs; mixed Bangla and English; lakh-crore digit grouping (1,23,456)", "Desk observation; team's sample invoices"],
    ["VAT obligations", "VAT-registered businesses must use the Mushak 6.3 tax invoice and file monthly returns (Mushak 9.1); a wrong VAT figure or supplier BIN can cost the buyer its input-tax rebate", "VAT and SD Act 2012; VAT and SD Rules 2016 (NBR)"],
    ["Digitisation by NBR", "Online VAT system (IVAS) and electronic fiscal devices (EFDs) are being rolled out; adoption by small firms is partial", "NBR"],
    ["Main problems", "Repeated manual copying (paper → Excel/Tally → VAT return), errors in amounts and VAT, duplicate payments, Bangla and handwritten documents that tools cannot read, reluctance to share financial data, price sensitivity", "Synthesis of the sources above"],
], widths=[3.0, 9.4, 4.1], size=10)
d.p("Implications for the design: the verification checks target the copying errors and duplicate payments; the "
    "English-only Phase 1 leaves the Bangla and handwritten segment unserved, which is why Phase 2 Bangla reading "
    "is the first future-work item (C.7); and price sensitivity is why Part D tests a lower price.")

d.h("B.5 Illustrative stakeholder profiles (S01–S03)", 2)
d.p("**These are constructed profiles, not interview records.** They were built from the desk research to represent "
    "three contrasting users (a high-volume accounts assistant, a small SME owner and an accounting-firm partner), so "
    "that the design can be checked against different needs before the real interviews take place. Their figures "
    "are illustrative and are not used as evidence for any assumption in Part D.")
d.table("Illustrative profiles answering the ten interview questions", ["Question", "S01: accounts assistant", "S02: small SME owner", "S03: accounting-firm partner"], [
    ["Q1 Invoices per month", "About 600", "About 60", "About 1,200 (across clients)"],
    ["Q2 Process and tools", "Email and paper invoices typed into Tally; owner approves payment", "Excel; owner enters and approves", "Custom ERP; partner approves"],
    ["Q3 Minutes per invoice", "About 5; VAT and line-item split slowest", "About 15", "About 4"],
    ["Q4 Errors (12 months)", "Yes: wrong amount found at month-end; about 3 h and BDT 4,500 to resolve", "None noticed", "Yes"],
    ["Q5 Duplicate payments", "Yes: one, about BDT 12,000, found at bank reconciliation", "No", "Yes: one, about BDT 18,000; invoice number written differently on the copy"],
    ["Q6 Formats out of 10 (Bangla / handwritten / Mushak 6.3 / photo / PDF)", "3 / 2 / 4 / 3 / 7", "7 / 6 / 8 / 5 / 9", "2 / 1 / 3 / 2 / 6"],
    ["Q7 Check only flagged values?", "Yes, if shown beside the invoice image", "Not stated", "Not stated"],
    ["Q8 Cloud and privacy", "Yes, if data stays in Bangladesh and is deleted after a set period", "No", "Yes, with the same conditions"],
    ["Q9 Price per month", "Up to BDT 2,000; prefers per-page; owner decides", "BDT 500", "BDT 3,000"],
    ["Q10 Top three priorities", "Duplicate warnings, speed, Excel export", "Low price, Bangla support, mobile photo upload", "Duplicate warnings, Excel export, speed"],
], widths=[3.9, 4.3, 3.9, 4.4], size=9.5)
d.p("**What the profiles show about the design.** High-volume users (S01, S03) value the verification checks, "
    "duplicate warnings and Excel export that Phase 1 delivers, and accept cloud processing with conditions, which "
    "supports Option A with data-handling terms. The small SME owner (S02) shows the limits of Phase 1: mostly Bangla "
    "and handwritten invoices, a low price ceiling and a refusal of cloud upload. That profile is served only by "
    "Phase 2 Bangla reading, a lower-priced plan and the Option B route (C.7, D.4). The real interviews will test "
    "whether these profiles are typical.")

d.h("B.6 From needs to requirements", 2)
d.p("Each functional and non-functional requirement in the proposal is traced to the stakeholder need it "
    "serves, its evidence and its Phase 1 status in Appendix B3. In short, FR1–FR3 and FR5–FR9 serve the "
    "time, error and duplicate-payment problems in B.1 and are working; FR4 (Mushak 6.3), the Excel format of "
    "FR10 and the Bangla parts of FR3 and NFR4 are deferred to Phase 2.")


def trace_table():
    d.table("Requirement traceability and Phase 1 status", ["Req.", "Requirement (short)", "Need it serves", "Evidence", "Phase 1 status"], [
        ["FR1", "Organisation account; roles admin / reviewer / viewer", "Owners control access", "Charter; G.1", "Done"],
        ["FR2", "Upload PDF, scans, phone photos; batches", "Invoices arrive in many forms", "B.4 (formats)", "Done"],
        ["FR3", "Extract supplier, number, dates, line items, VAT, total", "Less typing", "B.4 (manual copying)", "Done (English)"],
        ["FR4", "Recognise Mushak 6.3 and its VAT fields", "VAT records", "B.4 (VAT duties)", "Phase 2"],
        ["FR5", "Check each value against the invoice text", "Trust", "C.3; C.5", "Done"],
        ["FR6", "Arithmetic checks", "Catch silent errors", "B.4 (errors)", "Done"],
        ["FR7", "Warn about duplicates", "Avoid double payment", "B.4 (duplicates)", "Done"],
        ["FR8", "Review only flagged values beside the image", "Speed", "C.5 (auto-pass rate)", "Done"],
        ["FR9", "Log every correction", "Accountability, audit", "G.6; VAT records (B.4)", "Done"],
        ["FR10", "Export approved data to Excel and CSV", "Fits current tools", "B.4 (Excel, Tally)", "CSV + JSON; .xlsx Phase 2"],
        ["NFR1", "≥95% of wrong values flagged; ≥90% field accuracy", "Trust", "Appendix E", "Met on test set; pilot pending"],
        ["NFR2", "One page processed in <60 s", "Speed", "Appendix E", "Pipeline 0.3 s + model call; live timing pending"],
        ["NFR3", "Encryption; each organisation sees only its own data", "Privacy", "Part G", "Isolation done; at-rest encryption Phase 2"],
        ["NFR4", "Reviewer handles a flagged invoice in <2 min; EN + BN UI", "Ease of use", "Pilot (WBS 7.0)", "English UI only; Bangla Phase 2"],
        ["NFR5", "AI + OCR cost <BDT 2 per page", "Affordability", "Part D", "Estimate BDT 1.29–1.40; live check pending"],
        ["NFR6", "Failed jobs retry; no invoice lost", "Reliability", "Appendix E", "Done (model-call retry; failed status, reprocess)"],
    ], widths=[1.2, 5.0, 3.2, 2.0, 5.0], size=9)


d.h("B.7 Limitations of the evidence", 2)
d.bullets([
    "No interviews were completed by the deadline, so Part B does not meet the guide's minimum of 15 interviews; "
    "the interviews are scheduled as the first task after submission.",
    "The profiles in B.5 are constructed for illustration and carry no evidential weight.",
    "Desk-research figures come from secondary sources and some still need verification against the original "
    "publications.",
    "Time-per-invoice and price figures are self-reported; pilot timing (WBS 7.0) is needed to confirm them.",
])

# ═════════════════════════════ Part C ═════════════════════════════
d.h("Part C: Solution and implementation options", 1)
d.lead("Nabil Subhan", "G M Mota-Tahrin Tayef, Mantasha Rahman Mahi")
d.h("C.1 Solution overview", 2)
d.p("The design separates two problems. **Reading the page** is open-ended: every supplier's layout differs, tables "
    "wrap and scans are skewed, so a vision AI model does it. **Checking the result** has exactly one right answer "
    "(does the column add up, is the due date after the issue date, is this value actually printed on the page), so "
    "deterministic code does it. The AI model transcribes; the verification layer decides whether to believe it.")
d.figure(str(SHOTS / "flow-diagram.png"), "How an invoice moves through the system", width_cm=8)

d.h("C.2 Architecture common to both options", 2)
d.p("Figure 2 shows the components; the technology choices and reasons are listed in Appendix E2. A document passes seven stages: preprocess (page images and a positioned text layer), classify (invoice, receipt, "
    "purchase order or unknown), extract (values with the verbatim text each was read from), ground, validate, score, "
    "and persist (raw model response kept unchanged for audit). Every exit path ends in a final status, so no invoice "
    "is left stuck in \"processing\".")
d.figure(str(FIGS / "architecture.png"), "System architecture: components shared by both options; only the AI model location differs", width_cm=12.5)

d.h("C.3 Verification design: the in-depth analysis (WP1)", 2)
d.p("Judging whether the solution works needs reasoning about OCR error, string similarity, numeric tolerance and "
    "threshold trade-offs, not just calling an AI service:")
d.bullets([
    "**Source checking (grounding).** The extraction prompt requires a verbatim source snippet for every value. The "
    "snippet is searched in the text layer, first exactly on a whitespace-removed index, then fuzzily. The fuzzy "
    "cut-off (88 on a 0–100 similarity scale) was calibrated so that one OCR character confusion (about 94) passes "
    "while three (about 83) fail. A value whose snippet cannot be found is the strongest available sign of an invented "
    "value; it is penalised, not rejected, because a poor text layer is an innocent explanation.",
    "**Arithmetic verification.** Line items against subtotal, subtotal + tax against total and quantity × price "
    "against amount per row, with a rounding tolerance of 0.02. Amounts are normalised from 1,234.56, 1.234,56, "
    "lakh-style 1,23,456.78, (1,234.56) and ৳1234 formats. Ambiguous dates such as 12/03/2026 are flagged, not guessed.",
    "**Omission check.** If a label such as \"Invoice No\" is on the page but no value was extracted, the field is "
    "flagged; grounding alone cannot see a dropped value.",
    "**Duplicate and fraud checks.** SHA-256 file hash, same supplier + invoice number, fuzzy supplier + total + "
    "date, a change in the supplier's bank details, and an amount more than 3 standard deviations from that "
    "supplier's history (only after 5 earlier invoices, to avoid false alarms).",
    "**Confidence scoring.** An additive penalty model gives one score per field, and fields below 0.85 go to review "
    "(table below). It is deliberately not a learned model: a reviewer who asks why a value is flagged gets reasons in "
    "sentences.",
])
d.table("Confidence penalties (score starts at 1.00; review if below 0.85)", ["Signal", "Penalty"], [
    ["Source snippet not found in the document", "0.45"],
    ["A validation rule is violated", "0.40"],
    ["Value does not parse as its type (date, amount)", "0.20"],
    ["This supplier's value for this field was corrected twice before", "0.20"],
    ["A validation rule warns", "0.15"],
    ["Snippet matched only fuzzily", "0.05"],
], widths=[12.0, 3.0])
d.p("Two calibration decisions came from measurement, not intuition: treating a legitimately absent optional field "
    "as correct cut the false-flag rate on digital PDFs from 19% to 2.4% with no loss of error catching, and the "
    "supplier-history penalty was raised from 0.15 to 0.20 because at 0.15 it landed exactly on the threshold and "
    "could never flag anything on its own.")

d.h("C.4 Two implementation options", 2)
d.table("Comparison of implementation options", ["Aspect", "Option A: cloud AI + in-house verification", "Option B: self-hosted open-weight model"], [
    ["Architecture", "Web app; vision AI model called through the provider adapter; local Tesseract/PyMuPDF text layer", "Same web app; open-weight vision-language model and OCR on a rented GPU server"],
    ["Data privacy", "Page images leave the venture's server for the provider, under its data terms", "Invoices stay on infrastructure the venture controls"],
    ["Expected accuracy", "High on printed English; Bangla to be measured", "Lower out of the box; improves with tuning"],
    ["Delivery cash (Part E.7)", f"BDT {bdt(DLV['cash_a'])}", f"BDT {bdt(DLV['cash_b'])}"],
    ["Delivery effort", f"{DLV['hours_a']} h", f"{DLV['hours_b']} h (+80 h deployment and tuning)"],
    ["Running cost", f"About BDT {Q['ai_cost_a']:.2f} per page; grows with use", f"GPU about BDT {n(R['crossover'][0])} a month whether used or not"],
    ["Break-even (Part D)", f"{A['breakeven']:.0f} organisations", f"{Bo['breakeven']:.0f} organisations"],
    ["Team skills", "Standard web and API development (team has them)", "Model deployment, GPU operations, tuning (team lacks experience)"],
    ["Main risk", "Provider price or terms change; live cost above target", "Accuracy and idle server cost at low volume"],
], widths=[3.2, 6.6, 6.6], size=9)

d.h("C.5 Feasibility and constraints", 2)
d.p("**Technical.** The prototype runs the whole Option A pipeline. Its evaluation harness replays recorded model "
    "responses for 22 synthetic invoices (10 currencies, 4 layouts, 4 degraded scans, a 28-row multi-page invoice) "
    "into which 9 realistic errors were injected, including a transposed digit, a subtotal read from the wrong row, an "
    "invented tax ID and a dropped line item.")
d.table("Prototype evaluation (replay mode, 22 documents)", ["Metric", "Digital PDFs (18)", "Scans (4)", "Meaning"], [
    ["Error catch rate", "100%", "100%", "Wrong values that reached a reviewer (6 of 6 overall)"],
    ["False-flag rate", "2.4%", "100%", "Correct values flagged unnecessarily"],
    ["Grounding rate", "97.7%", "0%", "Values found in the document text"],
    ["Documents needing no correction", "55.6%", "0%", "Reviewer only confirms and approves"],
    ["Field accuracy", "96.6%", "100%", "Property of the recordings, not of a live model"],
    ["Line-item F1", "0.990 overall", "", "Over 101 rows"],
    ["Pipeline time", "0.3 s mean", "", "Excluding the AI call"],
], widths=[4.0, 2.8, 2.0, 7.6], size=9.5)
d.p("Scans without a usable OCR text layer cannot be grounded, so every value on them is flagged. This is correct "
    "but costly, and it is the main reason Bangla OCR matters (C.7). Field accuracy and latency of a **live** model "
    "must still be measured on real invoices during the pilot (risk R1).")
d.p("**Operational.** Users need only a browser. Reviewers confirm the few flagged values instead of typing every "
    "invoice; a 30-minute walkthrough and a short guide are planned for pilot users. **Legal and privacy** constraints "
    "are in Part G. **Schedule:** the implementation plan in Part E needs about 40 working days.")


d.h("C.6 Implementation status against the proposal", 2)
d.p("Appendix B3 gives the status of every requirement. In summary, FR1–FR3 and FR5–FR9 are working for "
    "English-language invoices; FR4 (Mushak 6.3), the Excel format of FR10 and the Bangla parts of FR3 and NFR4 are "
    "deferred. In two places the prototype differs from the proposal, and both are recorded as changes (Part E.11):")
d.bullets([
    "**OCR engine:** local Tesseract and the PDF's own text layer replace Google Document AI (CR-02). This removes "
    "the per-page OCR fee and keeps scans on the venture's server, but Tesseract has not yet been set up for Bangla.",
    "**No automatic approval:** the proposal said fully verified invoices would be approved automatically. The "
    "prototype leaves them with zero flags for a person to approve with one click, so a named human stays "
    "accountable for every entry in the ledger (CR-05).",
])

d.h("C.7 Deferred scope and future work", 2)
d.p("The team intended Attest to read Bangla invoices, but this could not be completed within the semester. The "
    "following work is planned after the course, in priority order:")
d.table("Future work", ["Phase", "Work item", "What it involves", "Est. effort"], [
    ["2", "Printed Bangla reading", "Bangla OCR (Tesseract \"ben\" model or Document AI Enterprise OCR, which supports Bengali); convert Bangla digits ০–৯ and Bangla month names in normalisation and grounding; re-calibrate the fuzzy cut-off for Bangla conjunct characters", "60 h"],
    ["2", "Bilingual interface", "English/Bangla string table and language switch; Bangla flag messages; check wording with accountants", "30 h"],
    ["2", "Mushak 6.3", "Classifier option and VAT fields (supplier BIN, VAT rate and amount, date and time of issue); BIN format and VAT-rate checks", "30 h"],
    ["2", "Excel export and hardening", ".xlsx export with header and line-item sheets; encryption of stored files at rest", "15 h"],
    ["2", "Live evaluation", "Measure live field accuracy, latency and cost per page on real, consented pilot invoices", "15 h"],
    ["3", "Handwritten Bangla invoices", "Train a Bangla handwriting recogniser (e.g. docTR detection + CRNN/PARSeq recognition) on public datasets such as BN-HTRd, BanglaWriting and NumtaDB; use its word text, positions and confidence as the text layer so handwritten values can be grounded; build a test set of 30–50 handwritten cash memos", "120+ h"],
    ["3", "Option B trial", "Run an open-weight model on a GPU for privacy-sensitive clients and compare accuracy and cost", "80 h"],
    ["Later", "Integrations", "Direct export to common accounting software; still out of scope", "—"],
], widths=[1.2, 3.3, 9.8, 2.1], size=9)
d.p("Handwritten invoices were explicitly out of scope in the proposal (§1.6). Phase 3 is therefore a new piece of "
    "scope that would need its own change approval, data collection and consent.")

# ═════════════════════════════ Part D ═════════════════════════════
d.h("Part D: Financial evidence and economic effects", 1)
d.lead("G M Mota-Tahrin Tayef", "Md. Asif Hossain, Sabiha Nusrat")
d.h("D.1 Revenue model and assumptions", 2)
d.p("The venture sells a monthly subscription per organisation. All amounts are BDT, excluding tax, financing and "
    f"discounting, at USD 1 = BDT {FX}. Figures marked \"assumption\" are estimates to be validated with interview "
    "and pilot evidence; the workbook (CSE495_T01_M4_Calculations.xlsx, sheet Assumptions) holds every input.")
d.table("Venture assumptions", ["Code", "Assumption", "Value", "Basis"], [
    ["Q1", "Subscription price", f"BDT {n(Q['price'])} / organisation / month", "Assumption; to be tested in interviews (Q9)"],
    ["Q2", "Pages processed", f"{Q['pages']} pages / organisation / month", "Assumption; to be tested in interviews (Q1)"],
    ["Q3", "AI + OCR cost, Option A", f"BDT {Q['ai_cost_a']:.2f} / page", "Proposal §5.4; prototype replay estimate BDT 1.29"],
    ["Q4", "Customer support", f"BDT {Q['support']} / customer / month", "Assumption"],
    ["Q5", "Hosting and domain", f"USD {Q['host_usd']} / month + BDT {n(Q['domain'])} / year", "Small managed cloud plan (assumption)"],
    ["Q6", "Part-time support and operations", f"BDT {n(Q['staff'])} / month", "Assumption"],
    ["Q7", "Marketing and sales", f"BDT {n(Q['marketing'])} / year", "Assumption"],
    ["Q8", "Average paying organisations", f"{Q['customers'][0]} / {Q['customers'][1]} / {Q['customers'][2]} in Years 1–3", "Assumption (adoption)"],
    ["Q9", "GPU server, Option B", f"USD {Q['gpu_usd_h']:.2f} / h, always on", "Proposal Table 9"],
], widths=[1.2, 4.6, 5.4, 5.2], size=9.5)

d.h("D.2 Three-year cash flow", 2)
d.p("Year 0 is the delivery cash budget from Part E.7, counted once. Volunteer effort "
    f"(BDT {bdt(DLV['labour_a'])} for Option A) is not a cash payment and is excluded from the cash flow.")


def cf_rows(cf):
    ys = cf["years"]
    return [
        ["Average paying organisations", "—"] + [str(y["customers"]) for y in ys[1:]],
        ["Service receipts", "0"] + [bdt(y["receipts"]) for y in ys[1:]],
        ["Setup payment (delivery cash)", bdt(ys[0]["setup"]), "0", "0", "0"],
        ["Variable payments (AI per page + support)", "0"] + [bdt(y["variable"]) for y in ys[1:]],
        ["Fixed operating payments", "0"] + [bdt(y["fixed"]) for y in ys[1:]],
        ["**Net cash flow**"] + [f"**{bdt(y['net'])}**" for y in ys],
        ["**Cumulative cash flow**"] + [f"**{bdt(y['cum'])}**" for y in ys],
    ]


d.table("Cash flow, Option A (BDT)", ["Item", "Year 0", "Year 1", "Year 2", "Year 3"], cf_rows(A), widths=[6.4, 2.5, 2.5, 2.5, 2.5])
d.p("The Option B cash flow, built the same way, is in Appendix D (Table D2); its results are summarised in D.3.")

d.h("D.3 Break-even and cost recovery", 2)
d.bullets([
    f"**Option A:** each organisation contributes BDT {n(Q['price'] * 12)} − BDT {n(A['var_cust'])} = "
    f"BDT {n(A['contrib'])} a year. Annual operating break-even = {n(A['fixed'])} / {n(A['contrib'])} = "
    f"**{A['breakeven']:.1f} organisations**. Cumulative cash turns positive in Year 2 (payback about "
    f"{A['payback']:.1f} years if Year 2 cash arrives evenly).",
    f"**Option B:** fixed payments rise to BDT {n(Bo['fixed'])} a year because the GPU runs whether used or not. "
    f"Break-even = **{Bo['breakeven']:.1f} organisations**, and the venture is still BDT {n(-Bo['three_year'])} "
    "short after three years.",
    f"**Crossover:** the GPU costs BDT {n(R['crossover'][0])} a month, equal to Option A's per-page cost at "
    f"{n(R['crossover'][1])} pages a month (about {R['crossover'][1] / Q['pages']:.0f} organisations). Below that "
    "volume Option A is cheaper.",
])

d.h("D.4 Sensitivity", 2)
srows = []
for name, cf in R["sens"]:
    ys = cf["years"]
    srows.append([name] + [bdt(y["net"]) for y in ys[1:]] + [bdt(cf["three_year"]),
                 f"{cf['payback']:.1f} years" if cf["payback"] else "Not within 3 years"])
d.table("Sensitivity of Option A (BDT; one input changed per case)", ["Case", "Year 1 net", "Year 2 net", "Year 3 net", "3-year cumulative", "Payback"], srows,
        widths=[4.6, 2.2, 2.2, 2.2, 2.6, 2.6], size=9.5)
d.p("Each single change delays payback from about 1.5 to about 2.3 years but keeps Option A recoverable within three "
    f"years. A combined 20% lower price and 30% lower adoption ({'/'.join(map(str, LOW_ADOPTION))} organisations) "
    "leaves it short after three years. Price and adoption are therefore the assumptions the interviews and pilot "
    "must test first. A doubled AI cost (for example, if live calls use far more tokens than estimated) is survivable "
    "but breaks the NFR5 target of BDT 2 per page.")

d.h("D.5 Economic effects on stakeholders", 2)
u2, u4, u10 = R["user200"], R["user400"], R["user200_10"]
d.p(f"For a client the main cash effect is staff time. Assuming {U['manual_min']} minutes to type an invoice by hand, "
    f"{U['review_min']} minutes to review it with the system, and an accounts assistant costing BDT {n(U['wage'])} a "
    f"month (BDT {u2['hourly']:.0f} per hour): at 200 invoices a month the client saves {u2['saved_h']:.1f} hours, "
    f"worth BDT {n(u2['saved_bdt'])}, against a BDT {n(Q['price'])} fee, a net gain of only about "
    f"BDT {n(u2['saved_bdt'] - Q['price'])}. If manual entry actually takes 10 minutes, the saving doubles to "
    f"BDT {n(u10['saved_bdt'])}. The value case therefore rests on avoided errors and duplicate payments as much as on "
    "time: a single avoided duplicate payment of BDT 20,000 is worth more than a year of fees.")
d.table("Who gains and who pays under each option", ["Stakeholder", "Option A", "Option B"], [
    ["Client SMEs and firms (payers)", f"Pay BDT {n(Q['price'])}/month; save about BDT {n(u2['saved_bdt'])}/month of staff time at 200 invoices; fewer errors and duplicate payments", "Same fee and savings if priced the same; the venture's loss makes the service less likely to survive"],
    ["Accounts staff (users)", "Typing replaced by reviewing flags; time for higher-value work; some fear of job loss (Part F)", "Same as A"],
    ["Venture", f"3-year cumulative BDT {bdt(A['three_year'])}; break-even {A['breakeven']:.0f} organisations", f"3-year cumulative BDT {bdt(Bo['three_year'])}; break-even {Bo['breakeven']:.0f} organisations"],
    ["Suppliers", "Fewer wrong or duplicate payments to chase", "Same"],
    ["NBR / economy", "Cleaner purchase records (better VAT records in Phase 2); foreign-currency payments to the AI provider (about USD 0.011 per page)", "Foreign-currency payment for GPU rental instead (about USD 365/month)"],
    ["AI / cloud provider", "Per-page revenue", "GPU rental revenue"],
], widths=[3.4, 6.6, 6.4], size=9)
d.p("**Judgement.** Option A spreads costs in line with use, so a small client base does not sink the venture, and "
    "client savings are the same under both options. Two findings could change this: if interviews show clients "
    f"will not pay BDT {n(Q['price'])}, or that most refuse cloud processing, the plan must move to a per-page price "
    "or bring Option B forward for those clients.")

# ═════════════════════════════ Part E ═════════════════════════════
d.h("Part E: Project plan", 1)
d.lead("Md. Asif Hossain", "all members")
d.h("E.1 Project charter", 2)
d.table("Charter", ["Item", "Content"], [
    ["Project", "AI-Based Invoice Data Extraction and Verification System for Businesses (product name: Attest)"],
    ["Sponsor / approver", "Course instructor, Asraf Ullah Rahat (approves scope changes)"],
    ["Project manager", "Md. Asif Hossain"],
    ["Key dates", "Work began 1 October 2026; CSE495 Project Guide issued 5 October 2026; proposal submitted 6 October 2026; WBS and compressed sprint plan issued 15 October 2026"],
    ["Purpose", "Cut supplier-invoice data-entry time for Bangladeshi SMEs and accounting firms while stopping wrong values and duplicate payments from reaching their books"],
    ["Objectives (restated after CR-01)", "O1 Extract key fields from printed and digital English-language invoices (Bangla in Phase 2). O2 Flag ≥95% of incorrect values. O3 Cut data-entry time per invoice by ≥50% in the pilot. O4 Deliver in 8 weeks within the Option A budget"],
    ["Constraints", f"8 weeks; {DLV['hours_a']} volunteer hours; cash ≤ BDT {bdt(DLV['cash_a'])}; part-time student team"],
    ["Key assumptions", "Pilot businesses share consented invoices; provider prices stay near Q3"],
    ["Team rules", "Weekly meeting with minutes; decisions by discussion, majority vote if needed; conflicts raised at the weekly meeting, then escalated to the instructor (Appendix H)"],
], widths=[3.6, 12.8], size=9.5)

d.h("E.2 Scope", 2)
d.bullets([
    "**In scope (Phase 1):** printed and digital English-language invoices (including BDT and lakh formats), AI "
    "extraction, source, arithmetic and duplicate checks, confidence scoring, review screen, audit log, CSV/JSON export, "
    "pilot with 3–5 businesses.",
    "**Deferred to Phase 2 (CR-01):** Bangla OCR and digits, bilingual interface, Mushak 6.3, Excel (.xlsx) export, "
    "encryption at rest.",
    "**Out of scope:** handwritten invoices (Phase 3 research, needs a new change approval), native mobile apps, "
    "accounting-software integration, payment or billing features.",
])

d.h("E.3 Acceptance criteria", 2)
d.table("Deliverables and acceptance criteria", ["Deliverable", "Acceptance criterion"], [
    ["Interview evidence pack (1.0)", "15 consent records; 15 dated, anonymised note sets I01–I15 mapped to groups"],
    ["Integrated pipeline (2.0–4.0)", "Upload → text layer → AI extraction → storage works end to end on 10 real invoices; latency logged"],
    ["Verification layer (5.0)", "Source, arithmetic, duplicate and format checks and a confidence score run on every value; results stored"],
    ["Review, audit, export (6.0)", "Reviewer can confirm or correct each flagged value; every correction logged with reviewer, time, old and new value; export opens in Excel"],
    ["Evaluation and pilot (7.0)", "≥95% of seeded wrong values flagged; pilot report on 3–5 businesses with time per invoice before and after"],
    ["Final report and handover (8.0)", "Parts A–H, workbook, slides and evidence submitted; instructor sign-off"],
], widths=[4.6, 11.8], size=9.5)

d.h("E.4 Work breakdown structure", 2)
d.p("The WBS has eight deliverable-based work packages with 500 planned hours (Figure below); the table of work "
    "packages with their main deliverables and leads, the five-phase view and the WBS dictionary are in Appendix C.")
d.figure(str(FIGS / "wbs_tree.png"), "Work breakdown structure (levels 1–3) with planned hours", width_cm=14)

d.h("E.5 Schedule: PERT and critical path", 2)
d.p("Durations are working days for the team working in parallel. te = (a + 4m + b) / 6 and variance = ((b − a) / 6)². "
    "The forward and backward passes use te; the full calculation table (a, m, b, te, variance, ES, EF, LS, LF and "
    "float for every activity) is in Appendix C2 and the workbook sheet PERT; the network diagram below shows the results.")


def pert_table():
    prow = [[r["id"], r["name"], ", ".join(r["pred"]) or "None", f"{r['a']} / {r['m']} / {r['b']}", f"{r['te']:.2f}",
             f"{r['var']:.2f}"] + [f"{abs(r[k]) if abs(r[k]) < 0.005 else r[k]:.2f}" for k in ("es", "ef", "ls", "lf", "float")]
            for r in PT["rows"]]
    d.table("PERT estimates, passes and float (working days)", ["ID", "Activity (WBS)", "Pred.", "a / m / b", "te", "Var.", "ES", "EF", "LS", "LF", "Float"], prow,
            widths=[0.8, 4.6, 1.1, 1.7, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.1], size=8.5)


d.p(f"**Critical path:** {'–'.join(PT['critical'])}, expected duration **{PT['duration']:.1f} working days** (about 8 "
    f"weeks). Only C (accounts and upload) has float, {PT['rows'][2]['float']:.1f} days, because it runs beside "
    f"extraction and verification. Path variance = {PT['var']:.2f} days², standard deviation {PT['sd']:.2f} days; the "
    f"probability of finishing within 42 working days is about {PT['prob'] * 100:.0f}% (normal approximation, "
    "independent durations). Verification (E) is the longest critical activity, so it gets the most experienced "
    "member and starts its test set while D is still running.")
d.p(f"Figure {d.fig_no + 1} is the activity-on-node network diagram with the forward and backward pass "
    f"results in each node; Figure {d.fig_no + 2} is the resulting Gantt chart.")
d.figure(str(FIGS / "network.png"), "Activity network diagram (activity on node); critical path in red", width_cm=14.5)
d.figure(str(FIGS / "gantt.png"), "Gantt chart of the implementation schedule (working days)", width_cm=13.5)

d.h("E.6 Resources", 2)
d.table("Hours per member: 8-week plan and compressed 6-week plan", ["Member", "Sprint 1", "Sprint 2", "Sprint 3", "Sprint 4", "8-week total", "6-week plan (CR-04)"], [
    ["Nabil Subhan", "30", "26", "26", "18", "100", "26"],
    ["Md. Asif Hossain", "35", "22", "24", "26", "107", "15"],
    ["G M Mota-Tahrin Tayef", "30", "22", "26", "26", "104", "23"],
    ["Mantasha Rahman Mahi", "36", "23", "16", "20", "95", "19"],
    ["Sabiha Nusrat", "30", "24", "20", "20", "94", "20"],
    ["Total", "161", "117", "112", "110", "500", "103"],
], widths=[4.4, 1.6, 1.6, 1.6, 1.6, 2.1, 3.6], bold_last=True)
d.p("The 8-week figures come from the sprint workbook; the 6-week figures are the hours allocated in the compressed plan (Sprint-2 WBS document, 15 October 2026) after availability fell to 0.5–1 h per person per day. Equipment: members' own computers. Services: cloud server and domain, AI model API (Option A), source "
    "repository and CI. No hardware is bought.")

d.h("E.7 Delivery budget built from the WBS", 2)
crow = [[c[0], c[1], c[2], bdt(c[3]), bdt(c[4])] for c in CASH]
crow += [["Subtotal", "", "", bdt(DLV["sub_a"]), bdt(DLV["sub_b"])],
         ["Contingency (10%)", "Price changes, extra testing", "", bdt(DLV["cont_a"]), bdt(DLV["cont_b"])],
         ["**Total cash budget**", "", "", f"**{bdt(DLV['cash_a'])}**", f"**{bdt(DLV['cash_b'])}**"],
         ["Volunteer effort (in kind)", f"{DLV['hours_a']} h / {DLV['hours_b']} h × BDT 400", "1.0–8.0", bdt(DLV["labour_a"]), bdt(DLV["labour_b"])],
         ["**Total economic cost**", "", "", f"**{bdt(DLV['econ_a'])}**", f"**{bdt(DLV['econ_b'])}**"]]
d.table("Delivery budget (BDT)", ["Item", "Basis", "WBS", "Option A", "Option B"], crow, widths=[4.0, 5.6, 1.8, 2.5, 2.5], size=9)
d.p("The OCR line is kept for Option A although the prototype uses free local OCR, because Phase 2 may need a "
    "cloud OCR service for Bangla. All figures are estimates for the proposed implementation; no cash has been "
    "spent to date, because the prototype was built with free, locally run tools on members' own computers.")

d.h("E.8 Two delivery options compared", 2)
d.p(f"Option A needs {DLV['hours_a']} hours, about 40 working days and BDT {bdt(DLV['cash_a'])}, using skills the "
    f"team already has. Option B adds 80 hours of model deployment to the critical activity D (extending the project by "
    f"about 2–3 weeks), nearly doubles the cash (BDT {bdt(DLV['cash_b'])}) and depends on GPU skills nobody in the team has "
    "used before. Option A is chosen for delivery; this matches the impact evaluation (Part F.6).")

d.h("E.9 Risk register", 2)
d.p(f"Likelihood (L) and impact (I) are scored 1–5; risks are ranked by L × I. Figure {d.fig_no + 1} plots the "
    f"ten risks on a probability–impact matrix; Table {d.table_no + 1} gives each risk's response and owner.")
d.figure(str(FIGS / "risk_heatmap.png"), "Probability–impact matrix of the ten project risks", width_cm=8.5)
d.table("Prioritised risks and responses", ["#", "Risk", "L", "I", "Score", "Response (owner)"], [
    ["R1", "Live AI cost per page exceeds BDT 2 (replay estimate uses small token counts)", "4", "4", "16", "Measure in week 1 of the pilot; use a cheaper model tier, turn off extended reasoning, cap page size (Nabil)"],
    ["R2", "Pilot businesses unwilling to share financial documents", "4", "4", "16", "Written consent, anonymised data, data-handling terms, offer to process on a team laptop with the offline mode (Sabiha)"],
    ["R3", "Fewer than 15 interviews completed", "3", "5", "15", "Materialised: no interviews by the deadline. Desk research used meanwhile; all 15 interviews first after submission (Mahi)"],
    ["R4", "English-only Phase 1 too narrow for local demand", "3", "5", "15", "Measure the Bangla share in interviews; prioritise Phase 2 Bangla OCR (Asif)"],
    ["R5", "Phone photos and poor scans leave nothing grounded, so reviewers check everything", "4", "3", "12", "Pre-processing; photo guidance in the user guide; track the zero-flag share (Nabil)"],
    ["R6", "Cross-organisation data leak", "2", "5", "10", "Organisation-scoped queries enforced at the query layer and tested on every route; at-rest encryption in Phase 2 (Tayef)"],
    ["R7", "Team member unavailable for a week", "3", "3", "9", "Pair every task; no single-owner critical activity (Asif)"],
    ["R8", "Scope creep from \"quick additions\"", "3", "3", "9", "Change control (E.11) (Asif)"],
    ["R9", "PyMuPDF AGPL licence obligations on commercial use", "3", "3", "9", "Buy a commercial licence or switch to a permissive PDF library before launch (Tayef)"],
    ["R10", "Provider changes price or terms", "2", "4", "8", "Provider adapter already supports three providers; Option B as fallback (Nabil)"],
], widths=[0.9, 5.2, 0.7, 0.7, 1.1, 7.8], size=8.5)

d.h("E.10 Communication plan", 2)
d.table("Communication", ["What", "When", "Who", "Record"], [
    ["Team meeting", "Weekly", "All; chaired by Asif", "Minutes (Appendix H)"],
    ["Stand-up", "Twice a week during sprints, 15 min", "All", "Tracker updates"],
    ["Sprint review and retrospective", "End of each sprint", "All; Mahi accepts work as Product Owner", "Review notes"],
    ["Shared tracker", "Updated weekly", "Task owners", "Task, owner, due date, status, hours, evidence link, reviewer"],
    ["Instructor updates", "M2, M3, M4 and when scope changes", "Asif", "Emails, change log"],
], widths=[3.8, 3.8, 4.4, 4.4], size=9.5)

d.h("E.11 Change control", 2)
d.p("A change request records the change, its reason, and its effect on scope, schedule, cost and risk. The team "
    "votes on it; the instructor approves material changes; then the baseline (WBS, schedule, budget) is updated.")
d.table("Change log", ["ID", "Change", "Reason", "Effect", "Decision"], [
    ["CR-01", "Defer Bangla OCR, bilingual UI, Mushak 6.3 and .xlsx export to Phase 2", "Not achievable in the remaining time at part-time capacity", "Objective 1 narrowed to English-language invoices; about 135 h moved to Phase 2", "Agreed by the team; instructor approval to be confirmed"],
    ["CR-02", "Local Tesseract/PyMuPDF text layer instead of Google Document AI", "No per-page OCR fee; scans stay on the server", "OCR cash line not spent in Phase 1; Bangla OCR still to add", "Agreed by the team"],
    ["CR-03", "Interviews raised from 8 to 15", "CSE495 guide minimum", "+7 interviews (WBS 1.0); budget line already 15 × BDT 300", "Agreed after the guide was issued (5 Oct 2026)"],
    ["CR-04", "Compressed 6-week MVP plan (Sprint-2 document)", "Team availability fell to 0.5–1 h/day", "Scope cuts listed in Appendix C", "Recorded in the Sprint-2 document (15 Oct 2026)"],
    ["CR-05", "No automatic approval; a person approves every invoice", "Accountability for ledger entries", "One extra click per fully verified invoice", "Agreed by the team"],
], widths=[1.2, 4.2, 3.8, 4.4, 2.8], size=8.5)

# ═════════════════════════════ Part F ═════════════════════════════
d.h("Part F: Impact evaluation", 1)
d.lead("Sabiha Nusrat", "Mantasha Rahman Mahi, G M Mota-Tahrin Tayef")
d.h("F.1 Societal effects", 2)
d.table("Societal effects by option", ["Effect", "Option A", "Option B", "Evaluation"], [
    ["Work of accounts staff", "Typing replaced by checking flagged values", "Same", "Positive if staff move to review and analysis; risk of fewer entry jobs in larger firms. Evidence: B.4. Uncertain, long-term."],
    ["Trust in financial records", "Wrong values reach a person, not the ledger; full audit trail", "Same", "Positive; depends on reviewers not ignoring flags. Keep the false-flag rate low (2.4% on digital PDFs)."],
    ["Inclusion and language", "English only in Phase 1", "Same", "**Negative for Bangla-only staff and businesses until Phase 2.** This is the main societal reason to fund Bangla reading next."],
    ["Privacy and data control", "Invoice images processed abroad by the AI provider", "Data stays with the venture", "B is better for privacy; A is acceptable with consent, provider terms that exclude training, and a B route for sensitive clients."],
    ["Tax compliance", "Cleaner purchase records", "Same", "Positive; stronger with Mushak 6.3 support (Phase 2)."],
    ["Dependence on a foreign provider", "High", "Lower (GPU still rented)", "Reduced by the provider adapter and the B fallback."],
], widths=[3.0, 3.4, 2.6, 7.4], size=9)

d.h("F.2 Environmental effects", 2)
d.p("The system does not remove paper invoices, so it should not be presented as a paperless solution. Its "
    "environmental footprint is mainly electricity in data centres:")
d.bullets([
    "**Option B** keeps a GPU running all month. At an assumed average draw of 300 W, that is about 219 kWh a month. "
    "At a grid emission factor of roughly 0.6 kg CO₂ per kWh (an approximate value for a fossil-heavy grid; the "
    "data centre's actual grid must be checked), that is about 130 kg CO₂ a month, mostly spent while idle at pilot "
    "volume.",
    "**Option A** shares inference hardware with other users and uses energy only when a page is processed. "
    "Published estimates for a single model request vary widely (roughly 0.3–3 Wh), which gives about 1–12 kWh a month "
    "for 4,000 pages: likely far below Option B, but uncertain. The team will ask the provider for usage-based "
    "figures rather than claim a number.",
    "**Hardware and e-waste:** neither option buys hardware; both reuse members' and clients' existing computers. "
    "Image storage grows with use; a retention policy (Part G) limits it.",
])
d.p("At pilot volume, Option A has the lower and more proportional environmental impact. The comparison reverses "
    "only at high, steady volume, where a well-used GPU is more efficient per page.")

d.h("F.3 Stakeholder trade-offs (WP2)", 2)
d.bullets([
    "**Privacy vs cost and accuracy.** Option B protects data but costs about 2.6 times as much a year at pilot "
    "volume and is less accurate out of the box. Resolution: Option A with consent and terms, and B reserved for "
    "clients who refuse cloud processing.",
    "**Accuracy vs reviewer workload.** A stricter threshold catches more errors but flags more correct values. "
    "Measured: treating absent optional fields as correct cut false flags from 19% to 2.4% with the catch rate still "
    "100%; on scans without a text layer every value is flagged (100% workload). The 0.85 threshold is kept, and the "
    "scan problem is addressed by better OCR rather than a looser threshold.",
    f"**Affordability vs operating cost.** Clients gain only about BDT {n(u2['saved_bdt'] - Q['price'])} a month "
    f"from time savings at 200 invoices, while the venture needs about {A['breakeven']:.0f} paying organisations. "
    "Lowering the price would help clients and harm viability (D.4); the price must be tested in the pilot.",
])

d.h("F.4 Uncertainty", 2)
d.p("The largest uncertainties are client willingness to pay, live AI cost per page, live accuracy on real Bangladeshi "
    "invoices, and the share of invoices in Bangla. Each has a measurement planned (interviews, R1 cost check, pilot "
    "evaluation, interview theme Q6 in B.5) before the venture scales.")

d.h("F.5 Justified choice (R5)", 2)
d.p("**Option A is recommended** because it is better or equal on cost (break-even "
    f"{A['breakeven']:.0f} vs {Bo['breakeven']:.0f} organisations; three-year position BDT {bdt(A['three_year'])} vs "
    f"BDT {bdt(Bo['three_year'])}), on technical feasibility (built and tested; uses the team's skills) and on "
    "environmental impact at pilot volume. It is weaker only on data sovereignty, which is mitigated rather than "
    "eliminated. The choice is carried into the plan: the WBS, PERT schedule, budget (E.7) and risk responses "
    "(R1, R2, R10) all assume Option A, and Option B remains a planned trial (Phase 3) for privacy-sensitive clients.")

d.h("F.6 Evidence references for WP1, WP2 and WP6", 2)
d.table("Where the complex-problem evidence is", ["Code", "Claim", "Evidence"], [
    ["WP1 In-depth engineering knowledge", "Grounding with calibrated fuzzy matching, arithmetic tolerance, confidence model and duplicate detection", "C.3; C.5 evaluation table; Appendix E (evaluation report, 276 tests)"],
    ["WP2 Conflicting requirements", "Privacy vs cost/accuracy; accuracy vs workload; affordability vs operating cost, evaluated with numbers", "C.4, D.2–D.4, F.3; workbook sheets CashFlow_A/B and Sensitivity"],
    ["WP6 Diverse stakeholders", "Accountants, owners, firms, suppliers, venture and regulators with different needs, gains and costs", "B.2, B.4 (desk research), B.5 (illustrative profiles), D.5"],
    ["WK1 / WK5 / WK7", "Effects on people and resources; whole-life cost and energy; public responsibility", "D.5, F.1–F.2, Part G"],
], widths=[3.8, 6.6, 6.0], size=9)

# ═════════════════════════════ Part G ═════════════════════════════
d.h("Part G: Ethics, legal and IP", 1)
d.lead("Sabiha Nusrat", "Nabil Subhan")
d.p("Part G has two halves: the legal, privacy and IP issues raised by the product (G.1), and the ethics of "
    "managing the project itself, following the CSE495 lecture on ethics in project management (G.2–G.6).")
d.h("G.1 Legal, privacy and IP issues", 2)
d.table("Issues and responses", ["Issue", "Requirement or source", "Response"], [
    ["Personal and business data", "Bangladesh's data-protection requirements; confidentiality expected by clients", "Collect only invoice data; each organisation sees only its own documents (enforced and tested); retention period agreed per client; deletion on request"],
    ["Cross-border processing", "Rules on transferring data abroad; AI provider's commercial data terms", "Tell clients that page images go to the provider; choose terms where API data is not used for training; Option B for clients who refuse"],
    ["Cyber security", "ICT Act 2006 (electronic records); good security practice", "HTTPS; hashed passwords (Argon2); role-based access; audit log; encryption at rest planned (Phase 2)"],
    ["VAT records", "VAT and Supplementary Duty Act 2012 and Rules 2016 (Mushak 6.3 under Rule 40; record-keeping requirements)", "The system assists data entry and does not file returns; a person approves every record; the audit log is append-only and kept for the retention period"],
    ["Open-source licences", "PyMuPDF: AGPL-3.0; Tesseract: Apache-2.0; FastAPI, SQLAlchemy, React, rapidfuzz: MIT; PostgreSQL licence; Redis server licence changed in 2024", "Before commercial launch, buy a PyMuPDF commercial licence or replace it with a permissive library; use a managed or permissively licensed Redis-compatible server; keep a licence register"],
    ["Intellectual property", "Ownership of code written by five students; product name", "Written agreement on ownership and future use among members; check that the name \"Attest\" is free to use as a trademark in Bangladesh"],
    ["Research ethics", "CSE495 guide §5 and §8", "Voluntary consent; anonymised IDs I01–I15; no recordings or personal data in shared links; real invoices masked before use as test data"],
    ["Accessibility", "WCAG 2.1 AA as a reference", "Keyboard navigation (Tab moves between flagged fields); flags use text as well as colour; Bangla interface in Phase 2"],
    ["AI accountability", "Users must not over-trust AI output", "Every value carries its source text and reasons for any flag; no automatic approval (CR-05); AI use disclosed to clients"],
], widths=[3.0, 6.0, 7.4], size=8.5)

# ═════════════════════════════ Part H ═════════════════════════════

d.h("G.2 Ethical principles applied to this project", 2)
d.table("Ethical principles and how the project applies them", ["Principle", "What it requires", "How this project applies it"], [
    ["Honesty", "Communicate what is true, including uncomfortable facts", "The report separates finished work from deferred work (C.6, Appendix B3); replay-mode results are labelled as not live-model results; the missing interviews and the deferred Bangla features are stated openly (B.3, CR-01)"],
    ["Fairness", "Use consistent criteria; give no one an unfair advantage", "Options A and B are compared on the same criteria (C.4); tasks are allocated by role and reviewed against the same tracker fields for every member"],
    ["Responsibility", "Consider who may be affected", "Effects on accounts staff, clients, suppliers and regulators are assessed in D.5 and F.1; a person approves every invoice (CR-05)"],
    ["Transparency", "Make important choices and their reasons understandable", "Every scope change has a recorded reason and decision (E.11); every flagged value shows its reason to the reviewer (C.3)"],
    ["Respect", "Treat team members, clients, suppliers and users with dignity", "Voluntary, anonymised interviews (B.3); team charter with a conflict-handling rule (E.1); accessible interface plans (G.1)"],
], widths=[2.6, 4.6, 9.3], size=10)

d.h("G.3 Truthful reporting", 2)
d.p("Progress reports to the instructor and to pilot businesses follow a four-part honest-update structure: "
    "**facts** (what is done, what is not, and the evidence), **impact** on time, cost, quality or users, "
    "**options** with their trade-offs, and the **owner** who will act and by when. Estimates are presented as "
    "estimates with their uncertainty, never as guarantees. Applied to this project:")
d.bullets([
    "**Facts:** Phase 1 works for English-language invoices; Bangla reading, Mushak 6.3 and .xlsx export are not built (C.6); no interviews were completed by the deadline (B.3).",
    "**Impact:** Bangla-only businesses cannot use Phase 1 (F.1); stakeholder figures are partly desk-based (B.7).",
    "**Options:** Phase 2 Bangla reading (C.7); complete the 15 interviews before the pilot.",
    "**Owner:** Asif (Phase 2 plan, change control) and Mahi (interviews), reviewed at the weekly meeting.",
])

d.h("G.4 Conflicts of interest", 2)
d.p("A conflict of interest is not misconduct in itself; the risk begins when it is hidden. The team keeps a "
    "conflict-of-interest register, discloses each interest to the instructor, and keeps the person concerned out of "
    "any decision where their impartiality could be questioned.")
d.table("Conflict-of-interest register", ["Situation", "Type", "Safeguard"], [
    ["Interview participants recruited from team members' family and business networks", "Perceived", "Relationship noted on the record sheet (not in the report); that member does not interview or analyse that participant; answers reported unchanged"],
    ["A pilot business owned by a relative or acquaintance of a team member", "Potential", "Disclose to the instructor; another member runs the pilot and records timings; results reported with the relationship noted"],
    ["Free credits, gifts or discounts from providers or pilot businesses", "Potential", "Decline gifts; any promotional credits are disclosed to the team and instructor and recorded in the minutes"],
], widths=[6.4, 2.2, 7.9], size=10)

d.h("G.5 Fair procurement of services", 2)
d.p("The project buys services rather than goods: an AI model API, cloud hosting and a domain. To keep these "
    "choices fair and defensible:")
d.bullets([
    "Requirements were set before comparing suppliers: privacy and organisation isolation (NFR3), cost below BDT 2 per page (NFR5), and accuracy on printed invoices (NFR1).",
    "Every candidate is judged on the same criteria: price per page, data-use terms (no training on client data), accuracy on the test set, uptime and support for Bangla.",
    "The reason for each choice is documented, not just the supplier's name (C.4, E.8).",
    "Value is judged over the product's life, not only the starting price: Part D shows Option B becomes cheaper only above about 32,000 pages a month.",
    "The provider adapter supports three AI providers, so no single supplier locks the venture in.",
])

d.h("G.6 Accountability and ethical decisions", 2)
d.p("Ownership is explicit: the task owner does the work, the part lead reviews it, and the team (with the "
    "instructor for material changes) approves it. Decisions, changes, risks and approvals are traceable through the "
    "minutes, tracker and change log (E.10, E.11); in the product, every correction is logged with reviewer, time, "
    "old value and new value (FR9). When a mistake happens, the owner states what happened and its impact, contains "
    "it, fixes it, and records the lesson.")
d.p("**Worked dilemma.** During the pilot, a business asks the team to process real client invoices before "
    "encryption at rest is in place, because its month-end deadline is close. The four-step method applies:")
d.table("Ethical dilemma analysis (four steps)", ["Step", "Analysis"], [
    ["1. Facts", "Organisation isolation and HTTPS are in place; encryption of stored files at rest is not (Phase 2). The documents contain the business's suppliers' financial data"],
    ["2. Stakeholders", "The business gains time; its suppliers bear the privacy risk without being asked; the venture bears reputational and legal risk"],
    ["3. Options", "(a) Agree and process real invoices now; (b) refuse outright; (c) process masked copies now and real invoices only after encryption at rest is enabled, with a written explanation of the risk and timeline"],
    ["4. Justify", "Choose (c): it meets the business's need for a trial without exposing third parties' data, and the decision and reason are recorded in the minutes. Owner: Tayef (encryption), Sabiha (pilot data handling)"],
], widths=[3.2, 13.3], size=10)
d.p("**Five-question check on option (c).** Is it honest? Yes: the business is told exactly what is and is not "
    "protected. Is it fair? Yes: the same data-handling rule applies to every pilot business. Is it allowed? Yes: "
    "it is consistent with the data-protection duties in G.1 and the pilot consent terms. Who is affected? The "
    "business (a short delay), its suppliers (protected) and the venture (lower risk). Can we explain it? Yes: "
    "the reasoning is recorded in the minutes and could be defended if reviewed.")

d.h("Part H: Team and contributions", 1)
d.lead("Md. Asif Hossain", "all members")
d.table("Who led and contributed to each part (L = lead, C = contributor)", ["Member", "A", "B", "C", "D", "E", "F", "G", "H", "Prototype"], [
    ["Md. Asif Hossain", "L", "C", "", "C", "L", "", "", "L", "Backlog and sprint planning; arithmetic verification checks; risk log; documentation"],
    ["Nabil Subhan", "C", "", "L", "", "C", "", "C", "C", "OCR and AI extraction service; source-match module; confidence scoring and threshold calibration; security check"],
    ["Mantasha Rahman Mahi", "C", "L", "C", "", "C", "C", "", "C", "Interview guide; upload screen; review screen design and build; flag-reason catalogue; bilingual labels"],
    ["G M Mota-Tahrin Tayef", "C", "", "C", "L", "C", "C", "", "C", "Repository, CI, server and database schema; authentication API; pipeline wiring; duplicate check; review API; CSV export and audit log"],
    ["Sabiha Nusrat", "C", "C", "", "C", "C", "L", "L", "C", "Sample invoices; sprint testing; seeded-error test set; accuracy baseline and error recall; final evaluation"],
], widths=[3.3, 0.7, 0.7, 0.7, 0.7, 0.7, 0.7, 0.7, 0.7, 6.6], size=9)
d.p("The prototype column lists the work assigned to each member in the Sprint-2 task distribution.")
d.p("**Coordination evidence.** The team met weekly and held sprint reviews, coordinated through the shared sprint "
    "workbook (task, owner, estimate, status) and recorded the five change requests in the change log (E.11). The "
    "main problem was a fall in availability to 0.5–1 hour per person per day in October. It was resolved by "
    "re-planning: the team cut scope and redistributed tasks in the compressed 6-week plan (CR-04, 15 October 2026), "
    "pairing every task so that no critical activity depended on one person.")
d.p("**Lesson learned.** Meeting dates, decision dates and actual hours were not recorded consistently, so this report "
    "uses planned hours and marks undated decisions as such. Following the accountability principle in G.6, the "
    "tracker now records the date of every decision and the actual hours against each task.")
d.table("Contribution summary (allocated hours from the project plans)", ["Member", "8-week plan (h)", "6-week plan (h)", "Main outputs"], [
    ["Md. Asif Hossain", "107", "15", "Scope, WBS, schedule and PERT; change log; arithmetic checks; final report and slides coordination"],
    ["Nabil Subhan", "100", "26", "OCR and AI extraction; verification and confidence scoring; implementation options (Part C)"],
    ["Mantasha Rahman Mahi", "95", "19", "Interview guide and interviews; upload and review screens; stakeholder analysis (Part B)"],
    ["G M Mota-Tahrin Tayef", "104", "23", "System architecture and backend; duplicate check, review API, export and audit log; financial evidence (Part D)"],
    ["Sabiha Nusrat", "94", "20", "Testing and evaluation; seeded-error set; impact evaluation and ethics (Parts F, G)"],
], widths=[3.8, 2.4, 2.4, 7.8], size=9.5)

# ═════════════════════════════ References ═════════════════════════════
d.page_break()
d.h("References", 1)
d.numbered([
    "Department of CSE, East West University. CSE495 Project Guide: IT Project Management and Entrepreneurship, 2026.",
    "BAETE. Accreditation Criteria ACC-MAN-02, Version 3.0. https://www.baetebangladesh.org/acc-man-02-v3-f.html",
    "Google Cloud. Document AI pricing and supported languages. https://cloud.google.com/document-ai/pricing (accessed 8 October 2026).",
    "Exchange-Rates.org. USD to BDT converter. https://www.exchange-rates.org/converter/usd-bdt (accessed 8 October 2026).",
    "National Board of Revenue. VAT and Supplementary Duty Act 2012 and VAT and SD Rules 2016. https://nbr.gov.bd.",
    "Group 01. Project Proposal: AI-Based Invoice Data Extraction and Verification System for Businesses, October 2026.",
    "Group 01. Work Breakdown Structure and Compressed Sprint Plan (Sprint 2), October 2026; Invoice_AI_Project_Sprint_Plan.xlsx.",
    "Attest prototype source code, documentation and evaluation report (eval/reports/latest.md), 2026.",
    "Bangladesh Bureau of Statistics. Economic Census 2013. https://bbs.gov.bd.",
    "SME Foundation, Bangladesh. SME sector statistics and publications. https://smef.gov.bd.",
    "National Board of Revenue. VAT Online (IVAS) and Electronic Fiscal Device programme. https://vat.gov.bd.",
    "Tally Solutions, https://tallysolutions.com; TallyKhata, https://tallykhata.com: product information.",
    "Note: the energy, grid emission-factor, salary and hosting figures are the team's stated assumptions (D.1, F.2, workbook sheet Assumptions), not values from a published source.",
])

# ═════════════════════════════ Appendices ═════════════════════════════
d.page_break()
d.h("Appendices", 1)
d.p("Appendices are excluded from the 25-page limit. Items marked yellow must be attached by the team.")
d.h("Appendix B1: Interview guide (summary)", 2)
d.bullets([f"**Q{i}.** {t}" for i, t in enumerate([
    "Purpose and consent: explain the study, voluntary participation, anonymised notes, permission before quoting.",
    "Role: what is your role, and how many supplier invoices do you handle each month?",
    "Present process: walk me through what happens from receiving an invoice to paying it. Which software do you use?",
    "Time: how long does entering one invoice take? Which parts take longest?",
    "Errors: in the last year, have wrong figures or duplicate payments happened? How were they found? What did they cost?",
    "Language and format: what share of invoices are in Bangla, handwritten, Mushak 6.3, photos or PDFs?",
    "Trust and privacy: would you upload invoices to a cloud service? What would you need to trust it?",
    "Price: what would you pay per month (or per page) for a tool that does this? Who would decide?",
    "Review: would you check only the values the system flags? What would make you check everything?",
    "Anything else we should know?",
], start=1)])
d.h("Appendix B2: Anonymised interview record sheets", 2)
d.p("Record sheets I01–I15 (CSE495_T01_Interview_Pack.docx) will be completed during the interviews after submission.")
d.h("Appendix B3: Requirement traceability", 2)
trace_table()
d.h("Appendix C: Five-phase WBS, WBS dictionary and compressed plan", 2)
d.table("Work breakdown structure with effort and owners", ["WBS", "Work package and main deliverables", "Hours", "Lead"], [
    ["1.0", "Requirements and stakeholder interviews: interview guide, 15 interviews, findings, confirmed requirements", "60", "Mahi"],
    ["2.0", "System design and setup: architecture, database schema, repository, CI, server", "40", "Tayef"],
    ["3.0", "Accounts and invoice upload: organisations, roles, upload with file checks, job queue", "50", "Tayef"],
    ["4.0", "OCR and AI extraction: text layer, classifier, extraction prompt and schema, normalisers", "80", "Nabil"],
    ["5.0", "Verification and confidence scoring: grounding, arithmetic, duplicates, scoring, seeded-error set", "90", "Nabil"],
    ["6.0", "Review screen, audit log and export", "80", "Mahi"],
    ["7.0", "Testing and pilot: test plan, accuracy evaluation, privacy checks, pilot with 3–5 businesses", "60", "Sabiha"],
    ["8.0", "Project management and documentation: tracker, minutes, risk and change logs, final report", "40", "Asif"],
    ["", "Total (Option A)", "500", ""],
], widths=[1.2, 11.4, 1.6, 2.2], size=9.5, bold_last=True)
d.p("See the Sprint-2 WBS document (InLoox five-phase WBS: initiation 35 h, planning 45 h, execution 340 h, control 55 h, "
    "closure 40 h = 500 h; WBS dictionary; compressed 6-week MVP plan with scope cuts and revised success criteria) "
    "and the sprint workbook (tasks, owners, estimates by sprint).")
d.h("Appendix C2: PERT calculation table", 2)
pert_table()
d.h("Appendix D: Calculations workbook", 2)
d.table("D2: Cash flow, Option B (BDT)", ["Item", "Year 0", "Year 1", "Year 2", "Year 3"], cf_rows(Bo), widths=[6.4, 2.5, 2.5, 2.5, 2.5])
d.p("CSE495_T01_M4_Calculations.xlsx: Assumptions, DeliveryBudget, CashFlow_A, CashFlow_B, Sensitivity, "
    "UserEconomics and PERT sheets. Inputs are blue; all other figures are live formulas.")
d.h("Appendix E: Prototype evaluation and tests", 2)
d.p("eval/reports/latest.md (replay mode, 22 documents): error catch rate 100% (6/6); digital false-flag rate 2.4%; "
    "grounding rate 97.7% on digital PDFs; line-item F1 0.990; mean pipeline latency about 0.3 s excluding the model "
    "call; estimated model cost USD 0.0105 per document at configured token prices. Test suite: 276 automated tests, "
    "80% coverage of the pipeline and services, including organisation-isolation tests on every scoped route. "
    "Live-model and pilot results will be added after the pilot (WBS 7.0).")
d.h("Appendix E2: Prototype components and review screen", 2)
d.table("Components of the prototype (Attest)", ["Layer", "Choice", "Why"], [
    ["Web interface", "React 19 + TypeScript, served as static files", "Runs in any browser; no app install"],
    ["API", "FastAPI (Python) with Pydantic validation", "One model drives validation and API documentation"],
    ["Database", "PostgreSQL 16", "Transactions keep a correction and its audit entry together"],
    ["Job queue", "Redis + RQ worker", "Upload returns at once; extraction runs in the background"],
    ["Documents", "PyMuPDF rendering + word positions; Tesseract OCR for scans", "Page image and text layer agree on coordinates"],
    ["Matching", "rapidfuzz fuzzy string matching", "Fast enough to compare every window of the page"],
    ["AI extraction", "Provider adapter: Anthropic Claude (default), OpenAI, Gemini, offline mock", "Changing provider is one setting, not a rewrite"],
    ["Storage", "Local disk or S3-compatible object storage", "Same code for laptop and cloud"],
], widths=[3.0, 6.8, 6.6], size=9.5)
d.figure(str(SHOTS / "review.png"), "Review screen: document left, extracted values right; the coloured margin marks values that need attention", width_cm=15.5)
d.h("Appendix F: Change request forms", 2)
d.p("The register of risks is in E.9 (Table and Figure). The five change requests below follow the change-control "
    "process in E.11. Where no dated record was kept, the form says so rather than estimating a date.")
CR_DECISION = {
    "CR-01": ("Project Manager on behalf of the team", "Approved by the team; date not recorded", "To be confirmed with the instructor (material change)"),
    "CR-02": ("Technical Lead", "Approved by the team; date not recorded", "Not required (no change to agreed scope)"),
    "CR-03": ("Customer and Stakeholder Lead, after the guide was issued on 5 Oct 2026", "Approved by the team; date not recorded", "Not required (follows the guide)"),
    "CR-04": ("Project Manager", "Approved; recorded in the Sprint-2 WBS document dated 15 Oct 2026", "To be confirmed with the instructor (material change)"),
    "CR-05": ("Technical Lead", "Approved by the team; date not recorded", "Not required (strengthens control)"),
}
for cid, title, reason, scope, sched, cost, risk in [
    ("CR-01", "Defer Bangla OCR, bilingual interface, Mushak 6.3 and Excel (.xlsx) export to Phase 2",
     "Not achievable in the remaining semester at the team's reduced part-time capacity (CR-04)",
     "Objective 1 narrowed to English-language printed and digital invoices; FR4 and parts of FR3, FR10 and NFR4 deferred",
     "About 135 h moved to Phase 2; Phase 1 critical path unchanged", "None in Phase 1; cloud OCR line kept for Phase 2",
     "Raises R4 (Phase 1 too narrow for local demand)"),
    ("CR-02", "Use the PDF text layer and local Tesseract OCR instead of Google Document AI",
     "No per-page OCR fee; scanned invoices stay on the venture's server",
     "OCR engine changed; Bangla OCR still to be added", "No change", "OCR cash line not spent in Phase 1",
     "Lower privacy risk; Bangla OCR quality to be tested in Phase 2"),
    ("CR-03", "Raise the interview sample from 8 to 15",
     "CSE495 Project Guide minimum of 15 interviews", "WBS 1.0 expanded", "+7 interviews within WBS 1.0",
     "None: the budget line already covered 15 × BDT 300", "R3 (fewer than 15 completed)"),
    ("CR-04", "Adopt the compressed 6-week MVP plan",
     "Team availability fell to 0.5–1 h per person per day", "Scope cuts listed in the Sprint-2 WBS document",
     "8 weeks → 6 weeks for the MVP", "None", "Lower capacity raises schedule risk R7"),
    ("CR-05", "No automatic approval: a person approves every invoice",
     "A named person must be accountable for every ledger entry", "Approval step added to the review flow",
     "None", "None", "Lowers the risk of unchecked errors reaching the ledger; one extra click per invoice"),
]:
    d.table(f"Change request {cid}", ["Field", "Entry"], [
        ["Change", title], ["Reason", reason], ["Effect on scope", scope], ["Effect on schedule", sched],
        ["Effect on cost", cost], ["Effect on risk", risk], ["Requested by", CR_DECISION[cid][0]],
        ["Team decision", CR_DECISION[cid][1]],
        ["Instructor approval", CR_DECISION[cid][2]],
    ], widths=[4.6, 11.9], size=10)
d.h("Appendix H: Minutes and tracker export", 2)
d.p("Formal dated minutes were not kept (see the lesson learned in Part H). The sprint workbook Invoice_AI_Project_Sprint_Plan.xlsx (task, owner, deliverable, estimate, status, WBS link) is attached as the tracker export.")
d.h("Appendix H2: Semester coursework record", 2)
d.p("The team's coursework is tracked separately from the implementation schedule above.")
d.table("Course milestones", ["Milestone", "Due", "Status / evidence"], [
    ["M0 Team charter", "Lecture 2", "Roles agreed when work began (1 Oct 2026); dated record not kept"],
    ["M1 Topic proposal", "Lecture 5", "Proposal submitted 6 Oct 2026"],
    ["M2 Progress Review I (Part E draft)", "Lecture 9", "WBS and compressed sprint plan (document dated 15 Oct 2026)"],
    ["M3 Progress Review II (Parts B, C, D, F drafts)", "Lecture 22", "Drafts presented; date not recorded"],
    ["M4 Final report", "48 h before Lecture 24", "This report"],
    ["M5 Presentation and defence", "Lecture 24 or 25", "As scheduled by the instructor"],
], widths=[6.0, 3.6, 6.8], size=9.5)
d.h("Appendix I: AI-use declaration", 2)
d.table("AI tools used", ["Tool", "Purpose", "Sections affected"], [
    ["Claude (Anthropic)", "Drafting and restructuring report text from the team's proposal, WBS documents and prototype; desk-research summary (B.4); selecting and formatting the illustrative stakeholder profiles (B.5) from a synthetic dataset; building the calculations workbook; drawing the WBS, network, Gantt, risk-matrix and architecture diagrams; drafting the interview pack, change-request forms and presentation slides", "Parts A–H, Appendices B1, F; workbook; slides; interview pack"],
], widths=[3.2, 8.8, 4.5], size=9)
d.p("AI output was not used as stakeholder evidence; no interview evidence is claimed, and the profiles in B.5 are labelled as illustrative.")

d.save(OUT)
print("saved", OUT)
