"""
make_invoice_case.py - a full year of a small business AS A REAL OWNER WOULD HAND IT TO AN ACCOUNTANT (18 Dec 2026, user request):
no trial balance, no question paper - only documents, mixed and jumbled:
  * last year's closing balance sheet (a scanned PDF)
  * every invoice of the year: sales, purchases, rent, phone, insurance, a printer, repairs, a credit note -
    some clean PDFs, some scans, some phone photos, with messy file names, in random order
  * the bank statement for the year (PDF)
  * the petty cash book (Excel)
  * the owner's year-end note (stock count, unpaid salary, loan interest, bad debt, goods taken home ...)

The correct answer is worked out HERE, by plain double entry, from the same transactions (not by the workspace engine),
and written to a separate folder that must NOT be attached:  _ANSWER_KEY_do_not_attach/

Run:  .venv-rag/Scripts/python scripts/make_invoice_case.py
Same seed = same documents and answers every time.
"""
import json
import random
import shutil
import sys
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import make_synthetic_business as G                                            # noqa: E402  (invoice templates, scan / photo effects)
from reportlab.lib import colors                                               # noqa: E402
from reportlab.lib.pagesizes import A4                                         # noqa: E402
from reportlab.lib.styles import ParagraphStyle                                # noqa: E402
from reportlab.lib.units import mm                                             # noqa: E402
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle   # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "invoice_case_2026" / "godavari_hardware"
ATTACH = OUT / "ATTACH_THIS_FOLDER"
KEY = OUT / "_ANSWER_KEY_do_not_attach"
Z = Decimal("0.00")
M = G.money
rng = random.Random(20261218)

FY0, FY1 = date(2025, 4, 1), date(2026, 3, 31)
HOME = "36"                                                                    # Telangana
SAL = 15000                                                                    # one shop assistant, a month

# ---------------------------------------------------------------- parties (all fictional)
used = set()
BIZ = G.make_party(rng, "self", HOME, used, name="Godavari Hardware & Paints", entity_letter="P")
BIZ["address"] = "Shop No. 14, Ramnagar Main Road, Hyderabad, Telangana - 500020"
OWNER = "B. Ramesh Babu"
C = {n: G.make_party(rng, "customer", s, used, name=n, entity_letter=e) for n, s, e in [
    ("Vijaya Constructions", HOME, "F"), ("Nirmal Interiors", HOME, "F"), ("Sahu Builders", HOME, "F"),
    ("Deccan Facility Services", HOME, "C"), ("Charminar Property Developers", HOME, "C"), ("Coastal Homes", "37", "F")]}
V = {n: G.make_party(rng, "vendor", s, used, name=n, entity_letter=e) for n, s, e in [
    ("Balaji Paint Distributors", HOME, "F"), ("Sri Sai Pipes & Fittings", HOME, "F"), ("Kaveri Cement Agencies", HOME, "F"),
    ("Pune Tools Corporation", "27", "C"), ("Ramnagar Estates (Landlord)", HOME, "P"), ("Airwave Broadband", HOME, "C"),
    ("Sentinel General Insurance", HOME, "C"), ("Hitech Computers", HOME, "F"), ("Quick Fix Services", HOME, "F")]}
for p in list(C.values()) + list(V.values()):
    p["template"] = rng.choice(["T1", "T2", "T3"])
    p["prefix"] = "".join(w[0] for w in p["name"].split() if w[0].isalpha())[:3].upper() + "/"
ITEMS = {  # name: (hsn, unit, cost, sale, gst%)
    "Exterior Emulsion Paint 20 L": ("3209", "Tin", 4200, 5350, 18),
    "Interior Emulsion Paint 20 L": ("3209", "Tin", 2600, 3350, 18),
    "Wall Putty 40 kg": ("3214", "Bag", 780, 1000, 18),
    "CPVC Pipe 1 inch (3 m)": ("3917", "Nos", 410, 540, 18),
    "Chrome Bib Cock": ("8481", "Nos", 1150, 1520, 18),
    "Portland Cement 50 kg": ("2523", "Bag", 360, 440, 28),
    "Claw Hammer 500 g": ("8205", "Nos", 380, 520, 18),
    "FR Copper Wire 1.5 sq mm (90 m)": ("8544", "Coil", 1650, 2090, 18),
}
SUPPLIER_OF = {"Exterior Emulsion Paint 20 L": "Balaji Paint Distributors", "Interior Emulsion Paint 20 L": "Balaji Paint Distributors",
               "Wall Putty 40 kg": "Balaji Paint Distributors", "CPVC Pipe 1 inch (3 m)": "Sri Sai Pipes & Fittings",
               "Chrome Bib Cock": "Sri Sai Pipes & Fittings", "Portland Cement 50 kg": "Kaveri Cement Agencies",
               "Claw Hammer 500 g": "Pune Tools Corporation", "FR Copper Wire 1.5 sq mm (90 m)": "Sri Sai Pipes & Fittings"}

# ---------------------------------------------------------------- the ledger (plain double entry)
LEDGER = []                                                                    # (date, account, dr, cr, narration, doc)


def post(d, rows, narr, doc=""):
    dr = sum(r[1] for r in rows)
    cr = sum(r[2] for r in rows)
    assert dr == cr, (narr, dr, cr)
    for a, x, y in rows:
        if x or y:
            LEDGER.append((d, a, M(x), M(y), narr, doc))


def bal(acct, upto=None):
    return sum(x - y for d, a, x, y, _, _ in LEDGER if a == acct and (upto is None or d <= upto))


GROUP = {}                                                                     # account -> statement group (answer key)


def g(acct, grp):
    GROUP[acct] = grp
    return acct


# ---------------------------------------------------------------- 1. opening balance sheet (31 March 2025)
open_stock_qty = {"Exterior Emulsion Paint 20 L": 12, "Interior Emulsion Paint 20 L": 15, "Wall Putty 40 kg": 40, "CPVC Pipe 1 inch (3 m)": 120,
                  "Chrome Bib Cock": 25, "Portland Cement 50 kg": 80, "Claw Hammer 500 g": 30, "FR Copper Wire 1.5 sq mm (90 m)": 18}
open_stock = sum(M(ITEMS[i][2] * q) for i, q in open_stock_qty.items())
OPEN = {  # account: (group, Dr +, Cr -)
    "Furniture and fittings": ("Fixed assets", M(135000)), "Computers": ("Fixed assets", M(28000)), "Goods van": ("Fixed assets", M(420000)),
    "Rent deposit (landlord)": ("Deposits", M(72000)), "Stock": ("Stock", open_stock),
    "Vijaya Constructions": ("Debtors", M(64800)), "Sahu Builders": ("Debtors", M(18400)),
    "Cash": ("Cash", M(18500)), "Bank": ("Bank", M(525000)),
    "Van loan (bank)": ("Loans", M(-280000)), "Balaji Paint Distributors": ("Creditors", M(-72600)), "Sri Sai Pipes & Fittings": ("Creditors", M(-41300)),
    "Salary payable": ("Outstanding expenses", M(-SAL)), "Electricity payable": ("Outstanding expenses", M(-6850)),
    "GST payable": ("Duties and taxes", M(-21400)),
}
capital0 = -sum(v for _, v in OPEN.values())
OPEN["Capital"] = ("Capital", capital0)                                        # a credit (negative here)
cap_open = -capital0
for a, (grp, v) in OPEN.items():                                              # opening balances: Dr assets, Cr liabilities and capital
    g(a, grp)
    LEDGER.append((FY0, a, v if v > 0 else Z, -v if v < 0 else Z, "Opening balance 1-4-2025", "BS 31-3-2025"))
assert sum(x - y for _, _, x, y, _, _ in LEDGER) == 0

# ---------------------------------------------------------------- 2. the year's documents and entries
DOCS = []                                                                      # every invoice-like document: dict(inv, kind)
stock_qty = dict(open_stock_qty)
cost_in = defaultdict(lambda: [Decimal(0), 0])                                 # item -> [cost, qty] (opening + purchases) for weighted average
for i, q in open_stock_qty.items():
    cost_in[i][0] += M(ITEMS[i][2] * q)
    cost_in[i][1] += q
gst_out, gst_in = defaultdict(Decimal), defaultdict(Decimal)                   # by quarter (1..4)
q_of = lambda d: (d.month - 4) // 3 + 1 if d.month >= 4 else 4


def line(desc, hsn, qty, unit, rate, gst, intra, account, itc=True):
    rate = M(rate)
    taxable = M(rate * qty)
    cg = sg = M(taxable * gst / 200) if intra else Z
    ig = Z if intra else M(taxable * gst / 100)
    return {"description": desc, "hsn": hsn, "qty": qty, "unit": unit, "rate": rate, "taxable": taxable, "gst_rate": gst,
            "cgst": cg, "sgst": sg, "igst": ig, "account": account, "itc": itc}


def purchase(d, vendor, lines, account_for_party=None, doc_type="purchase"):
    v = V[vendor]
    v["next_no"] += rng.randint(3, 40)
    inv = G.assemble(f"P-{len(DOCS) + 1:03d}", doc_type, f"{v['prefix']}{v['next_no']}", d, v, BIZ, lines, v["template"], "test")
    rows = defaultdict(Decimal)
    for l in lines:
        rows[l["account"]] += l["taxable"]
    tax = inv["cgst"] + inv["sgst"] + inv["igst"]
    gst_in[q_of(d)] += tax
    entry = [(a, v_, Z) for a, v_ in rows.items()] + [("GST input credit", tax, Z)]
    ro = inv["round_off"]
    entry += [("Round off", ro, Z) if ro > 0 else ("Round off", Z, -ro)]
    post(d, entry + [(account_for_party or vendor, Z, inv["total"])], f"Purchase {inv['invoice_no']} from {vendor}", inv["doc_id"])
    g(vendor, "Creditors")
    DOCS.append(inv)
    return inv


our_no = [0]


def sale(d, customer, lines):
    our_no[0] += 1
    buyer = C[customer] if customer in C else {"name": customer, "role": "customer", "state_code": HOME, "state": "Telangana",
                                                 "address": "Hyderabad, Telangana", "gstin": ""}
    inv = G.assemble(f"S-{our_no[0]:03d}", "sales", f"GHP/25-26/{our_no[0]:03d}", d, BIZ, buyer, lines, "T2", "test")
    tax = inv["cgst"] + inv["sgst"] + inv["igst"]
    gst_out[q_of(d)] += tax
    party = customer if customer in C else "Cash"
    if party != "Cash":
        g(customer, "Debtors")
    ro = inv["round_off"]
    post(d, [(party, inv["total"], Z), ("Sales", Z, inv["taxable"]), ("GST output tax", Z, tax),
             ("Round off", Z, ro) if ro > 0 else ("Round off", -ro, Z)], f"Sale {inv['invoice_no']} to {customer}", inv["doc_id"])
    for l in lines:
        stock_qty[l["description"]] -= l["qty"]
        assert stock_qty[l["description"]] >= 0, l
    DOCS.append(inv)
    return inv


def bank_pay(d, acct, amt, narr):
    post(d, [(acct, M(amt), Z), ("Bank", Z, M(amt))], narr)


def bank_get(d, acct, amt, narr):
    post(d, [("Bank", M(amt), Z), (acct, Z, M(amt))], narr)


g("Sales", "Sales"); g("Sales returns", "Sales returns"); g("Purchases", "Purchases"); g("GST input credit", "GST"); g("GST output tax", "GST")
g("Round off", "Indirect expenses"); g("Rent", "Indirect expenses"); g("Telephone and internet", "Indirect expenses")
g("Insurance", "Indirect expenses"); g("Repairs and maintenance", "Indirect expenses"); g("Salaries", "Indirect expenses")
g("Electricity", "Indirect expenses"); g("Bank charges", "Indirect expenses"); g("Interest on van loan", "Indirect expenses")
g("Staff tea and refreshments", "Indirect expenses"); g("Shop cleaning", "Indirect expenses"); g("Conveyance", "Indirect expenses")
g("Printing and stationery", "Indirect expenses"); g("Drawings", "Drawings"); g("GST paid (cash ledger)", "GST")

# goods purchases: 10 bills through the year
pur_dates = [date(2025, 4, 9), date(2025, 5, 14), date(2025, 6, 18), date(2025, 7, 22), date(2025, 8, 26), date(2025, 9, 23),
             date(2025, 10, 28), date(2025, 11, 25), date(2026, 1, 13), date(2026, 2, 17)]
vendors_cycle = ["Balaji Paint Distributors", "Sri Sai Pipes & Fittings", "Kaveri Cement Agencies", "Balaji Paint Distributors",
                 "Pune Tools Corporation", "Sri Sai Pipes & Fittings", "Balaji Paint Distributors", "Kaveri Cement Agencies",
                 "Sri Sai Pipes & Fittings", "Balaji Paint Distributors"]
purchases = []
for d, vn in zip(pur_dates, vendors_cycle):
    its = [i for i in ITEMS if SUPPLIER_OF[i] == vn]
    lines = []
    for it in its:
        hsn, unit, cost, _, gst = ITEMS[it]
        q = {"Tin": rng.randint(22, 45), "Bag": rng.randint(90, 200), "Nos": rng.randint(70, 160), "Coil": rng.randint(22, 45)}[unit]
        rate = M(cost * rng.uniform(0.97, 1.05))
        lines.append(line(it, hsn, q, unit, rate, gst, V[vn]["state_code"] == HOME, "Purchases"))
        stock_qty[it] += q
        cost_in[it][0] += M(rate * q)
        cost_in[it][1] += q
    purchases.append(purchase(d, vn, lines))

# sales: 10 credit sales to firms + 6 cash sales (walk-in), never more than the stock in hand
sale_dates = sorted({date(2025, m_ if m_ >= 4 else m_, rng.randint(3, 27)).replace(year=2025 if m_ >= 4 else 2026)
                     for m_ in [4, 5, 6, 7, 8, 9, 10, 11, 12, 1, 2, 3] * 2})
buyers = ["Vijaya Constructions", "Nirmal Interiors", "Deccan Facility Services", "Charminar Property Developers", "Coastal Homes"]
sales = []
for k, d in enumerate(sale_dates):
    walk_in = k % 4 == 3 and len([s for s in sales if s["buyer"]["gstin"] == ""]) < 6
    cust = rng.choice(G.PERSONS) if walk_in else buyers[k % len(buyers)]
    intra = cust not in C or C[cust]["state_code"] == HOME
    lines = []
    for it in rng.sample(list(ITEMS), 2 if walk_in else rng.randint(3, 5)):
        hsn, unit, _, price, gst = ITEMS[it]
        avail = stock_qty[it]
        q = min(avail - 12, rng.randint(2, 8) if walk_in else rng.randint(20, 80))        # never sell the last dozen: the shop keeps a minimum stock
        if q <= 0:
            continue
        lines.append(line(it, hsn, q, unit, M(price * rng.uniform(0.98, 1.03)), gst, intra, "Sales"))
    if lines:
        sales.append(sale(d, cust, lines))

# sales return (credit note) - 2 tins came back from the first credit customer, goods back in stock
first = next(s for s in sales if s["buyer"]["name"] == "Nirmal Interiors")
ret_line = next(l for l in first["lines"])
rq = max(1, min(2, ret_line["qty"]))
cn_line = line(ret_line["description"], ret_line["hsn"], rq, ret_line["unit"], ret_line["rate"], ret_line["gst_rate"], True, "Sales returns")
cn_date = first["date"] + timedelta(days=9)
cn = G.assemble("CN-001", "credit_note", "GHP/CN/25-26/001", cn_date, BIZ, first["buyer"], [cn_line], "T1", "test")
cn["against"] = first["invoice_no"]
gst_out[q_of(cn_date)] -= cn["cgst"] + cn["sgst"] + cn["igst"]
post(cn_date, [("Sales returns", cn["taxable"], Z), ("GST output tax", cn["cgst"] + cn["sgst"] + cn["igst"], Z),
               ("Nirmal Interiors", Z, cn["total"]),
               ("Round off", cn["round_off"], Z) if cn["round_off"] > 0 else ("Round off", Z, -cn["round_off"])],
     f"Credit note {cn['invoice_no']} (goods returned) against {first['invoice_no']}", "CN-001")
stock_qty[ret_line["description"]] += rq
DOCS.append(cn)

# expenses and the asset, each with its bill
for k, d in enumerate([date(2025, 4, 1), date(2025, 7, 1), date(2025, 10, 1), date(2026, 1, 1)]):   # rent, quarterly in advance
    inv = purchase(d, "Ramnagar Estates (Landlord)", [line(f"Shop rent for the quarter {['Apr-Jun 2025', 'Jul-Sep 2025', 'Oct-Dec 2025', 'Jan-Mar 2026'][k]}",
                                                            "997212", 1, "Qtr", 36000, 18, True, "Rent")])
    bank_pay(d + timedelta(days=rng.randint(3, 8)), "Ramnagar Estates (Landlord)", inv["total"], f"NEFT-RAMNAGAR ESTATES-{inv['invoice_no']}")
phone = []
for d in [date(2025, 6, 28), date(2025, 9, 27), date(2025, 12, 29), date(2026, 3, 28)]:
    phone.append(purchase(d, "Airwave Broadband", [line("Broadband and phone charges for the quarter", "998422", 1, "Qtr", 2400, 18, True,
                                                        "Telephone and internet")]))
ins = purchase(date(2025, 10, 1), "Sentinel General Insurance",
               [line("Shopkeeper's insurance policy, period 01-10-2025 to 30-09-2026", "997137", 1, "Policy", 14000, 18, True, "Insurance")])
bank_pay(date(2025, 10, 3), "Sentinel General Insurance", ins["total"], "NEFT-SENTINEL GENERAL INS-PREMIUM")
pc = purchase(date(2025, 11, 12), "Hitech Computers", [line("Laptop for billing (i5, 16 GB)", "8471", 1, "Nos", 41000, 18, True, "Computers"),
                                                       line("Laser printer", "8443", 1, "Nos", 11000, 18, True, "Computers")])
bank_pay(date(2025, 11, 12), "Hitech Computers", pc["total"], f"NEFT-HITECH COMPUTERS-{pc['invoice_no']}")
rep = purchase(date(2025, 8, 9), "Quick Fix Services", [line("Electrical and plumbing repairs at shop", "998719", 1, "Job", 8500, 18, True,
                                                              "Repairs and maintenance")])
bank_pay(date(2025, 8, 12), "Quick Fix Services", rep["total"], "UPI-QUICK FIX SERVICES")
for inv in phone[:3]:
    bank_pay(inv["date"] + timedelta(days=6), "Airwave Broadband", inv["total"], "AUTO DEBIT-AIRWAVE BROADBAND")
# (the March phone bill is paid in April 2026 -> owed at the year end)

# ---------------------------------------------------------------- 3. bank and cash flows
# opening items settled
bank_get(date(2025, 4, 16), "Vijaya Constructions", 64800, "NEFT CR-VIJAYA CONSTRUCTIONS")
bank_pay(date(2025, 4, 11), "Balaji Paint Distributors", 72600, "NEFT-BALAJI PAINT DISTRIBUTORS")
bank_pay(date(2025, 4, 24), "Sri Sai Pipes & Fittings", 41300, "NEFT-SRI SAI PIPES")
bank_pay(date(2025, 4, 7), "Salary payable", SAL, "SALARY MAR-25")
bank_pay(date(2025, 4, 9), "Electricity payable", 6850, "BILLDESK-TGSPDCL ELECTRICITY")
bank_pay(date(2025, 4, 20), "GST payable", 21400, "GST CHALLAN CPIN 2504 (GSTR-3B Q4 24-25)")
# customers pay 20-50 days later; vendors are paid 15-40 days later (unless after 31 March)
for s in sales:
    if s["buyer"]["gstin"]:
        due = s["date"] + timedelta(days=rng.randint(15, 40))
        amt = s["total"] - (cn["total"] if s is first else Z)
        if due <= FY1:
            bank_get(due, s["buyer"]["name"], amt, f"NEFT CR-{s['buyer']['name'].upper()[:22]}-{s['invoice_no']}")
for p in purchases:
    due = p["date"] + timedelta(days=rng.randint(25, 55))
    if due <= FY1:
        bank_pay(due, p["seller"]["name"], p["total"], f"NEFT-{p['seller']['name'].upper()[:22]}-{p['invoice_no']}")
# salaries: each month's salary (one assistant) paid on the 7th of the next month
for k in range(11):                                                            # Apr-25 .. Feb-26 paid May-25 .. Mar-26
    y, m_ = (2025, 5 + k) if 5 + k <= 12 else (2026, 5 + k - 12)
    post(date(y, m_, 7), [("Salaries", M(SAL), Z), ("Bank", Z, M(SAL))], f"SALARY {date(y, m_, 1) - timedelta(days=1):%b-%y} ")
# electricity: bills every two months, paid by Billdesk
for d, amt in [(date(2025, 6, 6), 6920), (date(2025, 8, 6), 7380), (date(2025, 10, 7), 7050), (date(2025, 12, 5), 6610), (date(2026, 2, 6), 6740)]:
    post(d, [("Electricity", M(amt), Z), ("Bank", Z, M(amt))], "BILLDESK-TGSPDCL ELECTRICITY")
# van loan EMI 9,500 on the 5th; 10% a year on the reducing balance (the lender's statement gives interest for the year)
loan, interest_year = M(280000), Z
for k in range(12):
    y, m_ = (2025, 4 + k) if 4 + k <= 12 else (2026, 4 + k - 12)
    i_ = M(loan * Decimal("0.10") / 12)
    interest_year += i_
    loan = loan - (M(9500) - i_)
    post(date(y, m_, 5), [("Van loan (bank)", M(9500), Z), ("Bank", Z, M(9500))], "EMI-VAN LOAN A/C 7781")
# owner's personal transfers (bank) and cash withdrawals
for k in range(12):
    y, m_ = (2025, 4 + k) if 4 + k <= 12 else (2026, 4 + k - 12)
    post(date(y, m_, 10), [("Drawings", M(15000), Z), ("Bank", Z, M(15000))], "IMPS-TO SB A/C 50210088xxxx-B RAMESH BABU")
for q in range(4):
    post(date(2025 if q < 3 else 2026, [6, 9, 12, 3][q], 30 if q != 3 else 28), [("Bank charges", M(354), Z), ("Bank", Z, M(354))],
         "SERVICE CHARGES INCL GST")
# GST: quarterly GSTR-3B, net tax paid by the 22nd of the next month (Q4 is paid in April 2026 -> owed at the year end)
carry = Z
gst_paid = {}
for q, d in [(1, date(2025, 7, 22)), (2, date(2025, 10, 22)), (3, date(2026, 1, 22))]:
    net = M(gst_out[q] - gst_in[q] - carry)
    pay = max(Z, net).quantize(Decimal("1"), ROUND_HALF_UP)
    carry = max(Z, -net)
    gst_paid[q] = pay
    if pay:
        post(d, [("GST paid (cash ledger)", pay, Z), ("Bank", Z, pay)], f"GST CHALLAN CPIN 25{d.month:02d} (GSTR-3B Q{q})")
# petty cash: monthly small expenses; cash sales deposited; cash withdrawn by the owner twice
petty = []
for k in range(12):                                                            # petty cash refilled from the bank on the 2nd of each month
    y, m_ = (2025, 4 + k) if 4 + k <= 12 else (2026, 4 + k - 12)
    post(date(y, m_, 2), [("Cash", M(4000), Z), ("Bank", Z, M(4000))], "CHQ WDL-SELF (PETTY CASH)")
for k in range(12):
    y, m_ = (2025, 4 + k) if 4 + k <= 12 else (2026, 4 + k - 12)
    for day, what, acct, lo, hi in [(5, "Tea and snacks for staff", "Staff tea and refreshments", 900, 1400),
                                    (12, "Shop cleaning (part-time helper)", "Shop cleaning", 800, 800),
                                    (18, "Auto / delivery charges", "Conveyance", 900, 2100),
                                    (25, "Bill books, pens, printer paper", "Printing and stationery", 300, 900)]:
        amt = M(rng.randint(lo // 10, hi // 10) * 10)
        post(date(y, m_, day), [(acct, amt, Z), ("Cash", Z, amt)], what)
        petty.append((date(y, m_, day), what, amt))
for d, amt in [(date(2025, 8, 30), 5000), (date(2026, 1, 31), 6000)]:
    post(d, [("Drawings", M(amt), Z), ("Cash", Z, M(amt))], "Cash taken by owner for home")
    petty.append((d, "Cash taken by owner for home (personal)", M(amt)))
cash_sales = [s for s in sales if not s["buyer"]["gstin"]]
for s in cash_sales:                                                           # deposit most of each cash sale within a week
    dep = M((s["total"] * Decimal("0.8")).quantize(Decimal("-2"), ROUND_HALF_UP))
    if dep > 0 and bal("Cash", s["date"] + timedelta(days=4)) - dep > 2000:
        post(s["date"] + timedelta(days=4), [("Bank", dep, Z), ("Cash", Z, dep)], "CASH DEPOSIT-BRANCH RAMNAGAR")

# ---------------------------------------------------------------- 4. sanity: cash and bank never negative
for acct in ("Cash", "Bank"):
    run = Z
    for d, a, x, y_, _, _ in sorted(LEDGER, key=lambda r: (r[0], -r[2])):
        if a == acct:
            run += x - y_
            assert run >= 0, (acct, d, run)

# ---------------------------------------------------------------- 5. year-end facts (the owner's note) and adjustments
avg = {i: (cost_in[i][0] / cost_in[i][1]) for i in ITEMS}                      # weighted average cost (opening + purchases)
taken_home = ("Exterior Emulsion Paint 20 L", 2)
stock_qty[taken_home[0]] -= taken_home[1]
goods_drawn = M(avg[taken_home[0]] * taken_home[1])
count = {i: q for i, q in stock_qty.items()}
stock_at_cost = {i: M(avg[i] * q) for i, q in count.items()}
damaged = ("Exterior Emulsion Paint 20 L", 3, M(1500))                         # 3 tins damaged, can be sold for 1,500 each
writedown = M(damaged[1] * (avg[damaged[0]] - damaged[2]))
closing_stock = sum(stock_at_cost.values()) - writedown
cash_count = bal("Cash")
elec_march = M(7420)
dep = {"Furniture and fittings": M(135000 * Decimal("0.10")), "Computers (old)": M(28000 * Decimal("0.40")),
       "Computers (new, Nov-25: 5 months)": M(pc["taxable"] * Decimal("0.40") * 5 / 12), "Goods van": M(420000 * Decimal("0.15"))}
prepaid_ins = M(ins["taxable"] * 6 / 12)
ADJ = [  # (what, rows)
    ("Goods taken home by the owner (at cost)", [("Drawings", goods_drawn, Z), ("Purchases", Z, goods_drawn)]),
    ("March 2026 salary unpaid", [("Salaries", M(SAL), Z), ("Salary payable", Z, M(SAL))]),
    ("Electricity Feb-Mar 2026 (bill dated 3 April)", [("Electricity", elec_march, Z), ("Electricity payable", Z, elec_march)]),
    ("Van loan interest for the year (lender's statement)", [("Interest on van loan", interest_year, Z), ("Van loan (bank)", Z, interest_year)]),
    ("Insurance prepaid Apr-Sep 2026 (6 of 12 months)", [("Prepaid insurance", prepaid_ins, Z), ("Insurance", Z, prepaid_ins)]),
    ("Bad debt: Sahu Builders written off", [("Bad debts", M(18400), Z), ("Sahu Builders", Z, M(18400))]),
    ("Depreciation", [("Depreciation", sum(dep.values()), Z), ("Furniture and fittings", Z, dep["Furniture and fittings"]),
                      ("Computers", Z, dep["Computers (old)"] + dep["Computers (new, Nov-25: 5 months)"]), ("Goods van", Z, dep["Goods van"])]),
    ("GST: set off input credit and tax paid against output tax", None),
]
g("Prepaid insurance", "Prepaid"); g("Bad debts", "Indirect expenses"); g("Depreciation", "Indirect expenses")
for what, rows in ADJ:
    if rows:
        post(FY1, rows, "ADJ: " + what)
# GST set-off: output - input - paid; net is payable (or a credit carried forward)
out_t, in_t, paid_t = -bal("GST output tax"), bal("GST input credit"), bal("GST paid (cash ledger)")
net_gst = out_t - in_t - paid_t
post(FY1, [("GST output tax", out_t, Z), ("GST input credit", Z, in_t), ("GST paid (cash ledger)", Z, paid_t),
           ("GST payable" if net_gst >= 0 else "GST credit carried forward", Z if net_gst >= 0 else -net_gst, net_gst if net_gst >= 0 else Z)],
     "ADJ: GST set-off")
g("GST credit carried forward", "Duties and taxes")

# ---------------------------------------------------------------- 6. final accounts (answer)
accts = sorted({a for _, a, _, _, _, _ in LEDGER})
B = {a: bal(a) for a in accts}
assert sum(B.values()) == 0
debtor_names = [a for a in accts if GROUP.get(a) == "Debtors"]
creditor_names = [a for a in accts if GROUP.get(a) == "Creditors"]
sales_net = -B["Sales"]
returns = B["Sales returns"]
purch = B["Purchases"]
gp = sales_net - returns - (open_stock + purch - closing_stock)
indirect = {a: B[a] for a in accts if GROUP.get(a) == "Indirect expenses" and B[a]}
np_ = gp - sum(indirect.values())
drawings = B["Drawings"]
cap_close = cap_open + np_ - drawings
fa = {a: B[a] for a in ("Furniture and fittings", "Computers", "Goods van")}
debtors = sum(B[a] for a in debtor_names if B[a] > 0)
creditors = -sum(B[a] for a in creditor_names if B[a] < 0)
assets = sum(fa.values()) + B["Rent deposit (landlord)"] + closing_stock + debtors + B["Cash"] + B["Bank"] + B["Prepaid insurance"] \
    + max(Z, B.get("GST credit carried forward", Z))
liab = cap_close + (-B["Van loan (bank)"]) + creditors + (-B["Salary payable"]) + (-B["Electricity payable"]) \
    + max(Z, -B.get("GST payable", Z))
assert abs(assets - liab) < Decimal("0.05"), (assets, liab)

answer = {
    "business": "Godavari Hardware & Paints (sole proprietor, Hyderabad), year ended 31 March 2026",
    "opening_capital": cap_open, "opening_stock": open_stock,
    "sales_gross": sales_net, "sales_returns": returns, "net_sales": sales_net - returns,
    "purchases_net_of_goods_drawn": purch, "goods_drawn_by_owner": goods_drawn,
    "closing_stock_at_cost": sum(stock_at_cost.values()), "damaged_stock_writedown": writedown, "closing_stock": closing_stock,
    "gross_profit": gp, "indirect_expenses": indirect, "total_indirect_expenses": sum(indirect.values()), "net_profit": np_,
    "drawings_total": drawings, "closing_capital": cap_close,
    "fixed_assets_net": fa, "depreciation": dep, "rent_deposit": B["Rent deposit (landlord)"],
    "debtors": {a: B[a] for a in debtor_names if B[a]}, "debtors_total": debtors,
    "creditors": {a: -B[a] for a in creditor_names if B[a]}, "creditors_total": creditors,
    "cash": B["Cash"], "bank": B["Bank"], "prepaid_insurance": B["Prepaid insurance"],
    "van_loan_closing": -B["Van loan (bank)"], "van_loan_interest": interest_year,
    "salary_payable": -B["Salary payable"], "electricity_payable": -B["Electricity payable"],
    "gst": {"output": out_t, "input_credit": in_t, "paid_in_year_for_this_year": paid_t, "payable_31_3_2026": max(Z, net_gst),
            "credit_carried_forward": max(Z, -net_gst)},
    "balance_sheet_total": assets,
}

# ---------------------------------------------------------------- 7. render the documents
if OUT.exists():
    shutil.rmtree(OUT)
ATTACH.mkdir(parents=True)
KEY.mkdir(parents=True)
work = OUT / "_work"
work.mkdir()
S = ParagraphStyle("b", fontName="Helvetica", fontSize=9, leading=12)
H = ParagraphStyle("h", parent=S, fontSize=13, leading=17, alignment=1)
f = G.fmt_indian


def render_cn(inv, path):
    doc = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=12 * mm, bottomMargin=12 * mm)
    el = [Paragraph("<b>CREDIT NOTE</b>", H), Spacer(1, 3 * mm), Paragraph(G.party_html(inv["seller"]), S), Spacer(1, 3 * mm),
          Paragraph(f"<b>To:</b><br/>{G.party_html(inv['buyer'])}", S), Spacer(1, 2 * mm),
          Paragraph(f"Credit Note No: <b>{inv['invoice_no']}</b> &nbsp; Date: {inv['date']:%d-%b-%Y} &nbsp; "
                    f"Against Invoice No: <b>{inv['against']}</b><br/>Reason: goods returned (damaged in transit)", S), Spacer(1, 3 * mm)]
    rows = [["Description", "HSN", "Qty", "Rate", "Taxable", "CGST", "SGST", "Total"]]
    for l in inv["lines"]:
        rows.append([l["description"], l["hsn"], l["qty"], f(l["rate"]), f(l["taxable"]), f(l["cgst"]), f(l["sgst"]),
                     f(l["taxable"] + l["cgst"] + l["sgst"])])
    rows.append(["", "", "", "", "", "", "Round off", f(inv["round_off"])])
    rows.append(["", "", "", "", "", "", "Credit amount", f(inv["total"])])
    t = Table(rows)
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -3), 0.5, colors.black), ("FONTSIZE", (0, 0), (-1, -1), 8.5)]))
    doc.build(el + [t, Spacer(1, 4 * mm), Paragraph(f"Amount in words: {inv['words']}", S)])


def render_table_doc(path, title, sub, rows, widths, notes=()):
    doc = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=14 * mm, rightMargin=14 * mm, topMargin=12 * mm, bottomMargin=12 * mm)
    t = Table(rows, colWidths=widths, repeatRows=1)
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.grey), ("FONTSIZE", (0, 0), (-1, -1), 8),
                           ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e6e6e6")), ("ALIGN", (1, 1), (-1, -1), "RIGHT"),
                           ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    doc.build([Paragraph(f"<b>{title}</b>", H), Paragraph(sub, S), Spacer(1, 4 * mm), t] + [Paragraph(n, S) for n in notes])


names_used = set()


def fname(kind, inv=None):
    while True:
        if kind == "photo":
            d = (inv["date"] if inv else FY1) + timedelta(days=rng.randint(0, 5))
            n = rng.choice([f"IMG_{d:%Y%m%d}_{rng.randint(8, 21):02d}{rng.randint(0, 59):02d}{rng.randint(0, 59):02d}.jpg",
                            f"WhatsApp Image {d:%Y-%m-%d} at {rng.randint(9, 21)}.{rng.randint(10, 59)}.{rng.randint(10, 59)}.jpeg"])
        elif kind == "scan":
            n = rng.choice([f"scan_{rng.randint(1, 9999):04d}.pdf", f"Scanned Document {rng.randint(2, 60)}.pdf", f"CamScanner {rng.randint(1, 99):02d}.pdf"])
        else:
            no = (inv["invoice_no"] if inv else "doc").replace("/", "-")
            n = rng.choice([f"Invoice_{no}.pdf", f"{inv['seller']['name'].split()[0].lower()}_bill.pdf" if inv else "document.pdf",
                            f"download ({rng.randint(1, 30)}).pdf", f"{no}.pdf"])
        if n.lower() not in names_used:
            names_used.add(n.lower())
            return n


index = []
for inv in DOCS:
    clean = work / f"{inv['doc_id']}.pdf"
    (render_cn if inv["doc_type"] == "credit_note" else G.TEMPLATES[inv["template"]])(inv, clean)
    form = rng.choices(["digital", "scan", "photo"], weights=[40, 35, 25])[0]
    n = fname(form, inv)
    if form == "digital":
        shutil.copy(clean, ATTACH / n)
    elif form == "scan":
        G.make_scanned(G.page_image(clean), rng, ATTACH / n)
    else:
        G.make_photo(G.page_image(clean), rng, ATTACH / n)
    index.append({"file": n, "form": form, "doc_id": inv["doc_id"], "type": inv["doc_type"], "invoice_no": inv["invoice_no"],
                  "date": inv["date"].isoformat(), "party": inv["buyer"]["name"] if inv["doc_type"] in ("sales", "credit_note") else inv["seller"]["name"],
                  "taxable": inv["taxable"], "gst": inv["cgst"] + inv["sgst"] + inv["igst"], "total": inv["total"]})

# opening balance sheet (prepared last year by the previous accountant) -> scanned
liab_rows = [("Capital account (B. Ramesh Babu)", cap_open), ("Van loan from bank (secured on the van)", M(280000)),
             ("Sundry creditors: Balaji Paint Distributors", M(72600)), ("Sundry creditors: Sri Sai Pipes & Fittings", M(41300)),
             ("Salary payable (March 2025)", M(SAL)), ("Electricity bill payable", M(6850)), ("GST payable (GSTR-3B Jan-Mar 2025)", M(21400))]
asset_rows = [("Furniture and fittings (WDV)", M(135000)), ("Computers (WDV)", M(28000)), ("Goods van (WDV)", M(420000)),
              ("Rent deposit with landlord", M(72000)), ("Stock in trade (at cost)", open_stock),
              ("Sundry debtors: Vijaya Constructions", M(64800)), ("Sundry debtors: Sahu Builders", M(18400)),
              ("Cash in hand", M(18500)), ("Cash at bank (Krishna Valley Bank CA)", M(525000))]
rows = [["Liabilities", "Rs.", "Assets", "Rs."]]
for k in range(max(len(liab_rows), len(asset_rows))):
    l_ = liab_rows[k] if k < len(liab_rows) else ("", "")
    a_ = asset_rows[k] if k < len(asset_rows) else ("", "")
    rows.append([l_[0], f(l_[1]) if l_[1] != "" else "", a_[0], f(a_[1]) if a_[1] != "" else ""])
tot = sum(v for _, v in liab_rows)
rows.append(["Total", f(tot), "Total", f(sum(v for _, v in asset_rows))])
stock_rows = [["Item", "Qty", "Cost per unit", "Value"]] + [[i, str(q), f(M(ITEMS[i][2])), f(M(ITEMS[i][2] * q))] for i, q in open_stock_qty.items()]
bs_pdf = work / "opening_bs.pdf"
doc = SimpleDocTemplate(str(bs_pdf), pagesize=A4, leftMargin=12 * mm, rightMargin=12 * mm, topMargin=12 * mm, bottomMargin=12 * mm)
t1 = Table(rows, colWidths=[62 * mm, 28 * mm, 62 * mm, 28 * mm])
t1.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.black), ("FONTSIZE", (0, 0), (-1, -1), 8.5), ("ALIGN", (1, 1), (1, -1), "RIGHT"),
                        ("ALIGN", (3, 1), (3, -1), "RIGHT"), ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 9), ("FONT", (0, -1), (-1, -1), "Helvetica-Bold", 9)]))
t2 = Table(stock_rows, colWidths=[80 * mm, 20 * mm, 35 * mm, 35 * mm])
t2.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.black), ("FONTSIZE", (0, 0), (-1, -1), 8), ("ALIGN", (1, 1), (-1, -1), "RIGHT")]))
doc.build([Paragraph("<b>GODAVARI HARDWARE &amp; PAINTS</b>", H), Paragraph("Proprietor: B. Ramesh Babu, Ramnagar, Hyderabad", ParagraphStyle("c", parent=S, alignment=1)),
           Paragraph("<b>Balance Sheet as at 31st March 2025</b>", ParagraphStyle("c2", parent=S, alignment=1, fontSize=11, leading=15)), Spacer(1, 4 * mm), t1,
           Spacer(1, 5 * mm), Paragraph("<b>Schedule: Stock in trade as on 31-03-2025</b>", S), Spacer(1, 2 * mm), t2, Spacer(1, 8 * mm),
           Paragraph("Prepared from the books of account. For Godavari Hardware &amp; Paints - Proprietor", S)])
G.make_scanned(G.page_image(bs_pdf, dpi=160), rng, ATTACH / "BS 31.3.2025 (last year).pdf")

# bank statement (the bank's own PDF)
brow = [["Date", "Narration", "Withdrawal", "Deposit", "Balance"]]
run = M(525000)
brow.append(["01-04-2025", "OPENING BALANCE", "", "", f(run)])
bank_lines = sorted([r for r in LEDGER if r[1] == "Bank" and not r[4].startswith("Opening") and not r[4].startswith("ADJ")],
                    key=lambda r: (r[0], -r[2]))
for d, _, x, y_, narr, _ in bank_lines:
    run += x - y_
    brow.append([f"{d:%d-%m-%Y}", narr[:58], f(y_) if y_ else "", f(x) if x else "", f(run)])
brow.append(["31-03-2026", "CLOSING BALANCE", "", "", f(run)])
assert run == B["Bank"]
render_table_doc(ATTACH / "Statement_CA_xx4471_01Apr25-31Mar26.pdf", "KRISHNA VALLEY BANK LTD - Ramnagar Branch",
                 "Statement of account: GODAVARI HARDWARE &amp; PAINTS, Current A/c No. xxxxxx4471, 01-04-2025 to 31-03-2026",
                 brow, [20 * mm, 88 * mm, 25 * mm, 25 * mm, 26 * mm], ["This is a computer generated statement."])

# petty cash book (Excel kept by the shop): cash sales are in the sale bills, so only payments are written here
from openpyxl import Workbook                                                  # noqa: E402
wb = Workbook()
ws = wb.active
ws.title = "Petty cash 2025-26"
ws.append(["Date", "Paid for", "Amount (Rs)"])
for d, what, amt in sorted(petty):
    ws.append([d.strftime("%d-%m-%Y"), what, float(amt)])
ws.append([])
ws.append(["Note: cash sales are written in the sale bills; cash deposited in the bank is in the bank statement."])
ws.column_dimensions["B"].width = 44
wb.save(ATTACH / "petty cash book 25-26.xlsx")

# the owner's year-end note (what an owner actually tells the accountant)
PLURAL = {"Tin": "tins", "Bag": "bags", "Nos": "pieces", "Coil": "coils"}
assert all(q >= 0 for q in count.values()) and count[damaged[0]] >= damaged[1], count
stock_list = "".join(f"<br/>&nbsp;&nbsp;- {i}: {q} {PLURAL[ITEMS[i][1]]}, value at cost Rs {f(stock_at_cost[i])}" for i, q in count.items() if q)
note = [
    "To our accountant - details for closing the books for 2025-26 (Godavari Hardware &amp; Paints, proprietor B. Ramesh Babu)",
    "1. All our bills for the year are in this folder (sale bills, purchase bills, rent, phone, insurance, the new laptop and printer, "
    "repairs, one credit note). Some are photos from my phone and some are scans - sorry about the quality.",
    "2. Last year's balance sheet (31-3-2025) is in the folder. Bank statement for the full year is also there.",
    f"3. Stock counted on 31-03-2026 (valued at weighted average cost as per our stock register):{stock_list}"
    f"<br/>&nbsp;&nbsp;Total at cost Rs {f(sum(stock_at_cost.values()))}. Out of the exterior emulsion tins, 3 tins are damaged - "
    "we can sell them for only Rs 1,500 each.",
    f"4. I took 2 tins of exterior emulsion paint home for painting my house (cost Rs {f(goods_drawn)}). This is NOT in any bill.",
    "5. The transfers to my savings account (IMPS to SB A/c ...B RAMESH BABU) are for my family expenses. The cash in the petty cash book "
    "marked personal is also mine.",
    f"6. Staff salary for March 2026 (Rs {f(M(SAL))}) was paid on 7th April 2026.",
    f"7. Electricity bill for Feb-Mar 2026 came on 3rd April 2026: Rs {f(elec_march)}.",
    f"8. Van loan: the bank's loan statement shows interest of Rs {f(interest_year)} for 2025-26. The EMI (Rs 9,500 a month) includes this interest.",
    "9. The shop insurance policy runs from 1-10-2025 to 30-9-2026.",
    "10. Sahu Builders have closed their business. Their old balance of Rs 18,400 will not come. Please write it off.",
    "11. Depreciation as you did last year: furniture 10%, computers 40%, van 15% (written down value). "
    "The new laptop and printer were bought in November 2025.",
    f"12. Cash counted in the shop on 31-03-2026: Rs {f(cash_count)}.",
    "13. GST: returns are filed quarterly (GSTR-3B); the tax for Apr-Jun, Jul-Sep and Oct-Dec was paid by challan (see bank statement). "
    + ("For Jan-Mar 2026 the tax will be paid in April 2026." if net_gst > 0 else
       "For Jan-Mar 2026 nothing was payable - our input credit was more than the output tax, so the balance credit is carried forward."),
    "Please prepare the Trading and Profit &amp; Loss account and the Balance Sheet as on 31-03-2026. - Ramesh",
]
nd = SimpleDocTemplate(str(ATTACH / "year end details from owner.pdf"), pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=15 * mm)
nd.build(sum(([Paragraph(p, S), Spacer(1, 2.5 * mm)] for p in note), []))
shutil.rmtree(work)

# ---------------------------------------------------------------- 8. the answer key (never attach)
def js(x):
    if isinstance(x, Decimal):
        return float(x)
    if isinstance(x, dict):
        return {k: js(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [js(v) for v in x]
    return x


(KEY / "answer.json").write_text(json.dumps(js(answer), indent=1, ensure_ascii=False), encoding="utf-8")
(KEY / "documents_index.json").write_text(json.dumps(js(index), indent=1, ensure_ascii=False), encoding="utf-8")
wb = Workbook()
ws = wb.active
ws.title = "Journal"
ws.append(["Date", "Account", "Group", "Debit", "Credit", "Narration", "Document"])
for d, a, x, y_, narr, docid in sorted(LEDGER, key=lambda r: r[0]):
    ws.append([d.isoformat(), a, GROUP.get(a, ""), float(x) or None, float(y_) or None, narr, docid])
tb = wb.create_sheet("Adjusted trial balance")
tb.append(["Account", "Group", "Debit", "Credit"])
for a in accts:
    if B[a]:
        tb.append([a, GROUP.get(a, ""), float(B[a]) if B[a] > 0 else None, float(-B[a]) if B[a] < 0 else None])
fs = wb.create_sheet("Final accounts")
for k, v in js(answer).items():
    if isinstance(v, dict):
        fs.append([k])
        for k2, v2 in v.items():
            fs.append(["", k2, v2])
    else:
        fs.append([k, "", v])
wb.save(KEY / "answer_key.xlsx")
(KEY / "README.md").write_text(
    "# Answer key - Godavari Hardware & Paints, FY 2025-26 (synthetic)\n\nDo NOT attach this folder to the workspace.\n"
    "Worked out by plain double entry in scripts/make_invoice_case.py from the same transactions that made the documents.\n"
    "answer.json = headline figures; answer_key.xlsx = full journal, adjusted trial balance, final accounts;\n"
    "documents_index.json = which file is which bill (digital / scan / photo).\n", encoding="utf-8")

n_forms = defaultdict(int)
for x in index:
    n_forms[x["form"]] += 1
print(f"{len(DOCS)} bills ({dict(n_forms)}) + opening balance sheet (scan) + bank statement + petty cash Excel + owner's note -> {ATTACH}")
print(f"answer key -> {KEY}")
print(f"check: BS total {assets:,.2f}; net profit {np_:,.2f}; closing stock {closing_stock:,.2f}; GST payable {max(Z, net_gst):,.2f}")
