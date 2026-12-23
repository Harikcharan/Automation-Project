"""
classification.py - THE S2 benchmark: turning each business document into the correct journal entry
(transaction classification / automated journalising), all in one script.

Run it:
    .venv/Scripts/python scripts/classification.py --data      # part 1: build the test data + answer key

What part 1 builds (data/synthetic/<business>/s2/):
  transactions.jsonl     THIS year (FY 2025-26): every document the books are written from, with its correct entry
                         - the 126 invoices of Stage 1 (unchanged), credit notes and debit notes (returns),
                         - every line of 12 monthly bank statements, petty-cash vouchers
  history.jsonl          LAST year (FY 2024-25), same customers and suppliers: the business's past books.
                         Learning methods may learn from it; it is never scored.
  chart_of_accounts.csv  every ledger account a method may choose (Schedule III group, BS or PL)
  journal_gold.csv       the answer key in readable form (one row per Dr / Cr line)
  bank_statements/       the 12 monthly bank statements as PDFs (what the bank actually sends)

Every transaction is marked "dev" (practice set, for tuning) or "test" (exam set, for the final scores),
like the earlier benchmarks. Same seed = the same data every time.
"""

import argparse
import csv
import json
import os
import random
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
import re
import subprocess
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    import make_synthetic_business as msb                   # the Stage 1 business (only needed to build the data)
except ImportError:
    msb = None

PROJECT = Path(__file__).resolve().parents[1]
CONFIG = PROJECT / "configs" / "business_electricals.json"
ZERO = Decimal("0.00")
m = lambda x: Decimal(str(x)).quantize(Decimal("0.01"), ROUND_HALF_UP)

# Ledger accounts the bank, returns and petty-cash documents need (on top of the Stage 1 chart)
EXTRA_ACCOUNTS = [
    ("HDFC Bank Current A/c", "Cash and Cash Equivalents", "BS"),
    ("Capital", "Owner's Capital", "BS"),
    ("Drawings", "Owner's Capital", "BS"),
    ("HDFC Term Loan", "Long-term Borrowings", "BS"),
    ("GST Cash Ledger", "Other Current Assets", "BS"),
    ("Sales Returns", "Revenue from Operations", "PL"),
    ("Purchase Returns", "Purchases of Stock-in-Trade", "PL"),
    ("Salaries", "Employee Benefits Expense", "PL"),
    ("Interest on Loan", "Finance Costs", "PL"),
    ("Bank Charges", "Finance Costs", "PL"),
    ("Interest Income", "Other Income", "PL"),
    ("Electricity Charges", "Other Expenses", "PL"),
    ("Insurance", "Other Expenses", "PL"),
    ("Carriage Outward", "Other Expenses", "PL"),
    ("Postage & Courier", "Other Expenses", "PL"),
    ("Printing & Stationery", "Other Expenses", "PL"),
    ("Travelling Expenses", "Other Expenses", "PL"),
]
BANK = "HDFC Bank Current A/c"
OWNER = "Lakshmi Narayana"
STAFF = ["Ravi Kumar", "Manjunath S"]
IFSC = ["HDFC0001234", "ICIC0004521", "SBIN0007788", "UTIB0002299", "KKBK0008123", "CNRB0003344"]


# =====================================================================================
# 1. THE TEST DATA AND ITS ANSWER KEY
# =====================================================================================
def money_rows(rows):
    return [[a, g, f"{Decimal(dr):.2f}", f"{Decimal(cr):.2f}"] for a, g, dr, cr in rows]


def invoice_view(inv):
    """What a method sees for an invoice: the fields a perfect parser would return (S1 errors are kept out of S2)."""
    s, b = inv["seller"], inv["buyer"]
    kind = {"sales": "Sales invoice (issued by us)", "purchase": "Purchase invoice (received by us)",
            "credit_note": "Credit note (issued by us to the customer, for goods returned)",
            "debit_note": "Debit note (issued by us to the supplier, for goods returned)"}[inv["doc_type"]]
    lines = [f"- {l['description']} | HSN/SAC {l['hsn']} | {l['qty']} {l['unit']} x {l['rate']} = {l['taxable']} | GST {l['gst_rate']}%"
             f" (CGST {l['cgst']}, SGST {l['sgst']}, IGST {l['igst']})" for l in inv["lines"]]
    text = (f"{kind}\nNo. {inv['invoice_no']}  Date {inv['date'].isoformat()}\n"
            f"Seller: {s['name']}, GSTIN {s['gstin'] or 'unregistered'}, {s['state']}\n"
            f"Buyer: {b['name']}, GSTIN {b['gstin'] or 'unregistered'}, {b['state']}\n" + "\n".join(lines) +
            f"\nTaxable {inv['taxable']} | CGST {inv['cgst']} | SGST {inv['sgst']} | IGST {inv['igst']} | Round off {inv['round_off']} | Total {inv['total']}")
    fields = {"doc_type": inv["doc_type"], "number": inv["invoice_no"], "seller": s["name"], "seller_gstin": s["gstin"],
              "buyer": b["name"], "buyer_gstin": b["gstin"], "taxable": str(inv["taxable"]), "cgst": str(inv["cgst"]),
              "sgst": str(inv["sgst"]), "igst": str(inv["igst"]), "round_off": str(inv["round_off"]), "total": str(inv["total"]),
              "lines": [{"description": l["description"], "hsn": l["hsn"], "taxable": str(l["taxable"]), "gst_rate": l["gst_rate"]} for l in inv["lines"]]}
    return text, fields


def invoice_category(inv):
    if inv["doc_type"] == "sales":
        return "sales_invoice_cash" if not inv["buyer"]["gstin"] else "sales_invoice_credit"
    acc = inv["lines"][0]["account"]
    if acc == "Purchases":
        return "purchase_goods"
    if acc in ("Computers", "Furniture & Fixtures"):
        return "purchase_fixed_asset"
    return "purchase_expense_blocked_itc" if not inv["lines"][0]["itc"] else "purchase_expense"


def make_history_invoices(cfg, biz, parties, rng):
    """Last year's invoices: same customers, vendors and items, different dates and amounts."""
    b, c = cfg["business"], cfg["counts"]
    start, end = date(2024, 4, 1), date(2025, 3, 31)
    groups = {a["name"]: a["group"] for a in cfg["accounts"]}
    customers = [p for p in parties if p["role"] == "customer"]
    vendors = {p["name"]: p for p in parties if p["role"] == "vendor"}
    goods_vendors = [v for n, v in vendors.items() if n not in {i["vendor"] for i in cfg["expense_items"]}]
    out = []
    for i, d in enumerate(sorted(msb.random_date(rng, start, end) for _ in range(c["sales_invoices"])), 1):
        if rng.random() < c["b2c_share"]:
            buyer = {"name": rng.choice(msb.PERSONS), "role": "customer", "state_code": b["state_code"],
                     "state": msb.STATES[b["state_code"]][0], "address": b["city"], "gstin": ""}
            ledger, group = "Cash", groups["Cash"]
        else:
            buyer = rng.choice(customers)
            ledger, group = buyer["name"], "Trade Receivables"
        intra = buyer["state_code"] == b["state_code"]
        lines = [msb.make_line(rng, it, "sale_rate", intra, "Sales", True) for it in rng.sample(cfg["sales_items"], rng.randint(1, 6))]
        inv = msb.assemble(f"HS-{i:04d}", "sales", f"SLE/24-25/{i:03d}", d, biz, buyer, lines, "T1", "history")
        out.append((inv, msb.journal_for(inv, ledger, group, groups)))
    purchases = []
    for _ in range(c["goods_purchase_invoices"]):
        v = rng.choice(goods_vendors)
        lines = [msb.make_line(rng, it, "cost_rate", v["state_code"] == b["state_code"], "Purchases", True)
                 for it in rng.sample(cfg["sales_items"], rng.randint(1, 5))]
        purchases.append((msb.random_date(rng, start, end), v, lines))
    for item in cfg["expense_items"]:
        v = vendors[item["vendor"]]
        for k in range(item["invoices_per_year"]):
            d = date(2024 + (3 + k) // 12, (3 + k) % 12 + 1, rng.randint(1, 5)) if item["invoices_per_year"] == 12 else msb.random_date(rng, start, end)
            purchases.append((d, v, [msb.make_line(rng, item, "rate", v["state_code"] == b["state_code"], item["account"], item["itc"])]))
    for j, (d, v, lines) in enumerate(sorted(purchases, key=lambda p: p[0]), 1):
        inv = msb.assemble(f"HP-{j:04d}", "purchase", f"{v['prefix']}H{rng.randint(100, 999)}", d, v, biz, lines, "T1", "history")
        out.append((inv, msb.journal_for(inv, v["name"], "Trade Payables", groups)))
    return out


def make_returns(invoices, biz, groups, rng, prefix, start_no=1):
    """Credit notes (sales returns) and debit notes (purchase returns): part of an earlier invoice comes back."""
    out = []
    sales = [i for i, _ in invoices if i["doc_type"] == "sales"]
    goods = [i for i, _ in invoices if i["doc_type"] == "purchase" and i["lines"][0]["account"] == "Purchases"]
    for n, (orig, kind) in enumerate([(x, "credit_note") for x in rng.sample(sales, 6)] + [(x, "debit_note") for x in rng.sample(goods, 4)], start_no):
        line = dict(rng.choice(orig["lines"]))
        qty = max(1, line["qty"] // rng.choice([2, 3, 4, 5]))
        taxable = m(line["rate"] * qty)
        intra = bool(line["cgst"])
        half = m(taxable * Decimal(line["gst_rate"]) / 200)
        line.update(qty=qty, taxable=taxable, cgst=half if intra else ZERO, sgst=half if intra else ZERO,
                    igst=ZERO if intra else m(taxable * Decimal(line["gst_rate"]) / 100))
        d = orig["date"] + timedelta(days=rng.randint(3, 25))
        no = f"{'CN' if kind == 'credit_note' else 'DN'}/{prefix}/{n:03d}"
        note = msb.assemble(f"{'CN' if kind == 'credit_note' else 'DN'}-{prefix}-{n:03d}", kind, no, d,
                            biz if kind == "credit_note" else orig["seller"], orig["buyer"] if kind == "credit_note" else biz,
                            [line], "T1", "")
        note["against"] = orig["invoice_no"]
        party = orig["buyer"]["name"] if kind == "credit_note" else orig["seller"]["name"]
        if kind == "credit_note":
            ledger, grp = (party, "Trade Receivables") if orig["buyer"]["gstin"] else ("Cash", groups["Cash"])
            rows = [("Sales Returns", groups["Sales Returns"], note["taxable"], ZERO)]
            rows += [(f"Output {t.upper()}", groups[f"Output {t.upper()}"], note[t], ZERO) for t in ("cgst", "sgst", "igst") if note[t]]
            rows.append((ledger, grp, ZERO, note["total"]))
        else:
            rows = [(party, "Trade Payables", note["total"], ZERO), ("Purchase Returns", groups["Purchase Returns"], ZERO, note["taxable"])]
            rows += [(f"Input {t.upper()}", groups[f"Input {t.upper()}"], ZERO, note[t]) for t in ("cgst", "sgst", "igst") if note[t]]
        diff = sum(r[2] for r in rows) - sum(r[3] for r in rows)
        if diff:
            rows.append(("Round Off", groups["Round Off"], ZERO, diff) if diff > 0 else ("Round Off", groups["Round Off"], -diff, ZERO))
        out.append((note, rows))
    return out


def short(name, n=20):
    return name.upper().replace("&", "AND")[:n]


def make_bank_lines(invoices, notes, fy_start, groups, rng, opening):
    """Every line of 12 monthly bank statements, each with its correct entry. Narrations follow real Indian bank formats
    (upper case, truncated names, NEFT / RTGS / IMPS / UPI / cheque references)."""
    fy_end = date(fy_start.year + 1, 3, 31)
    lines = []

    def add(d, narr, ref, wdl, dep, rows, cat):
        if fy_start <= d <= fy_end:
            lines.append({"date": d, "narration": narr, "ref": ref, "withdrawal": wdl, "deposit": dep, "rows": rows, "category": cat})

    bank = lambda dr, cr: (BANK, groups[BANK], dr, cr)
    returned = defaultdict(Decimal)
    for nt, _ in notes:
        returned[nt["against"]] += nt["total"]
    for inv, _ in invoices:                                         # customers pay, we pay suppliers
        if inv["doc_type"] == "sales" and inv["buyer"]["gstin"]:
            amt = inv["total"] - returned[inv["invoice_no"]]
            d = inv["date"] + timedelta(days=rng.randint(5, 45))
            nm = short(inv["buyer"]["name"])
            mode = rng.choice(["NEFT", "RTGS", "IMPS", "UPI", "CHQ"])
            if mode == "UPI":
                narr, ref = f"UPI/{rng.randint(10**11, 10**12 - 1)}/{nm[:15]}/{inv['invoice_no'][-3:]}", ""
            elif mode == "CHQ":
                narr, ref = f"CLG CHQ DEP {nm}", f"{rng.randint(100000, 999999)}"
            else:
                narr, ref = f"{mode} CR-{rng.choice(IFSC)}-{nm}-{inv['invoice_no']}", f"{mode[0]}{rng.randint(10**9, 10**10 - 1)}"
            add(d, narr, ref, ZERO, amt, [bank(amt, ZERO), (inv["buyer"]["name"], "Trade Receivables", ZERO, amt)], "bank_customer_receipt")
        elif inv["doc_type"] == "purchase":
            amt = inv["total"] - returned[inv["invoice_no"]]
            d = inv["date"] + timedelta(days=rng.randint(2, 40))
            nm = short(inv["seller"]["name"])
            mode = rng.choice(["NEFT", "IMPS", "UPI", "CHQ"])
            if mode == "CHQ":
                narr, ref = f"CHQ PAID-{nm}", f"{rng.randint(100000, 999999)}"
            elif mode == "UPI":
                narr, ref = f"UPI/{rng.randint(10**11, 10**12 - 1)}/{nm[:15]}/PAYMENT", ""
            else:
                narr, ref = f"{mode} DR-{rng.choice(IFSC)}-{nm}-{inv['invoice_no']}", f"{mode[0]}{rng.randint(10**9, 10**10 - 1)}"
            add(d, narr, ref, amt, ZERO, [(inv["seller"]["name"], "Trade Payables", amt, ZERO), bank(ZERO, amt)], "bank_supplier_payment")
    add(fy_start + timedelta(days=1), f"NEFT CR-SBIN0007788-{short(OWNER)}-CAPITAL", f"N{rng.randint(10**9, 10**10 - 1)}", ZERO, m(200000),
        [bank(m(200000), ZERO), ("Capital", groups["Capital"], ZERO, m(200000))], "bank_capital")
    loan_no = rng.randint(10**7, 10**8 - 1)
    add(fy_start + timedelta(days=20), f"LOAN DISB TL{loan_no}", "", ZERO, m(500000),
        [bank(m(500000), ZERO), ("HDFC Term Loan", groups["HDFC Term Loan"], ZERO, m(500000))], "bank_loan_received")
    principal = m(500000)
    for k in range(12):
        y, mo = fy_start.year + (fy_start.month - 1 + k) // 12, (fy_start.month - 1 + k) % 12 + 1
        last = (date(y + (mo == 12), mo % 12 + 1, 1) - timedelta(days=1))
        sal_day = date(y, mo, 1) + timedelta(days=rng.randint(0, 4))
        for s in STAFF:
            amt = m(rng.choice([16000, 18000, 21000]) if s == STAFF[0] else rng.choice([14000, 15000]))
            add(sal_day, f"NEFT DR-{rng.choice(IFSC)}-{short(s)}-SAL {last:%b%y}".upper(), f"N{rng.randint(10**9, 10**10 - 1)}", amt, ZERO,
                [("Salaries", groups["Salaries"], amt, ZERO), bank(ZERO, amt)], "bank_salary")
        bill = m(rng.uniform(1800, 4200))
        add(date(y, mo, rng.randint(8, 15)), f"BILLPAY BESCOM {rng.randint(10**9, 10**10 - 1)}", "", bill, ZERO,
            [("Electricity Charges", groups["Electricity Charges"], bill, ZERO), bank(ZERO, bill)], "bank_electricity")
        draw = m(rng.choice([10000, 15000, 20000, 25000]))
        add(date(y, mo, rng.randint(5, 25)), f"UPI/{rng.randint(10**11, 10**12 - 1)}/{short(OWNER, 15)}/SELF", "", draw, ZERO,
            [("Drawings", groups["Drawings"], draw, ZERO), bank(ZERO, draw)], "bank_drawings")
        dep = m(rng.randint(15, 60) * 1000)
        add(date(y, mo, rng.randint(10, 28)), f"CASH DEP {rng.choice(['MG ROAD', 'JAYANAGAR', 'MALLESWARAM'])} BR", "", ZERO, dep,
            [bank(dep, ZERO), ("Cash", groups["Cash"], ZERO, dep)], "bank_cash_deposit")
        if rng.random() < 0.5:
            wdl = m(rng.choice([5000, 10000]))
            add(date(y, mo, rng.randint(1, 28)), f"ATW-{rng.randint(1000, 9999)}XXXX-S1AW{rng.randint(1000, 9999)}-BENGALURU", "", wdl, ZERO,
                [("Cash", groups["Cash"], wdl, ZERO), bank(ZERO, wdl)], "bank_cash_withdrawal")
        gst = m(rng.uniform(4000, 16000))
        add(date(y, mo, rng.randint(15, 20)), f"GST PMT CPIN {rng.randint(10**13, 10**14 - 1)}", "", gst, ZERO,
            [("GST Cash Ledger", groups["GST Cash Ledger"], gst, ZERO), bank(ZERO, gst)], "bank_gst_payment")
        emi_day = date(y, mo, 5)
        if emi_day > fy_start + timedelta(days=20):                 # loan EMI: interest and principal as two lines
            interest, prin = m(principal * Decimal("0.105") / 12), m(9000)
            principal -= prin
            add(emi_day, f"LN INT RECOV TL{loan_no}", "", interest, ZERO,
                [("Interest on Loan", groups["Interest on Loan"], interest, ZERO), bank(ZERO, interest)], "bank_loan_interest")
            add(emi_day, f"LN PRIN RECOV TL{loan_no}", "", prin, ZERO,
                [("HDFC Term Loan", groups["HDFC Term Loan"], prin, ZERO), bank(ZERO, prin)], "bank_loan_repayment")
        chg = m(rng.choice([15, 25, 59, 118, 236]))
        tax = m(chg * Decimal("0.09"))
        cd = last - timedelta(days=rng.randint(0, 2))
        add(cd, rng.choice(["CHRG: SMS ALERT CHGS", "CHRG: NEFT CHGS", "CHRG: CHQ BOOK ISSUE", "CHRG: QTRLY AVG BAL NON MAINT"]), "", chg, ZERO,
            [("Bank Charges", groups["Bank Charges"], chg, ZERO), bank(ZERO, chg)], "bank_charges")
        add(cd, "CGST ON CHRG @9%", "", tax, ZERO, [("Input CGST", groups["Input CGST"], tax, ZERO), bank(ZERO, tax)], "bank_gst_on_charges")
        add(cd, "SGST ON CHRG @9%", "", tax, ZERO, [("Input SGST", groups["Input SGST"], tax, ZERO), bank(ZERO, tax)], "bank_gst_on_charges")
        if mo in (6, 9, 12, 3):
            it = m(rng.uniform(900, 2600))
            add(last, f"INT.CR SWEEP FD {rng.randint(10**9, 10**10 - 1)}", "", ZERO, it,
                [bank(it, ZERO), ("Interest Income", groups["Interest Income"], ZERO, it)], "bank_interest_received")
    prem = m(rng.uniform(7000, 11000))
    add(fy_start + timedelta(days=rng.randint(30, 60)), "ICICI LOMBARD GIC SHOPKEEPER POLICY", "", prem, ZERO,
        [("Insurance", groups["Insurance"], prem, ZERO), bank(ZERO, prem)], "bank_insurance")
    lines.sort(key=lambda x: (x["date"], x["deposit"] == ZERO))
    bal = opening
    for ln in lines:
        bal += ln["deposit"] - ln["withdrawal"]
        ln["balance"] = bal
    return lines


def make_cash_vouchers(fy_start, groups, rng, prefix):
    out = []
    kinds = [("Auto charges for delivery of goods to customer", "Carriage Outward", (150, 600)),
             ("Courier charges for documents", "Postage & Courier", (80, 350)),
             ("Bill books and printer paper", "Printing & Stationery", (250, 1200)),
             ("Bus fare and local travel to Mysuru supplier", "Travelling Expenses", (300, 1500))]
    for k in range(24):
        d = fy_start + timedelta(days=rng.randint(0, 364))
        text, acc, (lo, hi) = rng.choice(kinds)
        amt = m(rng.randint(lo, hi))
        out.append({"date": d, "no": f"PCV/{prefix}/{k + 1:03d}", "text": text, "amount": amt,
                    "rows": [(acc, groups[acc], amt, ZERO), ("Cash", groups["Cash"], ZERO, amt)]})
    return out


def transactions_for_year(invoices, notes, bank, cash, rng_split, year_tag):
    """One record per document: id, source, category, what the method sees (text + fields), and the correct entry."""
    recs = []
    split = (lambda inv=None: "history") if year_tag == "history" else (lambda inv=None: inv["split"] if inv else ("dev" if rng_split.random() < 0.3 else "test"))
    for inv, rows in invoices:
        text, fields = invoice_view(inv)
        recs.append({"id": inv["doc_id"], "source": "invoice", "category": invoice_category(inv), "date": inv["date"].isoformat(),
                     "split": split(inv), "text": text, "fields": fields, "gold": money_rows(rows)})
    for nt, rows in notes:
        text, fields = invoice_view(nt)
        fields["against"] = nt["against"]
        recs.append({"id": nt["doc_id"], "source": "credit_note" if nt["doc_type"] == "credit_note" else "debit_note",
                     "category": "sales_return" if nt["doc_type"] == "credit_note" else "purchase_return", "date": nt["date"].isoformat(),
                     "split": split(), "text": text + f"\nAgainst invoice {nt['against']}", "fields": fields, "gold": money_rows(rows)})
    for n, ln in enumerate(bank, 1):
        amt = ln["withdrawal"] or ln["deposit"]
        side = "Withdrawal (money out)" if ln["withdrawal"] else "Deposit (money in)"
        text = (f"Bank statement line, {BANK} of Sri Lakshmi Electricals\nDate {ln['date'].isoformat()}\nNarration: {ln['narration']}"
                f"{'  Ref ' + ln['ref'] if ln['ref'] else ''}\n{side}: {amt:.2f}\nBalance: {ln['balance']:.2f}")
        recs.append({"id": f"B-{'H' if year_tag == 'history' else ''}{n:04d}", "source": "bank_statement", "category": ln["category"],
                     "date": ln["date"].isoformat(), "split": split(), "text": text,
                     "fields": {"narration": ln["narration"], "ref": ln["ref"], "withdrawal": f"{ln['withdrawal']:.2f}",
                                "deposit": f"{ln['deposit']:.2f}", "balance": f"{ln['balance']:.2f}"}, "gold": money_rows(ln["rows"])})
    for v in cash:
        text = f"Petty cash voucher {v['no']}\nDate {v['date'].isoformat()}\nPaid in cash: {v['text']}\nAmount: {v['amount']}"
        recs.append({"id": v["no"].replace("/", "-"), "source": "cash_voucher", "category": "cash_expense", "date": v["date"].isoformat(),
                     "split": split(), "text": text, "fields": {"particulars": v["text"], "amount": str(v["amount"])}, "gold": money_rows(v["rows"])})
    recs.sort(key=lambda r: (r["date"], r["id"]))
    for r in recs:                                                   # safety: every answer-key entry balances
        dr = sum(Decimal(x[2]) for x in r["gold"])
        cr = sum(Decimal(x[3]) for x in r["gold"])
        assert dr == cr and dr > 0, f"{r['id']} does not balance: Dr {dr} vs Cr {cr}"
    return recs


def render_statements(bank, out_dir, biz, opening):
    """The 12 monthly bank statements as PDFs, in a common Indian bank layout."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate, Spacer, Table, TableStyle
    out_dir.mkdir(parents=True, exist_ok=True)
    by_month = defaultdict(list)
    for ln in bank:
        by_month[ln["date"].strftime("%Y-%m")].append(ln)
    bal = opening
    for ym in sorted(by_month):
        rows = [["Date", "Narration", "Chq./Ref.No.", "Withdrawal Amt.", "Deposit Amt.", "Closing Balance"]]
        rows.append(["", "OPENING BALANCE", "", "", "", msb.fmt_western(bal)])
        for ln in by_month[ym]:
            rows.append([ln["date"].strftime("%d/%m/%y"), msb.P(ln["narration"], msb.SMALL), ln["ref"],
                         msb.fmt_western(ln["withdrawal"]) if ln["withdrawal"] else "", msb.fmt_western(ln["deposit"]) if ln["deposit"] else "",
                         msb.fmt_western(ln["balance"])])
            bal = ln["balance"]
        doc = SimpleDocTemplate(str(out_dir / f"{ym}.pdf"), pagesize=A4, leftMargin=10 * mm, rightMargin=10 * mm, topMargin=12 * mm, bottomMargin=12 * mm)
        head = msb.P(f"<b>HDFC BANK</b> &nbsp; Statement of account<br/>{msb.e(biz['name'])}, {msb.e(biz['address'])}<br/>"
                     f"Account: Current A/c 50200012345678 &nbsp; IFSC HDFC0001234 &nbsp; Period: {ym}")
        t = Table(rows, colWidths=[16 * mm, 74 * mm, 26 * mm, 25 * mm, 25 * mm, 26 * mm], repeatRows=1)
        t.setStyle(TableStyle([("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 7.5), ("FONTSIZE", (0, 1), (-1, -1), 7.5),
                               ("ALIGN", (3, 0), (-1, -1), "RIGHT"), ("LINEBELOW", (0, 0), (-1, 0), 0.6, colors.black),
                               ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8eef5")), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        doc.build([head, Spacer(1, 4 * mm), t])


# ---- The HARD exam set: things the methods have never seen (new parties, new wording, messy bank narrations).
#      Real books look like this; it shows which methods can handle something new, not just repeat last year.
HARD_VENDORS = {   # name: (state, item, HSN/SAC, account, GST credit allowed, rate range)
    "Shree Bhagya Estates": ("29", "Lease rental for godown - monthly", "997212", "Rent", True, (12000, 18000)),
    "Airwave Fibrenet Pvt Ltd": ("29", "Fibre plan 100 Mbps - quarterly", "998422", "Telephone & Internet", True, (2400, 3600)),
    "Colour Craft Signages": ("29", "Flex hoarding and shop front signage", "998912", "Advertisement", True, (6000, 14000)),
    "Volt Care Services": ("29", "Annual maintenance contract - inverter and UPS", "998719", "Repairs & Maintenance", True, (3000, 7000)),
    "Hegde & Kamath LLP": ("29", "Retainership fee - GST returns and books", "998222", "Professional Fees", True, (7500, 7500)),
    "Advocate R Venkatesh": ("29", "Drafting reply to legal notice", "998211", "Professional Fees", True, (5000, 9000)),
    "Retail Tech Solutions": ("33", "POS billing terminal with barcode scanner", "84715000", "Computers", True, (18000, 26000)),
    "Godrej Interio Dealer Mysuru": ("29", "Steel cupboard 4 shelf", "94031090", "Furniture & Fixtures", True, (11000, 16000)),
    "Udupi Grand Hotel": ("29", "Diwali lunch for staff", "996331", "Staff Welfare", False, (4000, 9000)),
    "Pest Shield Services": ("29", "Pest control for godown", "998531", "Repairs & Maintenance", True, (1500, 3000)),
}
HARD_GOODS = [{"name": "Inverter Battery 150Ah", "hsn": "85072000", "unit": "Nos", "gst": 18, "cost_rate": [9500, 12500], "qty": [2, 10]},
              {"name": "Wireless Door Bell", "hsn": "85311090", "unit": "Nos", "gst": 18, "cost_rate": [350, 600], "qty": [10, 50]},
              {"name": "Rechargeable Emergency Light", "hsn": "85131090", "unit": "Nos", "gst": 18, "cost_rate": [450, 800], "qty": [10, 40]},
              {"name": "PVC Conduit Pipe 25mm 3m", "hsn": "39172390", "unit": "Nos", "gst": 18, "cost_rate": [60, 95], "qty": [50, 300]}]
HARD_GOODS_VENDORS = {"Tirumala Power Systems": "36", "Vasavi Lighting House": "29", "Deccan Cables & Conduits": "29"}
HARD_CUSTOMERS = {"Nandi Krishna Enterprises": "29", "Kaveri Electro Traders": "29", "Sree Durga Constructions": "29", "Coastal Builders & Developers": "32"}


def initials(name):                                           # "Nandi Krishna Enterprises" -> "N K ENTERPRISES"
    w = name.upper().replace("&", "AND").split()
    return " ".join(x[0] for x in w[:-1]) + " " + w[-1]


def make_hard_set(cfg, biz, groups, rng):
    fy = date.fromisoformat(cfg["business"]["fy_start"])
    day = lambda: fy + timedelta(days=rng.randint(0, 364))
    used = set()
    vend = {n: msb.make_party(rng, "vendor", s, used, name=n) for n, (s, *_r) in HARD_VENDORS.items()}
    vend.update({n: msb.make_party(rng, "vendor", s, used, name=n) for n, s in HARD_GOODS_VENDORS.items()})
    cust = {n: msb.make_party(rng, "customer", s, used, name=n) for n, s in HARD_CUSTOMERS.items()}
    recs, k = [], 0

    def rec(src, cat, d, text, fields, lab):
        nonlocal k
        k += 1
        r = {"id": f"X-{k:04d}", "source": src, "category": cat, "date": d.isoformat(), "split": "hard", "text": text, "fields": fields}
        rows = build_entry(r, lab)
        grp = lambda a: groups.get(a) or ("Trade Receivables" if a in cust else "Trade Payables")
        r["gold"] = money_rows([(a, grp(a), dr, cr) for a, dr, cr in rows])
        recs.append(r)

    for n, (_s, item, hsn, acc, itc, rate) in HARD_VENDORS.items():          # expense / asset bills in new words
        for _ in range(2 if acc not in ("Computers", "Furniture & Fixtures") else 1):
            v = vend[n]
            line = msb.make_line(rng, {"name": item, "hsn": hsn, "unit": "Job", "gst": 18 if itc or acc != "Staff Welfare" else 5,
                                       "rate": list(rate), "qty": [1, 1]}, "rate", v["state_code"] == "29", acc, itc)
            inv = msb.assemble("", "purchase", f"{v['prefix']}{rng.randint(100, 999)}", day(), v, biz, [line], "T1", "hard")
            text, fields = invoice_view(inv)
            rec("invoice", "purchase_expense_blocked_itc" if not itc else ("purchase_fixed_asset" if acc in ("Computers", "Furniture & Fixtures") else "purchase_expense"),
                inv["date"], text, fields, {"account": acc, "itc": itc, "cash": None})
    for n in HARD_GOODS_VENDORS:                                               # new goods for resale from new suppliers
        for _ in range(3):
            v = vend[n]
            lines = [msb.make_line(rng, it, "cost_rate", v["state_code"] == "29", "Purchases", True) for it in rng.sample(HARD_GOODS, rng.randint(1, 3))]
            inv = msb.assemble("", "purchase", f"{v['prefix']}{rng.randint(100, 999)}", day(), v, biz, lines, "T1", "hard")
            text, fields = invoice_view(inv)
            rec("invoice", "purchase_goods", inv["date"], text, fields, {"account": "Purchases", "itc": True, "cash": None})
    for n, c in cust.items():                                                  # sales to new customers
        for _ in range(2):
            lines = [msb.make_line(rng, it, "sale_rate", c["state_code"] == "29", "Sales", True) for it in rng.sample(cfg["sales_items"], rng.randint(1, 3))]
            inv = msb.assemble("", "sales", f"SLE/25-26/{rng.randint(61, 99)}", day(), biz, c, lines, "T1", "hard")
            text, fields = invoice_view(inv)
            rec("invoice", "sales_invoice_credit", inv["date"], text, fields, {"account": "Sales", "itc": None, "cash": False})

    bal = [m(250000)]

    def bank(narr, amt, out, acc, cat):
        bal[0] += -amt if out else amt
        d = day()
        f = {"narration": narr, "ref": "", "withdrawal": f"{amt if out else ZERO:.2f}", "deposit": f"{ZERO if out else amt:.2f}", "balance": f"{bal[0]:.2f}"}
        text = (f"Bank statement line, {BANK} of Sri Lakshmi Electricals\nDate {d.isoformat()}\nNarration: {narr}\n"
                f"{'Withdrawal (money out)' if out else 'Deposit (money in)'}: {amt:.2f}\nBalance: {bal[0]:.2f}")
        rec("bank_statement", cat, d, text, f, {"account": acc, "itc": None, "cash": None})

    R = lambda lo, hi: m(rng.uniform(lo, hi))
    for n in cust:                                                             # receipts: full names, initials, cut-offs
        for style in ("full", "initials", "cms"):
            nm = {"full": short(n, 24), "initials": initials(n), "cms": short(n, 10)}[style]
            narr = {"full": f"NEFT-CR/UBIN0531{rng.randint(100, 999)}/{nm}/PYMT", "initials": f"BY TRANSFER-RTGS-M/S {nm}",
                    "cms": f"CMS/COLLN/{nm}/{rng.randint(10**5, 10**6 - 1)}"}[style]
            bank(narr, R(15000, 160000), False, n, "bank_customer_receipt")
    for n in list(HARD_GOODS_VENDORS) + ["Shree Bhagya Estates", "Colour Craft Signages", "Hegde & Kamath LLP", "Volt Care Services"]:
        for style in ("full", "initials"):
            nm = short(n, 22) if style == "full" else initials(n)
            bank(f"{'NEFT DR' if style == 'full' else 'IB FUNDS TRF'}/{rng.choice(IFSC)}/{nm}", R(3000, 90000), True, n, "bank_supplier_payment")
    messy = [("IMPS-P2A-RAVI KUMAR-NOV PAY", "Salaries", "bank_salary", (16000, 21000), True),
             ("WAGES OCT MANJUNATH S", "Salaries", "bank_salary", (14000, 15000), True),
             ("BBPS-ELEC BILL-RR NO 4521", "Electricity Charges", "bank_electricity", (1800, 4200), True),
             ("ACH D- NEW INDIA ASSURANCE-PREM", "Insurance", "bank_insurance", (6000, 9000), True),
             ("INB GSTN PAYMENT 29FTRPR1424S2ZH", "GST Cash Ledger", "bank_gst_payment", (4000, 16000), True),
             ("CREDIT INTEREST CAPITALISED", "Interest Income", "bank_interest_received", (500, 2500), False),
             ("CHQ WDL SELF 000215", "Cash", "bank_cash_withdrawal", (5000, 20000), True),
             ("BY CASH-MG ROAD BRANCH", "Cash", "bank_cash_deposit", (15000, 60000), False),
             ("UPI/LAKSHMI NARAYAN/HOUSEHOLD EXP", "Drawings", "bank_drawings", (8000, 25000), True),
             ("POS 512345XXXXXX1234 SAPNA BOOK HOUSE", "Printing & Stationery", "bank_stationery", (400, 2500), True),
             ("SERVICE CHARGE - IMPS", "Bank Charges", "bank_charges", (5, 25), True),
             ("IGST ON SERV CHG", "Input IGST", "bank_gst_on_charges", (1, 5), True),
             ("EMI INT TL95278241", "Interest on Loan", "bank_loan_interest", (3500, 4400), True),
             ("EMI PRIN TL95278241", "HDFC Term Loan", "bank_loan_repayment", (9000, 9000), True),
             ("TRF FROM LAKSHMI NARAYAN SB A/C-ADDL CAPITAL", "Capital", "bank_capital", (50000, 100000), False)]
    for narr, acc, cat, (lo, hi), out in messy:
        for _ in range(3):
            bank(narr, R(lo, hi), out, acc, cat)
    vouchers = [("Porter to load fans into tempo", "Carriage Outward", (100, 400)), ("Tempo hire for supply to customer", "Carriage Outward", (400, 1200)),
                ("Speed post - reply to GST notice", "Postage & Courier", (40, 120)), ("Xerox and spiral binding of invoices", "Printing & Stationery", (60, 400)),
                ("Ola cab to bank for deposit", "Travelling Expenses", (150, 450)), ("Bus ticket to Hubballi for dealer meet", "Travelling Expenses", (500, 1400))]
    for text, acc, (lo, hi) in vouchers:
        for _ in range(3):
            amt, d = m(rng.randint(lo, hi)), day()
            rec("cash_voucher", "cash_expense", d, f"Petty cash voucher PCV/25-26/H{k + 1:03d}\nDate {d.isoformat()}\nPaid in cash: {text}\nAmount: {amt:.2f}",
                {"particulars": text, "amount": f"{amt:.2f}"}, {"account": acc, "itc": None, "cash": None})
    rng.shuffle(recs)
    for r in recs:
        dr, cr = sum(Decimal(x[2]) for x in r["gold"]), sum(Decimal(x[3]) for x in r["gold"])
        assert dr == cr and dr > 0, r["id"]
    return recs, list(vend.values()) + list(cust.values())


def build_data():
    cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
    out = PROJECT / "data" / "synthetic" / cfg["business"]["slug"] / "s2"
    groups = {a["name"]: a["group"] for a in cfg["accounts"]}
    groups.update({a: g for a, g, _ in EXTRA_ACCOUNTS})
    biz, parties, invoices, journals = msb.generate(cfg)              # exactly the Stage 1 invoices
    rng = random.Random(cfg["seed"] + 202)
    cur = list(journals)
    # check: these are the same invoices as the Stage 1 answer key
    key = PROJECT / "data" / "synthetic" / cfg["business"]["slug"] / "answer_key" / "invoice_headers.csv"
    if key.exists():
        with open(key, encoding="utf-8-sig") as f:
            old = {r["doc_id"]: r["total"] for r in csv.DictReader(f)}
        assert all(old.get(i["doc_id"]) == str(i["total"]) for i, _ in cur), "Stage 1 invoices changed - stop"
    fy = date.fromisoformat(cfg["business"]["fy_start"])
    notes = make_returns(cur, biz, groups, rng, "25-26")
    bank = make_bank_lines(cur, notes, fy, groups, rng, opening=m(185000))
    cash = make_cash_vouchers(fy, groups, rng, "25-26")
    this_year = transactions_for_year(cur, notes, bank, cash, random.Random(cfg["seed"] + 303), "this")
    hrng = random.Random(cfg["seed"] + 404)
    hist_inv = make_history_invoices(cfg, biz, parties, hrng)
    hist_notes = make_returns(hist_inv, biz, groups, hrng, "24-25")
    hist_bank = make_bank_lines(hist_inv, hist_notes, date(2024, 4, 1), groups, hrng, opening=m(120000))
    hist_cash = make_cash_vouchers(date(2024, 4, 1), groups, hrng, "24-25")
    history = transactions_for_year(hist_inv, hist_notes, hist_bank, hist_cash, hrng, "history")

    hard, new_parties = make_hard_set(cfg, biz, groups, random.Random(cfg["seed"] + 505))
    parties = parties + new_parties                                  # new ledgers opened this year

    out.mkdir(parents=True, exist_ok=True)
    for name, recs in (("transactions.jsonl", this_year), ("history.jsonl", history), ("transactions_hard.jsonl", hard)):
        with open(out / name, "w", encoding="utf-8") as f:
            for r in recs:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
    with open(out / "journal_gold.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["id", "split", "source", "category", "date", "line_no", "account", "account_group", "debit", "credit"])
        for r in this_year:
            for n, (a, g, dr, cr) in enumerate(r["gold"], 1):
                w.writerow([r["id"], r["split"], r["source"], r["category"], r["date"], n, a, g, dr if dr != "0.00" else "", cr if cr != "0.00" else ""])
    coa = [[a["name"], a["group"], a["statement"]] for a in cfg["accounts"]] + [list(x) for x in EXTRA_ACCOUNTS]
    coa += [[p["name"], "Trade Receivables" if p["role"] == "customer" else "Trade Payables", "BS"] for p in parties if p["role"] in ("customer", "vendor")]
    with open(out / "chart_of_accounts.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["account", "group", "statement"])
        w.writerows(coa)
    render_statements(bank, out / "bank_statements", biz, m(185000))

    used = {x[0] for r in this_year + history + hard for x in r["gold"]}
    missing = used - {c[0] for c in coa}
    assert not missing, f"accounts in the answer key but not in the chart: {missing}"
    print(f"S2 data -> {out}")
    print(f"  this year (FY 2025-26): {len(this_year)} transactions  "
          f"({sum(r['split'] == 'dev' for r in this_year)} practice, {sum(r['split'] == 'test' for r in this_year)} exam)")
    print(f"  hard exam set: {len(hard)} transactions (new parties, new wording, messy bank lines)  "
          + ", ".join(f"{k} {v}" for k, v in Counter(r["source"] for r in hard).most_common()))
    print(f"  last year (FY 2024-25): {len(history)} transactions (history, for learning only)")
    print(f"  chart of accounts: {len(coa)} ledgers")
    print("  by source:  " + ", ".join(f"{k} {v}" for k, v in Counter(r["source"] for r in this_year).most_common()))
    print("  by category:")
    for k, v in sorted(Counter(r["category"] for r in this_year).items()):
        print(f"    {k:30s} {v}")
    print("  every answer-key entry balances (Dr = Cr)")


# =====================================================================================
# 2. THE TASK: WHAT A METHOD DECIDES, AND THE SHARED ENTRY BUILDER
#    A method makes the accounting DECISIONS: which account, which party, GST credit allowed or blocked,
#    cash or credit. One shared piece of code then writes the entry (amounts, GST lines, round off), so every
#    method is judged on its decisions and every entry balances. (Rule of the project: AI reads and decides,
#    code does the arithmetic.)
# =====================================================================================
S2DIR = PROJECT / "data" / "synthetic" / "sri_lakshmi_electricals" / "s2"
RES = PROJECT / "results" / "classification"
RAG_PY = PROJECT / ".venv-rag" / "Scripts" / "python.exe"


def load_eval():
    """Everything that is scored: this year's transactions (practice + exam) and the hard exam set."""
    return load("transactions.jsonl") + (load("transactions_hard.jsonl") if (S2DIR / "transactions_hard.jsonl").exists() else [])


def load(name):
    with open(S2DIR / name, encoding="utf-8") as f:
        return [json.loads(l) for l in f]


def chart():
    with open(S2DIR / "chart_of_accounts.csv", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def label_of(r):
    """The decision hidden in an answer-key entry: {account, itc, cash}."""
    g = [(a, Decimal(dr), Decimal(cr)) for a, _, dr, cr in r["gold"]]
    src, f = r["source"], r["fields"]
    if src == "invoice" and f["doc_type"] == "sales":
        return {"account": "Sales", "cash": g[0][0] == "Cash", "itc": None}
    if src == "invoice":
        acc = next(a for a, dr, _ in g if dr and not a.startswith("Input") and a != "Round Off")
        return {"account": acc, "itc": any(a.startswith("Input") for a, _, _ in g), "cash": None}
    if src == "credit_note":
        party = next(a for a, _, cr in g if cr and a != "Round Off")
        return {"account": "Sales Returns", "cash": party == "Cash", "itc": None}
    if src == "debit_note":
        return {"account": "Purchase Returns", "itc": None, "cash": None}
    if src == "bank_statement":
        return {"account": next(a for a, _, _ in g if a != BANK), "itc": None, "cash": None}
    return {"account": next(a for a, dr, _ in g if dr), "itc": None, "cash": None}      # cash voucher


def build_entry(r, lab):
    """Write the journal entry from a method's decisions. Returns [(account, dr, cr)]."""
    f, src, acc = r["fields"], r["source"], lab.get("account") or "?"
    D = lambda k: Decimal(f[k])
    rows = []
    if src in ("invoice", "credit_note", "debit_note"):
        taxable, total = D("taxable"), D("total")
        taxes = [(t, D(t)) for t in ("cgst", "sgst", "igst") if D(t)]
        kind = f["doc_type"]
        if kind == "sales":
            party = "Cash" if lab.get("cash") else f["buyer"]
            rows = [(party, total, ZERO), (acc, ZERO, taxable)] + [(f"Output {t.upper()}", ZERO, v) for t, v in taxes]
        elif kind == "purchase":
            if lab.get("itc") is False:
                rows = [(acc, taxable + sum(v for _, v in taxes), ZERO)]
            else:
                rows = [(acc, taxable, ZERO)] + [(f"Input {t.upper()}", v, ZERO) for t, v in taxes]
            rows.append((f["seller"], ZERO, total))
        elif kind == "credit_note":
            party = "Cash" if lab.get("cash") else f["buyer"]
            rows = [(acc, taxable, ZERO)] + [(f"Output {t.upper()}", v, ZERO) for t, v in taxes] + [(party, ZERO, total)]
        else:
            rows = [(f["seller"], total, ZERO), (acc, ZERO, taxable)] + [(f"Input {t.upper()}", ZERO, v) for t, v in taxes]
        diff = sum(x[1] for x in rows) - sum(x[2] for x in rows)
        if diff:
            rows.append(("Round Off", ZERO, diff) if diff > 0 else ("Round Off", -diff, ZERO))
    elif src == "bank_statement":
        if D("deposit"):
            rows = [(BANK, D("deposit"), ZERO), (acc, ZERO, D("deposit"))]
        else:
            rows = [(acc, D("withdrawal"), ZERO), (BANK, ZERO, D("withdrawal"))]
    else:
        rows = [(acc, D("amount"), ZERO), ("Cash", ZERO, D("amount"))]
    return rows


def same_entry(a, b):
    key = lambda rows: sorted((x[0], "Dr" if Decimal(x[1]) else "Cr", Decimal(x[1]) or Decimal(x[2])) for x in rows)
    return key(a) == key([(x[0], x[2], x[3]) for x in b]) if b and len(b[0]) == 4 else key(a) == key(b)


def oracle_check():
    """The builder, given the CORRECT decisions, must rebuild every answer-key entry exactly."""
    bad = [r["id"] for r in load_eval() + load("history.jsonl") if not same_entry(build_entry(r, label_of(r)), r["gold"])]
    assert not bad, f"builder does not match the answer key for {len(bad)} entries, e.g. {bad[:5]}"
    print("  entry builder check: every answer-key entry rebuilt exactly from its decisions")


def target(lab):
    """One string per decision, for the learning methods."""
    return f"{lab['account']}|itc={lab['itc']}|cash={lab['cash']}"


def untarget(s):
    a, i, c = s.split("|")
    v = lambda x: None if x.endswith("None") else x.endswith("True")
    return {"account": a, "itc": v(i), "cash": v(c)}


# =====================================================================================
# 3. THE METHODS (each writes results/classification/runs/<method>.json)
# =====================================================================================
def save_run(name, preds, secs, meta):
    (RES / "runs").mkdir(parents=True, exist_ok=True)
    (RES / "runs" / f"{name}.json").write_text(json.dumps({"method": name, **meta, "seconds": secs, "preds": preds}, ensure_ascii=False), encoding="utf-8")
    print(f"[{name}] done in {secs:.1f} s")


# ---- 3a. Rules written by an accountant (the baseline every other method must beat)
KEYWORDS = [(r"\brent\b", "Rent"), (r"internet|broadband|telephone|mobile", "Telephone & Internet"),
            (r"printing|pamphlet|advertis|banner", "Advertisement"), (r"repair|maintenance|servic", "Repairs & Maintenance"),
            (r"accounting|audit|tax filing|professional|consult", "Professional Fees"), (r"laptop|computer|printer|desktop", "Computers"),
            (r"table|chair|furniture|almirah|rack", "Furniture & Fixtures"), (r"tea|snack|food|meal|cater", "Staff Welfare")]
BLOCKED = r"tea|snack|food|meal|cater"                         # GST credit blocked on food (s.17(5) CGST Act)
BANK_RULES = [(r"CGST ON", "Input CGST"), (r"SGST ON", "Input SGST"), (r"IGST ON", "Input IGST"), (r"CHRG|CHGS|CHARGES", "Bank Charges"),
              (r"LN INT|LOAN INT", "Interest on Loan"), (r"LN PRIN|LOAN REPAY|LOAN DISB", "HDFC Term Loan"), (r"GST PMT|CPIN", "GST Cash Ledger"),
              (r"CASH DEP", "Cash"), (r"\bATW|\bATM", "Cash"), (r"INT\.?CR|INT CR|INTEREST", "Interest Income"),
              (r"BESCOM|ELECTRICITY|POWER BILL", "Electricity Charges"), (r"-SAL |SALARY", "Salaries"), (r"LOMBARD|INSURANCE|POLICY", "Insurance"),
              (r"CAPITAL", "Capital"), (r"/SELF|-SELF", "Drawings")]
VOUCHER_RULES = [(r"deliver|carriage|freight|auto charges|transport", "Carriage Outward"), (r"courier|postage|post", "Postage & Courier"),
                 (r"stationery|paper|bill book|pen", "Printing & Stationery"), (r"travel|fare|bus|train|taxi", "Travelling Expenses")]


def method_rules():
    t0 = time.perf_counter()
    parties = [c["account"] for c in chart() if c["group"] in ("Trade Receivables", "Trade Payables")]
    preds = {}
    for r in load_eval():
        f, src = r["fields"], r["source"]
        lab = {"account": None, "itc": None, "cash": None}
        if src == "invoice" and f["doc_type"] == "sales":
            lab.update(account="Sales", cash=not f["buyer_gstin"])
        elif src == "invoice":
            desc = " ".join(l["description"] for l in f["lines"]).lower()
            lab["account"] = next((a for p, a in KEYWORDS if re.search(p, desc)), "Purchases")
            lab["itc"] = not re.search(BLOCKED, desc)
        elif src == "credit_note":
            lab.update(account="Sales Returns", cash=not f["buyer_gstin"])
        elif src == "debit_note":
            lab["account"] = "Purchase Returns"
        elif src == "bank_statement":
            n = f["narration"].upper()
            lab["account"] = next((a for p, a in BANK_RULES if re.search(p, n)), None)
            if not lab["account"]:                                  # a customer or supplier: match the (cut-off) name
                hits = [(len(p), p) for p in parties if short(p, 12) in n]
                lab["account"] = max(hits)[1] if hits else "Suspense"
        else:
            lab["account"] = next((a for p, a in VOUCHER_RULES if re.search(p, f["particulars"].lower())), "Suspense")
        preds[r["id"]] = lab
    save_run("rules", preds, time.perf_counter() - t0, {"family": "rules", "name": "Accountant's rules", "learns_from": "none"})


# ---- 3b. Machine learning from last year's books (TF-IDF + logistic regression)
def method_tfidf():
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline, make_union
    t0 = time.perf_counter()
    hist, cur = load("history.jsonl"), load_eval()
    X = [h["text"] for h in hist]
    y = [target(label_of(h)) for h in hist]
    model = make_pipeline(make_union(TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5), sublinear_tf=True),
                                     TfidfVectorizer(analyzer="word", ngram_range=(1, 2), sublinear_tf=True)),
                          LogisticRegression(max_iter=3000, C=20))
    model.fit(X, y)
    pred = model.predict([r["text"] for r in cur])
    save_run("tfidf_lr", {r["id"]: untarget(p) for r, p in zip(cur, pred)}, time.perf_counter() - t0,
             {"family": "machine learning", "name": "TF-IDF + logistic regression", "learns_from": "last year's books (410 entries)"})


# ---- 3c. Meaning search: copy the decision of the most similar entry in last year's books
EMBEDDERS = {"knn_bge_small": ("BAAI/bge-small-en-v1.5", "", "", "BGE small"),
             "knn_e5_base": ("intfloat/e5-base-v2", "query: ", "passage: ", "E5 base")}


def method_knn(key):
    import numpy as np
    import torch
    from sentence_transformers import SentenceTransformer
    torch.set_num_threads(12)
    hf, qp, pp, nm = EMBEDDERS[key]
    t0 = time.perf_counter()
    hist, cur = load("history.jsonl"), load_eval()
    model = SentenceTransformer(hf, device="cpu")
    H = model.encode([pp + h["text"] for h in hist], normalize_embeddings=True, batch_size=32)
    C = model.encode([qp + r["text"] for r in cur], normalize_embeddings=True, batch_size=32)
    best = (C @ H.T).argmax(axis=1)
    save_run(key, {r["id"]: label_of(hist[int(b)]) for r, b in zip(cur, best)}, time.perf_counter() - t0,
             {"family": "meaning search", "name": f"Nearest past entry ({nm})", "learns_from": "last year's books (410 entries)"})


# ---- 3d. AI language models on this laptop (Ollama), three ways of asking
#      zero    : chart of accounts + the document
#      fewshot : + the 5 most similar entries from last year's books, with their decisions
#      rules   : + those examples + the 3 most relevant ICAI rule-book passages (the S3 winner's model, E5 base)
OLLAMA = "http://127.0.0.1:11434"
LLM_MODELS = {"qwen2.5:3b": "Qwen 2.5 3B", "llama3.2:3b": "Llama 3.2 3B", "gemma2:2b": "Gemma 2 2B", "phi3.5": "Phi 3.5 (3.8B)",
              "qwen2.5:7b": "Qwen 2.5 7B", "llama3.1:8b": "Llama 3.1 8B"}
VARIANTS = {"zero": "zero-shot", "fewshot": "with 5 past examples", "rules": "with past examples + ICAI rule book"}
slug = lambda model: model.replace(":", "_").replace(".", "")


def system_prompt():
    accts = "\n".join(f"- {c['account']}  ({c['group']})" for c in chart())
    return f"""You are an experienced Indian accountant writing the books of Sri Lakshmi Electricals, a sole proprietor
electrical goods shop in Bengaluru, Karnataka (GSTIN state 29). It buys electrical goods for resale and sells them.

For the document you are given, make the accounting decision. Answer ONLY with JSON:
{{"account": "<one ledger name copied exactly from the chart below>", "itc": true | false | null, "cash": true | false | null}}

What "account" means:
- Sales invoice issued by us: the revenue account. Credit note issued by us: the sales returns account.
- Purchase invoice received by us: the account to DEBIT for what was bought: Purchases for goods bought for resale,
  otherwise the expense account, or the fixed asset account for things kept for use in the business.
- Debit note issued by us to a supplier: the purchase returns account.
- Bank statement line: the OTHER account of the entry (never the bank account itself): the customer or supplier
  ledger, an expense, an income, the loan, capital, drawings, cash, or a GST ledger.
- Petty cash voucher: the expense account paid in cash.
"itc": only for purchase invoices: true if GST input tax credit can be claimed, false if it is blocked
(section 17(5) CGST Act, for example food and beverages for staff); otherwise null.
"cash": only for sales invoices and credit notes: true if the buyer is an unregistered walk-in customer paying cash
(no GSTIN), false if it is a credit sale to a registered customer; otherwise null.

Chart of accounts (ledger name, Schedule III group):
{accts}"""


def ollama_chat(model, system, user):
    import urllib.request
    body = json.dumps({"model": model, "stream": False, "format": "json", "keep_alive": "30m",
                       "options": {"temperature": 0, "seed": 42, "num_ctx": 8192},
                       "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}).encode()
    req = urllib.request.Request(f"{OLLAMA}/api/chat", data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=900) as resp:
        return json.loads(resp.read())["message"]["content"]


def parse_answer(raw, names):
    """Read the model's JSON; the account must be a real ledger (exact, or the same ignoring case and spaces)."""
    try:
        d = json.loads(raw)
    except Exception:
        mt = re.search(r"\{.*\}", raw or "", re.S)
        try:
            d = json.loads(mt.group(0)) if mt else {}
        except Exception:
            d = {}
    acc = str(d.get("account") or "").strip()
    norm = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())
    acc = acc if acc in names else next((n for n in names if norm(n) == norm(acc)), acc)
    b = lambda v: v if isinstance(v, bool) else (None if v in (None, "null", "") else str(v).lower() == "true")
    return {"account": acc, "itc": b(d.get("itc")), "cash": b(d.get("cash")), "valid": acc in names}


def neighbours(cur, hist, k=5):
    import numpy as np
    from sentence_transformers import SentenceTransformer
    mdl = SentenceTransformer("BAAI/bge-small-en-v1.5", device="cpu")
    H = mdl.encode([h["text"] for h in hist], normalize_embeddings=True, batch_size=32)
    C = mdl.encode([r["text"] for r in cur], normalize_embeddings=True, batch_size=32)
    return {r["id"]: [hist[int(j)] for j in np.argsort(-(C[i] @ H.T))[:k]] for i, r in enumerate(cur)}


def rule_passages(cur, k=3):
    """Top ICAI passages for each document from the whole library (S3: E5 base on structure chunks)."""
    import numpy as np
    import icai_retrieval as ir
    chunks = ir.load_chunks_cached("structure")
    E, ids = ir.load_emb("e5-base", "structure", "full")
    mdl = ir.load_model("e5-base")
    Q = mdl.encode([ir.MODELS["e5-base"][1] + r["text"][:600] for r in cur], normalize_embeddings=True, batch_size=16)
    out = {}
    for i, r in enumerate(cur):
        top = np.argsort(-(E @ Q[i]))[:k]
        out[r["id"]] = [chunks[int(ids[j])]["text"][:700] for j in top]
    return out


def method_llm(model, variant, only_ids=None):
    name = f"llm_{variant}__{slug(model)}"
    cur = [r for r in load_eval() if not only_ids or r["id"] in only_ids]
    names = [c["account"] for c in chart()]
    system = system_prompt()
    ex = neighbours(cur, load("history.jsonl")) if variant in ("fewshot", "rules") else {}
    rules = rule_passages(cur) if variant == "rules" else {}
    part = RES / "runs" / f"{name}.partial.jsonl"
    part.parent.mkdir(parents=True, exist_ok=True)
    done = {}
    if part.exists():
        for line in open(part, encoding="utf-8"):
            try:
                x = json.loads(line)
                done[x["id"]] = x
            except Exception:
                pass
    todo = [r for r in cur if r["id"] not in done]
    print(f"[{name}] {len(done)} done, {len(todo)} to go", flush=True)
    t0 = time.perf_counter()
    with open(part, "a", encoding="utf-8") as fh:
        for n, r in enumerate(todo, 1):
            user = ""
            if rules.get(r["id"]):
                user += "Relevant passages from the ICAI study material:\n" + "\n---\n".join(rules[r["id"]]) + "\n\n"
            if ex.get(r["id"]):
                user += "Similar entries from last year's books and the decision taken:\n" + "\n\n".join(
                    f"{h['text']}\nDecision: {json.dumps(label_of(h))}" for h in ex[r["id"]]) + "\n\n"
            user += f"Document:\n{r['text']}\n\nDecision (JSON only):"
            s = time.perf_counter()
            try:
                raw = ollama_chat(model, system, user)
            except Exception as err:
                raw = f"ERROR {type(err).__name__}: {err}"
            x = {"id": r["id"], "raw": raw[:500], "seconds": round(time.perf_counter() - s, 2), **parse_answer(raw, names)}
            fh.write(json.dumps(x, ensure_ascii=False) + "\n")
            fh.flush()
            done[r["id"]] = x
            if n % 20 == 0 or n == len(todo):
                el = time.perf_counter() - t0
                print(f"  [{name}] {len(done)}/{len(cur)}  ({el / n:.1f} s each, about {el / n * (len(todo) - n) / 60:.0f} min left)", flush=True)
    preds = {i: {"account": x["account"], "itc": x["itc"], "cash": x["cash"]} for i, x in done.items()}
    secs = sum(x["seconds"] for x in done.values())
    save_run(name, preds, secs, {"family": "AI model (laptop)", "name": f"{LLM_MODELS[model]} · {VARIANTS[variant]}", "model": model,
                                 "variant": variant, "learns_from": {"zero": "nothing (chart of accounts only)", "fewshot": "5 similar past entries",
                                 "rules": "5 similar past entries + ICAI rule book"}[variant],
                                 "invalid_answers": sum(not x["valid"] for x in done.values()), "sec_per_doc": secs / max(1, len(done)),
                                 "covers": "all" if not only_ids else "exam+hard"})


# =====================================================================================
# 4. SCORING
#    Entry correct  the whole entry equals the answer key (every account, side and amount)  <- primary
#    Account right  the main account / counter-account is right                               <- primary
#    GST credit and cash/credit decisions right; results per document type
#    McNemar exact test on "entry correct", best method against every other
# =====================================================================================
def mcnemar(b, c):
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    from math import comb
    return min(1.0, 2 * sum(comb(n, i) for i in range(k + 1)) / 2 ** n)


def score_run(run, recs):
    out = {}
    for r in recs:
        p = run["preds"].get(r["id"]) or {"account": None, "itc": None, "cash": None}
        g = label_of(r)
        entry = build_entry(r, p)
        out[r["id"]] = {"entry_ok": same_entry(entry, r["gold"]), "account_ok": p.get("account") == g["account"],
                        "itc_ok": None if g["itc"] is None else (p.get("itc") is not False) == g["itc"],   # blank = allowed, as in the builder
                        "cash_ok": None if g["cash"] is None else bool(p.get("cash")) == g["cash"],
                        "pred_account": p.get("account"), "gold_account": g["account"]}
    return out


def summarise(scored, recs, split):
    ids = [r["id"] for r in recs if split == "all" or r["split"] == split]
    mean = lambda k: sum(scored[i][k] for i in ids if scored[i][k] is not None) / max(1, sum(scored[i][k] is not None for i in ids))
    by = defaultdict(list)
    for r in recs:
        if r["id"] in ids:
            by[r["source"]].append(scored[r["id"]]["entry_ok"])
    return {"n": len(ids), "entry": mean("entry_ok"), "account": mean("account_ok"), "itc": mean("itc_ok"), "cash": mean("cash_ok"),
            "by_source": {k: sum(v) / len(v) for k, v in by.items()}}


def score_all(show=True):
    recs = load_eval()
    runs = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted((RES / "runs").glob("*.json"))}
    scored = {k: score_run(v, recs) for k, v in runs.items()}
    summ = {k: {s: summarise(scored[k], recs, s) for s in ("test", "dev", "hard")} for k in runs}
    if show:
        print(f"\n{'method':22s} {'entry exam':>10s} {'entry HARD':>10s} {'account':>8s} {'GST cr.':>8s} {'cash/cr':>8s}   hard set by source")
        for k in sorted(summ, key=lambda k: -summ[k]["test"]["entry"]):
            s, h = summ[k]["test"], summ[k]["hard"]
            print(f"{k:22s} {s['entry']:10.1%} {h['entry']:10.1%} {s['account']:8.1%} {s['itc']:8.1%} {s['cash']:8.1%}   " +
                  "  ".join(f"{a} {v:.0%}" for a, v in h["by_source"].items()))
    return recs, runs, scored, summ


# =====================================================================================
# 5. DASHBOARD (reports/classification_dashboard.html, also opened from reports/index.html)
# =====================================================================================
REPORT = PROJECT / "reports" / "classification_dashboard.html"
SPLITS = {"test": "Exam set", "hard": "Hard exam set", "dev": "Practice set"}


def holm(ps):
    order = sorted(range(len(ps)), key=lambda i: ps[i])
    out, run = [0.0] * len(ps), 0.0
    for rank, i in enumerate(order):
        run = max(run, min(1.0, ps[i] * (len(ps) - rank)))
        out[i] = run
    return out


def dashboard_payload():
    recs, runs, scored, summ = score_all(show=False)
    cat_names = sorted({r["category"] for r in recs})
    methods = []
    for k, run in runs.items():
        by_cat = {}
        for s in SPLITS:
            ids = defaultdict(list)
            for r in recs:
                if r["split"] == s and r["id"] in run["preds"]:
                    ids[r["category"]].append(scored[k][r["id"]]["entry_ok"])
            by_cat[s] = {c: [sum(v), len(v)] for c, v in ids.items()}
        methods.append({"key": k, "name": run.get("name", k), "family": run.get("family", ""), "learns_from": run.get("learns_from", ""),
                        "variant": run.get("variant"), "model": run.get("model"), "covers": run.get("covers", "all"),
                        "sec_per_doc": run.get("sec_per_doc", run["seconds"] / max(1, len(run["preds"]))),
                        "invalid": run.get("invalid_answers", 0), "summ": summ[k], "by_cat": by_cat})
    methods.sort(key=lambda x: -x["summ"]["test"]["entry"])
    best = methods[0]["key"] if methods else None
    tests = {}
    for s in ("test", "hard"):
        ids = [r["id"] for r in recs if r["split"] == s]
        rows = []
        for mt in methods[1:]:
            a = [scored[best][i]["entry_ok"] for i in ids]
            b = [scored[mt["key"]][i]["entry_ok"] for i in ids]
            ob, oo = sum(x and not y for x, y in zip(a, b)), sum(y and not x for x, y in zip(a, b))
            rows.append({"other": mt["key"], "both": sum(x and y for x, y in zip(a, b)), "only_best": ob, "only_other": oo,
                         "neither": sum(not x and not y for x, y in zip(a, b)), "p": mcnemar(ob, oo)})
        for t, adj in zip(rows, holm([t["p"] for t in rows])):
            t["p_holm"] = adj
        tests[s] = rows
    conf = defaultdict(Counter)
    for mt in methods:
        for r in recs:
            sc = scored[mt["key"]][r["id"]]
            if r["split"] != "dev" and r["id"] in runs[mt["key"]]["preds"] and not sc["account_ok"]:
                conf[mt["key"]][(sc["gold_account"], sc["pred_account"] or "(no answer)")] += 1
    res = {mt["key"]: [[(1 if scored[mt["key"]][r["id"]]["entry_ok"] else 0) if r["id"] in runs[mt["key"]]["preds"] else -1,
                        (runs[mt["key"]]["preds"].get(r["id"]) or {}).get("account")] for r in recs] for mt in methods}
    decisions = {mt["key"]: [runs[mt["key"]]["preds"].get(r["id"]) for r in recs] for mt in methods}
    fmt = lambda rows: [[a, f"{Decimal(dr):.2f}", f"{Decimal(cr):.2f}"] for a, dr, cr in rows]
    built = {mt["key"]: [fmt(build_entry(r, d)) if d else None for r, d in zip(recs, decisions[mt["key"]])] for mt in methods}
    return {"generated": datetime.now().strftime("%d %b %Y, %H:%M"), "best": best, "methods": methods, "tests": tests,
            "counts": {s: sum(r["split"] == s for r in recs) for s in SPLITS} | {"history": len(load("history.jsonl"))},
            "ledgers": len(chart()), "categories": cat_names,
            "recs": [{"id": r["id"], "split": r["split"], "source": r["source"], "category": r["category"], "text": r["text"],
                      "gold_account": label_of(r)["account"], "gold": [[a, dr, cr] for a, _, dr, cr in r["gold"]]} for r in recs],
            "res": res, "decisions": decisions, "built": built,
            "confusions": {k: [[g, p, n] for (g, p), n in v.most_common(12)] for k, v in conf.items()}}


def build_dashboard(open_it=True):
    from invoice_parsing import CSS, JS_COMMON
    payload = dashboard_payload()
    with open(RES / "per_transaction.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["id", "set", "source", "category", "method", "entry_correct", "predicted_account", "correct_account"])
        for i, r in enumerate(payload["recs"]):
            for mt in payload["methods"]:
                ok, acc = payload["res"][mt["key"]][i]
                if ok >= 0:
                    w.writerow([r["id"], SPLITS[r["split"]], r["source"], r["category"], mt["key"], ok, acc, r["gold_account"]])
    (RES / "classification_scores.json").write_text(json.dumps({k: v for k, v in payload.items() if k not in ("recs", "res", "decisions", "built")}, indent=1), encoding="utf-8")
    html = TEMPLATE.replace("__CSS__", CSS).replace("__JS__", JS_COMMON).replace("__DATA__", json.dumps(payload, ensure_ascii=False).replace("</", "<\\/"))
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(html, encoding="utf-8")
    print(f"\nDashboard: {REPORT}")
    try:
        import build_hub
        build_hub.build()
    except Exception as err:
        print(f"  (hub not rebuilt: {err})")
    if open_it:
        import webbrowser
        webbrowser.open(REPORT.as_uri())


TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>Journal Entry Benchmark</title>
<style>__CSS__
.caution{border-left:3px solid var(--warn);padding:8px 12px;background:var(--surface-2);border-radius:6px;font-size:12.5px;color:var(--ink-2);margin-top:10px}
.je{border-collapse:collapse;width:100%;font-size:12.5px}
.je td,.je th{padding:6px 8px}
.je td.amt{text-align:right;font-variant-numeric:tabular-nums;font-family:var(--mono)}
.je tr.bad td{background:color-mix(in oklab,var(--crit) 9%,transparent)}
.je tr.good td{background:color-mix(in oklab,var(--good) 8%,transparent)}
.tk{font-weight:700}.tk.y{color:var(--good-ink)}.tk.n{color:var(--crit)}
.dec{display:flex;flex-wrap:wrap;gap:6px 14px;font-size:12.5px;margin:6px 0 10px}
.dec span{border:1px solid var(--border);border-radius:6px;padding:3px 8px;background:var(--surface-2)}
.gcell{text-align:center;font-weight:700;width:34px}
.gcell.y{color:var(--good-ink)}.gcell.n{color:var(--crit);background:color-mix(in oklab,var(--crit) 8%,transparent)}.gcell.m{color:var(--ink-3)}
</style>
</head>
<body>
<header class="top">
  <div class="wrap">
    <div>
      <div class="crumb">S2 Journal entries · transaction classification · Agentic Financial Statements</div>
      <h1>Journal Entry Benchmark</h1>
      <div class="meta" id="meta"></div>
    </div>
    <div><span class="filterlabel">Transactions</span><div class="seg" role="group" aria-label="Transaction set" id="seg"></div></div>
  </div>
</header>
<main class="wrap">
  <section class="card verdict" aria-label="Verdict"><div class="badge">✓</div><div id="verdict"></div></section>
  <section class="card"><div class="card-h"><div><h2>How we evaluated: five steps</h2><p>No number on this page is a guess. Each step is shown in full further down, so anyone can check it.</p></div></div><div class="steps" id="steps"></div></section>
  <section class="card" id="sec-metrics"><div class="card-h"><div><h2>Evaluation metrics used</h2><p>Every method was judged on the same transactions and the same answer key. Higher is better for every score.</p></div></div><div class="card-b tw" id="metrics"></div></section>
  <section class="kpis" id="kpis" aria-label="Key figures"></section>
  <section class="card"><div class="card-h"><div><h2>Leaderboard</h2><p id="lb-sub"></p></div></div><div class="card-b tw" id="lb"></div></section>
  <section class="card"><div class="card-h"><div><h2>Which documents each method gets right</h2><p id="hm-sub"></p></div></div><div class="card-b tw" id="hm"></div></section>
  <section class="card" id="sec-ev"><div class="card-h"><div><h2>Evidence 1 · Worked example: one document, its answer key, and what the method wrote</h2><p>Pick a transaction and a method. The list starts with transactions where the methods disagree.</p></div></div><div class="card-b" id="ev"></div></section>
  <section class="card" id="sec-stat"><div class="card-h"><div><h2>Evidence 2 · Is the winner's lead real? (McNemar exact test, Holm-corrected)</h2><p id="stat-sub"></p></div></div><div class="card-b" id="stat"></div></section>
  <section class="card" id="sec-grid"><div class="card-h"><div><h2>Evidence 3 · Every transaction, every method</h2><p>✓ = the whole entry matches the answer key, ✗ = it does not, · = not run on this set. Search, or download as CSV.</p></div></div><div class="card-b" id="grid"></div></section>
  <section class="card"><div class="card-h"><div><h2>The most common mistakes</h2><p id="cf-sub"></p></div></div><div class="card-b tw" id="conf"></div></section>
  <section class="card method"><div class="card-h"><div><h2>How this was measured</h2></div></div><div class="card-b" id="method"></div></section>
  <footer id="foot"></footer>
</main>
<div id="tip" hidden></div>
<script>
const D = __DATA__;
__JS__
const SPL = {test:"Exam set", hard:"Hard exam set", dev:"Practice set"};
const S = {split:"test"};
const MT = D.methods, byKey = Object.fromEntries(MT.map(m=>[m.key,m])), best = D.best;
const sm = (m,s) => m.summ[s||S.split];
const ranked = () => [...MT].sort((a,b)=>(sm(b).entry??0)-(sm(a).entry??0));
const pv = p => p==null ? "–" : p<0.001 ? "< 0.001" : p.toFixed(3);
const scoreBg = v => cellBg(Math.max(0,Math.min(1,v)));
const cell = v => v==null ? `<td class="r">–</td>` : `<td class="sc ${v>0.55?"hi":""}" style="background:${scoreBg(v)};text-align:center">${pct(v)}</td>`;
const SRC = {invoice:"Invoices", bank_statement:"Bank lines", cash_voucher:"Petty cash", credit_note:"Credit notes", debit_note:"Debit notes"};
const nm = k => byKey[k]?.name || k;
const covered = (m,s) => !(s==="dev" && m.covers!=="all");

function header(){
  document.getElementById("meta").textContent = `${D.counts.test} exam + ${D.counts.hard} hard + ${D.counts.dev} practice transactions · ${D.counts.history} entries from last year's books to learn from · ${D.ledgers} ledgers · ${MT.length} methods · updated ${D.generated}`;
  const seg = document.getElementById("seg");
  seg.innerHTML = Object.keys(SPL).map(s=>`<button type="button" data-s="${s}" aria-pressed="${s===S.split}">${SPL[s]}</button>`).join("");
  seg.onclick = e => { const b=e.target.closest("button"); if(!b) return; S.split=b.dataset.s; seg.querySelectorAll("button").forEach(x=>x.setAttribute("aria-pressed",x.dataset.s===S.split)); render(); };
}
function verdict(){
  const el = document.getElementById("verdict");
  if(!MT.length){ el.innerHTML = `<h2>No method has run yet</h2>`; return; }
  const b = byKey[best], hardBest = [...MT].sort((x,y)=>sm(y,"hard").entry-sm(x,"hard").entry)[0];
  const ai = MT.filter(m=>m.family.startsWith("AI")).sort((x,y)=>sm(y,"test").entry-sm(x,"test").entry)[0];
  const t = D.tests.test || [], sig = t.filter(x=>x.p_holm<0.05 && x.only_best>x.only_other).length;
  el.innerHTML = `<h2>${esc(b.name)} writes the correct journal entry for ${pct(sm(b,"test").entry)} of exam transactions.</h2><ul>
    <li><b>On the hard set</b> (new parties, new wording, messy bank lines): best is <b>${esc(hardBest.name)}</b> with ${pct(sm(hardBest,"hard").entry)}; ${esc(b.name)} scores ${pct(sm(b,"hard").entry)}.</li>
    ${ai?`<li><b>Best AI model:</b> ${esc(ai.name)}, ${pct(sm(ai,"test").entry)} on the exam set and ${pct(sm(ai,"hard").entry)} on the hard set.</li>`:""}
    <li><b>Statistics (exam set, McNemar, Holm-corrected):</b> ${esc(b.name)} is right more often than ${sig} of ${t.length} other methods; the rest are statistically tied with it.</li>
    <li>Every entry is written by the same code from the method's decisions, so every entry balances (Dr = Cr); methods differ only in their accounting decisions.</li></ul>`;
}
function steps(){
  const S5 = [["Build the answer key", `${D.counts.test+D.counts.dev} transactions of one financial year plus ${D.counts.hard} hard ones, each with its correct entry, checked to balance.`, "sec-ev"],
    ["Give each method the document", `Invoices, credit and debit notes, bank statement lines and petty cash vouchers, as text.`, "sec-ev"],
    ["Method decides", `Which account, which party, GST credit allowed or blocked, cash or credit. Code then writes the entry.`, "sec-ev"],
    ["Compare with the answer key", `Whole entry, account, GST credit and cash/credit decisions, for every transaction.`, "sec-grid"],
    ["Test the lead", `McNemar exact test of the winner against every other method, Holm-corrected.`, "sec-stat"]];
  document.getElementById("steps").innerHTML = S5.map(([h,t,a])=>`<div class="step"><b>${h}</b>${t} <a href="#${a}">See evidence ↓</a></div>`).join("");
}
function metricsCard(){
  const b = byKey[best], s = b ? sm(b) : null;
  const rows = [
    ["Primary","<b>Entry correct</b>","Is the whole journal entry exactly right: every account, Dr/Cr side and amount?","Transactions whose entry equals the answer key ÷ transactions","A wrong line means wrong books, so only a fully right entry counts.", s?`<b>${pct(s.entry)}</b>`:"–"],
    ["Primary","Account right","Is the main account (or, for bank lines, the other account) right?","Transactions with the right account ÷ transactions","The core accounting judgement.", s?pct(s.account):"–"],
    ["Supporting","GST credit decision","For purchase invoices: is input tax credit correctly allowed or blocked (s.17(5))?","Right decisions ÷ purchase invoices","Blocked credit changes the expense and the GST ledgers.", s?pct(s.itc):"–"],
    ["Supporting","Cash or credit","For sales and credit notes: walk-in cash customer or a registered party?","Right decisions ÷ sales documents","Decides Cash vs Trade Receivables.", s?pct(s.cash):"–"],
    ["Supporting","Hard-set score","Entry correct on new parties, new wording and messy bank lines.","Same formula on the hard set","Shows whether a method understands or only repeats last year.", b?pct(sm(b,"hard").entry):"–"],
    ["Supporting","Speed","Seconds per document: laptop CPU, or a free Kaggle T4 GPU where the method says so (not comparable across the two).","Total time ÷ documents","Thousands of entries a year must be fast enough.", b?secs(b.sec_per_doc):"–"],
    ["Statistical test","McNemar exact test","Is the winner right on more transactions than each other method by more than luck?","Paired right/wrong; only transactions where the two disagree count; Holm correction for many comparisons","Standard test for paired right/wrong results.","see Evidence 2"]];
  document.getElementById("metrics").innerHTML = `<table><thead><tr><th>Role</th><th>Metric</th><th>What it measures</th><th>How it is calculated</th><th>Why we use it</th><th class="r">Winner's result · ${SPL[S.split]}</th></tr></thead><tbody>${
    rows.map(r=>`<tr><td><span class="pill ${r[0]==="Primary"?"ok":"pend"}">${r[0]}</span></td><td>${r[1]}</td><td>${r[2]}</td><td class="note">${r[3]}</td><td class="note">${r[4]}</td><td class="r num">${r[5]}</td></tr>`).join("")}</tbody></table>`;
}
function kpis(){
  const b = byKey[best]; if(!b) return;
  const tile = (l,v,s) => `<div class="card kpi"><div class="lab">${l}</div><div class="val">${v}</div><div class="sub">${s}</div></div>`;
  document.getElementById("kpis").innerHTML = tile("Transactions", (D.counts.test+D.counts.hard+D.counts.dev).toLocaleString(), `${D.counts.test} exam · ${D.counts.hard} hard · ${D.counts.dev} practice`)
    + tile("Methods tested", MT.length, `${MT.filter(m=>m.family.startsWith("AI")).length} AI runs`)
    + tile("Best · exam", pct(sm(b,"test").entry,1), esc(b.name))
    + tile("Best · hard set", pct(Math.max(...MT.map(m=>sm(m,"hard").entry)),1), "new parties and wording")
    + tile("Ledgers", D.ledgers, "Schedule III groups")
    + tile("Past entries", D.counts.history, "last year's books");
}
function leaderboard(){
  document.getElementById("lb-sub").textContent = `${SPL[S.split]} (${D.counts[S.split]} transactions). Sorted by Entry correct.`;
  const rows = ranked().filter(m=>covered(m,S.split)).map((m,i)=>{ const s = sm(m);
    return `<tr class="${m.key===best?"sel":""}"><td class="rank">${i+1}</td><td><b>${esc(m.name)}</b><div class="fam">${esc(m.family)} · learns from ${esc(m.learns_from)}</div></td>
      <td><div class="bar"><div class="track"><div class="fill" style="width:${s.entry*100}%"></div></div><span class="v num">${pct(s.entry)}</span></div></td>
      <td class="r num">${pct(s.account)}</td><td class="r num">${pct(s.itc)}</td><td class="r num">${pct(s.cash)}</td>
      ${S.split!=="hard"?`<td class="r num">${pct(sm(m,"hard").entry)}</td>`:""}<td class="r num">${secs(m.sec_per_doc)}</td><td class="r num">${m.invalid||0}</td></tr>`; }).join("");
  document.getElementById("lb").innerHTML = `<table><thead><tr><th></th><th>Method</th><th>Entry correct</th><th class="r">Account</th><th class="r">GST credit</th><th class="r">Cash/credit</th>${S.split!=="hard"?`<th class="r">Hard set</th>`:""}<th class="r">Time / doc</th><th class="r">Invalid answers</th></tr></thead><tbody>${rows}</tbody></table>`;
}
function heat(){
  const cats = D.categories.filter(c=>MT.some(m=>m.by_cat[S.split]?.[c]));
  document.getElementById("hm-sub").textContent = `Entry correct by kind of transaction · ${SPL[S.split]}. Hover a cell for the count.`;
  const rows = ranked().filter(m=>covered(m,S.split)).map(m=>`<tr><td><b>${esc(m.name)}</b></td>${cats.map(c=>{ const v = m.by_cat[S.split]?.[c]; if(!v) return `<td>–</td>`;
    const x = v[0]/v[1]; return `<td class="sc ${x>0.55?"hi":""}" style="background:${scoreBg(x)};text-align:center" data-tip="<b>${esc(m.name)}</b><br>${esc(c.replace(/_/g," "))}: ${v[0]} of ${v[1]} right">${Math.round(x*100)}</td>`; }).join("")}</tr>`).join("");
  document.getElementById("hm").innerHTML = `<table class="pt"><thead><tr><th>Method</th>${cats.map(c=>`<th style="text-align:center;white-space:normal;min-width:62px">${esc(c.replace(/^bank_|_/g," ").trim())}</th>`).join("")}</tr></thead><tbody>${rows}</tbody></table>
    <div class="scale"><span>0%</span><span class="ramp"></span><span>100%</span></div>`;
}
const ev = {i:null, m:null};
function evidence(){
  const R = D.recs, el = document.getElementById("ev");
  const dis = R.map((r,i)=>[i, MT.filter(m=>D.res[m.key][i][0]===1).length, MT.filter(m=>D.res[m.key][i][0]===0).length]).filter(x=>x[1]&&x[2]).map(x=>x[0]);
  const order = [...dis, ...R.map((r,i)=>i).filter(i=>!dis.includes(i))];
  if(ev.i==null) ev.i = order[0];
  if(ev.m==null) ev.m = best;
  const r = R[ev.i], dec = D.decisions[ev.m][ev.i], ok = D.res[ev.m][ev.i][0];
  const opts = order.slice(0,400).map(i=>`<option value="${i}" ${i===ev.i?"selected":""}>${R[i].id} · ${SPL[R[i].split]} · ${esc(R[i].category.replace(/_/g," "))}</option>`).join("");
  const mopts = MT.map(m=>`<option value="${m.key}" ${m.key===ev.m?"selected":""}>${esc(m.name)}</option>`).join("");
  const gold = r.gold, goldKey = new Set(gold.map(g=>`${g[0]}|${g[1]}|${g[2]}`));
  const built = D.built[ev.m][ev.i];
  const line = (rows, mark) => rows.map(g=>{ const k = `${g[0]}|${g[1]}|${g[2]}`, y = mark ? goldKey.has(k) : null;
    return `<tr class="${mark?(y?"good":"bad"):""}"><td>${mark?`<span class="tk ${y?"y":"n"}">${y?"✓":"✗"}</span>`:""}</td><td>${+g[1]?"Dr":"&nbsp;&nbsp;&nbsp;Cr"}</td><td>${esc(g[0])}</td><td class="amt">${+g[1]?g[1]:""}</td><td class="amt">${+g[2]?g[2]:""}</td></tr>`; }).join("");
  el.innerHTML = `<div class="ev-ctl"><label class="note">Transaction <select id="evi">${opts}</select></label><label class="note">Method <select id="evm">${mopts}</select></label></div>
    <div class="grid2"><div><h3 class="evh">Step 1 · The document the method saw</h3><pre class="box">${esc(r.text)}</pre>
      <h3 class="evh" style="margin-top:14px">Step 2 · Answer key (the correct entry)</h3><table class="je"><tbody>${line(gold.map(g=>[g[0],g[1],g[2]]), false)}</tbody></table></div>
    <div><h3 class="evh">Step 3 · ${esc(nm(ev.m))}'s decision</h3>${dec?`<div class="dec"><span>Account: <b>${esc(dec.account||"–")}</b></span>${dec.itc!=null?`<span>GST credit: <b>${dec.itc?"allowed":"blocked"}</b></span>`:""}${dec.cash!=null?`<span>Cash sale: <b>${dec.cash?"yes":"no"}</b></span>`:""}</div>`:`<p class="note">Not run on this transaction.</p>`}
      ${built?`<h3 class="evh">Step 4 · The entry written from that decision, checked line by line</h3><table class="je"><tbody>${line(built, true)}</tbody></table>
      <div class="calc" style="margin-top:12px"><div class="blk total"><div class="ln"><span>Lines that match the answer key</span><span class="num">${built.filter(g=>goldKey.has(`${g[0]}|${g[1]}|${g[2]}`)).length} of ${built.length} (answer key has ${gold.length})</span></div>
      <div class="ln"><span>Entry correct</span><span class="res ${ok?"okm":"badm"}">${ok?"✓ yes, counts as right":"✗ no, counts as wrong"}</span></div></div></div>`:""}</div></div>`;
  document.getElementById("evi").onchange = e => { ev.i = +e.target.value; evidence(); };
  document.getElementById("evm").onchange = e => { ev.m = e.target.value; evidence(); };
}
function stats(){
  const s = S.split==="hard" ? "hard" : "test", T = D.tests[s] || [], b = byKey[best];
  document.getElementById("stat-sub").textContent = `${b?b.name:""} (best on the exam set) against every other method, on the ${SPL[s].toLowerCase()}.`;
  if(!T.length){ document.getElementById("stat").innerHTML = `<p class="note">Needs at least two methods.</p>`; return; }
  const c = T[0];
  document.getElementById("stat").innerHTML = `<div class="grid2"><div><h3 class="evh">The working: winner vs ${esc(nm(c.other))}</h3><ol class="work">
      <li><span>For each of the <b>${D.counts[s]}</b> transactions, mark whether each method's entry is right.</span></li>
      <li><span>Both right: <b>${c.both}</b>. Both wrong: <b>${c.neither}</b>. These say nothing about which is better and are set aside.</span></li>
      <li><span>They disagree on <b>${c.only_best+c.only_other}</b>: only the winner right on <b>${c.only_best}</b>, only the other on <b>${c.only_other}</b>.</span></li>
      <li><span>If both were equally good, each disagreement would be a coin toss. McNemar p = <b>${pv(c.p)}</b>.</span></li>
      <li><span>Because ${T.length} comparisons are made, Holm correction gives p = <b>${pv(c.p_holm)}</b>. ${c.p_holm<0.05?"Below 0.05: a real difference.":"Not below 0.05: the two are statistically tied."}</span></li></ol></div>
    <div><h3 class="evh">Why this test</h3><p class="note">Each transaction is either right or wrong for both methods, on the same transactions. McNemar's exact test is the standard test for paired right/wrong results; Holm correction keeps the chance of a false "better" claim at 5% when many methods are compared.</p></div></div>
    <div class="tw" style="margin-top:12px"><table><thead><tr><th>Compared with</th><th class="r">Its score</th><th class="r">Both right</th><th class="r">Only winner</th><th class="r">Only other</th><th class="r">Neither</th><th class="r">McNemar p</th><th class="r">Holm p</th><th>Verdict</th></tr></thead><tbody>${
      T.map(t=>`<tr><td>${esc(nm(t.other))}</td><td class="r num">${pct(sm(byKey[t.other],s).entry)}</td><td class="r num">${t.both}</td><td class="r num">${t.only_best}</td><td class="r num">${t.only_other}</td><td class="r num">${t.neither}</td><td class="r num">${pv(t.p)}</td><td class="r num"><b>${pv(t.p_holm)}</b></td><td>${t.p_holm<0.05?(t.only_best>t.only_other?`<span class="okm">✓ winner really better</span>`:`<span class="badm">other really better</span>`):`<span class="note">no real difference</span>`}</td></tr>`).join("")}</tbody></table></div>`;
}
const gq = {q:"", at:0, size:40};
function grid(){
  const R = D.recs, ms = ranked(), el = document.getElementById("grid");
  let idx = R.map((r,i)=>i).filter(i=>R[i].split===S.split);
  if(gq.q){ const q = gq.q.toLowerCase(); idx = idx.filter(i=>`${R[i].id} ${R[i].category} ${R[i].text}`.toLowerCase().includes(q)); }
  const pages = Math.max(1, Math.ceil(idx.length/gq.size)); gq.at = Math.min(gq.at, pages-1);
  const body = idx.slice(gq.at*gq.size, (gq.at+1)*gq.size).map(i=>`<tr><td class="num"><span class="jump" data-i="${i}">${R[i].id}</span></td><td>${esc(R[i].category.replace(/_/g," "))}</td><td class="note" style="max-width:340px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${esc(R[i].text.split("\n").slice(0,3).join(" · "))}</td>${
    ms.map(m=>{ const [ok, acc] = D.res[m.key][i]; return ok<0?`<td class="gcell m">·</td>`:`<td class="gcell ${ok?"y":"n"}" data-tip="<b>${esc(m.name)}</b><br>chose ${esc(acc||"(no answer)")}">${ok?"✓":"✗"}</td>`; }).join("")}</tr>`).join("");
  el.innerHTML = `<div class="pager"><input id="gq" type="search" placeholder="Search id, kind or text" value="${esc(gq.q)}" aria-label="Search transactions">
      <button class="btn" id="gprev" ${gq.at?"":"disabled"}>‹ Prev</button><span class="note num">${idx.length?gq.at+1:0} of ${pages} · ${idx.length} transactions</span><button class="btn" id="gnext" ${gq.at<pages-1?"":"disabled"}>Next ›</button>
      <button class="btn" id="gcsv">⬇ Download all results (CSV)</button></div>
    <div class="tw"><table class="pt"><thead><tr><th>Id</th><th>Kind</th><th>Document</th>${ms.map(m=>`<th style="text-align:center;white-space:normal;min-width:70px;font-size:10px">${esc(m.name)}</th>`).join("")}</tr></thead><tbody>${body}</tbody></table></div>`;
  const q = document.getElementById("gq");
  q.oninput = () => { gq.q = q.value; gq.at = 0; grid(); const n = document.getElementById("gq"); n.focus(); n.setSelectionRange(n.value.length, n.value.length); };
  document.getElementById("gprev").onclick = () => { gq.at--; grid(); };
  document.getElementById("gnext").onclick = () => { gq.at++; grid(); };
  document.getElementById("gcsv").onclick = () => {
    const out = [["id","set","source","category","method","entry_correct","chosen_account"]];
    R.forEach((r,i)=>ms.forEach(m=>{ const [ok, acc] = D.res[m.key][i]; if(ok>=0) out.push([r.id, SPL[r.split], r.source, r.category, m.key, ok, acc||""]); }));
    const csv = out.map(r=>r.map(v=>{ v = String(v); return /[",\n]/.test(v) ? `"${v.replace(/"/g,'""')}"` : v; }).join(",")).join("\n");
    const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob(["﻿"+csv], {type:"text/csv"})); a.download = "journal_entry_results.csv"; a.click();
    setTimeout(()=>URL.revokeObjectURL(a.href), 2000); };
  el.querySelectorAll(".jump").forEach(j=>j.onclick=()=>{ ev.i = +j.dataset.i; evidence(); document.getElementById("sec-ev").scrollIntoView({behavior:"smooth"}); });
}
function confusions(){
  const k = best, C = D.confusions[k] || [];
  document.getElementById("cf-sub").textContent = `${nm(k)} on the exam and hard sets: where the right account was X, it chose Y.`;
  document.getElementById("conf").innerHTML = C.length ? `<table><thead><tr><th>Correct account</th><th>Chosen instead</th><th class="r">Times</th></tr></thead><tbody>${C.map(c=>`<tr><td>${esc(c[0])}</td><td class="badm" style="font-weight:600">${esc(c[1])}</td><td class="r num">${c[2]}</td></tr>`).join("")}</tbody></table>` : `<p class="note">No mistakes.</p>`;
}
function method(){
  document.getElementById("method").innerHTML = `<ol>
    <li><b>The business:</b> Sri Lakshmi Electricals, a sole proprietor electrical shop in Bengaluru (Stage 1 synthetic business). This year: invoices (the same 126 as the S1 benchmark), credit and debit notes, every line of 12 monthly HDFC bank statements, and petty-cash vouchers. Last year's books (${D.counts.history} entries, same parties) are what learning methods learn from; they are never scored.</li>
    <li><b>Hard exam set:</b> ${D.counts.hard} transactions with parties not in last year's books, items described in new words, and bank narrations in other banks' formats (abbreviated names, ACH, BBPS, INB, self cheques). It tests understanding rather than memory.</li>
    <li><b>What a method decides:</b> the account (for bank lines, the other account of the entry), GST input credit allowed or blocked, and cash or credit sale. One shared piece of code turns these decisions into the entry (amounts, CGST/SGST/IGST lines, round off), so entries always balance and the comparison is about accounting judgement.</li>
    <li><b>Invoices are given as perfectly read fields</b> (from the S1 answer key), so S1 reading errors do not leak into S2. The end-to-end pipeline is tested later.</li>
    <li><b>AI models</b> run on this laptop through Ollama, temperature 0, fixed seed, JSON answers. Answers naming a ledger that is not in the chart count as wrong ("invalid answers"). The best two on the practice set were also asked with 5 similar past entries, and with those plus the 3 most relevant ICAI rule-book passages (the S3 search).</li>
    <li><b>Evidence files:</b> answer key <code>data/synthetic/sri_lakshmi_electricals/s2/</code>, every method's answers <code>results/classification/runs/</code>, every transaction's result <code>results/classification/per_transaction.csv</code>. Re-run with <code>python scripts/classification.py</code>.</li></ol>
    <div class="caution"><b>Fairness note.</b> The accountant's rules were written by the same person who designed the synthetic data, so on the normal exam set they know its patterns in advance. The hard exam set is the fairer comparison for rules: it was written with new wording the rules do not contain.</div>`;
  document.getElementById("foot").textContent = `Built ${D.generated} · scripts/classification.py`;
}
function render(){ metricsCard(); leaderboard(); heat(); stats(); grid(); }
header(); verdict(); steps(); kpis(); evidence(); confusions(); method(); render();
</script>
</body>
</html>
"""


# =====================================================================================
# MAIN
# =====================================================================================
METHODS = {"rules": method_rules, "tfidf_lr": method_tfidf, "knn_bge_small": lambda: method_knn("knn_bge_small"),
           "knn_e5_base": lambda: method_knn("knn_e5_base")}
for _m in LLM_MODELS:
    METHODS[f"llm_zero__{slug(_m)}"] = (lambda mm: lambda: method_llm(mm, "zero"))(_m)
    for _v in ("fewshot", "rules"):                       # extra ways of asking: exam + hard set only
        METHODS[f"llm_{_v}__{slug(_m)}"] = (lambda mm, vv: lambda: method_llm(
            mm, vv, {r["id"] for r in load_eval() if r["split"] != "dev"}))(_m, _v)
CLASSIC = ["rules", "tfidf_lr", "knn_bge_small", "knn_e5_base"]


def run_method(name):
    """Each method in its own process, in the environment that has its libraries; one at a time."""
    py = RAG_PY if RAG_PY.exists() else Path(sys.executable)
    print(f"\n=== {name} ===", flush=True)
    return subprocess.run([str(py), "-u", __file__, "--worker", name], cwd=PROJECT).returncode


def ollama_ready():
    import urllib.request
    try:
        with urllib.request.urlopen(f"{OLLAMA}/api/tags", timeout=5) as r:
            have = {x["name"] for x in json.loads(r.read())["models"]}
        return {m for m in LLM_MODELS if m in have or f"{m}:latest" in have}
    except Exception:
        return set()


def run_all():
    if os.name == "nt":                                   # keep Windows awake while this runs
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)
    done = lambda n: (RES / "runs" / f"{n}.json").exists()
    for n in CLASSIC:
        if not done(n):
            run_method(n)
    ready = ollama_ready()
    if not ready:
        print("Ollama is not running or has no models: AI methods skipped.")
        return
    for mdl in LLM_MODELS:                                # 1. every model, zero-shot, one at a time
        if done(f"llm_zero__{slug(mdl)}"):
            continue
        for _ in range(180):                              # still downloading? wait (up to 3 hours)
            if mdl in ollama_ready():
                break
            time.sleep(60)
        if mdl in ollama_ready():
            run_method(f"llm_zero__{slug(mdl)}")
    ready = ollama_ready()
    recs = load_eval()
    dev = [r["id"] for r in recs if r["split"] == "dev"]
    zs = {}
    for mdl in ready:                                     # 2. the best two on the PRACTICE set get the other two ways
        p = RES / "runs" / f"llm_zero__{slug(mdl)}.json"
        if p.exists():
            sc = score_run(json.loads(p.read_text(encoding="utf-8")), recs)
            zs[mdl] = sum(sc[i]["entry_ok"] for i in dev) / len(dev)
    top = sorted(zs, key=zs.get, reverse=True)[:2]
    print("\nBest two AI models on the practice set: " + ", ".join(f"{LLM_MODELS[t]} ({zs[t]:.1%})" for t in top))
    (RES / "selection.json").write_text(json.dumps({"practice_entry_zero_shot": zs, "top2": top}), encoding="utf-8")
    for mdl in top:
        for v in ("fewshot", "rules"):
            if not done(f"llm_{v}__{slug(mdl)}"):
                run_method(f"llm_{v}__{slug(mdl)}")


def main():
    ap = argparse.ArgumentParser(description="S2 benchmark: document -> journal entry.")
    ap.add_argument("--data", action="store_true", help="build the S2 test data and answer key")
    ap.add_argument("--methods", nargs="+", help="run only these methods")
    ap.add_argument("--score", action="store_true", help="only print the scores")
    ap.add_argument("--dashboard", action="store_true", help="only rebuild and open the dashboard")
    ap.add_argument("--no-open", action="store_true", help="do not open the dashboard")
    ap.add_argument("--worker", help=argparse.SUPPRESS)
    a = ap.parse_args()
    if a.worker:
        return METHODS[a.worker]()
    if a.data:
        build_data()
        return oracle_check()
    if a.score:
        return score_all()
    if a.dashboard:
        return build_dashboard(open_it=not a.no_open)
    oracle_check()
    if a.methods:
        for name in a.methods:
            run_method(name)
    else:
        run_all()
    score_all()
    build_dashboard(open_it=not a.no_open)


if __name__ == "__main__":
    main()
