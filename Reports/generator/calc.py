"""Single source of truth for every figure in the M4 report and workbook.

compute() returns plain numbers for the report; build_workbook() writes the same
model to Excel with live formulas so the marker can trace every figure.
"""
from __future__ import annotations

import math

FX = 123  # BDT per USD (proposal §5.1, early Oct 2026)
RATE = 400  # BDT per hour, volunteer labour value (proposal §5.1)

# ── WBS / delivery budget (proposal Table 8 and Table 9, interviews = 15) ─────
WBS = [
    ("1.0", "Requirements and stakeholder interviews", 60),
    ("2.0", "System design and project setup", 40),
    ("3.0", "Accounts and invoice upload", 50),
    ("4.0", "OCR and AI extraction", 80),
    ("5.0", "Verification checks and confidence scoring", 90),
    ("6.0", "Review screen, audit log and export", 80),
    ("7.0", "Testing and pilot with businesses", 60),
    ("8.0", "Project management and documentation", 40),
]
OPTION_B_EXTRA_HOURS = 80  # model deployment and tuning, WBS 4.0
LOW_ADOPTION = [14, 32, 56]  # Q8 x 0.7, rounded

# cash items: (item, basis, WBS, optionA, optionB)
CASH = [
    ("Web hosting server", "USD 24/month x 2 months", "2.0", 6000, 6000),
    ("OCR service", "3,000 pages x USD 1.50/1,000 (Option A, if cloud OCR used)", "4.0", 550, 0),
    ("AI model service", "3,000 pages x ~USD 0.01/page", "4.0 / 7.0", 3700, 0),
    ("GPU server (self-hosted)", "~300 h x USD 0.50/h", "4.0 / 7.0", 0, 18500),
    ("Domain name", "One year", "2.0", 1500, 1500),
    ("Interview logistics", "15 interviews x BDT 300", "1.0", 4500, 4500),
    ("Printing (consent forms, guides)", "Lump sum", "7.0", 500, 500),
]
CONTINGENCY = 0.10

# ── venture assumptions (Q-codes are cited in the report) ─────────────────────
Q = {
    "price": 1500,          # Q1 BDT per organisation per month (to validate)
    "pages": 200,           # Q2 invoice pages per organisation per month
    "ai_cost_a": 1.40,      # Q3 BDT per page, Option A (proposal §5.4)
    "support": 200,         # Q4 BDT support cost per customer per month
    "host_usd": 60,         # Q5 USD/month managed hosting (app, DB, queue, storage)
    "domain": 1500,         # Q5 BDT/year
    "staff": 15000,         # Q6 BDT/month part-time support & operations
    "marketing": 60000,     # Q7 BDT/year
    "customers": [20, 45, 80],  # Q8 average paying organisations, Years 1-3
    "gpu_usd_h": 0.50,      # Q9 USD/hour, always-on GPU for Option B
    "gpu_hours": 730,       # hours per month
    "ai_cost_b": 0.0,       # Option B: no per-page fee
}

# user-side assumptions (U-codes)
U = {
    "manual_min": 6,     # U1 minutes to type one invoice by hand
    "review_min": 2,     # U2 minutes to review one invoice with the system
    "wage": 25000,       # U3 BDT/month accounts assistant
    "work_hours": 208,   # U3 hours/month (26 days x 8 h)
}

# ── PERT (working days) ───────────────────────────────────────────────────────
PERT = [
    # id, wbs, activity, predecessors, a, m, b, owner
    ("A", "1.0", "Requirements and stakeholder interviews", [], 3, 5, 8, "Mahi (lead), Sabiha"),
    ("B", "2.0", "System design and project setup", ["A"], 2, 3, 5, "Tayef (lead), Nabil"),
    ("C", "3.0", "Accounts and invoice upload", ["B"], 3, 5, 8, "Tayef (lead), Mahi"),
    ("D", "4.0", "OCR and AI extraction", ["B"], 5, 7, 11, "Nabil (lead), Tayef"),
    ("E", "5.0", "Verification checks and confidence scoring", ["D"], 6, 8, 12, "Nabil (lead), Asif"),
    ("F", "6.0", "Review screen, audit log and export", ["C", "E"], 5, 7, 10, "Mahi (lead), Tayef"),
    ("G", "7.0", "Testing and pilot with businesses", ["F"], 4, 6, 10, "Sabiha (lead), Mahi"),
    ("H", "8.0", "Final evaluation, report and handover", ["G"], 1, 2, 4, "Asif (lead), all"),
]


def r2(x):
    return round(x + 1e-12, 2)


def pert():
    rows = {}
    for aid, wbs, name, pred, a, m, b, owner in PERT:
        te = (a + 4 * m + b) / 6
        var = ((b - a) / 6) ** 2
        rows[aid] = dict(id=aid, wbs=wbs, name=name, pred=pred, a=a, m=m, b=b, te=te, var=var, owner=owner)
    order = [p[0] for p in PERT]
    for aid in order:
        r = rows[aid]
        r["es"] = max((rows[p]["ef"] for p in r["pred"]), default=0.0)
        r["ef"] = r["es"] + r["te"]
    duration = max(r["ef"] for r in rows.values())
    for aid in reversed(order):
        r = rows[aid]
        succ = [s for s in order if aid in rows[s]["pred"]]
        r["lf"] = min((rows[s]["ls"] for s in succ), default=duration)
        r["ls"] = r["lf"] - r["te"]
        r["float"] = r["ls"] - r["es"]
    critical = [aid for aid in order if abs(rows[aid]["float"]) < 1e-9]
    var = sum(rows[c]["var"] for c in critical)
    sd = math.sqrt(var)
    target = 42.0  # 8.4 working weeks
    z = (target - duration) / sd
    prob = 0.5 * (1 + math.erf(z / math.sqrt(2)))
    return dict(rows=[rows[a] for a in order], duration=duration, critical=critical,
                var=var, sd=sd, target=target, z=z, prob=prob)


def delivery():
    hours_a = sum(h for *_, h in WBS)
    hours_b = hours_a + OPTION_B_EXTRA_HOURS
    sub_a = sum(c[3] for c in CASH)
    sub_b = sum(c[4] for c in CASH)
    cont_a, cont_b = round(sub_a * CONTINGENCY), round(sub_b * CONTINGENCY)
    cash_a, cash_b = sub_a + cont_a, sub_b + cont_b
    return dict(hours_a=hours_a, hours_b=hours_b, labour_a=hours_a * RATE, labour_b=hours_b * RATE,
                sub_a=sub_a, sub_b=sub_b, cont_a=cont_a, cont_b=cont_b, cash_a=cash_a, cash_b=cash_b,
                econ_a=cash_a + hours_a * RATE, econ_b=cash_b + hours_b * RATE)


def fixed_costs(option):
    host = Q["host_usd"] * FX * 12
    base = host + Q["domain"] + Q["staff"] * 12 + Q["marketing"]
    if option == "B":
        base += Q["gpu_usd_h"] * Q["gpu_hours"] * FX * 12
    return base


def cashflow(option, price=None, customers=None, ai_cost=None):
    price = Q["price"] if price is None else price
    customers = Q["customers"] if customers is None else customers
    if ai_cost is None:
        ai_cost = Q["ai_cost_a"] if option == "A" else Q["ai_cost_b"]
    d = delivery()
    setup = d["cash_a"] if option == "A" else d["cash_b"]
    fixed = fixed_costs(option)
    var_cust = (Q["pages"] * ai_cost + Q["support"]) * 12
    years = []
    cum = -setup
    years.append(dict(year=0, receipts=0, setup=setup, variable=0, fixed=0, net=-setup, cum=cum))
    for i, n in enumerate(customers, start=1):
        receipts = n * price * 12
        variable = n * var_cust
        net = receipts - variable - fixed
        cum += net
        years.append(dict(year=i, customers=n, receipts=receipts, setup=0, variable=variable,
                          fixed=fixed, net=net, cum=cum))
    contrib = price * 12 - var_cust
    breakeven = fixed / contrib if contrib > 0 else float("inf")
    payback = None
    for prev, cur in zip(years, years[1:]):
        if prev["cum"] < 0 <= cur["cum"]:
            payback = prev["year"] + (-prev["cum"]) / cur["net"]
    return dict(years=years, fixed=fixed, var_cust=var_cust, contrib=contrib,
                breakeven=breakeven, payback=payback, three_year=years[-1]["cum"])


def sensitivity():
    base = cashflow("A")
    cases = [
        ("Base case", base),
        ("Price -20% (BDT 1,200/month)", cashflow("A", price=Q["price"] * 0.8)),
        ("Adoption -30% (14 / 32 / 56)", cashflow("A", customers=LOW_ADOPTION)),
        ("AI cost doubles (BDT 2.80/page)", cashflow("A", ai_cost=Q["ai_cost_a"] * 2)),
        ("Price -20% and adoption -30%", cashflow("A", price=Q["price"] * 0.8,
                                                  customers=LOW_ADOPTION)),
    ]
    return cases


def crossover_pages():
    gpu_month = Q["gpu_usd_h"] * Q["gpu_hours"] * FX
    return gpu_month, gpu_month / (Q["ai_cost_a"] - Q["ai_cost_b"])


def user_econ(invoices, manual=None):
    manual = U["manual_min"] if manual is None else manual
    hourly = U["wage"] / U["work_hours"]
    saved_h = invoices * (manual - U["review_min"]) / 60
    return dict(hourly=hourly, saved_h=saved_h, saved_bdt=saved_h * hourly)


def compute():
    return dict(pert=pert(), delivery=delivery(), A=cashflow("A"), B=cashflow("B"),
                sens=sensitivity(), crossover=crossover_pages(),
                user200=user_econ(200), user400=user_econ(400), user200_10=user_econ(200, manual=10))


# ── workbook with live formulas ──────────────────────────────────────────────
def build_workbook(path):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    H = Font(bold=True, color="FFFFFF")
    HF = PatternFill("solid", fgColor="1F3864")
    IN = PatternFill("solid", fgColor="DDEBF7")
    B = Font(bold=True)

    def header(ws, row, values):
        for i, v in enumerate(values, start=1):
            c = ws.cell(row=row, column=i, value=v)
            c.font, c.fill = H, HF
            c.alignment = Alignment(wrap_text=True, vertical="top")

    def widths(ws, ws_widths):
        for i, w in enumerate(ws_widths, start=1):
            ws.column_dimensions[get_column_letter(i)].width = w

    # Assumptions
    ws = wb.active
    ws.title = "Assumptions"
    ws["A1"] = "CSE495 Group 01 - Calculations workbook (M4). Blue cells are inputs; every other figure is a formula."
    ws["A1"].font = B
    header(ws, 3, ["Code", "Assumption", "Value", "Unit", "Source / status"])
    rows = [
        ("FX", "Exchange rate", FX, "BDT per USD", "Exchange-Rates.org, accessed 8 Oct 2026 (proposal ref. 2)"),
        ("RATE", "Volunteer labour value", RATE, "BDT per hour", "Assumed entry-level developer rate; benchmark to be cited"),
        ("Q1", "Subscription price per organisation", Q["price"], "BDT per month", "ASSUMPTION - validate with interview evidence (willingness to pay)"),
        ("Q2", "Invoice pages per organisation", Q["pages"], "pages per month", "ASSUMPTION - validate with interview evidence"),
        ("Q3", "AI + OCR cost per page, Option A", Q["ai_cost_a"], "BDT per page", "Proposal §5.4 (BDT 0.18 OCR + 1.23 AI); prototype replay estimate BDT 1.29/document; live measurement pending"),
        ("Q4", "Customer support cost", Q["support"], "BDT per customer per month", "ASSUMPTION"),
        ("Q5a", "Managed hosting (app, database, queue, storage)", Q["host_usd"], "USD per month", "ASSUMPTION based on small managed-cloud plans"),
        ("Q5b", "Domain name", Q["domain"], "BDT per year", "Proposal Table 9"),
        ("Q6", "Part-time support and operations staff", Q["staff"], "BDT per month", "ASSUMPTION"),
        ("Q7", "Marketing and sales", Q["marketing"], "BDT per year", "ASSUMPTION"),
        ("Q8a", "Average paying organisations, Year 1", Q["customers"][0], "organisations", "ASSUMPTION - adoption"),
        ("Q8b", "Average paying organisations, Year 2", Q["customers"][1], "organisations", "ASSUMPTION - adoption"),
        ("Q8c", "Average paying organisations, Year 3", Q["customers"][2], "organisations", "ASSUMPTION - adoption"),
        ("Q9", "GPU server price, Option B", Q["gpu_usd_h"], "USD per hour", "Proposal Table 9"),
        ("Q9h", "GPU hours per month (always on)", Q["gpu_hours"], "hours", "24 h x 365 / 12"),
        ("Q3b", "Per-page cash cost, Option B", Q["ai_cost_b"], "BDT per page", "Self-hosted: covered by GPU fixed cost"),
        ("U1", "Manual entry time per invoice", U["manual_min"], "minutes", "ASSUMPTION - validate in interviews / pilot timing"),
        ("U2", "Review time per invoice with the system", U["review_min"], "minutes", "ASSUMPTION - NFR4 target is under 2 minutes for a flagged invoice"),
        ("U3a", "Accounts assistant salary", U["wage"], "BDT per month", "ASSUMPTION - validate in interviews"),
        ("U3b", "Working hours per month", U["work_hours"], "hours", "26 days x 8 h"),
        ("CONT", "Contingency on delivery cash", CONTINGENCY, "share", "Proposal §5.3"),
    ]
    ref = {}
    for i, (code, name, val, unit, src) in enumerate(rows, start=4):
        ws.cell(row=i, column=1, value=code)
        ws.cell(row=i, column=2, value=name)
        c = ws.cell(row=i, column=3, value=val)
        c.fill = IN
        ws.cell(row=i, column=4, value=unit)
        ws.cell(row=i, column=5, value=src)
        ref[code] = f"Assumptions!$C${i}"
    widths(ws, [8, 46, 12, 26, 80])

    # Delivery budget
    ws = wb.create_sheet("DeliveryBudget")
    ws["A1"] = "Delivery budget built from the WBS (one-off, Year 0). Volunteer effort is shown separately from cash."
    ws["A1"].font = B
    header(ws, 3, ["WBS", "Work package", "Hours (Option A)", "Hours (Option B)", "Value A (BDT)", "Value B (BDT)"])
    r = 4
    for code, name, h in WBS:
        ws.cell(row=r, column=1, value=code)
        ws.cell(row=r, column=2, value=name)
        ws.cell(row=r, column=3, value=h).fill = IN
        extra = OPTION_B_EXTRA_HOURS if code == "4.0" else 0
        ws.cell(row=r, column=4, value=f"=C{r}+{extra}")
        ws.cell(row=r, column=5, value=f"=C{r}*{ref['RATE']}")
        ws.cell(row=r, column=6, value=f"=D{r}*{ref['RATE']}")
        r += 1
    last = r - 1
    ws.cell(row=r, column=2, value="Total volunteer effort (in kind)").font = B
    for col in "CDEF":
        ws[f"{col}{r}"] = f"=SUM({col}4:{col}{last})"
        ws[f"{col}{r}"].font = B
    effort_row = r
    r += 2
    header(ws, r, ["Cash item", "Basis", "WBS", "Option A (BDT)", "Option B (BDT)"])
    r += 1
    first_cash = r
    for item, basis, w, a, b in CASH:
        ws.cell(row=r, column=1, value=item)
        ws.cell(row=r, column=2, value=basis)
        ws.cell(row=r, column=3, value=w)
        ws.cell(row=r, column=4, value=a).fill = IN
        ws.cell(row=r, column=5, value=b).fill = IN
        r += 1
    last_cash = r - 1
    ws.cell(row=r, column=1, value="Subtotal").font = B
    ws[f"D{r}"] = f"=SUM(D{first_cash}:D{last_cash})"
    ws[f"E{r}"] = f"=SUM(E{first_cash}:E{last_cash})"
    sub = r
    r += 1
    ws.cell(row=r, column=1, value="Contingency")
    ws[f"D{r}"] = f"=ROUND(D{sub}*{ref['CONT']},0)"
    ws[f"E{r}"] = f"=ROUND(E{sub}*{ref['CONT']},0)"
    r += 1
    ws.cell(row=r, column=1, value="Total cash budget").font = B
    ws[f"D{r}"] = f"=D{sub}+D{sub+1}"
    ws[f"E{r}"] = f"=E{sub}+E{sub+1}"
    cash_row = r
    r += 1
    ws.cell(row=r, column=1, value="Total economic cost (cash + volunteer effort)").font = B
    ws[f"D{r}"] = f"=D{cash_row}+E{effort_row}"
    ws[f"E{r}"] = f"=E{cash_row}+F{effort_row}"
    widths(ws, [34, 52, 14, 16, 16, 16])
    cashA = f"DeliveryBudget!$D${cash_row}"
    cashB = f"DeliveryBudget!$E${cash_row}"

    # Cash flows
    def cash_sheet(name, option):
        ws = wb.create_sheet(name)
        ws["A1"] = f"Three-year venture cash flow, Option {option} (BDT, excluding tax, financing and discounting)"
        ws["A1"].font = B
        header(ws, 3, ["Item", "Year 0", "Year 1", "Year 2", "Year 3"])
        cust = [ref["Q8a"], ref["Q8b"], ref["Q8c"]]
        per_page = ref["Q3"] if option == "A" else ref["Q3b"]
        gpu = f"+{ref['Q9']}*{ref['Q9h']}*{ref['FX']}*12" if option == "B" else ""
        ws["A4"] = "Average paying organisations"
        ws["A5"] = "Service receipts"
        ws["A6"] = "Setup payment (delivery cash budget)"
        ws["A7"] = "Variable payments (AI/OCR per page + support)"
        ws["A8"] = "Fixed operating payments"
        ws["A9"] = "Net cash flow"
        ws["A10"] = "Cumulative cash flow"
        ws["B4"], ws["B5"], ws["B6"], ws["B7"], ws["B8"] = 0, 0, f"={cashA if option == 'A' else cashB}", 0, 0
        for j, col in enumerate("CDE"):
            ws[f"{col}4"] = f"={cust[j]}"
            ws[f"{col}5"] = f"={col}4*{ref['Q1']}*12"
            ws[f"{col}6"] = 0
            ws[f"{col}7"] = f"={col}4*({ref['Q2']}*{per_page}+{ref['Q4']})*12"
            ws[f"{col}8"] = (f"={ref['Q5a']}*{ref['FX']}*12+{ref['Q5b']}+{ref['Q6']}*12+{ref['Q7']}{gpu}")
        for col in "BCDE":
            ws[f"{col}9"] = f"={col}5-{col}6-{col}7-{col}8"
        ws["B10"] = "=B9"
        for prev, col in zip("BCD", "CDE"):
            ws[f"{col}10"] = f"={prev}10+{col}9"
        ws["A12"] = "Contribution per organisation per year"
        ws["B12"] = f"={ref['Q1']}*12-({ref['Q2']}*{per_page}+{ref['Q4']})*12"
        ws["A13"] = "Annual operating break-even (organisations)"
        ws["B13"] = "=C8/B12"
        ws["A14"] = "Three-year cumulative position"
        ws["B14"] = "=E10"
        for cell in ("A9", "A10", "A13"):
            ws[cell].font = B
        widths(ws, [46, 14, 14, 14, 14])

    cash_sheet("CashFlow_A", "A")
    cash_sheet("CashFlow_B", "B")

    # Sensitivity (computed values; the scenario inputs are shown)
    ws = wb.create_sheet("Sensitivity")
    ws["A1"] = ("Sensitivity of Option A. Blue cells are the changed inputs for each case; every other "
                "input comes from the Assumptions sheet. Net = customers x (price x 12 - (pages x cost/page "
                "+ support) x 12) - fixed operating payments (CashFlow_A!C8).")
    ws["A1"].font = B
    header(ws, 3, ["Case", "Price (BDT/month)", "Customers Y1", "Customers Y2", "Customers Y3",
                   "AI cost (BDT/page)", "Year 0 net", "Year 1 net", "Year 2 net", "Year 3 net",
                   "3-year cumulative"])
    base_c = [ref["Q8a"], ref["Q8b"], ref["Q8c"]]
    cases = [
        ("Base case", f"={ref['Q1']}", [f"={c}" for c in base_c], f"={ref['Q3']}"),
        ("Price -20%", f"={ref['Q1']}*0.8", [f"={c}" for c in base_c], f"={ref['Q3']}"),
        ("Adoption -30%", f"={ref['Q1']}", LOW_ADOPTION, f"={ref['Q3']}"),
        ("AI cost doubles", f"={ref['Q1']}", [f"={c}" for c in base_c], f"={ref['Q3']}*2"),
        ("Price -20% and adoption -30%", f"={ref['Q1']}*0.8", LOW_ADOPTION, f"={ref['Q3']}"),
    ]
    for i, (name, price, cust, cost) in enumerate(cases, start=4):
        ws.cell(row=i, column=1, value=name)
        ws.cell(row=i, column=2, value=price).fill = IN
        for j, c in enumerate(cust, start=3):
            ws.cell(row=i, column=j, value=c).fill = IN
        ws.cell(row=i, column=6, value=cost).fill = IN
        ws.cell(row=i, column=7, value="=-CashFlow_A!$B$6")
        for j, ccol in zip(range(8, 11), "CDE"):
            ws.cell(row=i, column=j, value=(
                f"={ccol}{i}*($B{i}*12-({ref['Q2']}*$F{i}+{ref['Q4']})*12)-CashFlow_A!$C$8"))
        ws.cell(row=i, column=11, value=f"=SUM(G{i}:J{i})")
    ws["A11"] = "Option B GPU cost per month (BDT)"
    ws["B11"] = f"={ref['Q9']}*{ref['Q9h']}*{ref['FX']}"
    ws["A12"] = "Pages per month at which Option B's GPU equals Option A's per-page cost"
    ws["B12"] = f"=B11/({ref['Q3']}-{ref['Q3b']})"
    ws["A13"] = "Equivalent organisations at Q2 pages each"
    ws["B13"] = f"=B12/{ref['Q2']}"
    widths(ws, [32, 12, 11, 11, 11, 12, 12, 12, 12, 12, 14])

    # User economics
    ws = wb.create_sheet("UserEconomics")
    ws["A1"] = "Economic effect on a client organisation (labour time only; error and duplicate-payment avoidance not included)"
    ws["A1"].font = B
    header(ws, 3, ["Scenario", "Invoices per month", "Manual minutes", "Review minutes", "Hours saved", "Hourly cost (BDT)", "Value of time saved (BDT/month)", "Subscription (BDT/month)", "Net to client (BDT/month)"])
    scen = [("200 invoices, base", 200, ref["U1"]), ("400 invoices, base", 400, ref["U1"]), ("200 invoices, 10-min manual entry", 200, "10")]
    for i, (name, n, manual) in enumerate(scen, start=4):
        ws.cell(row=i, column=1, value=name)
        ws.cell(row=i, column=2, value=n).fill = IN
        ws.cell(row=i, column=3, value=f"={manual}")
        ws.cell(row=i, column=4, value=f"={ref['U2']}")
        ws.cell(row=i, column=5, value=f"=B{i}*(C{i}-D{i})/60")
        ws.cell(row=i, column=6, value=f"={ref['U3a']}/{ref['U3b']}")
        ws.cell(row=i, column=7, value=f"=E{i}*F{i}")
        ws.cell(row=i, column=8, value=f"={ref['Q1']}*IF(B{i}>{ref['Q2']},2,1)")
        ws.cell(row=i, column=9, value=f"=G{i}-H{i}")
    ws["A8"] = "Assumes an organisation above Q2 pages buys two plan units."
    widths(ws, [34, 12, 12, 12, 12, 14, 18, 16, 16])

    # PERT
    ws = wb.create_sheet("PERT")
    ws["A1"] = "PERT schedule for the proposed implementation (working days). te = (a + 4m + b)/6; variance = ((b - a)/6)^2"
    ws["A1"].font = B
    header(ws, 3, ["ID", "WBS", "Activity", "Predecessors", "a", "m", "b", "te", "Variance", "ES", "EF", "LS", "LF", "Total float", "Critical", "Owner"])
    p = pert()
    for i, row in enumerate(p["rows"], start=4):
        ws.cell(row=i, column=1, value=row["id"])
        ws.cell(row=i, column=2, value=row["wbs"])
        ws.cell(row=i, column=3, value=row["name"])
        ws.cell(row=i, column=4, value=", ".join(row["pred"]) or "None")
        for j, k in enumerate("amb", start=5):
            ws.cell(row=i, column=j, value=row[k]).fill = IN
        ws.cell(row=i, column=8, value=f"=(E{i}+4*F{i}+G{i})/6")
        ws.cell(row=i, column=9, value=f"=((G{i}-E{i})/6)^2")
        for j, k in enumerate(["es", "ef", "ls", "lf", "float"], start=10):
            ws.cell(row=i, column=j, value=round(row[k], 2))
        ws.cell(row=i, column=15, value="Yes" if row["id"] in p["critical"] else "No")
        ws.cell(row=i, column=16, value=row["owner"])
    n = 4 + len(p["rows"])
    ws.cell(row=n + 1, column=1, value="Project duration (days)")
    ws.cell(row=n + 1, column=3, value=round(p["duration"], 2))
    ws.cell(row=n + 2, column=1, value="Critical path")
    ws.cell(row=n + 2, column=3, value="-".join(p["critical"]))
    ws.cell(row=n + 3, column=1, value="Critical-path variance (days^2)")
    ws.cell(row=n + 3, column=3, value=f"=SUMIF(O4:O{n-1},\"Yes\",I4:I{n-1})")
    ws.cell(row=n + 4, column=1, value="Standard deviation (days)")
    ws.cell(row=n + 4, column=3, value=f"=SQRT(C{n+3})")
    ws.cell(row=n + 5, column=1, value="P(finish within 42 working days)")
    ws.cell(row=n + 5, column=3, value=f"=NORMSDIST((42-C{n+1})/C{n+4})")
    ws.cell(row=n + 6, column=1, value="ES/EF/LS/LF are from the forward and backward passes on te (computed in calc.py).")
    widths(ws, [6, 6, 40, 12, 5, 5, 5, 8, 9, 8, 8, 8, 8, 10, 8, 22])

    wb.save(path)


if __name__ == "__main__":
    import json
    import sys

    res = compute()
    build_workbook(sys.argv[1])
    p = res["pert"]
    print("PERT duration", round(p["duration"], 2), "critical", p["critical"], "sd", round(p["sd"], 2), "prob", round(p["prob"], 3))
    for r in p["rows"]:
        print(r["id"], round(r["te"], 2), round(r["es"], 2), round(r["ef"], 2), round(r["ls"], 2), round(r["lf"], 2), round(r["float"], 2))
    print("delivery", res["delivery"])
    for k in ("A", "B"):
        cf = res[k]
        print(k, "fixed", cf["fixed"], "var/cust", cf["var_cust"], "contrib", cf["contrib"], "BE", round(cf["breakeven"], 1), "payback", cf["payback"])
        for y in cf["years"]:
            print("  ", {kk: round(v) if isinstance(v, float) else v for kk, v in y.items()})
    for name, cf in res["sens"]:
        print(name, [round(y["net"]) for y in cf["years"]], round(cf["three_year"]), cf["payback"])
    print("crossover", res["crossover"])
    print("user", res["user200"], res["user400"], res["user200_10"])
