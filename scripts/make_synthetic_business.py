"""
make_synthetic_business.py - Stage 1: build a fake-but-realistic business with a known answer key.

The idea (in simple words):
  We create the transactions FIRST, so we know the correct answer for every invoice.
  Then we "print" them as invoices, like a real business would receive them.
  Later, every parsing / classification tool is scored against this answer key.

What it creates (in data/synthetic/<business>/):
  invoices/digital/   clean PDFs (text inside, like e-mailed invoices)
  invoices/scanned/   the same invoices as scanned images (slightly tilted, grainy)
  invoices/photo/     the same invoices as phone photos (shadow, blur, background)
  answer_key/
    invoice_headers.csv   correct header fields for each invoice (parsing gold)
    invoice_lines.csv     correct line items
    journal_gold.csv      correct journal entry for each invoice (classification gold)
    parties.csv           customers and vendors
    chart_of_accounts.csv the ledger accounts used
  business_profile.json   the business details

Each invoice is marked "dev" (practice set, used for tuning) or "test" (exam set, used for final scores).

How to run (from the project folder):
  .venv/Scripts/python scripts/make_synthetic_business.py configs/business_electricals.json

Same config + same seed = exactly the same data every time (reproducible research).
"""

import csv
import html
import json
import random
import string
import sys
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

import pymupdf
from PIL import Image, ImageEnhance, ImageFilter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

PROJECT = Path(__file__).resolve().parent.parent
TWO = Decimal("0.01")

# ---------------------------------------------------------------- reference data
STATES = {  # GST state code: (state name, cities, PIN prefix)
    "29": ("Karnataka", ["Bengaluru", "Mysuru", "Hubballi", "Mangaluru"], "56"),
    "27": ("Maharashtra", ["Mumbai", "Pune", "Nagpur"], "41"),
    "33": ("Tamil Nadu", ["Chennai", "Coimbatore", "Madurai"], "60"),
    "36": ("Telangana", ["Hyderabad", "Warangal"], "50"),
    "07": ("Delhi", ["New Delhi"], "11"),
    "24": ("Gujarat", ["Ahmedabad", "Surat", "Rajkot"], "38"),
    "32": ("Kerala", ["Kochi", "Thiruvananthapuram"], "68"),
    "37": ("Andhra Pradesh", ["Vijayawada", "Visakhapatnam"], "52"),
    "09": ("Uttar Pradesh", ["Lucknow", "Noida"], "22"),
    "19": ("West Bengal", ["Kolkata", "Howrah"], "70"),
}
NAME_A = ["Sri", "Shree", "New", "Royal", "Global", "Classic", "Prime", "Sai", "Balaji", "Ganesh",
          "Venkateswara", "National", "Modern", "Bharat", "Surya", "Kaveri", "Mahalakshmi", "Om"]
NAME_B = ["Electricals", "Traders", "Enterprises", "Agencies", "Distributors", "Sales Corporation",
          "Marketing", "Associates", "Electric Stores", "Power Solutions"]
STREETS = ["MG Road", "Main Road", "Station Road", "1st Cross", "Industrial Area", "Market Street",
           "Ring Road", "Gandhi Nagar", "Nehru Street", "Temple Road"]
PERSONS = ["Ramesh Kumar", "Priya Sharma", "Anil Reddy", "Suresh Babu", "Kavitha Rao", "Mohammed Irfan",
           "Deepa Nair", "Vikram Singh", "Lakshmi Devi", "Arjun Patel", "Meena Iyer", "Rahul Jain"]
ENTITY_LETTER = {"sole_proprietor": "P", "partnership": "F", "company": "C"}

# ---------------------------------------------------------------- GSTIN (with real check digit)
GST_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def gstin_checksum(first14):
    total = 0
    for i, ch in enumerate(first14):
        prod = GST_CHARS.index(ch) * (1 if i % 2 == 0 else 2)
        total += prod // 36 + prod % 36
    return GST_CHARS[(36 - total % 36) % 36]


def make_gstin(rng, state_code, entity_letter):
    letters = string.ascii_uppercase
    pan = ("".join(rng.choices(letters, k=3)) + entity_letter + rng.choice(letters)
           + f"{rng.randint(0, 9999):04d}" + rng.choice(letters))
    first14 = state_code + pan + str(rng.randint(1, 3)) + "Z"
    return first14 + gstin_checksum(first14)


# ---------------------------------------------------------------- money and words
def money(x):
    return Decimal(str(x)).quantize(TWO, ROUND_HALF_UP)


def fmt_indian(d):          # 1234567.5 -> 12,34,567.50
    s = f"{d:.2f}"
    neg = s.startswith("-")
    whole, frac = s.lstrip("-").split(".")
    if len(whole) > 3:
        head, tail, parts = whole[:-3], whole[-3:], []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        whole = ",".join(parts + [tail])
    return ("-" if neg else "") + whole + "." + frac


def fmt_western(d):         # 1234567.5 -> 1,234,567.50
    return f"{d:,.2f}"


def fmt_plain(d):           # 1234567.5 -> 1234567.50
    return f"{d:.2f}"


ONES = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven",
        "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen", "Eighteen", "Nineteen"]
TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]


def _below_1000(n):
    h, r = divmod(n, 100)
    out = [ONES[h] + " Hundred"] if h else []
    if r:
        out.append(ONES[r] if r < 20 else TENS[r // 10] + (" " + ONES[r % 10] if r % 10 else ""))
    return " ".join(out)


def words_indian(n):
    if n == 0:
        return "Zero"
    parts = []
    for value, name in ((10**7, "Crore"), (10**5, "Lakh"), (1000, "Thousand")):
        q, n = divmod(n, value)
        if q:
            parts.append(f"{_below_1000(q) if q < 1000 else words_indian(q)} {name}")
    if n:
        parts.append(_below_1000(n))
    return " ".join(parts)


# ---------------------------------------------------------------- parties
def random_date(rng, start, end):
    return start + timedelta(days=rng.randint(0, (end - start).days))


def make_party(rng, role, state_code, used, name=None, entity_letter=None):
    if name is None:
        while True:
            name = f"{rng.choice(NAME_A)} {rng.choice(NAME_B)}"
            if name not in used:
                break
    used.add(name)
    state, cities, pin = STATES[state_code]
    city = rng.choice(cities)
    return {
        "name": name, "role": role, "state_code": state_code, "state": state,
        "address": f"No. {rng.randint(1, 250)}, {rng.choice(STREETS)}, {city}, {state} - {pin}{rng.randint(0, 9999):04d}",
        "gstin": make_gstin(rng, state_code, entity_letter or rng.choice("FPC")),
        "template": rng.choice(["T1", "T2", "T3"]),
        "prefix": "".join(w[0] for w in name.split()[:3]).upper() + "/",
        "next_no": rng.randint(100, 900),
    }


def other_state(rng, home):
    return rng.choice([c for c in STATES if c != home])


# ---------------------------------------------------------------- invoices
def make_line(rng, item, rate_key, intra, account, itc):
    qty = rng.randint(*item["qty"])
    lo, hi = item[rate_key]
    rate = money(rng.uniform(lo, hi)) if lo != hi else money(lo)
    taxable = money(rate * qty)
    gst = Decimal(item["gst"])
    if intra:
        cgst = sgst = money(taxable * gst / 200)
        igst = Decimal("0.00")
    else:
        cgst = sgst = Decimal("0.00")
        igst = money(taxable * gst / 100)
    return {"description": item["name"], "hsn": item["hsn"], "qty": qty, "unit": item["unit"],
            "rate": rate, "taxable": taxable, "gst_rate": item["gst"],
            "cgst": cgst, "sgst": sgst, "igst": igst, "account": account, "itc": itc}


def assemble(doc_id, doc_type, invoice_no, inv_date, seller, buyer, lines, template, split):
    taxable = sum(l["taxable"] for l in lines)
    cgst = sum(l["cgst"] for l in lines)
    sgst = sum(l["sgst"] for l in lines)
    igst = sum(l["igst"] for l in lines)
    exact = taxable + cgst + sgst + igst
    total = exact.quantize(Decimal("1"), ROUND_HALF_UP)
    return {"doc_id": doc_id, "doc_type": doc_type, "invoice_no": invoice_no, "date": inv_date,
            "seller": seller, "buyer": buyer, "place_of_supply": f"{buyer['state']} ({buyer['state_code']})",
            "lines": lines, "taxable": taxable, "cgst": cgst, "sgst": sgst, "igst": igst,
            "round_off": total - exact, "total": total,
            "words": f"Rupees {words_indian(int(total))} Only", "template": template, "split": split}


def journal_for(inv, our_party_ledger, party_group, account_group):
    """Correct journal entry from OUR business's point of view. Returns list of (account, group, dr, cr)."""
    rows = []
    zero = Decimal("0.00")
    if inv["doc_type"] == "sales":
        rows.append((our_party_ledger, party_group, inv["total"], zero))
        by_acc = defaultdict(Decimal)
        for l in inv["lines"]:
            by_acc[l["account"]] += l["taxable"]
        rows += [(a, account_group[a], zero, v) for a, v in by_acc.items()]
        for tax in ("cgst", "sgst", "igst"):
            if inv[tax]:
                rows.append((f"Output {tax.upper()}", account_group[f"Output {tax.upper()}"], zero, inv[tax]))
    else:
        by_acc = defaultdict(Decimal)
        input_tax = defaultdict(Decimal)
        for l in inv["lines"]:
            taxes = l["cgst"] + l["sgst"] + l["igst"]
            if l["itc"]:
                by_acc[l["account"]] += l["taxable"]
                for tax in ("cgst", "sgst", "igst"):
                    input_tax[tax] += l[tax]
            else:   # blocked credit: GST becomes part of the expense
                by_acc[l["account"]] += l["taxable"] + taxes
        rows += [(a, account_group[a], v, zero) for a, v in by_acc.items()]
        rows += [(f"Input {t.upper()}", account_group[f"Input {t.upper()}"], v, zero)
                 for t, v in input_tax.items() if v]
        rows.append((our_party_ledger, party_group, zero, inv["total"]))
    diff = sum(r[2] for r in rows) - sum(r[3] for r in rows)
    if diff > 0:
        rows.append(("Round Off", account_group["Round Off"], zero, diff))
    elif diff < 0:
        rows.append(("Round Off", account_group["Round Off"], -diff, zero))
    return rows


def generate(cfg):
    rng = random.Random(cfg["seed"])
    b, c = cfg["business"], cfg["counts"]
    start, end = date.fromisoformat(b["fy_start"]), date.fromisoformat(b["fy_end"])
    used = set()
    biz = make_party(rng, "self", b["state_code"], used, name=b["name"],
                     entity_letter=ENTITY_LETTER[b["entity_type"]])
    account_group = {a["name"]: a["group"] for a in cfg["accounts"]}

    def pick_state():
        return other_state(rng, b["state_code"]) if rng.random() < c["interstate_share"] else b["state_code"]

    customers = [make_party(rng, "customer", pick_state(), used) for _ in range(c["customers"])]
    goods_vendors = [make_party(rng, "vendor", pick_state(), used) for _ in range(c["goods_vendors"])]
    expense_vendors = {}
    for item in cfg["expense_items"]:
        if item["vendor"] not in expense_vendors:
            expense_vendors[item["vendor"]] = make_party(rng, "vendor", item["vendor_state"], used, name=item["vendor"])

    invoices, journals = [], []
    split = lambda: "dev" if rng.random() < c["dev_share"] else "test"

    # Sales invoices: our own format, sequential numbers
    for i, d in enumerate(sorted(random_date(rng, start, end) for _ in range(c["sales_invoices"])), 1):
        if rng.random() < c["b2c_share"]:
            buyer = {"name": rng.choice(PERSONS), "role": "customer", "state_code": b["state_code"],
                     "state": STATES[b["state_code"]][0], "address": f"{b['city']}, {STATES[b['state_code']][0]}",
                     "gstin": ""}
            ledger, group = "Cash", account_group["Cash"]
        else:
            buyer = rng.choice(customers)
            ledger, group = buyer["name"], "Trade Receivables"
        intra = buyer["state_code"] == b["state_code"]
        items = rng.sample(cfg["sales_items"], rng.randint(1, 6))
        lines = [make_line(rng, it, "sale_rate", intra, "Sales", True) for it in items]
        inv = assemble(f"S-{i:04d}", "sales", f"{b['invoice_prefix']}{i:03d}", d, biz, buyer, lines,
                       b["sales_template"], split())
        invoices.append(inv)
        journals.append((inv, journal_for(inv, ledger, group, account_group)))

    # Purchase invoices: goods for resale
    purchases = []
    for _ in range(c["goods_purchase_invoices"]):
        v = rng.choice(goods_vendors)
        intra = v["state_code"] == b["state_code"]
        items = rng.sample(cfg["sales_items"], rng.randint(1, 5))
        lines = [make_line(rng, it, "cost_rate", intra, "Purchases", True) for it in items]
        purchases.append((random_date(rng, start, end), v, lines))

    # Purchase invoices: expenses and fixed assets
    for item in cfg["expense_items"]:
        v = expense_vendors[item["vendor"]]
        intra = v["state_code"] == b["state_code"]
        n = item["invoices_per_year"]
        for k in range(n):
            if n == 12:   # monthly bills: one per month
                y, m = (start.year, start.month + k) if start.month + k <= 12 else (start.year + 1, start.month + k - 12)
                d = date(y, m, rng.randint(1, 5))
            else:
                d = random_date(rng, start, end)
            line = make_line(rng, {**item, "rate": item["rate"]}, "rate", intra, item["account"], item["itc"])
            purchases.append((d, v, [line]))

    for j, (d, v, lines) in enumerate(sorted(purchases, key=lambda p: p[0]), 1):
        no = f"{v['prefix']}{v['next_no']}"
        v["next_no"] += rng.randint(1, 40)
        inv = assemble(f"P-{j:04d}", "purchase", no, d, v, biz, lines, v["template"], split())
        invoices.append(inv)
        journals.append((inv, journal_for(inv, v["name"], "Trade Payables", account_group)))

    parties = [biz] + customers + goods_vendors + list(expense_vendors.values())
    return biz, parties, invoices, journals


# ---------------------------------------------------------------- PDF templates
BASE = ParagraphStyle("base", fontName="Helvetica", fontSize=8.5, leading=11)
SMALL = ParagraphStyle("small", parent=BASE, fontSize=7.5, leading=9.5)
RIGHT = ParagraphStyle("right", parent=BASE, alignment=2)


def e(text):
    return html.escape(str(text))


def P(text, style=BASE):
    return Paragraph(text, style)


def party_html(p):
    gst = f"GSTIN: {p['gstin']}" if p["gstin"] else "GSTIN: Unregistered"
    return f"<b>{e(p['name'])}</b><br/>{e(p['address'])}<br/>{gst}<br/>State: {e(p['state'])} (Code {p['state_code']})"


def tax_summary(inv):
    """Group taxes by rate: {rate: {'cgst':..,'sgst':..,'igst':..}}"""
    out = defaultdict(lambda: defaultdict(Decimal))
    for l in inv["lines"]:
        for t in ("cgst", "sgst", "igst"):
            out[l["gst_rate"]][t] += l[t]
    return out


def render_t1(inv, path):
    """Classic Indian format: dd-Mon-yyyy dates, Indian commas, 'Rs.'"""
    f = fmt_indian
    s, b = inv["seller"], inv["buyer"]
    doc = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm,
                            topMargin=12 * mm, bottomMargin=12 * mm)
    el = [P("<b>TAX INVOICE</b>", ParagraphStyle("t", parent=BASE, fontSize=14, leading=18, alignment=1)),
          Spacer(1, 3 * mm), P(party_html(s)), Spacer(1, 3 * mm)]
    meta = Table([[P("<b>Bill To:</b><br/>" + party_html(b)),
                   P(f"Invoice No: <b>{e(inv['invoice_no'])}</b><br/>Invoice Date: {inv['date']:%d-%b-%Y}"
                     f"<br/>Place of Supply: {e(inv['place_of_supply'])}")]], colWidths=[105 * mm, 75 * mm])
    meta.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.6, colors.black),
                              ("INNERGRID", (0, 0), (-1, -1), 0.6, colors.black),
                              ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    el += [meta, Spacer(1, 3 * mm)]
    rows = [["S.No", "Description of Goods / Services", "HSN/SAC", "Qty", "Unit", "Rate (Rs.)", "Amount (Rs.)"]]
    for i, l in enumerate(inv["lines"], 1):
        rows.append([i, P(e(l["description"])), l["hsn"], l["qty"], l["unit"], f(l["rate"]), f(l["taxable"])])
    t = Table(rows, colWidths=[11 * mm, 66 * mm, 22 * mm, 13 * mm, 14 * mm, 25 * mm, 29 * mm])
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.black), ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 8),
                           ("FONTSIZE", (0, 1), (-1, -1), 8.5), ("ALIGN", (3, 1), (-1, -1), "RIGHT"),
                           ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e6e6e6"))]))
    el += [t, Spacer(1, 2 * mm)]
    summ = [["Taxable Value", f(inv["taxable"])]]
    for rate, tx in sorted(tax_summary(inv).items()):
        if tx["cgst"]:
            summ += [[f"CGST @ {rate / 2:g}%", f(tx["cgst"])], [f"SGST @ {rate / 2:g}%", f(tx["sgst"])]]
        if tx["igst"]:
            summ.append([f"IGST @ {rate}%", f(tx["igst"])])
    summ += [["Round Off", f(inv["round_off"])], ["Total (Rs.)", f(inv["total"])]]
    st = Table(summ, colWidths=[45 * mm, 35 * mm], hAlign="RIGHT")
    st.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.black), ("ALIGN", (1, 0), (1, -1), "RIGHT"),
                            ("FONT", (0, -1), (-1, -1), "Helvetica-Bold", 9)]))
    el += [st, Spacer(1, 3 * mm), P(f"<b>Amount in words:</b> {inv['words']}"), Spacer(1, 10 * mm),
           P(f"For <b>{e(s['name'])}</b><br/><br/><br/>Authorised Signatory", RIGHT)]
    doc.build(el)


def render_t2(inv, path):
    """Modern format: colour header, dd/mm/yyyy dates, western commas, tax per line, 'INR'"""
    f = fmt_western
    s, b = inv["seller"], inv["buyer"]
    doc = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=12 * mm, rightMargin=12 * mm,
                            topMargin=10 * mm, bottomMargin=10 * mm)
    white = ParagraphStyle("w", parent=BASE, textColor=colors.white)
    head = Table([[P(f"<font size=13><b>{e(s['name'])}</b></font><br/>{e(s['address'])}<br/>GSTIN {s['gstin']}", white),
                   P("<font size=16><b>INVOICE</b></font><br/>Tax Invoice (Original for Recipient)", ParagraphStyle("wr", parent=white, alignment=2))]],
                 colWidths=[120 * mm, 66 * mm])
    head.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#1f4e79")),
                              ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 0), (-1, -1), 8),
                              ("BOTTOMPADDING", (0, 0), (-1, -1), 8)]))
    meta = Table([[P("<b>Billed To</b><br/>" + party_html(b)),
                   P(f"<b>Invoice #</b> {e(inv['invoice_no'])}<br/><b>Invoice Date</b> {inv['date']:%d/%m/%Y}"
                     f"<br/><b>Place of Supply</b> {e(inv['place_of_supply'])}<br/><b>Supplier State</b> {e(s['state'])} ({s['state_code']})")]],
                 colWidths=[110 * mm, 76 * mm])
    meta.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 6)]))
    rows = [["#", "Item", "HSN", "Qty", "Rate", "Taxable", "GST%", "CGST", "SGST", "IGST", "Total"]]
    for i, l in enumerate(inv["lines"], 1):
        line_total = l["taxable"] + l["cgst"] + l["sgst"] + l["igst"]
        rows.append([i, P(e(l["description"]), SMALL), l["hsn"], l["qty"], f(l["rate"]), f(l["taxable"]),
                     f"{l['gst_rate']}%", f(l["cgst"]), f(l["sgst"]), f(l["igst"]), f(line_total)])
    t = Table(rows, colWidths=[7 * mm, 38 * mm, 16 * mm, 9 * mm, 17 * mm, 20 * mm, 11 * mm, 16 * mm, 16 * mm, 16 * mm, 20 * mm])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#dbe7f3")), ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 7.5),
                           ("FONTSIZE", (0, 1), (-1, -1), 7.5), ("ALIGN", (3, 1), (-1, -1), "RIGHT"),
                           ("LINEBELOW", (0, 0), (-1, -1), 0.3, colors.HexColor("#9fb6cc"))]))
    totals = [["Sub Total (Taxable)", f(inv["taxable"])], ["CGST", f(inv["cgst"])], ["SGST", f(inv["sgst"])],
              ["IGST", f(inv["igst"])], ["Rounding", f(inv["round_off"])], ["Grand Total (INR)", f(inv["total"])]]
    tt = Table(totals, colWidths=[45 * mm, 32 * mm], hAlign="RIGHT")
    tt.setStyle(TableStyle([("ALIGN", (1, 0), (1, -1), "RIGHT"), ("FONT", (0, -1), (-1, -1), "Helvetica-Bold", 10),
                            ("LINEABOVE", (0, -1), (-1, -1), 1, colors.HexColor("#1f4e79"))]))
    doc.build([head, Spacer(1, 4 * mm), meta, Spacer(1, 4 * mm), t, Spacer(1, 3 * mm), tt, Spacer(1, 4 * mm),
               P(f"In words: {inv['words']}"), Spacer(1, 6 * mm),
               P("Thank you for your business. This is a computer-generated invoice.", SMALL)])


def render_t3(inv, path):
    """Simple small-shop bill: 'Bill No', yyyy-mm-dd dates, plain numbers, taxes as 'Add:' lines"""
    f = fmt_plain
    s, b = inv["seller"], inv["buyer"]
    doc = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=22 * mm, rightMargin=22 * mm,
                            topMargin=15 * mm, bottomMargin=15 * mm)
    center = ParagraphStyle("c", parent=BASE, alignment=1)
    el = [P(f"<font size=15><b>{e(s['name'])}</b></font>", ParagraphStyle("c1", parent=center, leading=19)),
          P(e(s["address"]), center), P(f"GSTIN: {s['gstin']}", center), Spacer(1, 2 * mm),
          P("<u>GST BILL</u>", center), Spacer(1, 4 * mm)]
    buyer_gst = b["gstin"] or "-"
    info = Table([[P(f"Bill No: <b>{e(inv['invoice_no'])}</b>"), P(f"Dated: {inv['date']:%Y-%m-%d}", RIGHT)],
                  [P(f"M/s {e(b['name'])}, {e(b['address'])}<br/>Party GSTIN: {buyer_gst}"),
                   P(f"State Code: {b['state_code']}", RIGHT)]], colWidths=[120 * mm, 46 * mm])
    el += [info, Spacer(1, 4 * mm)]
    rows = [["Particulars", "Qty", "Rate", "Amount (Rs)"]]
    for l in inv["lines"]:
        rows.append([P(f"{e(l['description'])} (HSN {l['hsn']})"), f"{l['qty']} {l['unit']}", f(l["rate"]), f(l["taxable"])])
    rows.append(["", "", "Total", f(inv["taxable"])])
    for rate, tx in sorted(tax_summary(inv).items()):
        if tx["cgst"]:
            rows += [["", "", f"Add: CGST {rate / 2:g}%", f(tx["cgst"])], ["", "", f"Add: SGST {rate / 2:g}%", f(tx["sgst"])]]
        if tx["igst"]:
            rows.append(["", "", f"Add: IGST {rate}%", f(tx["igst"])])
    rows += [["", "", "Less/Add: R/O", f(inv["round_off"])], ["", "", "Grand Total", f(inv["total"])]]
    t = Table(rows, colWidths=[86 * mm, 22 * mm, 30 * mm, 28 * mm])
    n_items = len(inv["lines"])
    t.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, 0), 0.8, colors.black), ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 9),
                           ("LINEABOVE", (0, n_items + 1), (-1, n_items + 1), 0.5, colors.black),
                           ("ALIGN", (1, 1), (-1, -1), "RIGHT"), ("FONT", (0, -1), (-1, -1), "Helvetica-Bold", 10),
                           ("LINEABOVE", (0, -1), (-1, -1), 0.8, colors.black)]))
    el += [t, Spacer(1, 4 * mm), P(inv["words"]), Spacer(1, 12 * mm), P("Receiver's Signature", BASE),
           P(f"for {e(s['name'])}", RIGHT)]
    doc.build(el)


TEMPLATES = {"T1": render_t1, "T2": render_t2, "T3": render_t3}


# ---------------------------------------------------------------- scanned / photo versions
def page_image(pdf_path, dpi=150):
    with pymupdf.open(pdf_path) as d:
        pix = d[0].get_pixmap(dpi=dpi)
        return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


def seeded_noise(rng, size, scale=4):
    """Grainy noise made from our seeded random generator (so results are reproducible)."""
    w, h = max(1, size[0] // scale), max(1, size[1] // scale)
    small = Image.frombytes("L", (w, h), bytes(rng.getrandbits(8) for _ in range(w * h)))
    return small.resize(size, Image.BILINEAR)


def make_scanned(img, rng, out_pdf):
    g = img.convert("L").rotate(rng.uniform(-1.5, 1.5), resample=Image.BICUBIC, expand=True, fillcolor=255)
    g = Image.blend(g, seeded_noise(rng, g.size), rng.uniform(0.06, 0.12))
    g = g.filter(ImageFilter.GaussianBlur(rng.uniform(0.4, 0.8)))
    g = ImageEnhance.Contrast(g).enhance(rng.uniform(1.05, 1.25))
    g.save(out_pdf, "PDF", resolution=150)


def make_photo(img, rng, out_jpg):
    bg = (rng.randint(90, 140), rng.randint(70, 110), rng.randint(50, 80))     # table-top colour
    p = img.rotate(rng.uniform(-4, 4), resample=Image.BICUBIC, expand=True, fillcolor=bg)
    canvas = Image.new("RGB", (int(p.width * 1.08), int(p.height * 1.06)), bg)
    canvas.paste(p, (int(p.width * rng.uniform(0.01, 0.07)), int(p.height * rng.uniform(0.01, 0.05))))
    grad = Image.linear_gradient("L").rotate(rng.choice([0, 90, 180, 270])).resize(canvas.size)
    canvas = Image.composite(canvas, Image.blend(canvas, Image.new("RGB", canvas.size, (0, 0, 0)), rng.uniform(0.25, 0.45)), grad)
    canvas = Image.blend(canvas, Image.new("RGB", canvas.size, (255, 236, 210)), 0.06)          # warm indoor light
    canvas = ImageEnhance.Brightness(canvas).enhance(rng.uniform(0.85, 1.05))
    canvas = canvas.filter(ImageFilter.GaussianBlur(rng.uniform(0.6, 1.2)))
    canvas = canvas.resize((1100, int(canvas.height * 1100 / canvas.width)), Image.LANCZOS)
    canvas.save(out_jpg, "JPEG", quality=rng.randint(60, 80))


# ---------------------------------------------------------------- answer key files
def write_csv(path, header, rows):
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(header)
        w.writerows(rows)


def write_answer_key(out, cfg, biz, parties, invoices, journals):
    key = out / "answer_key"
    key.mkdir(parents=True, exist_ok=True)
    write_csv(key / "invoice_headers.csv",
              ["doc_id", "split", "doc_type", "template", "invoice_no", "invoice_date", "seller_name", "seller_gstin",
               "buyer_name", "buyer_gstin", "place_of_supply", "taxable_value", "cgst", "sgst", "igst",
               "round_off", "total", "amount_in_words"],
              [[i["doc_id"], i["split"], i["doc_type"], i["template"], i["invoice_no"], i["date"].isoformat(),
                i["seller"]["name"], i["seller"]["gstin"], i["buyer"]["name"], i["buyer"]["gstin"], i["place_of_supply"],
                i["taxable"], i["cgst"], i["sgst"], i["igst"], i["round_off"], i["total"], i["words"]] for i in invoices])
    write_csv(key / "invoice_lines.csv",
              ["doc_id", "line_no", "description", "hsn_sac", "qty", "unit", "rate", "taxable_value", "gst_rate",
               "cgst", "sgst", "igst", "correct_account", "itc_eligible"],
              [[i["doc_id"], n, l["description"], l["hsn"], l["qty"], l["unit"], l["rate"], l["taxable"], l["gst_rate"],
                l["cgst"], l["sgst"], l["igst"], l["account"], l["itc"]] for i in invoices for n, l in enumerate(i["lines"], 1)])
    jrows = []
    for inv, rows in sorted(journals, key=lambda x: (x[0]["date"], x[0]["doc_id"])):
        for n, (acc, grp, dr, cr) in enumerate(rows, 1):
            jrows.append([inv["doc_id"], inv["date"].isoformat(), n, acc, grp, dr if dr else "", cr if cr else "",
                          f"Being {'goods sold to' if inv['doc_type'] == 'sales' else 'purchase from'} "
                          f"{inv['buyer']['name'] if inv['doc_type'] == 'sales' else inv['seller']['name']} "
                          f"vide {inv['invoice_no']}"])
    write_csv(key / "journal_gold.csv", ["doc_id", "date", "line_no", "account", "account_group", "debit", "credit", "narration"], jrows)
    write_csv(key / "parties.csv", ["name", "role", "gstin", "state_code", "state", "address"],
              [[p["name"], p["role"], p["gstin"], p["state_code"], p["state"], p["address"]] for p in parties])
    groups = [[a["name"], a["group"], a["statement"]] for a in cfg["accounts"]]
    groups += [[p["name"], "Trade Receivables" if p["role"] == "customer" else "Trade Payables", "BS"]
               for p in parties if p["role"] in ("customer", "vendor")]
    write_csv(key / "chart_of_accounts.csv", ["account", "group", "statement"], groups)
    profile = {k: v for k, v in cfg["business"].items()}
    profile.update({"gstin": biz["gstin"], "address": biz["address"], "state": biz["state"]})
    (out / "business_profile.json").write_text(json.dumps(profile, indent=2), encoding="utf-8")


# ---------------------------------------------------------------- main
def main():
    cfg_path = Path(sys.argv[1]) if len(sys.argv) > 1 else PROJECT / "configs" / "business_electricals.json"
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    out = PROJECT / "data" / "synthetic" / cfg["business"]["slug"]
    print(f"Building synthetic business: {cfg['business']['name']}  ->  {out}")

    biz, parties, invoices, journals = generate(cfg)

    # Safety check: every gold journal entry must balance (debits = credits)
    for inv, rows in journals:
        dr, cr = sum(r[2] for r in rows), sum(r[3] for r in rows)
        assert dr == cr, f"{inv['doc_id']} does not balance: Dr {dr} vs Cr {cr}"

    write_answer_key(out, cfg, biz, parties, invoices, journals)

    img_rng = random.Random(cfg["seed"] + 1)
    for sub in ("digital", "scanned", "photo"):
        (out / "invoices" / sub).mkdir(parents=True, exist_ok=True)
    for n, inv in enumerate(invoices, 1):
        digital = out / "invoices" / "digital" / f"{inv['doc_id']}.pdf"
        TEMPLATES[inv["template"]](inv, digital)
        img = page_image(digital)
        make_scanned(img, img_rng, out / "invoices" / "scanned" / f"{inv['doc_id']}.pdf")
        make_photo(img, img_rng, out / "invoices" / "photo" / f"{inv['doc_id']}.jpg")
        if n % 20 == 0 or n == len(invoices):
            print(f"  rendered {n}/{len(invoices)} invoices (x3 versions)")

    sales = sum(1 for i in invoices if i["doc_type"] == "sales")
    dev = sum(1 for i in invoices if i["split"] == "dev")
    print(f"\nDone. {len(invoices)} invoices ({sales} sales, {len(invoices) - sales} purchases) "
          f"= {len(invoices) * 3} documents across digital / scanned / photo.")
    print(f"Practice (dev) set: {dev}   Exam (test) set: {len(invoices) - dev}")
    print("All gold journal entries balance (Dr = Cr).")


if __name__ == "__main__":
    main()
