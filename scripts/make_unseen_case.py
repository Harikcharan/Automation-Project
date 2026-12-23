"""
make_unseen_case.py - a BLIND test case for the Finance Workspace (never used for tuning).

Business: VAIGAI ELECTRIC MART, a partnership firm (2 partners, 3:2) trading in electrical goods
at Madurai, Tamil Nadu. Financial year 1-4-2025 to 31-3-2026.

How it works (simple words):
  1. A plain double-entry ledger (ENTRIES below) is the single source of truth.
  2. Every client document (bills, last year's balance sheet, bank statement, cash book, partners' e-mail)
     is printed FROM that ledger, so documents and answer key agree by construction.
  3. Checks: cash, bank and stock never negative; trial balance agrees; balance sheet agrees.

Output:
  data/invoice_case_2026/vaigai_electric_mart/ATTACH_THIS_FOLDER/         client documents only
  data/invoice_case_2026/vaigai_electric_mart/_ANSWER_KEY_do_not_attach/  answer.json, documents_index.json,
                                                                          answer_key.xlsx, README.md
  UNSEEN_TEST_Vaigai_to_attach/                                           copy of the client documents

Run:  .venv-rag/Scripts/python.exe -X utf8 scripts/make_unseen_case.py
Same seed = same files every time.
"""

import csv
import json
import random
import shutil
import sys
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP, ROUND_CEILING
from pathlib import Path

import pymupdf
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Spacer, Table, TableStyle, PageBreak, KeepTogether

sys.path.insert(0, str(Path(__file__).resolve().parent))
import make_synthetic_business as G  # noqa: E402  (rendering helpers only)

ROOT = Path(__file__).resolve().parent.parent
SLUG = "vaigai_electric_mart"
OUT = ROOT / "data" / "invoice_case_2026" / SLUG
ATTACH = OUT / "ATTACH_THIS_FOLDER"
KEY = OUT / "_ANSWER_KEY_do_not_attach"
ROOT_COPY = ROOT / "UNSEEN_TEST_Vaigai_to_attach"

rng = random.Random(41730)
D = Decimal
M = G.money
f = G.fmt_indian
FY1, FY2 = date(2025, 4, 1), date(2026, 3, 31)
P, e = G.P, G.e
BASE, SMALL, RIGHT = G.BASE, G.SMALL, G.RIGHT
CENTER = ParagraphStyle("ctr", parent=BASE, alignment=1)
MONO = ParagraphStyle("mono", fontName="Courier", fontSize=8, leading=9.6)
MONO_C = ParagraphStyle("monoc", parent=MONO, alignment=1)
MONO_B = ParagraphStyle("monob", parent=MONO, fontName="Courier-Bold")


# ================================================================ parties
STATE_NAME = {"33": "Tamil Nadu", "32": "Kerala", "29": "Karnataka", "27": "Maharashtra"}


def party(name, address, sc, letter="F", registered=True):
    return {"name": name, "address": address, "state": STATE_NAME[sc], "state_code": sc,
            "gstin": G.make_gstin(rng, sc, letter) if registered else ""}


BIZ = party("VAIGAI ELECTRIC MART", "14/3 North Masi Street, Madurai, Tamil Nadu - 625001", "33", "F")
BIZ_PHONE = "0452-2338417"
PARTNERS = ["K. Senthilnathan", "P. Revathi"]
RATIO = {PARTNERS[0]: D(3), PARTNERS[1]: D(2)}
FIXED_CAP = {PARTNERS[0]: D(1050000), PARTNERS[1]: D(700000)}
OPEN_CUR = {PARTNERS[0]: D("38450"), PARTNERS[1]: D("12800")}
IOC_RATE = D("0.06")
SALARY_PM = D(12000)                     # to P. Revathi, the working partner
BANK_NAME = "VAANAVIL BANK LTD"
BANK_BRANCH = "Simmakkal Branch, Madurai"
CA_NO = "502100044177"
FD_NO = "503100881236"
TL_NO = "450200017731"

# items: code -> (description, HSN, unit, cost, list price)  -- all 18% GST
ITEMS = {
    "W15": ("FR PVC Insulated Copper Wire 1.5 sq mm - 90 m coil", "8544", "Coil", D(1180), D(1490)),
    "W25": ("FR PVC Insulated Copper Wire 2.5 sq mm - 90 m coil", "8544", "Coil", D(1840), D(2320)),
    "SW": ("Modular Switch 6A 1-Way (box of 20)", "8536", "Box", D(520), D(675)),
    "MCB": ("MCB 32A Single Pole C-Curve", "8536", "Nos", D(165), D(215)),
    "DB": ("8-Way SPN Distribution Board (double door)", "8537", "Nos", D(1350), D(1720)),
    "FAN": ("Ceiling Fan 1200 mm Sweep", "8414", "Nos", D(1650), D(2090)),
    "CON": ("PVC Conduit Pipe 25 mm - 3 m length", "3917", "Length", D(68), D(89)),
    "SPK": ("Spike Guard 4+1 Socket, 2 m cord", "8536", "Nos", D(285), D(369)),
}
GST_RATE = 18
OPEN_QTY = {"W15": 40, "W25": 25, "SW": 50, "MCB": 120, "DB": 18, "FAN": 30, "CON": 300, "SPK": 45}
CLOSE_TARGET = {"W15": 35, "W25": 22, "SW": 45, "MCB": 110, "DB": 15, "FAN": 42, "CON": 260, "SPK": 44}
OBSOLETE = {"FAN": (18, D(1100), "older non-star-rated model, dealers no longer want it"),
            "SPK": (30, D(240), "cartons got wet in the October rains, will sell only at a discount")}

SUPPLIERS = {
    "KONGU": party("Kongu Cables Pvt Ltd", "SF No. 212, Avinashi Road, Coimbatore, Tamil Nadu - 641014", "33", "C"),
    "SHAKTI": party("Shakti Switchgear Distributors", "41 Anna Salai, Chennai, Tamil Nadu - 600002", "33", "F"),
    "AIRFLOW": party("Airflow Appliances (India)", "Plot 18, Peenya 2nd Stage, Bengaluru, Karnataka - 560058", "29", "F"),
    "DECCAN": party("Deccan Polymers", "Gat No. 77, Chakan MIDC, Pune, Maharashtra - 410501", "27", "P"),
    "MEENA": party("Meenakshi Power Accessories", "22 East Veli Street, Madurai, Tamil Nadu - 625001", "33", "P"),
}
SUP_ITEMS = {"KONGU": ["W15", "W25"], "SHAKTI": ["SW", "MCB", "DB"], "AIRFLOW": ["FAN"], "DECCAN": ["CON"], "MEENA": ["SPK"]}
SUP_TEMPLATE = {"KONGU": "T2", "SHAKTI": "T1", "AIRFLOW": "T3", "DECCAN": "T2", "MEENA": "T3"}
SUP_DATES = {"KONGU": [date(2025, 4, 4), date(2025, 7, 8), date(2025, 10, 6), date(2026, 1, 9)],
             "SHAKTI": [date(2025, 4, 12), date(2025, 8, 18), date(2025, 12, 3)],
             "AIRFLOW": [date(2025, 4, 21), date(2025, 9, 2), date(2026, 1, 14)],
             "DECCAN": [date(2025, 6, 10)],
             "MEENA": [date(2025, 6, 2)]}
SUP_INVNO = {"KONGU": lambda n: f"KCPL/25-26/{n:04d}", "SHAKTI": lambda n: f"SSD-{n}",
             "AIRFLOW": lambda n: f"AFA/KA/{n}", "DECCAN": lambda n: f"DP/MH/25-26/{n}", "MEENA": lambda n: f"MPA {n}"}
SUP_PAY = {  # bank narration style used when we pay this supplier
    "KONGU": lambda: ("NEFT/DR/KONGU CABLES P L", f"N{rng.randint(10**8, 10**9 - 1)}"),
    "SHAKTI": lambda: ("CHQ PAID-SHAKTI SWGR DIST", None),
    "AIRFLOW": lambda: ("RTGS DR AIRFLOW APPL INDIA", f"VANBR5{rng.randint(10**9, 10**10 - 1)}"),
    "DECCAN": lambda: ("TRF TO DECCAN POLY PUNE", f"N{rng.randint(10**8, 10**9 - 1)}"),
    "MEENA": lambda: (f"UPI/DR/{rng.randint(10**11, 10**12 - 1)}/MEENAKSHI POWER AC/IOBA", None),
}

CUSTOMERS = {
    "MURUGAN": (party("Sree Murugan Builders", "3/88 Bypass Road, Madurai, Tamil Nadu - 625016", "33", "F"), D(2)),
    "ANNAI": (party("Annai Electrical Contractors", "12 Spencer Compound, Dindigul, Tamil Nadu - 624003", "33", "P"), D(3)),
    "PANDIAN": (party("Pandian Hardwares", "Periyakulam Road, Theni, Tamil Nadu - 625531", "33", "P"), D(0)),
    "MALABAR": (party("Malabar Electro House", "Broadway, Ernakulam, Kochi, Kerala - 682031", "32", "F"), D(5)),
    "EZHIL": (party("Ezhil Constructions", "Sattur Road, Sivakasi, Tamil Nadu - 626123", "33", "C"), D(2)),
    "KALAI": (party("Kalaivani Wiring Works", "8 Main Bazaar, Virudhunagar, Tamil Nadu - 626001", "33", "P"), D(0)),
}
CUST_RECEIPT = {  # how the bank prints money coming from this customer
    "MURUGAN": lambda: ("NEFT INW-SBIN-SREE MURUGAN BLDRS", f"SBIN{rng.randint(10**9, 10**10 - 1)}", 0),
    "ANNAI": lambda: (f"BY CLG CHQ {rng.randint(100000, 999999)} ANNAI ELEC CONTR", None, 1),
    "PANDIAN": lambda: (f"UPI/CR/{rng.randint(10**11, 10**12 - 1)}/PANDIAN HW/pandianhw@okaxis", None, 0),
    "MALABAR": lambda: ("RTGS INW FDRL MALABAR ELECTRO HO", f"FDRLR5{rng.randint(10**9, 10**10 - 1)}", 0),
    "EZHIL": lambda: ("IMPS INW EZHIL CONST SIVAKASI", f"{rng.randint(10**11, 10**12 - 1)}", 0),
    "KALAI": lambda: ("NEFT INW KALAIVANI WIRI", f"CNRB{rng.randint(10**9, 10**10 - 1)}", 0),
}
OPEN_DEBTORS = {"Sree Murugan Builders": D(48600), "Pandian Hardwares": D(22350), "Nila Lights & Sounds": D(13900)}
OPEN_CREDITORS = {"Kongu Cables Pvt Ltd": D(86400), "Shakti Switchgear Distributors": D(41750)}

EXP_PARTIES = {
    "NETVEENA": party("NetVeena Broadband Pvt Ltd", "7th Floor, Tidel Park Annexe, Taramani, Chennai, Tamil Nadu - 600113", "33", "C"),
    "CA": party("R. Natarajan & Associates, Chartered Accountants", "45 Town Hall Road, Madurai, Tamil Nadu - 625001", "33", "F"),
    "SWIFT": party("Swiftline Cargo & Couriers", "Kalavasal Junction, Madurai, Tamil Nadu - 625016", "33", "P"),
    "STEEL": party("Steelcraft Storage Systems", "SIDCO Industrial Estate, Kurichi, Coimbatore, Tamil Nadu - 641021", "33", "F"),
    "BYTE": party("ByteCare Systems", "2nd Floor, 61 West Perumal Maistry Street, Madurai, Tamil Nadu - 625001", "33", "P"),
    "INS": party("Cauvery General Insurance Co. Ltd", "Regional Office, 9 Race Course Road, Madurai, Tamil Nadu - 625002", "33", "C"),
    "BOOK": party("Sri Lakshmi Stationery Mart", "Town Hall Road, Madurai, Tamil Nadu - 625001", "33", "P"),
}
POWER_BOARD = "PANDYA NADU POWER DISTRIBUTION BOARD"

# ================================================================ ledger
GROUP = {}
ENTRIES = []


def acct(name, group):
    GROUP.setdefault(name, group)
    return name


def Dr(a, x):
    return (a, M(x), D("0.00"))


def Cr(a, x):
    return (a, D("0.00"), M(x))


def post(d, narr, lines, bank=None, cash=None, prio=5, kind=""):
    lines = [l for l in lines if l[1] or l[2]]
    dr, cr = sum(l[1] for l in lines), sum(l[2] for l in lines)
    assert dr == cr and dr > 0, (d, narr, dr, cr)
    for a, _, _ in lines:
        assert a in GROUP, a
    ent = {"date": d, "seq": len(ENTRIES), "narr": narr, "lines": lines, "bank": bank, "cash": cash,
           "prio": prio, "kind": kind}
    ENTRIES.append(ent)
    return ent


for a, g in [("Cash", "Cash"), ("Bank - Vaanavil CA", "Bank"), ("Sales", "Sales"), ("Sales returns", "Sales returns"),
             ("Purchases", "Purchases"), ("Goods withdrawn by partner", "Purchases"), ("Opening stock", "Opening stock"),
             ("Output CGST", "GST"), ("Output SGST", "GST"), ("Output IGST", "GST"), ("Input CGST", "GST"),
             ("Input SGST", "GST"), ("Input IGST", "GST"), ("GST payable (net)", "GST"),
             ("Round off", "Expense"), ("Wages", "Expense"), ("Rent", "Expense"), ("Electricity charges", "Expense"),
             ("Telephone & internet", "Expense"), ("Audit fees", "Expense"), ("Courier & freight outward", "Expense"),
             ("Insurance", "Expense"), ("Computer AMC", "Expense"), ("Printing & stationery", "Expense"),
             ("Shop & office expenses", "Expense"), ("Bank charges", "Expense"), ("Interest on term loan", "Expense"),
             ("Bad debts", "Expense"), ("Provision for doubtful debts (P&L)", "Expense"),
             ("Depreciation", "Expense"), ("Interest on fixed deposit", "Other income"),
             ("Furniture & fixtures", "PPE"), ("Computers & printer", "PPE"),
             ("Goods carrier (cost)", "PPE"), ("Goods carrier - accumulated depreciation", "PPE"),
             ("Fixed deposit - Vaanavil Bank", "Investment"), ("Interest accrued on FD", "Other current asset"),
             ("Rent deposit", "Deposit"), ("Prepaid insurance", "Other current asset"), ("Prepaid AMC", "Other current asset"),
             ("Provision for doubtful debts", "Provision"), ("Term loan - Vaanavil Bank", "Secured loan"),
             ("Outstanding wages", "Other current liability"), ("Outstanding rent", "Other current liability"),
             ("Audit fee payable", "Other current liability")]:
    acct(a, g)
for p in PARTNERS:
    acct(f"{p} - Capital (fixed)", "Capital")
    acct(f"{p} - Current account", "Current account")
for n in OPEN_DEBTORS:
    acct(n, "Trade receivable")
for c, _ in CUSTOMERS.values():
    acct(c["name"], "Trade receivable")
for s in list(SUPPLIERS.values()) + list(EXP_PARTIES.values()):
    acct(s["name"], "Trade payable")
CASH, BANK = "Cash", "Bank - Vaanavil CA"


def gst_lines(inv, side):
    """Output tax (side='out', credit) or input tax (side='in', debit)."""
    pre = "Output" if side == "out" else "Input"
    mk = Cr if side == "out" else Dr
    return [mk(f"{pre} CGST", inv["cgst"]), mk(f"{pre} SGST", inv["sgst"]), mk(f"{pre} IGST", inv["igst"])]


def ro_line(inv, for_seller):
    ro = inv["round_off"]
    if not ro:
        return []
    # seller: total includes round off as income (credit) ; buyer: extra paid is expense (debit)
    if for_seller:
        return [Cr("Round off", ro)] if ro > 0 else [Dr("Round off", -ro)]
    return [Dr("Round off", ro)] if ro > 0 else [Cr("Round off", -ro)]


def mkline(desc, hsn, qty, unit, rate, intra, disc=D(0), gst=GST_RATE):
    gross = M(D(rate) * qty)
    taxable = M(gross * (1 - D(disc) / 100))
    if intra:
        c = s = M(taxable * D(gst) / 200)
        i = D("0.00")
    else:
        c = s = D("0.00")
        i = M(taxable * D(gst) / 100)
    return {"description": desc, "hsn": hsn, "qty": qty, "unit": unit, "rate": M(rate), "disc": D(disc), "gross": gross,
            "taxable": taxable, "gst_rate": gst, "cgst": c, "sgst": s, "igst": i}


# ---------------------------------------------------------------- opening balances (31-3-2025)
OPEN_STOCK_VAL = sum(M(ITEMS[k][3] * q) for k, q in OPEN_QTY.items())
FURN_OPEN, COMP_OPEN = D(164000), D(36500)
VAN_COST, VAN_ACC_OPEN = D(480000), D(144000)          # bought 1-4-2023, 15% SLM on cost
FD_AMT, RENT_DEP = D(200000), D(90000)
PREPAID_INS_OPEN = D(4400)                              # 4/12 of Rs 13,200 premium (1-8-2024 to 31-7-2025)
PROV_DD_OPEN = D(5000)
CASH_OPEN = D("36850")
LOAN_OPEN, LOAN_RATE, EMI = D(320000), D("0.105"), D(10400)
WAGES_PM = D(18000)                                     # two helpers @ 9,000
RENT_PM = D(15000)
AUDIT_OPEN, GST_OPEN = D(25000), D("23640")
liab_open = (sum(FIXED_CAP.values()) + sum(OPEN_CUR.values()) + LOAN_OPEN + sum(OPEN_CREDITORS.values())
             + WAGES_PM + AUDIT_OPEN + GST_OPEN + PROV_DD_OPEN + VAN_ACC_OPEN)
assets_open_wo_bank = (FURN_OPEN + COMP_OPEN + VAN_COST + FD_AMT + RENT_DEP + OPEN_STOCK_VAL + sum(OPEN_DEBTORS.values())
                       + PREPAID_INS_OPEN + CASH_OPEN)
BANK_OPEN = liab_open - assets_open_wo_bank
assert BANK_OPEN > 100000, BANK_OPEN

post(FY1, "Opening balances b/f from the balance sheet as at 31-03-2025",
     [Dr("Furniture & fixtures", FURN_OPEN), Dr("Computers & printer", COMP_OPEN), Dr("Goods carrier (cost)", VAN_COST),
      Dr("Fixed deposit - Vaanavil Bank", FD_AMT), Dr("Rent deposit", RENT_DEP), Dr("Opening stock", OPEN_STOCK_VAL),
      *[Dr(n, v) for n, v in OPEN_DEBTORS.items()], Dr("Prepaid insurance", PREPAID_INS_OPEN), Dr(CASH, CASH_OPEN),
      Dr(BANK, BANK_OPEN),
      *[Cr(f"{p} - Capital (fixed)", FIXED_CAP[p]) for p in PARTNERS], *[Cr(f"{p} - Current account", OPEN_CUR[p]) for p in PARTNERS],
      Cr("Term loan - Vaanavil Bank", LOAN_OPEN), *[Cr(n, v) for n, v in OPEN_CREDITORS.items()],
      Cr("Outstanding wages", WAGES_PM), Cr("Audit fee payable", AUDIT_OPEN), Cr("GST payable (net)", GST_OPEN),
      Cr("Provision for doubtful debts", PROV_DD_OPEN), Cr("Goods carrier - accumulated depreciation", VAN_ACC_OPEN)],
     prio=0, kind="opening")

# ================================================================ trading simulation (stock in quantities)
SCALE = 1.5
QTY_RANGE = {"W15": (30, 90), "W25": (20, 60), "SW": (40, 120), "MCB": (100, 300), "DB": (15, 40), "FAN": (20, 60),
             "CON": (200, 600), "SPK": (30, 80)}
COUNTER_RANGE = {"W15": (4, 12), "W25": (2, 8), "SW": (3, 10), "MCB": (10, 30), "DB": (1, 4), "FAN": (3, 10),
                 "CON": (20, 60), "SPK": (5, 15)}

# credit sales plan: 13 invoices
cust_seq = ["MURUGAN", "ANNAI", "PANDIAN", "MALABAR", "EZHIL", "KALAI", "MURUGAN", "ANNAI", "MALABAR", "EZHIL",
            "PANDIAN", "KALAI", "MURUGAN"]
sale_dates = sorted({date(2025, 4, 1) + timedelta(days=int(k * 27.5) + rng.randint(8, 20)) for k in range(13)})
assert len(sale_dates) == 13 and sale_dates[-1] <= FY2, sale_dates
sale_dates[-1] = date(2026, 3, 24)
EVENTS = []   # (date, order, kind, payload)
for k, d in enumerate(sale_dates):
    items = rng.sample(list(ITEMS), rng.randint(3, 5))
    want = {i: int(rng.randint(*QTY_RANGE[i]) * SCALE) for i in items}
    EVENTS.append((d, 2, "sale", {"cust": cust_seq[k], "want": want}))
# counter (cash, B2C) sales: twice a month, summarised in the cash book
for m in range(12):
    y, mo = (2025, 4 + m) if m < 9 else (2026, m - 8)
    for day in (15, 28):
        items = rng.sample(list(ITEMS), rng.randint(5, 7))
        EVENTS.append((date(y, mo, day), 3, "counter", {"want": {i: rng.randint(*COUNTER_RANGE[i]) for i in items}}))
# purchases: quantity = demand until the supplier's next bill + safety (last bill: up to the closing target)
for sup, dates in SUP_DATES.items():
    for j, d in enumerate(dates):
        EVENTS.append((d, 1, "purchase", {"sup": sup, "j": j}))
EVENTS.sort(key=lambda x: (x[0], x[1]))


def demand(item, start, end):
    return sum(ev[3]["want"].get(item, 0) for ev in EVENTS if ev[2] in ("sale", "counter") and start <= ev[0] < end)


stock = dict(OPEN_QTY)
stock_low = dict(OPEN_QTY)
SALES, PURCH, COUNTER = [], [], []
our_no = [0]
sup_no = {"KONGU": 457, "SHAKTI": 1123, "AIRFLOW": 2231, "DECCAN": 7781, "MEENA": 318}
for d, _, kind, pl in EVENTS:
    if kind == "purchase":
        sup, j = pl["sup"], pl["j"]
        dates = SUP_DATES[sup]
        nxt = dates[j + 1] if j + 1 < len(dates) else FY2 + timedelta(days=1)
        lines = []
        for it in SUP_ITEMS[sup]:
            need = demand(it, d, nxt) + (CLOSE_TARGET[it] if j + 1 == len(dates) else int(CLOSE_TARGET[it] * 0.3)) - stock[it]
            step = 50 if it in ("CON", "MCB") else 5
            q = int((D(max(need, step)) / step).to_integral_value(ROUND_CEILING)) * step
            stock[it] += q
            desc, hsn, unit, cost, _ = ITEMS[it]
            lines.append(mkline(desc, hsn, q, unit, cost, SUPPLIERS[sup]["state_code"] == "33"))
        inv = G.assemble(f"P{len(PURCH) + 1:02d}", "purchase", SUP_INVNO[sup](sup_no[sup]), d, SUPPLIERS[sup], BIZ,
                         lines, SUP_TEMPLATE[sup], "test")
        sup_no[sup] += rng.randint(40, 160)
        inv["sup"] = sup
        PURCH.append(inv)
        post(d, f"Purchase of goods from {inv['seller']['name']} vide bill {inv['invoice_no']}",
             [Dr("Purchases", inv["taxable"]), *gst_lines(inv, "in"), *ro_line(inv, False), Cr(inv["seller"]["name"], inv["total"])],
             kind="purchase")
    else:
        lines = []
        cust = CUSTOMERS[pl["cust"]][0] if kind == "sale" else None
        disc = CUSTOMERS[pl["cust"]][1] if kind == "sale" else D(0)
        intra = cust is None or cust["state_code"] == "33"
        for it, q in pl["want"].items():
            q = min(q, stock[it])
            if q <= 0:
                continue
            stock[it] -= q
            desc, hsn, unit, _, price = ITEMS[it]
            lines.append(dict(mkline(desc, hsn, q, unit, price, intra, disc), code=it))
        assert lines
        if kind == "sale":
            our_no[0] += 1
            inv = G.assemble(f"S{our_no[0]:02d}", "sales", f"VEM/{our_no[0] + 40:04d}/25-26", d, BIZ, cust, lines, "L4", "test")
            inv["cust"] = pl["cust"]
            SALES.append(inv)
            post(d, f"Goods sold to {cust['name']} vide invoice {inv['invoice_no']}",
                 [Dr(cust["name"], inv["total"]), Cr("Sales", inv["taxable"]), *gst_lines(inv, "out"), *ro_line(inv, True)],
                 kind="sale")
        else:
            taxable = sum(l["taxable"] for l in lines)
            c, s = sum(l["cgst"] for l in lines), sum(l["sgst"] for l in lines)
            COUNTER.append({"date": d, "lines": lines, "taxable": taxable, "cgst": c, "sgst": s, "total": taxable + c + s})
            post(d, f"Counter (B2C) cash sales {('1-15' if d.day == 15 else '16-end')} {d:%b %Y}",
                 [Dr(CASH, taxable + c + s), Cr("Sales", taxable), Cr("Output CGST", c), Cr("Output SGST", s)],
                 cash={"head": "Counter sales (B2C)", "detail": f"Cash sales {('01-15' if d.day == 15 else '16-' + str(d.day))} {d:%b-%y}; "
                       f"taxable {f(taxable)} + GST {f(c + s)}"}, prio=3, kind="counter")
    for k in stock:
        assert stock[k] >= 0, (d, k, stock[k])
        stock_low[k] = min(stock_low[k], stock[k])

# sales return (credit note) from Ezhil: 6 fans of the wrong sweep from their first invoice holding fans
cn_src = next(s for s in SALES if s["cust"] == "EZHIL" and any(l.get("code") == "FAN" for l in s["lines"]))
fan_line = next(l for l in cn_src["lines"] if l.get("code") == "FAN")
cn_date = cn_src["date"] + timedelta(days=9)
cn_line = dict(mkline(fan_line["description"], "8414", 6, "Nos", fan_line["rate"], True, fan_line["disc"]), code="FAN")
CN = G.assemble("CN1", "credit_note", "VEM/CN/03/25-26", cn_date, BIZ, cn_src["buyer"], [cn_line], "CN", "test")
CN["against"] = cn_src
stock["FAN"] += 6
post(cn_date, f"Sales return from {CN['buyer']['name']} - credit note {CN['invoice_no']} against {cn_src['invoice_no']}",
     [Dr("Sales returns", CN["taxable"]), Dr("Output CGST", CN["cgst"]), Dr("Output SGST", CN["sgst"]),
      *ro_line(CN, False), Cr(CN["buyer"]["name"], CN["total"])], kind="credit_note")

# goods taken by K. Senthilnathan for his house on 20-1-2026 (at cost; ITC reversed in Jan-Mar return)
WD_DATE = date(2026, 1, 20)
WD_QTY = {"FAN": 2, "W25": 3}
assert all(stock[k] >= q for k, q in WD_QTY.items())
for k, q in WD_QTY.items():
    stock[k] -= q
WD_COST = sum(M(ITEMS[k][3] * q) for k, q in WD_QTY.items())
WD_IGST = M(ITEMS["FAN"][3] * 2 * D("0.18"))            # fans came from Bengaluru (IGST credit)
WD_CS = M(ITEMS["W25"][3] * 3 * D("0.09"))              # wire from Coimbatore (CGST + SGST credit)
WD_ITC = WD_IGST + 2 * WD_CS
post(WD_DATE, "Goods taken by K. Senthilnathan for personal use (at cost) and input tax credit reversed",
     [Dr(f"{PARTNERS[0]} - Current account", WD_COST + WD_ITC), Cr("Goods withdrawn by partner", WD_COST),
      Cr("Input IGST", WD_IGST), Cr("Input CGST", WD_CS), Cr("Input SGST", WD_CS)], kind="withdrawal")

CLOSE_QTY = dict(stock)
for k, (q, nrv, _) in OBSOLETE.items():
    assert CLOSE_QTY[k] >= q, (k, CLOSE_QTY[k])

# ================================================================ receipts from customers / payments to suppliers
def bank_rec(d, party_acct, amt, style, narr):
    text, ref, vd = style()
    post(d, narr, [Dr(BANK, amt), Cr(party_acct, amt)], bank={"text": text, "ref": ref, "value_lag": vd}, prio=2, kind="receipt")


post(date(2025, 4, 18), "Received from Sree Murugan Builders (opening balance)", [Dr(BANK, 48600), Cr("Sree Murugan Builders", 48600)],
     bank={"text": "NEFT INW-SBIN-SREE MURUGAN BLDRS", "ref": f"SBIN{rng.randint(10**9, 10**10 - 1)}", "value_lag": 0}, prio=2)
post(date(2025, 5, 9), "Received from Pandian Hardwares on account", [Dr(BANK, 10000), Cr("Pandian Hardwares", 10000)],
     bank={"text": "UPI/CR/5129084471/PANDIAN HW/pandianhw@okaxis", "ref": None, "value_lag": 0}, prio=2)
post(date(2025, 6, 2), "Received from Pandian Hardwares on account", [Dr(BANK, 12350), Cr("Pandian Hardwares", 12350)],
     bank={"text": "UPI/CR/5153300219/PANDIAN HW/pandianhw@okaxis", "ref": None, "value_lag": 0}, prio=2)

RECEIPTS_DUE = []
for inv in SALES:
    total = inv["total"] - (CN["total"] if inv is cn_src else 0)
    c = inv["cust"]
    if c == "PANDIAN":
        first = M(int(total / 2 / 5000) * 5000) or M(total)
        parts = [(inv["date"] + timedelta(days=rng.randint(20, 35)), first)]
        if total - first > 0:
            parts.append((inv["date"] + timedelta(days=rng.randint(85, 100) if inv["date"] >= date(2026, 1, 1)
                                                  else rng.randint(55, 75)), total - first))
    else:
        late = inv["date"] >= date(2026, 1, 1)          # year-end season: customers pay slower
        parts = [(inv["date"] + timedelta(days=rng.randint(50, 80) if late else rng.randint(15, 40)), total)]
    for d, amt in parts:
        if d <= FY2:
            bank_rec(d, inv["buyer"]["name"], amt, CUST_RECEIPT[c], f"Received from {inv['buyer']['name']} against {inv['invoice_no']}")
        else:
            RECEIPTS_DUE.append((inv["buyer"]["name"], inv["invoice_no"], amt))


def bank_pay(d, party_acct, amt, text, ref, narr, kind="payment"):
    post(d, narr, [Dr(party_acct, amt), Cr(BANK, amt)], bank={"text": text, "ref": ref, "value_lag": 0}, prio=6, kind=kind)


chq = [112230]


def next_chq():
    chq[0] += rng.randint(1, 3)
    return str(chq[0])


bank_pay(date(2025, 4, 15), "Kongu Cables Pvt Ltd", 86400, "NEFT/DR/KONGU CABLES P L", f"N{rng.randint(10**8, 10**9 - 1)}",
         "Paid Kongu Cables (opening balance)")
bank_pay(date(2025, 4, 25), "Shakti Switchgear Distributors", 41750, "CHQ PAID-SHAKTI SWGR DIST", next_chq(),
         "Paid Shakti Switchgear (opening balance) by cheque")
for inv in PURCH:
    # big bills are settled in two or three instalments (round "on account" amounts, balance last)
    n_parts = 1 if inv["total"] < 300000 else (2 if inv["total"] < 600000 else 3)
    left = inv["total"]
    d = inv["date"] + timedelta(days=rng.randint(40, 55))
    for k in range(n_parts):
        amt = left if k == n_parts - 1 else M(int(inv["total"] / n_parts / 25000) * 25000)
        left -= amt
        if d <= FY2:
            text, ref = SUP_PAY[inv["sup"]]()
            if inv["sup"] == "SHAKTI":
                ref = next_chq()
            bank_pay(d, inv["seller"]["name"], amt, text, ref,
                     f"Paid {inv['seller']['name']} against {inv['invoice_no']}" + (f" (part {k + 1})" if n_parts > 1 else ""))
        d += timedelta(days=rng.randint(25, 35))

# ================================================================ expenses and other bank items
EXP_DOCS = []   # rendered expense / asset bills


def exp_bill(key, d, invno, lines, template, account, kind="expense", note=None):
    inv = G.assemble(f"E{len(EXP_DOCS) + 1:02d}", kind, invno, d, EXP_PARTIES[key], BIZ, lines, template, "test")
    inv["account"], inv["note"] = account, note
    EXP_DOCS.append(inv)
    return inv


def book_bill(inv, debit_lines):
    post(inv["date"], f"Bill {inv['invoice_no']} from {inv['seller']['name']}",
         [*debit_lines, *gst_lines(inv, "in"), *ro_line(inv, False), Cr(inv["seller"]["name"], inv["total"])], kind="bill")


# telephone & internet: quarterly in arrears (last one dated 31-3-2026, unpaid at year end)
for q, (bd, per) in enumerate([(date(2025, 7, 3), "01-04-2025 to 30-06-2025"), (date(2025, 10, 3), "01-07-2025 to 30-09-2025"),
                              (date(2026, 1, 3), "01-10-2025 to 31-12-2025"), (date(2026, 3, 31), "01-01-2026 to 31-03-2026")]):
    amt = D(3897) if q != 2 else D(4146)
    inv = exp_bill("NETVEENA", bd, f"NVB/TN/{2508811 + q * 9137}", [
        mkline(f"Business broadband 100 Mbps + landline - rental for {per}", "998422", 1, "Qtr", amt, True)],
        "T2", "Telephone & internet", note=f"Billing period {per}")
    book_bill(inv, [Dr("Telephone & internet", inv["taxable"])])
    if bd < FY2:
        bank_pay(bd + timedelta(days=6), inv["seller"]["name"], inv["total"], "ACH DR NETVEENA BB CHENNAI",
                 f"ACH{rng.randint(10**7, 10**8 - 1)}", f"Paid NetVeena bill {inv['invoice_no']}")

# audit fee for 2024-25 (provided last year) billed in June 2025
inv = exp_bill("CA", date(2025, 6, 12), "RNA/2025-26/118", [
    mkline("Professional fees - audit of accounts and tax audit for FY 2024-25", "998221", 1, "Job", AUDIT_OPEN, True)],
    "T1", "Audit fee payable", note="FY 2024-25 audit")
book_bill(inv, [Dr("Audit fee payable", AUDIT_OPEN)])
bank_pay(date(2025, 6, 20), inv["seller"]["name"], inv["total"], "IMPS TO RNATARAJAN AND AS", f"{rng.randint(10**11, 10**12 - 1)}",
         "Paid R. Natarajan & Associates")

# courier / freight outward: one paid in cash on the spot, one on credit
inv = exp_bill("SWIFT", date(2025, 8, 22), "SCC/2526/0917", [
    mkline("Door delivery - 14 cartons Madurai to Kochi (docket MDU7781029)", "996812", 1, "Trip", D(6450), True)],
    "T3", "Courier & freight outward")
post(inv["date"], f"Courier bill {inv['invoice_no']} paid in cash",
     [Dr("Courier & freight outward", inv["taxable"]), *gst_lines(inv, "in"), *ro_line(inv, False), Cr(CASH, inv["total"])],
     cash={"head": "Courier", "detail": f"Swiftline courier to Kochi, bill {inv['invoice_no']}"}, prio=6, kind="bill_cash")
inv["paid"] = "cash"
inv = exp_bill("SWIFT", date(2026, 2, 7), "SCC/2526/1688", [
    mkline("Freight - goods to Kochi, 22 cartons (docket MDU7790446)", "996812", 1, "Trip", D(8900), True),
    mkline("Loading & unloading", "996719", 1, "Job", D(650), True)], "T3", "Courier & freight outward")
book_bill(inv, [Dr("Courier & freight outward", inv["taxable"])])
bank_pay(date(2026, 2, 19), inv["seller"]["name"], inv["total"], f"UPI/DR/{rng.randint(10**11, 10**12 - 1)}/SWIFTLINE CARGO/HDFC",
         None, "Paid Swiftline Cargo")

# godown racks (fixed asset) - put up in the first week of October 2025
RACK_COST = D(84500)
inv = exp_bill("STEEL", date(2025, 10, 2), "SSS/25-26/064", [
    mkline("Heavy duty slotted angle racks 7 ft x 3 ft x 18 in, 6 shelves", "9403", 10, "Set", D(7600), True),
    mkline("Installation & fixing at godown", "995469", 1, "Job", D(8500), True)], "T1", "Furniture & fixtures", kind="fixed_asset")
assert inv["taxable"] == RACK_COST
book_bill(inv, [Dr("Furniture & fixtures", inv["taxable"])])
bank_pay(date(2025, 10, 9), inv["seller"]["name"], inv["total"], "RTGS DR STEELCRAFT STORAGE SYS", f"VANBR5{rng.randint(10**9, 10**10 - 1)}",
         "Paid Steelcraft for racks")

# computer AMC for calendar year 2026 (prepaid 9/12 at year end - only the bill tells the period)
AMC_AMT = D(8400)
inv = exp_bill("BYTE", date(2026, 1, 2), "BCS-AMC-2026-031", [
    mkline("Comprehensive AMC - 2 desktops, 1 laser printer, UPS. Contract period 01-01-2026 to 31-12-2026", "998713", 1,
           "Year", AMC_AMT, True)], "T2", "Computer AMC")
book_bill(inv, [Dr("Computer AMC", AMC_AMT)])
bank_pay(date(2026, 1, 12), inv["seller"]["name"], inv["total"], f"UPI/DR/{rng.randint(10**11, 10**12 - 1)}/BYTECARE SYS/ICIC",
         None, "Paid ByteCare AMC")

# shop insurance policy 1-8-2025 to 31-7-2026, paid on the day
INS_PREM = D(15600)
inv = exp_bill("INS", date(2025, 8, 1), "CGI/MDU/2025/448127", [
    mkline("Shopkeeper's package policy (fire, burglary, stock) - premium", "997137", 1, "Policy", INS_PREM, True)],
    "L7", "Insurance", note="Policy period 01-08-2025 to 31-07-2026")
post(inv["date"], "Shop insurance premium paid (policy 1-8-2025 to 31-7-2026)",
     [Dr("Insurance", INS_PREM), *gst_lines(inv, "in"), *ro_line(inv, False), Cr(BANK, inv["total"])],
     bank={"text": "NEFT TO CAUVERY GEN INS", "ref": f"N{rng.randint(10**8, 10**9 - 1)}", "value_lag": 0}, prio=6, kind="bill_bank")
inv["paid"] = "bank"

# small cash purchase of office stationery - thermal cash memo
inv = exp_bill("BOOK", date(2025, 11, 8), "CM-0042871", [
    mkline("Printer ink bottle black 70ml", "3215", 2, "Nos", D(380), True),
    mkline("Stapler pins 24/6 (box)", "8305", 10, "Box", D(22), True),
    mkline("Ball pen blue (pkt of 10)", "9608", 4, "Pkt", D(95), True),
    mkline("Cello tape 2 in", "3919", 6, "Nos", D(48), True)], "L5", "Printing & stationery")
post(inv["date"], f"Office stationery bought for cash, memo {inv['invoice_no']}",
     [Dr("Printing & stationery", inv["taxable"]), *gst_lines(inv, "in"), *ro_line(inv, False), Cr(CASH, inv["total"])],
     cash={"head": "Stationery", "detail": f"Sri Lakshmi Stationery - memo {inv['invoice_no']}"}, prio=6, kind="bill_cash")
inv["paid"] = "cash"

# electricity: bimonthly bills paid through BBPS (only two bills are in the folder)
ELEC = []
for k, bd in enumerate([date(2025, 5, 12), date(2025, 7, 12), date(2025, 9, 12), date(2025, 11, 12), date(2026, 1, 12), date(2026, 3, 12)]):
    units = rng.randint(820, 1180)
    energy = M(units * D("8.70"))
    fixed = D(290)
    tax = M(energy * D("0.05"))
    lines = [mkline(f"Energy charges {units} units @ 8.70", "", 1, "", energy, True, gst=0),
             mkline("Fixed charges (2 kW)", "", 1, "", fixed, True, gst=0),
             mkline("Electricity tax @ 5% on energy charges", "", 1, "", tax, True, gst=0)]
    bill = G.assemble(f"EB{k + 1}", "expense", f"SC 04-112-0459 / {bd:%m%y}", bd,
                      {"name": POWER_BOARD, "address": "Madurai Urban Circle, Tallakulam, Madurai - 625002", "state": "Tamil Nadu",
                       "state_code": "33", "gstin": ""}, BIZ, lines, "L6", "test")
    bill["units"] = units
    bill["prev"] = 40210 + k * 1000
    bill["account"] = "Electricity charges"
    ELEC.append(bill)
    post(bd + timedelta(days=rng.randint(2, 6)), f"Electricity bill {bd:%b %Y} paid (BBPS)",
         [Dr("Electricity charges", bill["total"]), Cr(BANK, bill["total"])],
         bank={"text": "BBPS/ELEC/SC 0411204593/PNPDB", "ref": f"BB{rng.randint(10**9, 10**10 - 1)}", "value_lag": 0}, prio=6)
EXP_DOCS += [ELEC[1], ELEC[4]]

# rent: 15,000 pm by NEFT around the 5th; March 2026 rent handed over on 4-4-2026 (outstanding)
for m in range(11):
    d = date(2025 + (m >= 9), (3 + m) % 12 + 1, rng.randint(3, 7))
    post(d, f"Rent for {d:%B %Y} paid to landlord", [Dr("Rent", RENT_PM), Cr(BANK, RENT_PM)],
         bank={"text": f"NEFT DR S ARUMUGAM RENT {d:%b%y}".upper(), "ref": f"N{rng.randint(10**8, 10**9 - 1)}", "value_lag": 0}, prio=6)

# wages: paid in cash on the 7th for the previous month (March-25 on 7-4-25 ... Feb-26 on 7-3-26)
for m in range(12):
    d = date(2025 + (m >= 9), (3 + m) % 12 + 1, 7)
    prev = d.replace(day=1) - timedelta(days=1)
    post(d, f"Wages for {prev:%B %Y} paid to Murugesan and Selvam",
         [Dr("Outstanding wages" if m == 0 else "Wages", WAGES_PM), Cr(CASH, WAGES_PM)],
         cash={"head": "Wages", "detail": f"Salary {prev:%b-%y} - Murugesan 9000, Selvam 9000"}, prio=6)

# partners: Senthilnathan's drawings by UPI, Revathi's remuneration by NEFT, Revathi's cash drawings
for m in range(12):
    y, mo = 2025 + (m >= 9), (3 + m) % 12 + 1
    d = date(y, mo, rng.randint(8, 12))
    post(d, "Drawings - K. Senthilnathan", [Dr(f"{PARTNERS[0]} - Current account", 13000), Cr(BANK, 13000)],
         bank={"text": f"UPI/DR/{rng.randint(10**11, 10**12 - 1)}/SENTHILNATHAN K/IOBA/self", "ref": None, "value_lag": 0}, prio=6)
    d = date(y, mo, rng.randint(1, 3))
    post(d, "Monthly remuneration paid to P. Revathi (working partner)", [Dr(f"{PARTNERS[1]} - Current account", SALARY_PM), Cr(BANK, SALARY_PM)],
         bank={"text": f"NEFT TO P REVATHI-REMUNERATION {date(y, mo, 1):%b%y}".upper(), "ref": f"N{rng.randint(10**8, 10**9 - 1)}",
               "value_lag": 0}, prio=6)
    d = date(y, mo, rng.randint(13, 20))
    post(d, "Cash drawings - P. Revathi", [Dr(f"{PARTNERS[1]} - Current account", 5000), Cr(CASH, 5000)],
         cash={"head": "Revathi (partner)", "detail": "Revathi madam - personal"}, prio=6)
    for _ in range(2):
        d = date(y, mo, rng.randint(2, 26))
        what = rng.choice(["Tea & snacks for staff", "Cleaning materials and sweeper", "Auto fare - bank and GST office",
                           "Drinking water cans", "Pooja items", "Xerox and spiral binding", "Shop light repair (electrician)"])
        amt = M(rng.randint(35, 160) * 10)
        post(d, what, [Dr("Shop & office expenses", amt), Cr(CASH, amt)], cash={"head": "Shop exp", "detail": what}, prio=6)

# term loan EMIs on the 5th; interest is booked once at year end per the bank's certificate
loan_bal, loan_int = LOAN_OPEN, D(0)
for m in range(12):
    y, mo = 2025 + (m >= 9), (3 + m) % 12 + 1
    post(date(y, mo, 5), "Term loan EMI", [Dr("Term loan - Vaanavil Bank", EMI), Cr(BANK, EMI)],
         bank={"text": f"LOAN RECOVERY TL {TL_NO}", "ref": None, "value_lag": 0}, prio=6)
    loan_bal -= EMI
    i = (loan_bal * LOAN_RATE / 12).quantize(D("1"), ROUND_HALF_UP)
    loan_bal += i
    loan_int += i
LOAN_CLOSE = loan_bal
nxt_bal, next12_principal = loan_bal, D(0)
for m in range(12):
    nxt_bal -= EMI
    i = (nxt_bal * LOAN_RATE / 12).quantize(D("1"), ROUND_HALF_UP)
    next12_principal += EMI - i
    nxt_bal += i

# FD interest: half-yearly payout; Apr-Sep paid 30-9-2025, Oct-Mar is credited on 1-4-2026 (accrued)
FD_HALF = M(FD_AMT * D("0.07") / 2)
post(date(2025, 9, 30), "Interest on FD for Apr-Sep 2025 credited", [Dr(BANK, FD_HALF), Cr("Interest on fixed deposit", FD_HALF)],
     bank={"text": f"INT.PD FD {FD_NO}", "ref": None, "value_lag": 0}, prio=2)

# bank charges
for d, txt, amt in [(date(2025, 6, 30), "CHRGS SMS ALERT Q1 INCL GST", D("17.70")), (date(2025, 9, 30), "CHRGS SMS ALERT Q2 INCL GST", D("17.70")),
                    (date(2025, 12, 31), "CHRGS SMS ALERT Q3 INCL GST", D("17.70")), (date(2026, 3, 31), "CHRGS SMS ALERT Q4 INCL GST", D("17.70")),
                    (date(2025, 10, 4), "CHRGS CASH HANDLING SEP25", D("354.00")), (date(2026, 3, 3), "CHRGS CASH HANDLING FEB26", D("413.00")),
                    (date(2025, 4, 30), "CHRGS CHQ BOOK ISSUE 25 LVS", D("118.00"))]:
    post(d, f"Bank charges: {txt}", [Dr("Bank charges", amt), Cr(BANK, amt)], bank={"text": txt, "ref": None, "value_lag": 0}, prio=7)

# ================================================================ GST: quarterly set-off and payment (QRMP)
GST_OUT = ["Output CGST", "Output SGST", "Output IGST"]
GST_IN = ["Input CGST", "Input SGST", "Input IGST"]


def balance_upto(a, d, include_same_day=True):
    tot = D(0)
    for en in ENTRIES:
        if en["date"] < d or (include_same_day and en["date"] == d):
            for x, dr, cr in en["lines"]:
                if x == a:
                    tot += dr - cr
    return tot


post(date(2025, 4, 20), "GST for Jan-Mar 2025 quarter paid (GSTR-3B)", [Dr("GST payable (net)", GST_OPEN), Cr(BANK, GST_OPEN)],
     bank={"text": "GST PMT CPIN 25043300418827", "ref": "CIN VANB25042000117", "value_lag": 0}, prio=6)
GST_QTR = []
for qe, pay_d, cpin in [(date(2025, 6, 30), date(2025, 7, 22), "25073300512094"), (date(2025, 9, 30), date(2025, 10, 22), "25103300660731"),
                        (date(2025, 12, 31), date(2026, 1, 22), "26013300290018"), (FY2, None, None)]:
    outs = {a: -balance_upto(a, qe) for a in GST_OUT}
    ins = {a: balance_upto(a, qe) for a in GST_IN}
    net = sum(outs.values()) - sum(ins.values())
    carry = -balance_upto("GST payable (net)", qe)            # credit balance = payable; debit = credit c/f
    post(qe, "GST set-off for the quarter (output tax less input tax credit)",
         [*[Dr(a, v) for a, v in outs.items()], *[Cr(a, v) for a, v in ins.items()],
          *( [Cr("GST payable (net)", net)] if net > 0 else [Dr("GST payable (net)", -net)] )], prio=9, kind="gst_setoff")
    payable = carry + net
    GST_QTR.append({"quarter_end": qe.isoformat(), "output": sum(outs.values()), "input": sum(ins.values()), "net": net,
                    "payable_after_carry": payable, "paid_on": pay_d.isoformat() if pay_d and payable > 0 else None})
    if pay_d and payable > 0:
        post(pay_d, "GST for the quarter paid (GSTR-3B)", [Dr("GST payable (net)", payable), Cr(BANK, payable)],
             bank={"text": f"GST PMT CPIN {cpin}", "ref": f"CIN VANB{pay_d:%y%m%d}{rng.randint(10000, 99999)}", "value_lag": 0}, prio=6)

# ================================================================ cash deposits (contra) and cash/bank checks
def sort_key(en):
    return (en["date"], en["prio"], en["seq"])


def cash_walk():
    bal = D(0)
    out = []
    for en in sorted(ENTRIES, key=sort_key):
        for a, dr, cr in en["lines"]:
            if a == CASH:
                bal += dr - cr
        out.append((en, bal))
    return out


# deposit surplus cash on the 2nd/17th of each month, keeping about Rs 32,000 in the drawer
dep_dates = sorted(date(2025 + (m >= 9), (3 + m) % 12 + 1, dd) for m in range(12) for dd in (2, 17))
dep_dates += [date(2026, 3, 30)]
for dd in dep_dates:
    walk = cash_walk()
    bal = D(0)
    for en, b in walk:
        if sort_key(en) <= (dd, 4, 10**9):
            bal = b
    # look ahead: cash needed before the next deposit date
    if bal > 45000:
        amt = M(int((bal - 32000) / 1000) * 1000)
        post(dd, "Cash deposited into Vaanavil Bank CA", [Dr(BANK, amt), Cr(CASH, amt)],
             bank={"text": "CASH DEP BY SELF-SIMMAKKAL", "ref": None, "value_lag": 0},
             cash={"head": "Bank (contra)", "detail": "Cash deposited in Vaanavil Bank"}, prio=4, kind="contra")

for en, b in cash_walk():
    assert b >= 0, ("cash negative", en["date"], en["narr"], b)
bank_bal = D(0)
for en in sorted(ENTRIES, key=sort_key):
    for a, dr, cr in en["lines"]:
        if a == BANK:
            bank_bal += dr - cr
    assert bank_bal >= 0, ("bank negative", en["date"], en["narr"], bank_bal)


def bal(a):
    return sum(dr - cr for en in ENTRIES for x, dr, cr in en["lines"] if x == a)


CASH_BOOK_CLOSE = bal(CASH)
BANK_CLOSE_BEFORE_ADJ = bal(BANK)

# ================================================================ year-end adjustments (31-3-2026)
ADJ = []


def adj(narr, lines):
    ADJ.append(post(FY2, narr, lines, prio=10, kind="adjustment"))


AUDIT_NEW = D(30000)
adj("March 2026 wages outstanding (paid 7-4-2026)", [Dr("Wages", WAGES_PM), Cr("Outstanding wages", WAGES_PM)])
adj("March 2026 rent outstanding (paid to landlord on 4-4-2026)", [Dr("Rent", RENT_PM), Cr("Outstanding rent", RENT_PM)])
adj("Audit fee for FY 2025-26 provided", [Dr("Audit fees", AUDIT_NEW), Cr("Audit fee payable", AUDIT_NEW)])
adj("Prepaid insurance of last year charged to this year", [Dr("Insurance", PREPAID_INS_OPEN), Cr("Prepaid insurance", PREPAID_INS_OPEN)])
PREPAID_INS = M(INS_PREM * 4 / 12)
adj("Insurance prepaid for Apr-Jul 2026 (4/12 of premium)", [Dr("Prepaid insurance", PREPAID_INS), Cr("Insurance", PREPAID_INS)])
PREPAID_AMC = M(AMC_AMT * 9 / 12)
adj("AMC prepaid for Apr-Dec 2026 (9/12)", [Dr("Prepaid AMC", PREPAID_AMC), Cr("Computer AMC", PREPAID_AMC)])
adj("Interest accrued on FD for Oct 2025-Mar 2026", [Dr("Interest accrued on FD", FD_HALF), Cr("Interest on fixed deposit", FD_HALF)])
adj("Interest on term loan for 2025-26 per bank certificate", [Dr("Interest on term loan", loan_int), Cr("Term loan - Vaanavil Bank", loan_int)])
DEP = {
    "Furniture & fixtures (opening WDV, 10% WDV)": M(FURN_OPEN * D("0.10")),
    "Godown racks added 2-10-2025 (10% WDV for 6 months)": M(RACK_COST * D("0.10") * 6 / 12),
    "Computers & printer (40% WDV)": M(COMP_OPEN * D("0.40")),
    "Goods carrier (15% SLM on cost)": M(VAN_COST * D("0.15")),
}
adj("Depreciation on furniture & fixtures", [Dr("Depreciation", DEP["Furniture & fixtures (opening WDV, 10% WDV)"]
                                             + DEP["Godown racks added 2-10-2025 (10% WDV for 6 months)"]),
                                            Cr("Furniture & fixtures", DEP["Furniture & fixtures (opening WDV, 10% WDV)"]
                                               + DEP["Godown racks added 2-10-2025 (10% WDV for 6 months)"])])
adj("Depreciation on computers & printer", [Dr("Depreciation", DEP["Computers & printer (40% WDV)"]),
                                            Cr("Computers & printer", DEP["Computers & printer (40% WDV)"])])
adj("Depreciation on goods carrier", [Dr("Depreciation", DEP["Goods carrier (15% SLM on cost)"]),
                                      Cr("Goods carrier - accumulated depreciation", DEP["Goods carrier (15% SLM on cost)"])])
adj("Nila Lights & Sounds closed down - balance written off", [Dr("Bad debts", 13900), Cr("Nila Lights & Sounds", 13900)])
DEBTORS = {a: bal(a) for a, g in GROUP.items() if g == "Trade receivable" and bal(a) != 0}
DEBTORS_GROSS = sum(DEBTORS.values())
PROV_DD = M(DEBTORS_GROSS * D("0.05"))
adj("Provision for doubtful debts raised to 5% of debtors", [Dr("Provision for doubtful debts (P&L)", PROV_DD - PROV_DD_OPEN),
                                                            Cr("Provision for doubtful debts", PROV_DD - PROV_DD_OPEN)])
# (bank balance not affected by adjustments)
assert bal(BANK) == BANK_CLOSE_BEFORE_ADJ

# ================================================================ closing stock and final accounts
STOCK_ROWS = []
CLOSE_COST = D(0)
CLOSE_VAL = D(0)
for k, q in CLOSE_QTY.items():
    desc, _, unit, cost, _ = ITEMS[k]
    at_cost = M(cost * q)
    val = at_cost
    if k in OBSOLETE:
        oq, nrv, why = OBSOLETE[k]
        val = M(cost * (q - oq)) + M(nrv * oq)
    STOCK_ROWS.append({"item": desc, "qty": q, "unit": unit, "cost_rate": cost, "at_cost": at_cost, "valued_at": val})
    CLOSE_COST += at_cost
    CLOSE_VAL += val
WRITE_DOWN = CLOSE_COST - CLOSE_VAL

BAL = {a: bal(a) for a in GROUP}
tb_dr = sum(v for v in BAL.values() if v > 0)
tb_cr = -sum(v for v in BAL.values() if v < 0)
assert tb_dr == tb_cr, ("trial balance", tb_dr, tb_cr)

SALES_GROSS = -BAL["Sales"]
SALES_RET = BAL["Sales returns"]
NET_SALES = SALES_GROSS - SALES_RET
PURCHASES = BAL["Purchases"]
WITHDRAWN = -BAL["Goods withdrawn by partner"]
COGS = BAL["Opening stock"] + PURCHASES - WITHDRAWN - CLOSE_VAL
GP = NET_SALES - COGS
EXPENSES = {a: BAL[a] for a, g in GROUP.items() if g == "Expense" and BAL[a] != 0}
OTHER_INC = {a: -BAL[a] for a, g in GROUP.items() if g == "Other income" and BAL[a] != 0}
NP = GP + sum(OTHER_INC.values()) - sum(EXPENSES.values())
IOC = {p: M(FIXED_CAP[p] * IOC_RATE) for p in PARTNERS}
SALARY = {PARTNERS[0]: D("0.00"), PARTNERS[1]: M(SALARY_PM * 12)}
DIVISIBLE = NP - sum(IOC.values()) - sum(SALARY.values())
assert DIVISIBLE > 0, ("profit not enough for appropriations", NP)
SHARE = {PARTNERS[0]: M(DIVISIBLE * 3 / 5)}
SHARE[PARTNERS[1]] = DIVISIBLE - SHARE[PARTNERS[0]]
CUR_ACC = {}
for p in PARTNERS:
    CUR_ACC[p] = {"opening": OPEN_CUR[p], "interest_on_capital": IOC[p], "salary": SALARY[p], "share_of_profit": SHARE[p],
                  "drawings_and_debits": BAL[f"{p} - Current account"] + OPEN_CUR[p]}
    CUR_ACC[p]["closing"] = -BAL[f"{p} - Current account"] + IOC[p] + SALARY[p] + SHARE[p]
    assert CUR_ACC[p]["closing"] == CUR_ACC[p]["opening"] + IOC[p] + SALARY[p] + SHARE[p] - CUR_ACC[p]["drawings_and_debits"]

CREDITORS = {a: -BAL[a] for a, g in GROUP.items() if g == "Trade payable" and BAL[a] != 0}
GST_NET = -BAL["GST payable (net)"]
for a in GST_OUT + GST_IN:
    assert BAL[a] == 0, a
FURN_CLOSE, COMP_CLOSE = BAL["Furniture & fixtures"], BAL["Computers & printer"]
VAN_ACC_CLOSE = -BAL["Goods carrier - accumulated depreciation"]
VAN_NET = VAN_COST - VAN_ACC_CLOSE
PPE_NET = FURN_CLOSE + COMP_CLOSE + VAN_NET
LOAN_BOOK = -BAL["Term loan - Vaanavil Bank"]
assert LOAN_BOOK == LOAN_CLOSE, (LOAN_BOOK, LOAN_CLOSE)

LIAB = [("Partners' fixed capital - " + p, FIXED_CAP[p]) for p in PARTNERS]
LIAB += [("Partners' current account - " + p, CUR_ACC[p]["closing"]) for p in PARTNERS]
LIAB += [("Term loan from Vaanavil Bank (secured)", LOAN_BOOK)]
LIAB += [("Trade payables - " + n, v) for n, v in CREDITORS.items()]
LIAB += [("Outstanding wages", -BAL["Outstanding wages"]), ("Outstanding rent", -BAL["Outstanding rent"]),
         ("Audit fee payable", -BAL["Audit fee payable"])]
LIAB += [("GST payable (Jan-Mar 2026)", GST_NET)] if GST_NET > 0 else []
ASSETS = [("Furniture & fixtures (WDV)", FURN_CLOSE), ("Computers & printer (WDV)", COMP_CLOSE),
          ("Goods carrier (cost less accumulated depreciation)", VAN_NET), ("Fixed deposit with Vaanavil Bank", FD_AMT),
          ("Interest accrued on FD", BAL["Interest accrued on FD"]), ("Rent deposit", RENT_DEP),
          ("Closing stock (lower of cost and NRV)", CLOSE_VAL), ("Sundry debtors less provision for doubtful debts", DEBTORS_GROSS - PROV_DD),
          ("Prepaid insurance", BAL["Prepaid insurance"]), ("Prepaid AMC", BAL["Prepaid AMC"]), ("Cash in hand", BAL[CASH]),
          ("Cash at bank - Vaanavil Bank CA", BAL[BANK])]
ASSETS += [("GST input credit carried forward", -GST_NET)] if GST_NET < 0 else []
BS_L, BS_A = sum(v for _, v in LIAB), sum(v for _, v in ASSETS)
assert BS_L == BS_A, ("balance sheet", BS_L, BS_A)
assert all(v >= 0 for _, v in ASSETS), ASSETS
print(f"Net sales {f(NET_SALES)}  GP {f(GP)} ({GP / NET_SALES:.1%})  NP {f(NP)}  BS {f(BS_L)}  cash {f(BAL[CASH])}  bank {f(BAL[BANK])}")
print("stock low-water", stock_low, "close", CLOSE_QTY)

# ================================================================ rendering
if OUT.exists():
    shutil.rmtree(OUT)
ATTACH.mkdir(parents=True)
KEY.mkdir(parents=True)
WORK = OUT / "_work"
WORK.mkdir()


def box(t, style):
    t.setStyle(TableStyle(style))
    return t


def render_sales_l4(inv, path):
    """Own layout: receiver block LEFT, supplier block RIGHT, dates dd.mm.yyyy, trade discount column,
    HSN-wise tax summary, firm's name repeated only in the signature stamp."""
    s, b = inv["seller"], inv["buyer"]
    is_cn = inv["doc_type"] == "credit_note"
    doc = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=13 * mm, rightMargin=13 * mm, topMargin=9 * mm, bottomMargin=9 * mm)
    el = [box(Table([[P("<font size=7>Ph: " + BIZ_PHONE + " | vaigaielectricmart@example.in</font>"),
                      P("<font size=7>ORIGINAL - BUYER'S COPY</font>", RIGHT)]], colWidths=[92 * mm, 92 * mm]), [])]
    el.append(P(f"<b>{'CREDIT NOTE' if is_cn else 'INVOICE'}</b>", ParagraphStyle("h", parent=CENTER, fontSize=13, leading=17)))
    el.append(Spacer(1, 2 * mm))
    recv = (f"<font size=7>RECEIVER (BILLED &amp; SHIPPED TO)</font><br/><b>M/s. {e(b['name'])}</b><br/>{e(b['address'])}<br/>"
            f"GSTIN/UIN : {b['gstin']}<br/>State : {e(b['state'])} &nbsp; Code : {b['state_code']}")
    supp = (f"<font size=7>SUPPLIER</font><br/><b>{e(s['name'])}</b><br/>{e(s['address'])}<br/>GSTIN : {s['gstin']}<br/>"
            f"State Code : {s['state_code']} &nbsp; (Partnership firm)")
    el.append(box(Table([[P(recv), P(supp)]], colWidths=[100 * mm, 84 * mm]),
                  [("BOX", (0, 0), (-1, -1), 0.7, colors.black), ("LINEAFTER", (0, 0), (0, 0), 0.7, colors.black),
                   ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    if is_cn:
        src = inv["against"]
        meta = [[P(f"Cr. Note No.<br/><b>{e(inv['invoice_no'])}</b>"), P(f"Dt.<br/><b>{inv['date']:%d.%m.%Y}</b>"),
                 P(f"Original Inv. Ref<br/><b>{e(src['invoice_no'])}</b>"), P(f"Orig. Inv. Dt.<br/><b>{src['date']:%d.%m.%Y}</b>")]]
    else:
        meta = [[P(f"Inv. Ref<br/><b>{e(inv['invoice_no'])}</b>"), P(f"Dt.<br/><b>{inv['date']:%d.%m.%Y}</b>"),
                 P(f"Terms<br/>{'45 days' if b['state_code'] != '33' else '30 days'}"),
                 P(f"Despatch through<br/>{'Swiftline Cargo' if b['state_code'] != '33' else 'Own goods carrier TN 59 BQ 4471'}")]]
    el.append(box(Table(meta, colWidths=[52 * mm, 34 * mm, 46 * mm, 52 * mm]),
                  [("BOX", (0, 0), (-1, -1), 0.7, colors.black), ("INNERGRID", (0, 0), (-1, -1), 0.4, colors.black)]))
    el.append(Spacer(1, 2 * mm))
    rows = [["Sl", "Product", "HSN", "Qty", "UoM", "List Rate", "Disc %", "Net Value"]]
    for i, l in enumerate(inv["lines"], 1):
        rows.append([str(i), P(e(l["description"]), SMALL), l["hsn"], str(l["qty"]), l["unit"], f(l["rate"]),
                     f"{l['disc']:g}" if l["disc"] else "-", f(l["taxable"])])
    rows.append(["", P("<b>Value of goods</b>"), "", "", "", "", "", f(inv["taxable"])])
    el.append(box(Table(rows, colWidths=[8 * mm, 70 * mm, 14 * mm, 12 * mm, 13 * mm, 22 * mm, 14 * mm, 31 * mm], repeatRows=1),
                  [("LINEBELOW", (0, 0), (-1, 0), 0.8, colors.black), ("LINEABOVE", (0, -1), (-1, -1), 0.8, colors.black),
                   ("BOX", (0, 0), (-1, -1), 0.7, colors.black), ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 7.5),
                   ("FONTSIZE", (0, 1), (-1, -1), 8), ("ALIGN", (3, 1), (-1, -1), "RIGHT")]))
    el.append(Spacer(1, 2 * mm))
    by_hsn = defaultdict(lambda: defaultdict(D))
    for l in inv["lines"]:
        for t in ("taxable", "cgst", "sgst", "igst"):
            by_hsn[l["hsn"]][t] += l[t]
    intra = inv["igst"] == 0
    hdr = ["HSN/SAC", "Taxable Value"] + (["CGST 9%", "SGST 9%"] if intra else ["IGST 18%"]) + ["Total Tax"]
    trows = [hdr]
    for h, t in sorted(by_hsn.items()):
        trows.append([h, f(t["taxable"])] + ([f(t["cgst"]), f(t["sgst"])] if intra else [f(t["igst"])])
                     + [f(t["cgst"] + t["sgst"] + t["igst"])])
    tax_tbl = box(Table(trows, colWidths=[18 * mm, 24 * mm] + ([20 * mm, 20 * mm] if intra else [22 * mm]) + [20 * mm]),
                  [("GRID", (0, 0), (-1, -1), 0.4, colors.grey), ("FONTSIZE", (0, 0), (-1, -1), 7), ("ALIGN", (1, 1), (-1, -1), "RIGHT")])
    tot = [["Value of goods", f(inv["taxable"])]]
    tot += [["Add CGST", f(inv["cgst"])], ["Add SGST", f(inv["sgst"])]] if intra else [["Add IGST", f(inv["igst"])]]
    tot += [["Rounded off", f(inv["round_off"])], ["CREDIT NOTE VALUE" if is_cn else "INVOICE VALUE", f(inv["total"])]]
    tot_tbl = box(Table(tot, colWidths=[30 * mm, 28 * mm]),
                  [("ALIGN", (1, 0), (1, -1), "RIGHT"), ("FONT", (0, -1), (-1, -1), "Helvetica-Bold", 9.5),
                   ("LINEABOVE", (0, -1), (-1, -1), 0.8, colors.black), ("FONTSIZE", (0, 0), (-1, -2), 8)])
    el.append(Table([[tax_tbl, tot_tbl]], colWidths=[122 * mm, 62 * mm], style=[("VALIGN", (0, 0), (-1, -1), "TOP")]))
    el.append(Spacer(1, 2 * mm))
    el.append(P(f"<b>Amount chargeable (in words):</b> {inv['words']}"))
    if is_cn:
        el.append(P("Reason: Sales return - 1200 mm fans supplied in place of 900 mm; goods received back in good condition."))
    el.append(Spacer(1, 3 * mm))
    stamp = box(Table([[P(f"<b>for {e(s['name'])}</b><br/><br/><br/>Partner", CENTER)]], colWidths=[62 * mm]),
                [("BOX", (0, 0), (-1, -1), 1.2, colors.HexColor("#2b3f8c")), ("TEXTCOLOR", (0, 0), (-1, -1), colors.HexColor("#2b3f8c"))])
    bankinfo = P(f"<font size=7>Our bank: {BANK_NAME}, {BANK_BRANCH}, CA {CA_NO}, IFSC VANB0000417<br/>"
                 "Interest @ 18% p.a. on bills not paid by the due date. Subject to Madurai jurisdiction. E. &amp; O.E.</font>")
    el.append(Table([[bankinfo, stamp]], colWidths=[120 * mm, 64 * mm], style=[("VALIGN", (0, 0), (-1, -1), "BOTTOM")]))
    doc.build(el)


def render_thermal(inv, path):
    """Compact thermal-printer cash memo (80 mm roll)."""
    s, b = inv["seller"], inv["buyer"]
    h = 175 * mm
    doc = SimpleDocTemplate(str(path), pagesize=(80 * mm, h), leftMargin=4 * mm, rightMargin=4 * mm, topMargin=4 * mm, bottomMargin=4 * mm)
    w = 72 * mm
    el = [P(f"<b>{e(s['name']).upper()}</b>", ParagraphStyle("tb", parent=MONO_C, fontName="Courier-Bold", fontSize=9.5, leading=11)),
          P("Town Hall Rd, Madurai-1  Ph 98430xxxxx", MONO_C), P(f"GSTIN {s['gstin']}", MONO_C),
          P("-" * 40, MONO), P("CASH MEMO / TAX INVOICE", MONO_C), P("-" * 40, MONO),
          P(f"No:{inv['invoice_no']}  {inv['date']:%d/%m/%y} 17:42", MONO), P(f"Cust: VAIGAI ELECTRIC MART", MONO),
          P(f"GSTIN: {b['gstin']}", MONO), P("-" * 40, MONO)]
    rows = [["Item", "Qty", "Rate", "Amt"]]
    for l in inv["lines"]:
        rows.append([P(e(l["description"]), MONO), str(l["qty"]), f"{l['rate']:.2f}", f"{l['taxable']:.2f}"])
    el.append(box(Table(rows, colWidths=[33 * mm, 9 * mm, 14 * mm, 16 * mm]),
                  [("FONT", (0, 0), (-1, -1), "Courier", 8), ("ALIGN", (1, 0), (-1, -1), "RIGHT"), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                   ("LINEBELOW", (0, 0), (-1, 0), 0.5, colors.black), ("TOPPADDING", (0, 0), (-1, -1), 1), ("BOTTOMPADDING", (0, 0), (-1, -1), 1)]))
    el.append(P("-" * 40, MONO))
    for k, v in [("Taxable", inv["taxable"]), ("CGST 9%", inv["cgst"]), ("SGST 9%", inv["sgst"]), ("R/off", inv["round_off"])]:
        el.append(P(f"{k:<22}{v:>12.2f}".replace(" ", "&nbsp;"), MONO))
    el.append(P(f"{'NET AMT':<18}{inv['total']:>16.2f}".replace(" ", "&nbsp;"), MONO_B))
    el.append(P("PAID: CASH", MONO))
    el.append(P("-" * 40, MONO))
    el.append(P("Thank you! Visit again", MONO_C))
    el.append(P("No exchange without bill", MONO_C))
    doc.build(el)


def render_power(inv, path):
    """Electricity bill-cum-notice."""
    b = inv["buyer"]
    doc = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=14 * mm)
    lines = inv["lines"]
    el = [P(f"<b>{POWER_BOARD}</b>", ParagraphStyle("pb", parent=CENTER, fontSize=12, leading=15)),
          P("Madurai Urban Circle - Tallakulam Section", CENTER), P("<b>LT BILL CUM DEMAND NOTICE</b>", CENTER), Spacer(1, 4 * mm)]
    info = [["Service Connection No.", "04-112-0459", "Tariff", "LT V - Commercial"],
            ["Name", P(e(b["name"])), "Phase", "Three phase, 2 kW"],
            ["Address", P("14/3 North Masi Street, Madurai"), "Bill date", f"{inv['date']:%d/%m/%Y}"],
            ["Assessment period", f"{(inv['date'] - timedelta(days=60)):%d/%m/%Y} to {inv['date']:%d/%m/%Y}", "Due date",
             f"{(inv['date'] + timedelta(days=15)):%d/%m/%Y}"],
            ["Previous reading", str(inv["prev"]), "Present reading", str(inv["prev"] + inv["units"])],
            ["Units consumed", str(inv["units"]), "Multiplying factor", "1"]]
    el.append(box(Table(info, colWidths=[38 * mm, 50 * mm, 34 * mm, 52 * mm]),
                  [("GRID", (0, 0), (-1, -1), 0.4, colors.black), ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                   ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#eeeeee")), ("BACKGROUND", (2, 0), (2, -1), colors.HexColor("#eeeeee"))]))
    el.append(Spacer(1, 4 * mm))
    ch = [["Charges", "Rs."]] + [[l["description"], f(l["taxable"])] for l in lines]
    ch += [["Rounding", f(inv["round_off"])], ["NET AMOUNT PAYABLE", f(inv["total"])]]
    el.append(box(Table(ch, colWidths=[110 * mm, 40 * mm]),
                  [("GRID", (0, 0), (-1, -1), 0.4, colors.black), ("ALIGN", (1, 0), (1, -1), "RIGHT"),
                   ("FONT", (0, -1), (-1, -1), "Helvetica-Bold", 10), ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 9)]))
    el += [Spacer(1, 4 * mm), P(f"Rupees {G.words_indian(int(inv['total']))} only"), Spacer(1, 4 * mm),
           P("Pay through BBPS / any authorised UPI app before the due date to avoid disconnection. "
             "Not a GST invoice - electricity is exempt from GST.", SMALL)]
    doc.build(el)


def render_insurance(inv, path):
    """Premium receipt cum tax invoice with policy schedule."""
    s, b = inv["seller"], inv["buyer"]
    doc = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm, topMargin=14 * mm)
    el = [box(Table([[P(f"<font size=14 color='white'><b>{e(s['name'])}</b></font><br/>"
                        f"<font color='white' size=8>{e(s['address'])} | GSTIN {s['gstin']}</font>")]], colWidths=[178 * mm]),
              [("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#7a1f1f")), ("TOPPADDING", (0, 0), (-1, -1), 7), ("BOTTOMPADDING", (0, 0), (-1, -1), 7)]),
          Spacer(1, 4 * mm), P("<b>PREMIUM RECEIPT CUM TAX INVOICE</b>", CENTER), Spacer(1, 3 * mm)]
    sched = [["Policy No.", inv["invoice_no"], "Receipt date", f"{inv['date']:%d %B %Y}"],
             ["Product", P("Shopkeeper's Package Policy"), "Period of insurance", P("From 00:00 hrs 01-08-2025 to midnight 31-07-2026")],
             ["Insured", P(f"{e(b['name'])}, {e(b['address'])}"), "Insured GSTIN", b["gstin"]],
             ["Sum insured", "Stock Rs 12,00,000; Building contents Rs 3,00,000", "", ""],
             ["Mode of payment", "NEFT", "SAC", "997137"]]
    el.append(box(Table(sched, colWidths=[30 * mm, 62 * mm, 34 * mm, 52 * mm]),
                  [("GRID", (0, 0), (-1, -1), 0.4, colors.grey), ("FONTSIZE", (0, 0), (-1, -1), 8.5), ("SPAN", (1, 3), (3, 3)),
                   ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    el.append(Spacer(1, 5 * mm))
    prem = [["Net premium", f(inv["taxable"])], ["CGST @ 9%", f(inv["cgst"])], ["SGST @ 9%", f(inv["sgst"])],
            ["Total premium received", f(inv["total"])]]
    el.append(box(Table(prem, colWidths=[60 * mm, 35 * mm], hAlign="LEFT"),
                  [("LINEBELOW", (0, -2), (-1, -2), 0.6, colors.black), ("ALIGN", (1, 0), (1, -1), "RIGHT"),
                   ("FONT", (0, -1), (-1, -1), "Helvetica-Bold", 10)]))
    el += [Spacer(1, 4 * mm), P(f"Received with thanks {inv['words']}."), Spacer(1, 10 * mm),
           P("Authorised signatory - Madurai Regional Office", RIGHT),
           P("This receipt is valid subject to realisation of the payment. Please read the policy wording for exclusions.", SMALL)]
    doc.build(el)


def render(inv, path):
    t = inv["template"]
    if t in ("L4", "CN"):
        render_sales_l4(inv, path)
    elif t == "L5":
        render_thermal(inv, path)
    elif t == "L6":
        render_power(inv, path)
    elif t == "L7":
        render_insurance(inv, path)
    else:
        G.TEMPLATES[t](inv, path)


BILLS = SALES + [CN] + PURCH + EXP_DOCS
BILLS.sort(key=lambda x: (x["date"], x["doc_id"]))
n = len(BILLS)
forced = {id(x): "photo" for x in BILLS if x["template"] == "L5"}
forced[id(ELEC[1])] = "scan"
forced[id(ELEC[4])] = "photo"
for x in BILLS:
    if x["template"] == "L7":
        forced[id(x)] = "digital"
n_photo, n_scan = round(n * 0.25), round(n * 0.25)
pool = ["photo"] * (n_photo - sum(1 for v in forced.values() if v == "photo")) + \
       ["scan"] * (n_scan - sum(1 for v in forced.values() if v == "scan"))
pool += ["digital"] * (n - len(forced) - len(pool))
rng.shuffle(pool)
names_used = set()


def file_name(inv, form):
    d = inv["date"] + timedelta(days=rng.randint(0, 4))
    while True:
        if form == "photo":
            c = rng.choice([f"PXL_{d:%Y%m%d}_{rng.randint(10**8, 10**9 - 1)}.jpg",
                            f"IMG-{d:%Y%m%d}-WA{rng.randint(1, 120):04d}.jpg",
                            f"{d:%Y%m%d}_{rng.randint(9, 20):02d}{rng.randint(0, 59):02d}{rng.randint(0, 59):02d}.jpg",
                            f"photo from revathi ({rng.randint(2, 40)}).jpg"])
        elif form == "scan":
            c = rng.choice([f"Adobe Scan {d:%d %b %Y}.pdf", f"EPSON{rng.randint(1, 400):03d}.PDF",
                            f"Doc_{d:%Y%m%d}_{rng.randint(1, 9):04d}.pdf", f"scanned_{d:%d%m%y}.pdf"])
        else:
            no = inv["invoice_no"].replace("/", "_").replace(" ", "")
            first = inv["seller"]["name"].split()[0].lower() if inv["doc_type"] not in ("sales", "credit_note") else "vem"
            c = rng.choice([f"{first}_{no}.pdf", f"TaxInvoice_{no}.pdf", f"{first} {d:%b%y}.pdf", f"{no}.pdf",
                            f"attachment {rng.randint(1, 99)}.pdf"])
            if inv["doc_type"] == "sales":
                c = rng.choice([f"VEM Sales {no}.pdf", f"Inv {no}.pdf", f"{no}.pdf"])
        if c.lower() not in names_used:
            names_used.add(c.lower())
            return c


INDEX = []
TYPE_NAME = {"sales": "sale", "purchase": "purchase", "expense": "expense", "credit_note": "credit_note", "fixed_asset": "fixed_asset"}
for x in BILLS:
    form = forced.get(id(x)) or pool.pop()
    clean = WORK / f"{x['doc_id']}.pdf"
    render(x, clean)
    nm = file_name(x, form)
    if form == "digital":
        shutil.copy(clean, ATTACH / nm)
    elif form == "scan":
        G.make_scanned(G.page_image(clean), rng, ATTACH / nm)
    else:
        G.make_photo(G.page_image(clean, dpi=170 if x["template"] == "L5" else 150), rng, ATTACH / nm)
    party_name = x["buyer"]["name"] if x["doc_type"] in ("sales", "credit_note") else x["seller"]["name"]
    INDEX.append({"file": nm, "form": form, "doc_id": x["doc_id"], "type": TYPE_NAME[x["doc_type"]], "layout": x["template"],
                  "invoice_no": x["invoice_no"], "date": x["date"].isoformat(), "party": party_name,
                  "inter_state": bool(x["igst"]), "taxable": str(x["taxable"]), "cgst": str(x["cgst"]), "sgst": str(x["sgst"]),
                  "igst": str(x["igst"]), "gst": str(x["cgst"] + x["sgst"] + x["igst"]), "round_off": str(x["round_off"]),
                  "total": str(x["total"]),
                  "booked_to": x.get("account") or {"sales": "Sales", "credit_note": "Sales returns", "purchase": "Purchases"}[x["doc_type"]],
                  "note": x.get("note")})


def scan_multi(pdf, out, dpi=160):
    parts = []
    with pymupdf.open(pdf) as d:
        for i in range(len(d)):
            pix = d[i].get_pixmap(dpi=dpi)
            from PIL import Image
            img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            p = WORK / f"_scanpage_{i}.pdf"
            G.make_scanned(img, rng, p)
            parts.append(p)
    res = pymupdf.open()
    for p in parts:
        with pymupdf.open(p) as src:
            res.insert_pdf(src)
    res.save(out)
    res.close()


# ---------------------------------------------------------------- last year's balance sheet: vertical, schedules, scanned
H = ParagraphStyle("H", parent=BASE, fontSize=12, leading=15, alignment=1)
S9 = ParagraphStyle("S9", parent=BASE, fontSize=9, leading=11.5)
open_cur_total = sum(OPEN_CUR.values())
cl_total = sum(OPEN_CREDITORS.values()) + WAGES_PM + AUDIT_OPEN + GST_OPEN
fa_total = FURN_OPEN + COMP_OPEN + VAN_COST - VAN_ACC_OPEN
deb_net = sum(OPEN_DEBTORS.values()) - PROV_DD_OPEN
ca_total = OPEN_STOCK_VAL + deb_net + CASH_OPEN + BANK_OPEN + RENT_DEP + PREPAID_INS_OPEN
src_total = sum(FIXED_CAP.values()) + open_cur_total + LOAN_OPEN + cl_total
app_total = fa_total + FD_AMT + ca_total
assert src_total == app_total, (src_total, app_total)
rows = [["Particulars", "Sch.", "As at 31.03.2025", "As at 31.03.2024"],
        [P("<b>I. SOURCES OF FUNDS</b>"), "", "", ""],
        ["1. Partners' Funds", "", "", ""],
        ["    (a) Partners' Capital Accounts", "A", f(sum(FIXED_CAP.values())), "17,50,000.00"],
        ["    (b) Partners' Current Accounts", "A", f(open_cur_total), "44,180.00"],
        ["2. Loan Funds - Secured", "", "", ""],
        [P("&nbsp;&nbsp;&nbsp;&nbsp;Term loan from Vaanavil Bank Ltd<br/>&nbsp;&nbsp;&nbsp;&nbsp;(hypothecation of stock and book debts)"), "",
         f(LOAN_OPEN), "4,12,600.00"],
        ["3. Current Liabilities & Provisions", "B", f(cl_total), "1,61,320.00"],
        [P("<b>TOTAL</b>"), "", f(src_total), "23,68,100.00"],
        [P("<b>II. APPLICATION OF FUNDS</b>"), "", "", ""],
        ["1. Fixed Assets (net block)", "C", f(fa_total), "6,25,000.00"],
        ["2. Investments: Fixed deposit with Vaanavil Bank", "", f(FD_AMT), "2,00,000.00"],
        ["3. Current Assets, Loans & Advances", "D", f(ca_total), "15,43,100.00"],
        [P("<b>TOTAL</b>"), "", f(app_total), "23,68,100.00"]]
t_bs = box(Table(rows, colWidths=[92 * mm, 12 * mm, 36 * mm, 36 * mm]),
           [("LINEBELOW", (0, 0), (-1, 0), 0.8, colors.black), ("LINEABOVE", (0, 8), (-1, 8), 0.6, colors.black),
            ("LINEBELOW", (0, 8), (-1, 8), 0.6, colors.black), ("LINEABOVE", (0, 13), (-1, 13), 0.6, colors.black),
            ("LINEBELOW", (0, 13), (-1, 13), 1.2, colors.black), ("FONTSIZE", (0, 0), (-1, -1), 9),
            ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 9), ("ALIGN", (2, 0), (-1, -1), "RIGHT"), ("ALIGN", (1, 0), (1, -1), "CENTER")])
schA = [["Schedule A - Partners' Accounts", PARTNERS[0], PARTNERS[1], "Total"],
        ["Capital account (fixed as per deed)", f(FIXED_CAP[PARTNERS[0]]), f(FIXED_CAP[PARTNERS[1]]), f(sum(FIXED_CAP.values()))],
        ["Current account - closing balance (Cr)", f(OPEN_CUR[PARTNERS[0]]), f(OPEN_CUR[PARTNERS[1]]), f(open_cur_total)],
        ["Profit sharing ratio", "3", "2", ""]]
schB = [["Schedule B - Current Liabilities & Provisions", "Rs."],
        *[[f"Sundry creditors - {k}", f(v)] for k, v in OPEN_CREDITORS.items()],
        ["Wages payable for March 2025", f(WAGES_PM)], ["Provision for audit fee", f(AUDIT_OPEN)],
        ["GST payable - GSTR-3B Jan-Mar 2025", f(GST_OPEN)], ["Total", f(cl_total)]]
schC = [["Schedule C - Fixed Assets", "Gross / WDV b/f", "Depreciation to date", "Net block"],
        ["Furniture & fixtures (WDV method, 10%)", f(FURN_OPEN), "-", f(FURN_OPEN)],
        ["Computers & printer (WDV method, 40%)", f(COMP_OPEN), "-", f(COMP_OPEN)],
        ["Goods carrier - bought 01.04.2023 (SLM 15% on cost)", f(VAN_COST), f(VAN_ACC_OPEN), f(VAN_COST - VAN_ACC_OPEN)],
        ["Total", "", "", f(fa_total)]]
schD = [["Schedule D - Current Assets, Loans & Advances", "Rs."],
        ["Stock-in-trade (Schedule E, at cost)", f(OPEN_STOCK_VAL)],
        *[[f"Sundry debtors - {k}", f(v)] for k, v in OPEN_DEBTORS.items()],
        ["Less: Provision for doubtful debts", f"({f(PROV_DD_OPEN)})"],
        ["Cash on hand", f(CASH_OPEN)], [f"Balance with {BANK_NAME} - CA {CA_NO[-4:]}", f(BANK_OPEN)],
        ["Rent advance to landlord", f(RENT_DEP)], ["Prepaid insurance (Apr-Jul 2025)", f(PREPAID_INS_OPEN)], ["Total", f(ca_total)]]
schE = [["Schedule E - Stock-in-trade as on 31.03.2025", "Qty", "Rate", "Value"]] + \
       [[ITEMS[k][0], f"{q} {ITEMS[k][2]}", f(ITEMS[k][3]), f(M(ITEMS[k][3] * q))] for k, q in OPEN_QTY.items()] + \
       [["Total", "", "", f(OPEN_STOCK_VAL)]]


def sched(data, widths):
    return box(Table(data, colWidths=widths),
               [("GRID", (0, 0), (-1, -1), 0.35, colors.black), ("FONTSIZE", (0, 0), (-1, -1), 7.8),
                ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 7.8), ("ALIGN", (1, 1), (-1, -1), "RIGHT"),
                ("FONT", (0, -1), (-1, -1), "Helvetica-Bold", 7.8)])


bs_pdf = WORK / "bs.pdf"
doc = SimpleDocTemplate(str(bs_pdf), pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm, topMargin=14 * mm, bottomMargin=12 * mm)
doc.build([P("<b>VAIGAI ELECTRIC MART</b>", H), P("(A partnership firm) 14/3 North Masi Street, Madurai - 625001", CENTER),
           Spacer(1, 2 * mm), P("<b>BALANCE SHEET AS AT 31ST MARCH, 2025</b>", CENTER), P("(Amount in Rupees)", RIGHT), Spacer(1, 2 * mm),
           t_bs, Spacer(1, 6 * mm), P("Schedules A to E form an integral part of this Balance Sheet.", S9), Spacer(1, 12 * mm),
           Table([[P("As per our report of even date<br/>for R. NATARAJAN &amp; ASSOCIATES<br/>Chartered Accountants<br/>FRN 00xxxxS<br/><br/>"
                     "(R. Natarajan) Partner<br/>Madurai, 18.08.2025"),
                   P(f"for VAIGAI ELECTRIC MART<br/><br/><br/>{PARTNERS[0]}&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;{PARTNERS[1]}<br/>Partners", RIGHT)]],
                 colWidths=[88 * mm, 88 * mm]),
           PageBreak(), P("<b>VAIGAI ELECTRIC MART - Schedules to the Balance Sheet as at 31.03.2025</b>", S9), Spacer(1, 3 * mm),
           sched(schA, [70 * mm, 34 * mm, 34 * mm, 34 * mm]), Spacer(1, 3 * mm), sched(schB, [120 * mm, 40 * mm]), Spacer(1, 3 * mm),
           sched(schC, [72 * mm, 32 * mm, 34 * mm, 32 * mm]), Spacer(1, 3 * mm), sched(schD, [120 * mm, 40 * mm]), Spacer(1, 3 * mm),
           sched(schE, [92 * mm, 24 * mm, 22 * mm, 30 * mm])])
scan_multi(bs_pdf, ATTACH / "Audited BS 2024-25 - Vaigai.pdf")

# ---------------------------------------------------------------- bank statement (separate Dr/Cr, dd/mm/yy, Cr suffix, landscape)
bank_entries = [en for en in sorted(ENTRIES, key=sort_key) if en["bank"]]
brow = [["Tran Date", "Value Date", "Particulars", "Chq/Ref No.", "Debit", "Credit", "Balance"]]
run = BANK_OPEN
tot_dr = tot_cr = D(0)
for en in bank_entries:
    amt = sum(dr - cr for a, dr, cr in en["lines"] if a == BANK)
    run += amt
    ref = en["bank"]["ref"] or ""
    txt = en["bank"]["text"]
    if txt.startswith("BY CLG CHQ"):
        ref = txt.split()[3]
    if txt.startswith("CHQ PAID") and en["bank"]["ref"]:
        ref = en["bank"]["ref"]
    vd = en["date"] + timedelta(days=en["bank"]["value_lag"])
    brow.append([f"{en['date']:%d/%m/%y}", f"{vd:%d/%m/%y}", P(e(txt), SMALL), ref,
                 f(-amt) if amt < 0 else "", f(amt) if amt > 0 else "", f"{f(run)} Cr"])
    tot_dr += -amt if amt < 0 else 0
    tot_cr += amt if amt > 0 else 0
assert run == BAL[BANK]
bank_pdf = ATTACH / f"VaanavilBank_CA_{CA_NO}_Apr25toMar26.pdf"
doc = SimpleDocTemplate(str(bank_pdf), pagesize=landscape(A4), leftMargin=10 * mm, rightMargin=10 * mm, topMargin=10 * mm, bottomMargin=10 * mm)
summary = [["Opening Balance", "Total Debits", "Total Credits", "Closing Balance"],
           [f"{f(BANK_OPEN)} Cr", f(tot_dr), f(tot_cr), f"{f(run)} Cr"]]
doc.build([P(f"<b>{BANK_NAME}</b>", ParagraphStyle("bk", parent=BASE, fontSize=14, leading=17, textColor=colors.HexColor("#0b5d3b"))),
           P(f"{BANK_BRANCH} | IFSC: VANB0000417 | MICR: 625xxx004", SMALL), Spacer(1, 3 * mm),
           Table([[P(f"<b>Account Name:</b> VAIGAI ELECTRIC MART<br/><b>Address:</b> 14/3 North Masi Street, Madurai 625001<br/>"
                     f"<b>Customer ID:</b> 88120417"),
                   P(f"<b>Account No:</b> {CA_NO}<br/><b>Account Type:</b> Current Account - Trade<br/>"
                     f"<b>Statement Period:</b> 01-Apr-2025 to 31-Mar-2026<br/><b>Currency:</b> INR")]], colWidths=[135 * mm, 135 * mm]),
           Spacer(1, 3 * mm),
           box(Table(summary, colWidths=[50 * mm] * 4, hAlign="LEFT"),
               [("GRID", (0, 0), (-1, -1), 0.4, colors.grey), ("FONTSIZE", (0, 0), (-1, -1), 8.5), ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 8.5),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#dcefe5"))]),
           Spacer(1, 4 * mm),
           box(Table(brow, colWidths=[20 * mm, 20 * mm, 92 * mm, 42 * mm, 30 * mm, 30 * mm, 36 * mm], repeatRows=1),
               [("FONTSIZE", (0, 0), (-1, -1), 7.6), ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 8),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0b5d3b")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("ALIGN", (4, 1), (-1, -1), "RIGHT"), ("LINEBELOW", (0, 1), (-1, -1), 0.25, colors.HexColor("#bbbbbb")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]),
           Spacer(1, 4 * mm),
           P("** End of statement ** Computer generated statement, does not require signature. Please report discrepancies within 15 days.", SMALL)])

# ---------------------------------------------------------------- cash book (CSV with receipts AND payments)
cash_entries = [en for en in sorted(ENTRIES, key=sort_key) if any(a == CASH for a, _, _ in en["lines"]) and en["kind"] != "opening"]
run = CASH_OPEN
vno = {"r": 0, "p": 0}
with open(ATTACH / "Cash Book 2025-26.csv", "w", newline="", encoding="utf-8-sig") as fh:
    w = csv.writer(fh)
    w.writerow(["Dt", "Vr No", "Head", "Details", "Cash In", "Cash Out", "Bal"])
    w.writerow(["01.04.2025", "", "B/F", "Opening cash in drawer", "", "", f"{CASH_OPEN:.2f}"])
    for en in cash_entries:
        amt = sum(dr - cr for a, dr, cr in en["lines"] if a == CASH)
        run += amt
        if amt > 0:
            vno["r"] += 1
            v = f"R{vno['r']:03d}"
        else:
            vno["p"] += 1
            v = f"P{vno['p']:03d}"
        w.writerow([f"{en['date']:%d.%m.%Y}", v, en["cash"]["head"], en["cash"]["detail"],
                    f"{amt:.2f}" if amt > 0 else "", f"{-amt:.2f}" if amt < 0 else "", f"{run:.2f}"])
    w.writerow(["31.03.2026", "", "C/F", "Closing cash in drawer", "", "", f"{run:.2f}"])
assert run == BAL[CASH]

# ---------------------------------------------------------------- partners' e-mail to the accountant (.txt)
st_lines = []
for r in STOCK_ROWS:
    st_lines.append(f"   {r['item']:<52} {r['qty']:>5} {r['unit']:<6}  cost Rs {f(r['cost_rate']):>9} each")
nila = 13900
letter = f"""From: Revathi P <revathi.vem@example.in>
To: R. Natarajan & Associates <audit.rna@example.in>
Cc: K. Senthilnathan <ksn.vem@example.in>
Date: Sat, 4 Apr 2026 19:12:45 +0530
Subject: Vaigai Electric Mart - closing for 2025-26, details you asked for

Dear Natarajan sir,

Hope you are well. As discussed on the phone, I have put everything for 2025-26 into one folder - all purchase
and sales bills (some are photos taken on my mobile and some are scans from the shop printer, sorry about the
quality), last year's audited balance sheet, the Vaanavil Bank current account statement for the full year and
our cash book. Below are the other things you wanted to know before finalising the accounts.

Stock. We counted the godown and the shop on the night of 31st March. Everything is at our purchase price
(our suppliers did not change rates during the year):

{chr(10).join(st_lines)}

Two problems in this. Out of the ceiling fans, {OBSOLETE['FAN'][0]} pieces are the old non-star model - nobody wants them now
and the best offer we have is Rs {f(OBSOLETE['FAN'][1])} a piece. Also {OBSOLETE['SPK'][0]} spike guards had their cartons damaged in the
October rain; they work fine but we will have to sell them at about Rs {f(OBSOLETE['SPK'][1])} each. Please value these
accordingly.

Senthil took 2 ceiling fans and 3 coils of 2.5 sq mm wire for his new house on 20th January. Nothing was billed.
Our GST consultant has reversed the input credit on these (Rs {f(WD_ITC)}) in the Jan-Mar return, so please put the
cost plus that GST to his account.

Things relating to 2025-26 that were paid only after 31st March:
 - The boys' salary for March (Murugesan and Selvam) was paid on 7th April as usual.
 - Our landlord Arumugam was out of station in March, so March rent was handed over to him only on 4th April.
 - Your audit fee for this year - you mentioned Rs {f(AUDIT_NEW)} plus GST; you will send the bill later, but please
   take it in this year's accounts.

Insurance - the shop policy was renewed from 1st August 2025 for one year; receipt is in the folder.

Fixed deposit - Rs 2 lakh FD at 7% with interest paid every six months. Interest for Oct-Mar (Rs {f(FD_HALF)}) comes into the
current account on 1st April, so it is not in the statement.

Term loan - the bank's interest certificate for 2025-26 shows interest of Rs {f(loan_int)} debited to the loan account and an
outstanding balance of Rs {f(LOAN_CLOSE)} as on 31-03-2026. The EMI of Rs {f(EMI)} goes from the current account on the 5th.

Debtors - Nila Lights & Sounds (old balance Rs {f(D(nila))}) has closed the shop and the owner has left town. Please write it off.
For the rest, keep a provision of 5% of whatever is due from customers at year end, like last year.

Depreciation - same as last year: furniture 10% and computers 40% on written down value, and the goods carrier 15% on its
original cost of Rs {f(VAN_COST)} (straight line). The new godown racks were fixed in the first week of October, so only half a
year's depreciation on them.

Partnership deed (no changes this year): profit and loss shared 3:2 between Senthil and me; capitals are fixed at
Rs 10.5 lakh and Rs 7 lakh and carry 6% interest per year; I get Rs {f(SALARY_PM)} per month as working partner's salary (I have
been taking it monthly through NEFT); no interest is charged on drawings and current accounts carry no interest.
Senthil's monthly UPI transfers and my cash withdrawals in the cash book are our personal drawings.

Cash in the drawer on 31-03-2026 after closing: Rs {f(BAL[CASH])}.

GST - we are quarterly filers. The Jan-Mar 2026 tax will be paid along with the return in April.
Please do not provide for income tax in these accounts; you can work it out when filing the return.

Please prepare the Trading and P&L account, P&L appropriation, partners' accounts and balance sheet. Call me if anything
is not clear.

Regards,
Revathi
Vaigai Electric Mart, Madurai | {BIZ_PHONE}
"""
(ATTACH / "Mail from partners - year end details.txt").write_text(letter, encoding="utf-8")
shutil.rmtree(WORK)

# ================================================================ answer key
def s(x):
    return str(M(x))


counter_taxable = sum(c["taxable"] for c in COUNTER)
answer = {
    "case": SLUG, "entity": "Partnership firm (2 partners, profit ratio 3:2, fixed capitals)", "state": "Tamil Nadu (33)",
    "period": "2025-04-01 to 2026-03-31", "business": "Wholesale and retail of electrical goods",
    "trading": {
        "sales_credit_invoices_taxable": s(sum(x["taxable"] for x in SALES)), "sales_counter_cash_taxable": s(counter_taxable),
        "gross_sales": s(SALES_GROSS), "sales_returns": s(SALES_RET), "net_sales": s(NET_SALES),
        "opening_stock": s(BAL["Opening stock"]), "purchases": s(PURCHASES), "goods_withdrawn_by_partner_at_cost": s(WITHDRAWN),
        "net_purchases": s(PURCHASES - WITHDRAWN),
        "closing_stock_at_cost": s(CLOSE_COST), "closing_stock_write_down_to_nrv": s(WRITE_DOWN), "closing_stock_valued": s(CLOSE_VAL),
        "cost_of_goods_sold": s(COGS), "gross_profit": s(GP)},
    "indirect_expenses": {k: s(v) for k, v in EXPENSES.items()},
    "other_income": {k: s(v) for k, v in OTHER_INC.items()},
    "net_profit_before_appropriation": s(NP),
    "appropriation": {"interest_on_capital": {p: s(v) for p, v in IOC.items()}, "partner_salary": {PARTNERS[1]: s(SALARY[PARTNERS[1]])},
                      "divisible_profit": s(DIVISIBLE), "share_of_profit": {p: s(v) for p, v in SHARE.items()}},
    "partners": {p: {"fixed_capital": s(FIXED_CAP[p]), "current_account": {k: s(v) for k, v in CUR_ACC[p].items()},
                     "total_capital_and_current": s(FIXED_CAP[p] + CUR_ACC[p]["closing"])} for p in PARTNERS},
    "fixed_assets": {
        "furniture_and_fixtures": {"opening_wdv": s(FURN_OPEN), "addition_racks_2025_10_02": s(RACK_COST),
                                   "depreciation_on_opening": s(DEP["Furniture & fixtures (opening WDV, 10% WDV)"]),
                                   "depreciation_on_addition": s(DEP["Godown racks added 2-10-2025 (10% WDV for 6 months)"]),
                                   "closing_wdv": s(FURN_CLOSE)},
        "computers_and_printer": {"opening_wdv": s(COMP_OPEN), "depreciation": s(DEP["Computers & printer (40% WDV)"]), "closing_wdv": s(COMP_CLOSE)},
        "goods_carrier": {"cost": s(VAN_COST), "accumulated_depreciation_opening": s(VAN_ACC_OPEN),
                          "depreciation_slm": s(DEP["Goods carrier (15% SLM on cost)"]), "accumulated_depreciation_closing": s(VAN_ACC_CLOSE),
                          "net_block": s(VAN_NET)},
        "total_depreciation": s(sum(DEP.values())), "total_net_block": s(PPE_NET)},
    "debtors": {"by_party_gross": {k: s(v) for k, v in DEBTORS.items()}, "gross": s(DEBTORS_GROSS), "bad_debt_written_off": "13900.00",
                "provision_5pct": s(PROV_DD), "opening_provision": s(PROV_DD_OPEN), "net": s(DEBTORS_GROSS - PROV_DD)},
    "creditors": {"by_party": {k: s(v) for k, v in CREDITORS.items()}, "total": s(sum(CREDITORS.values()))},
    "cash_in_hand": s(BAL[CASH]), "bank_balance": s(BAL[BANK]),
    "fixed_deposit": s(FD_AMT), "interest_accrued_on_fd": s(BAL["Interest accrued on FD"]), "rent_deposit": s(RENT_DEP),
    "term_loan": {"opening": s(LOAN_OPEN), "emi_paid": s(EMI * 12), "interest_for_year": s(loan_int), "closing": s(LOAN_BOOK),
                  "repayable_within_12_months": s(next12_principal)},
    "outstanding_and_prepaid": {"outstanding_wages": s(-BAL["Outstanding wages"]), "outstanding_rent": s(-BAL["Outstanding rent"]),
                                "audit_fee_payable": s(-BAL["Audit fee payable"]), "prepaid_insurance": s(BAL["Prepaid insurance"]),
                                "prepaid_amc": s(BAL["Prepaid AMC"]), "interest_accrued_on_fd": s(BAL["Interest accrued on FD"])},
    "gst": {"quarters": [{k: (s(v) if isinstance(v, Decimal) else v) for k, v in q.items()} for q in GST_QTR],
            "opening_payable_paid_april_2025": s(GST_OPEN), "itc_reversed_on_goods_withdrawn": s(WD_ITC),
            "closing_position": ("payable " if GST_NET >= 0 else "credit c/f ") + s(abs(GST_NET))},
    "balance_sheet_total": s(BS_L),
    "balance_sheet": {"liabilities": {k: s(v) for k, v in LIAB}, "assets": {k: s(v) for k, v in ASSETS}},
    "checks": {"trial_balance_dr": s(tb_dr), "trial_balance_cr": s(tb_cr), "balance_sheet_agrees": True,
               "cash_never_negative": True, "bank_never_negative": True, "stock_never_negative": True},
}
(KEY / "answer.json").write_text(json.dumps(answer, indent=2), encoding="utf-8")
(KEY / "documents_index.json").write_text(json.dumps(INDEX, indent=2), encoding="utf-8")

# ---------------------------------------------------------------- answer_key.xlsx
from openpyxl import Workbook  # noqa: E402
from openpyxl.styles import Font, Alignment  # noqa: E402

wb = Workbook()
BOLD = Font(bold=True)


def sheet(title, header, rows, widths=None):
    ws = wb.create_sheet(title)
    ws.append(header)
    for c in ws[1]:
        c.font = BOLD
    for r in rows:
        ws.append([float(x) if isinstance(x, Decimal) else x for x in r])
        if r and isinstance(r[0], str) and r[0].isupper() and len(r[0]) > 2:
            for c in ws[ws.max_row]:
                c.font = BOLD
    for i, wdt in enumerate(widths or [], 1):
        ws.column_dimensions[chr(64 + i)].width = wdt
    for row in ws.iter_rows(min_row=2):
        for c in row:
            if isinstance(c.value, float):
                c.number_format = "#,##0.00"
    return ws


wb.remove(wb.active)
jr = []
for en in sorted(ENTRIES, key=sort_key):
    for k, (a, dr, cr) in enumerate(en["lines"]):
        jr.append([en["date"].isoformat() if k == 0 else "", en["narr"] if k == 0 else "", a, dr if dr else None, cr if cr else None])
sheet("Journal", ["Date", "Narration", "Account", "Debit", "Credit"], jr, [11, 60, 42, 14, 14])
tb = [[a, GROUP[a], BAL[a] if BAL[a] > 0 else None, -BAL[a] if BAL[a] < 0 else None] for a in GROUP if BAL[a] != 0]
tb.append(["TOTAL", "", tb_dr, tb_cr])
tb.append(["Closing stock (not in trial balance; valued per partners' count)", "", CLOSE_VAL, None])
sheet("Trial Balance (adjusted)", ["Account", "Group", "Debit", "Credit"], tb, [52, 22, 15, 15])

pl = [["TRADING ACCOUNT for the year ended 31-03-2026", None], ["Sales (credit invoices + counter cash sales)", SALES_GROSS],
      ["Less: Sales returns", -SALES_RET], ["Net sales", NET_SALES], ["Opening stock", BAL["Opening stock"]], ["Purchases", PURCHASES],
      ["Less: Goods withdrawn by partner (at cost)", -WITHDRAWN], ["Less: Closing stock (cost " + f(CLOSE_COST) + " less write-down "
                                                                   + f(WRITE_DOWN) + ")", -CLOSE_VAL],
      ["Cost of goods sold", COGS], ["GROSS PROFIT", GP], ["", None], ["PROFIT AND LOSS ACCOUNT", None], ["Gross profit b/d", GP]]
pl += [[f"Add: {k}", v] for k, v in OTHER_INC.items()]
pl += [[f"Less: {k}", -v] for k, v in EXPENSES.items()]
pl += [["NET PROFIT BEFORE APPROPRIATION", NP]]
sheet("Trading and P&L", ["Particulars", "Rs."], pl, [70, 16])
ap = [["Net profit b/d", NP]] + [[f"Interest on capital @6% - {p}", -IOC[p]] for p in PARTNERS] + \
     [[f"Salary to working partner - {PARTNERS[1]}", -SALARY[PARTNERS[1]]], ["Divisible profit", DIVISIBLE]] + \
     [[f"Share of profit ({'3/5' if p == PARTNERS[0] else '2/5'}) - {p}", SHARE[p]] for p in PARTNERS]
sheet("P&L Appropriation", ["Particulars", "Rs."], ap, [60, 16])
pa = [["CAPITAL ACCOUNTS (FIXED)", None, None]] + [["Balance b/f and c/f", FIXED_CAP[PARTNERS[0]], FIXED_CAP[PARTNERS[1]]]]
pa += [["CURRENT ACCOUNTS", None, None]]
for k, lbl in [("opening", "Opening balance (Cr)"), ("interest_on_capital", "Add: Interest on capital"), ("salary", "Add: Salary"),
               ("share_of_profit", "Add: Share of profit"), ("drawings_and_debits", "Less: Drawings / remuneration drawn / goods taken"),
               ("closing", "Closing balance")]:
    pa.append([lbl] + [CUR_ACC[p][k] * (-1 if k == "drawings_and_debits" else 1) for p in PARTNERS])
dd = defaultdict(lambda: defaultdict(D))
for en in ENTRIES:
    for a, dr, cr in en["lines"]:
        for p in PARTNERS:
            if a == f"{p} - Current account" and dr:
                dd[p][en["narr"].split(" - ")[0] if "Drawings" in en["narr"] or "drawings" in en["narr"] else en["narr"][:60]] += dr
pa.append(["DETAIL OF DEBITS", None, None])
for p in PARTNERS:
    for k, v in dd[p].items():
        pa.append([f"{p}: {k}", v if p == PARTNERS[0] else None, v if p == PARTNERS[1] else None])
sheet("Partners Accounts", ["Particulars", PARTNERS[0], PARTNERS[1]], pa, [62, 16, 16])
bsr = [["LIABILITIES", None]] + [[k, v] for k, v in LIAB] + [["TOTAL", BS_L], ["ASSETS", None]] + [[k, v] for k, v in ASSETS] + [["TOTAL", BS_A]]
sheet("Balance Sheet (horizontal)", ["Particulars", "Rs."], bsr, [62, 16])
cur_total = sum(CUR_ACC[p]["closing"] for p in PARTNERS)
oth_cl = -BAL["Outstanding wages"] - BAL["Outstanding rent"] - BAL["Audit fee payable"] + (GST_NET if GST_NET > 0 else 0)
gn = [["I. EQUITY AND LIABILITIES", None], ["(1) Owners' funds", None], ["  (a) Owners' capital account (fixed)", sum(FIXED_CAP.values())],
      ["  (b) Owners' current account", cur_total], ["(2) Non-current liabilities", None],
      ["  (a) Long-term borrowings - term loan (secured), non-current portion", LOAN_BOOK - next12_principal],
      ["(3) Current liabilities", None], ["  (a) Short-term borrowings - current maturities of term loan", next12_principal],
      ["  (b) Trade payables", sum(CREDITORS.values())],
      ["  (c) Other current liabilities (outstanding wages, rent, audit fee, GST payable)", oth_cl], ["TOTAL", BS_L],
      ["II. ASSETS", None], ["(1) Non-current assets", None], ["  (a) Property, plant and equipment", PPE_NET],
      ["  (b) Long-term loans and advances - rent deposit", RENT_DEP], ["(2) Current assets", None],
      ["  (a) Inventories (stock-in-trade, lower of cost and NRV)", CLOSE_VAL], ["  (b) Trade receivables (net of provision)", DEBTORS_GROSS - PROV_DD],
      ["  (c) Cash and bank balances (cash, CA, fixed deposit)", BAL[CASH] + BAL[BANK] + FD_AMT],
      ["  (d) Short-term loans and advances - prepaid expenses", BAL["Prepaid insurance"] + BAL["Prepaid AMC"]],
      ["  (e) Other current assets - interest accrued on FD" + (", GST credit" if GST_NET < 0 else ""),
       BAL["Interest accrued on FD"] + (-GST_NET if GST_NET < 0 else 0)], ["TOTAL", BS_A]]
assert sum(v for k, v in gn[:11] if v is not None and not k.startswith("TOTAL")) == BS_L
assert sum(v for k, v in gn[12:] if v is not None and not k.startswith("TOTAL")) == BS_A
sheet("BS (ICAI GN non-corporate)", ["Particulars", "Rs."], gn, [78, 16])
spl = [["Revenue from operations (net sales)", NET_SALES], ["Other income", sum(OTHER_INC.values())],
       ["Total income", NET_SALES + sum(OTHER_INC.values())], ["Purchases of stock-in-trade (net of goods withdrawn)", PURCHASES - WITHDRAWN],
       ["Changes in inventories (opening - closing)", BAL["Opening stock"] - CLOSE_VAL], ["Employee benefits expense (wages)", EXPENSES["Wages"]],
       ["Finance costs (interest on term loan)", EXPENSES["Interest on term loan"]], ["Depreciation", EXPENSES["Depreciation"]],
       ["Other expenses", sum(v for k, v in EXPENSES.items() if k not in ("Wages", "Interest on term loan", "Depreciation"))],
       ["Profit before partners' interest, remuneration and tax", NP],
       ["Less: interest on partners' capital", sum(IOC.values())], ["Less: remuneration to partners", sum(SALARY.values())],
       ["Profit transferred to partners' current accounts (3:2)", DIVISIBLE]]
sheet("P&L (ICAI GN format)", ["Particulars", "Rs."], spl, [62, 16])
fa = [["Furniture & fixtures - opening WDV", FURN_OPEN], ["  Add: godown racks 02-10-2025", RACK_COST],
      *[[k, v] for k, v in DEP.items()], ["Furniture closing WDV", FURN_CLOSE], ["Computers closing WDV", COMP_CLOSE],
      ["Goods carrier net block", VAN_NET]]
sheet("Schedule - Fixed assets", ["Particulars", "Rs."], fa, [60, 16])
sheet("Schedule - Stock", ["Item", "Qty", "Unit", "Cost rate", "At cost", "Valued at"],
      [[r["item"], r["qty"], r["unit"], r["cost_rate"], r["at_cost"], r["valued_at"]] for r in STOCK_ROWS] +
      [["TOTAL", None, None, None, CLOSE_COST, CLOSE_VAL]], [52, 8, 8, 12, 14, 14])
sheet("Schedule - Debtors Creditors", ["Party", "Debtor", "Creditor"],
      [[k, v, None] for k, v in DEBTORS.items()] + [[k, None, v] for k, v in CREDITORS.items()], [50, 15, 15])
sheet("Schedule - GST", ["Quarter end", "Output", "Input (ITC)", "Net", "Payable after carry", "Paid on"],
      [[q["quarter_end"], q["output"], q["input"], q["net"], q["payable_after_carry"], q["paid_on"]] for q in GST_QTR], [12, 14, 14, 14, 16, 12])
wb.save(KEY / "answer_key.xlsx")

forms = defaultdict(int)
types = defaultdict(int)
for r in INDEX:
    forms[r["form"]] += 1
    types[r["type"]] += 1
readme = f"""# Unseen blind test case: Vaigai Electric Mart (FY 2025-26)

Generated by `scripts/make_unseen_case.py` (fixed seed; rerun gives identical files).
**Never attach `_ANSWER_KEY_do_not_attach`.** Attach only `ATTACH_THIS_FOLDER` (also copied to `UNSEEN_TEST_Vaigai_to_attach/` at project root).

## The business
- Vaigai Electric Mart, a partnership firm at Madurai, Tamil Nadu (GSTIN {BIZ['gstin']}), electrical goods wholesale + counter sales.
- Partners: {PARTNERS[0]} and {PARTNERS[1]}, profit ratio 3:2. Fixed capitals Rs 10,50,000 and Rs 7,00,000 with current accounts.
- Deed: 6% interest on capital, Rs 12,000 a month salary to {PARTNERS[1]}, no interest on drawings.

## What is in the folder ({len(INDEX)} bills + 4 other documents)
- Bills by type: {dict(types)}; by form: {dict(forms)}.
- Own layouts not in T1-T3: L4 sales invoice / credit note (receiver left, supplier right, discount column, HSN tax summary,
  dates dd.mm.yyyy), L5 thermal cash memo (80 mm roll), L6 electricity bill-cum-notice (no GST), L7 insurance premium receipt.
- `Audited BS 2024-25 - Vaigai.pdf` (2-page scan, vertical Sources/Application format with Schedules A-E).
- `VaanavilBank_CA_{CA_NO}_Apr25toMar26.pdf` (landscape, separate Debit/Credit, dd/mm/yy, balance with "Cr" suffix, summary box on top).
- `Cash Book 2025-26.csv` (Dt / Vr No / Head / Details / Cash In / Cash Out / Bal; counter cash sales appear only here).
- `Mail from partners - year end details.txt` (e-mail in prose).

## Points a careful accountant must catch
1. Counter (B2C) cash sales exist only in the cash book (taxable + GST given in the Details column).
2. March rent is outstanding: the e-mail only says it was handed over on 4 April; the amount (Rs 15,000) comes from the monthly NEFT in the bank statement.
3. Computer AMC covers calendar 2026 (only the bill says so): 9/12 prepaid.
4. Last year's audit fee (Rs 25,000) was provided last year; its June 2025 bill must be set against the provision, not expensed again.
5. Opening prepaid insurance (Rs 4,400) expires this year; new policy 1-8-2025 to 31-7-2026 gives 4/12 prepaid.
6. Wages for March 2025 paid in April 2025 clear last year's liability; March 2026 wages are outstanding.
7. Goods taken by a partner: cost + reversed ITC to his current account; purchases reduced by cost.
8. Bad debt plus 5% provision with an opening provision of Rs 5,000 (P&L charge is the net increase).
9. FD interest for Oct-Mar accrued; term loan interest per certificate added to the loan.
10. Closing stock at lower of cost and NRV for obsolete fans and damaged spike guards.
11. Telephone bill dated 31-3-2026 is unpaid (trade payable).
12. Electricity: only 2 of 6 bills are in the folder; all 6 are paid through BBPS in the bank statement (do not double count).

## Headline answer
- Net sales {f(NET_SALES)}; gross profit {f(GP)}; net profit before appropriation {f(NP)}.
- Interest on capital {f(IOC[PARTNERS[0]])} / {f(IOC[PARTNERS[1]])}; salary {f(SALARY[PARTNERS[1]])}; share of profit {f(SHARE[PARTNERS[0]])} / {f(SHARE[PARTNERS[1]])}.
- Current accounts closing {f(CUR_ACC[PARTNERS[0]]['closing'])} / {f(CUR_ACC[PARTNERS[1]]['closing'])}.
- Balance sheet total {f(BS_L)}.

## Simplifications
- Constant purchase cost per item through the year (so FIFO = weighted average = this cost).
- GST input/output netted each quarter into one "GST payable (net)" account (all supplies at 18%).
- Income tax not provided (per partners' instruction). Interest on FD accrued on a simple half-year basis (Rs 7,000).
- Statements: traditional Trading/P&L/Appropriation and horizontal BS, plus vertical formats following the ICAI Guidance Note on
  Financial Statements of Non-Corporate Entities (FD shown within cash and bank balances).

Files: answer.json (headline figures), documents_index.json (each bill), answer_key.xlsx (journal, adjusted trial balance,
Trading & P&L, appropriation, partners' accounts, balance sheet both formats, schedules).
"""
(KEY / "README.md").write_text(readme, encoding="utf-8")

if ROOT_COPY.exists():
    shutil.rmtree(ROOT_COPY)
shutil.copytree(ATTACH, ROOT_COPY)
print(f"{len(INDEX)} bills {dict(types)} forms {dict(forms)}")
print("ALL ASSERTIONS PASSED ->", ATTACH, "and", ROOT_COPY)
