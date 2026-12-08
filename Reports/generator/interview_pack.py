"""Builds the interview pack: guide, consent script, 10 questions, record sheets I01–I15."""
from __future__ import annotations

import sys

from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Cm, Pt

from docxkit import Doc

OUT = sys.argv[1]

QUESTIONS = [
    ("Role and volume",
     "What is your role, and roughly how many supplier invoices do you (or your firm) handle in a month?",
     "Role; invoices per month (number)."),
    ("Present process",
     "Walk me through what happens from the moment a supplier invoice arrives until it is paid. Which software or "
     "sheet do you type it into?",
     "Steps; tools used (Excel, Tally, other); who approves payment."),
    ("Time per invoice",
     "How many minutes does it usually take to enter one invoice by hand? Which part takes the longest?",
     "Minutes per invoice; slowest step."),
    ("Errors",
     "In the last 12 months, have wrong figures been entered from an invoice? How were they found, and what did "
     "fixing them cost in time or money?",
     "Yes/no; how found; example and cost (BDT or hours)."),
    ("Duplicate payments",
     "Has the same invoice ever been entered or paid twice? How did you find out?",
     "Yes/no; how often; example amount (BDT)."),
    ("Language and format",
     "Out of every 10 invoices you receive, about how many are in Bangla, handwritten, Mushak 6.3, phone photos, "
     "or PDFs?",
     "Count out of 10 for each format."),
    ("Trust in automatic reading",
     "If a system read invoices for you and showed you only the values it was unsure about, beside the matching "
     "part of the invoice, would you check only those, or everything? What would make you trust it?",
     "Check flagged only / check everything; conditions for trust."),
    ("Privacy and cloud",
     "Would you, or your clients, allow invoices to be uploaded to a cloud service that uses AI? What would you "
     "need to see first (terms, data stays in Bangladesh, deletion, etc.)?",
     "Yes / yes with conditions / no; conditions."),
    ("Price",
     "What is the most you would pay per month for this service, and would you prefer a monthly fee or a price "
     "per invoice page? Who would make that decision?",
     "BDT per month (or per page); preferred model; decision-maker."),
    ("Priorities",
     "From this list, which three matter most to you: Bangla support, Mushak 6.3 support, Excel export, "
     "duplicate warnings, speed, low price, data privacy, mobile photo upload? Anything we missed?",
     "Top three in order; other needs."),
]

GROUPS = [
    ("I01–I07", "Accountants / accounts assistants who enter supplier invoices", 7),
    ("I08–I11", "SME owners / managers who approve payments", 4),
    ("I12–I14", "Partners / managers of small accounting firms", 3),
    ("I15", "VAT consultant or tax practitioner", 1),
]


def group_for(n):
    if n <= 7:
        return GROUPS[0][1]
    if n <= 11:
        return GROUPS[1][1]
    if n <= 14:
        return GROUPS[2][1]
    return GROUPS[3][1]


d = Doc()
d.page_numbers()
d.p("**Stakeholder Interview Pack**", size=16, align="center", after=2)
d.p("AI-Based Invoice Data Extraction and Verification System for Businesses", size=12, align="center", after=2)
d.p("CSE495 Group 01 · Appendix B1 (guide) and B2 (record sheets)", size=11, align="center", after=14)

d.h("1. Purpose and how to use this pack", 1)
d.p("These 15 interviews provide the stakeholder evidence for Part B of the final report (CSE495 Project Guide §5). "
    "Every answer must come from a real, distinct participant who has given consent.")
d.bullets([
    "Interview each participant once, in Bangla or English, for about 20 minutes.",
    "Read the consent script first and record the answer on the record sheet.",
    "Write answers as close to the participant's words as possible; mark exact quotations with quotation marks.",
    "Do not write names, phone numbers, company names or other identifying details on the record sheet.",
    "Keep the list linking IDs to real people separately, with restricted access, and never put it in the report.",
    "Fill in the date and interviewer for every sheet; the guide requires dated, anonymised notes.",
])

d.h("2. Sample plan (15 participants)", 1)
d.table("Participant groups and IDs", ["IDs", "Group", "Number"],
        [[g[0], g[1], str(g[2])] for g in GROUPS] + [["", "Total", "15"]], widths=[2.6, 11.2, 2.4], bold_last=True)
d.p("Recruit through team members' family and business networks, EWU alumni working in accounts, and wholesale and "
    "retail markets in Dhaka. Approach about 20 people to allow for drop-outs.")

d.h("3. Consent script (read aloud)", 1)
d.p("\"We are students of East West University working on a course project about reading supplier invoices "
    "automatically. We would like to ask you 10 questions about how you handle invoices today; it takes about 20 "
    "minutes. Taking part is voluntary, and you can skip any question or stop at any time. We will not record your "
    "name or your company's name, and your answers will be identified only by a code such as I05. With your "
    "permission, we may quote short phrases from your answers in our report without naming you. We will not make "
    "an audio recording unless you agree. Do you agree to take part? May we quote your words anonymously?\"")

d.h("4. Interview questions", 1)
d.table("The 10 interview questions", ["No.", "Topic", "Question", "Record"],
        [[f"Q{i}", t, q, r] for i, (t, q, r) in enumerate(QUESTIONS, start=1)],
        widths=[1.1, 2.6, 8.4, 4.4], size=10)
d.p("Follow-up prompts: \"Can you give an example?\", \"About how much did that cost?\", \"Why?\". Ask Q6 with "
    "the \"out of 10\" framing so answers can be compared across participants.")

d.h("5. Link to the report", 1)
d.table("Where each answer is used", ["Question", "Used in"], [
    ["Q1, Q3", "B.4 findings; D.5 client time savings (assumptions U1, U2); Q2 pages per month"],
    ["Q2", "B.1 present process"],
    ["Q4, Q5", "B.4 findings; D.5 value of avoided errors and duplicate payments"],
    ["Q6", "B.4; justification for Phase 2 Bangla and Mushak 6.3 work (C.7, risk R4)"],
    ["Q7", "NFR4 and the review design; F.1 trust in records"],
    ["Q8", "WP2 privacy vs cost trade-off (F.3); Option A vs B (C.4, F.5); risk R2"],
    ["Q9", "Price assumption Q1 and the sensitivity analysis (D.1, D.4)"],
    ["Q10", "Requirement priorities (B.5) and future work order (C.7)"],
], widths=[2.6, 13.9])

# ── record sheets ─────────────────────────────────────────────────────────
for n in range(1, 16):
    d.page_break()
    d.h(f"Record sheet I{n:02d}", 1)
    d.table(f"Interview I{n:02d}: details", ["Field", "Entry"], [
        ["Participant ID", f"I{n:02d}"],
        ["Stakeholder group", group_for(n)],
        ["Date of interview", ""],
        ["Interviewer / note-taker", ""],
        ["Mode (in person / phone / online) and language", ""],
        ["Consent given (yes / no); quotation permitted (yes / no)", ""],
    ], widths=[6.5, 10.0], size=10)
    t = d.table(f"Interview I{n:02d}: answers", ["No.", "Topic", "Answer (participant's words where possible)"],
                [[f"Q{i}", tp, ""] for i, (tp, _, _) in enumerate(QUESTIONS, start=1)],
                widths=[1.1, 3.4, 12.0], size=10)
    for row in t.rows[1:]:
        row.height = Cm(1.2)
    d.p("Notable quotation (with permission): ________________________________________________", size=10)

d.save(OUT)
print("saved", OUT)
