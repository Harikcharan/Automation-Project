"""
mini_test.py - a SMALL end-to-end test for human evaluation: 10 documents of a tiny business, through the whole pipeline.

    .venv-rag/Scripts/python scripts/mini_test.py            # make the documents, run the pipeline, build the evaluation pack, open it

Business: Sri Ganesh Traders (sole proprietor, Bengaluru), FY 2025-26. Round numbers so a person can check by hand.
Pipeline (each step = the winner of its benchmark):
    S1  Marker reads each PDF (3 of the 10 are scanned copies)   -> invoice fields + item lines
    S2  Qwen 2.5 7B + 5 similar past entries decides the account -> code writes the journal entry
    Engine  books -> year-end adjustments -> Trading, P&L, Balance Sheet, cash flow, checks
The answer key is built from the TRUE documents with the same engine, so any difference comes from the AI steps.
Human evaluation pack: reports/mini_test_pack/ (the documents as the AI saw them, the year-end notes, an Excel sheet to fill in).
"""

import json
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
PACK = PROJECT / "reports" / "mini_test_pack"
DOCS = PACK / "1_documents"


def marker_worker(paths_file, out_file):
    """Runs inside .venv-marker (Marker has its own environment)."""
    from marker.converters.pdf import PdfConverter
    from marker.models import create_model_dict
    from marker.output import text_from_rendered
    conv = PdfConverter(artifact_dict=create_model_dict())
    out = {}
    for p in json.loads(Path(paths_file).read_text(encoding="utf-8")):
        out[p] = text_from_rendered(conv(p))[0]
        print("  read", Path(p).name, flush=True)
    Path(out_file).write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__" and "--marker-worker" in sys.argv:
    marker_worker(sys.argv[-2], sys.argv[-1])
    sys.exit()

import base64                                   # noqa: E402
import difflib                                  # noqa: E402
import random                                   # noqa: E402
import re                                       # noqa: E402
import subprocess                               # noqa: E402
import time                                     # noqa: E402
import webbrowser                               # noqa: E402
from datetime import date                       # noqa: E402
from decimal import Decimal                     # noqa: E402

import pandas as pd                             # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import accounts_engine as E                     # noqa: E402
import classification as C                      # noqa: E402
import invoice_parsing as IP                    # noqa: E402
import make_synthetic_business as msb           # noqa: E402
from accounts_engine import inr, r2             # noqa: E402

OUT = PROJECT / "results" / "mini_test"
REPORT = PROJECT / "reports" / "mini_test.html"
FY_START, FY_END = date(2025, 4, 1), date(2026, 3, 31)
MODEL = "qwen2.5:7b"
CFG = json.loads((PROJECT / "configs" / "business_electricals.json").read_text(encoding="utf-8"))
ITEMS = {i["name"]: i for i in CFG["sales_items"]} | {i["name"]: i for i in CFG["expense_items"]}
STOCK_ITEMS = {i["name"] for i in CFG["sales_items"]}
BANK = "Bank A/c"

CHART = {"Sales": "Revenue from Operations", "Sales Returns": "Revenue from Operations", "Purchases": "Purchases of Stock-in-Trade",
         "Purchase Returns": "Purchases of Stock-in-Trade", "Rent": "Other Expenses", "Telephone & Internet": "Other Expenses",
         "Advertisement": "Other Expenses", "Repairs & Maintenance": "Other Expenses", "Professional Fees": "Other Expenses",
         "Audit Fees": "Other Expenses", "Round Off": "Other Expenses", "Staff Welfare": "Employee Benefits Expense",
         "Computers": "Property, Plant and Equipment", "Furniture & Fixtures": "Property, Plant and Equipment",
         "Input CGST": "Other Current Assets", "Input SGST": "Other Current Assets", "Input IGST": "Other Current Assets",
         "Output CGST": "Other Current Liabilities", "Output SGST": "Other Current Liabilities", "Output IGST": "Other Current Liabilities",
         "Cash": "Cash and Cash Equivalents", BANK: "Cash and Cash Equivalents", "Capital": "Owner's Capital", "Drawings": "Owner's Capital",
         "Outstanding Expenses": "Other Current Liabilities", "Prepaid Expenses": "Other Current Assets"}

OPENING_STOCK = [("Ceiling Fan 1200mm", 10, 1400), ("LED Bulb 9W", 100, 60), ("Copper Wire 1.5 sq mm 90m", 5, 1100), ("MCB 32A Single Pole", 20, 125)]
SCANNED = {"P-02", "S-03", "P-05"}
FACTS = {"audit_fee": 10000.0, "provision_rate": 0.05, "nrv": {"Ceiling Fan 1200mm": (2, 800.0)},
         "goods_drawn": ("Ceiling Fan 1200mm", 2), "rent_period": ("2025-10-01", "2026-09-30"), "dep": {"Computers": ("WDV", 0.40)}}
NOTES = """Sri Ganesh Traders (sole proprietor), Bengaluru - information for the year ended 31 March 2026

Opening balances on 1 April 2025:
  Bank A/c Rs 1,50,000 | Cash Rs 20,000 | Capital: the balancing figure
  Stock: 10 Ceiling Fans @ Rs 1,400; 100 LED Bulbs @ Rs 60; 5 coils Copper Wire @ Rs 1,100; 20 MCBs @ Rs 125

During the year: only the 10 documents in folder 1_documents (no payments or receipts other than the cash sale).

Year-end information (31 March 2026):
  1. Physical stock agrees with the stock register. Value stock at weighted average cost (AS 2).
     2 Ceiling Fans are damaged and can be sold for only Rs 800 each.
  2. The owner took 2 Ceiling Fans home for personal use (record at cost).
  3. Depreciation on the laptop: 40% written down value, for the months it was used (bought 1 Aug 2025 -> 8 months).
  4. The shop rent invoice covers 1 Oct 2025 to 30 Sep 2026 (12 months) - the part after 31 March 2026 is prepaid.
  5. Audit fee for the year Rs 10,000 is payable.
  6. Create a provision for doubtful debts at 5% of debtors.
  7. Set off GST input tax credit against output tax (CGST Act s.49); show any balance.
Prepare: journal, ledgers, trial balance, adjustments, Trading A/c, Profit & Loss A/c and Balance Sheet as at 31 March 2026."""


# ---- 1. the documents --------------------------------------------------------------------------------------------------
def line(item, qty, rate, intra, account):
    it = ITEMS[item]
    taxable = msb.money(Decimal(qty) * Decimal(rate))
    g = Decimal(it["gst"])
    cg = msb.money(taxable * g / 200) if intra else Decimal("0.00")
    ig = Decimal("0.00") if intra else msb.money(taxable * g / 100)
    return {"description": item, "hsn": it["hsn"], "qty": qty, "unit": it.get("unit", "Nos"), "rate": msb.money(rate), "taxable": taxable,
            "gst_rate": it["gst"], "cgst": cg, "sgst": cg, "igst": ig, "account": account, "itc": True}


def make_documents():
    rng = random.Random(7)
    used = set()
    me = msb.make_party(rng, "self", "29", used, name="Sri Ganesh Traders", entity_letter="P")
    P = lambda name, st, tpl: {**msb.make_party(rng, "x", st, used, name=name), "template": tpl}
    om, west, dws, prakash = P("Om Electricals", "29", "T2"), P("Western Cables Pvt Ltd", "27", "T3"), P("Digital World Systems", "29", "T1"), P("Prakash Properties", "29", "T3")
    royal, chennai = P("Royal Traders", "29", "T1"), P("Chennai Power House", "33", "T1")
    walkin = {"name": "Ramesh Kumar", "state_code": "29", "state": "Karnataka", "address": "Bengaluru, Karnataka", "gstin": ""}
    D = date.fromisoformat
    spec = [  # doc_id, type, number, date, seller, buyer, lines, decision (the answer key)
        ("P-01", "purchase", "OE/412", "2025-04-10", om, me, [("Ceiling Fan 1200mm", 20, 1500, "Purchases"), ("LED Bulb 9W", 200, 65, "Purchases")], {"account": "Purchases", "itc": True, "cash": None}),
        ("S-01", "sales", "SGT/25-26/001", "2025-04-20", me, royal, [("Ceiling Fan 1200mm", 15, 2000, "Sales")], {"account": "Sales", "itc": None, "cash": False}),
        ("P-02", "purchase", "WCPL/2291", "2025-06-05", west, me, [("Copper Wire 1.5 sq mm 90m", 10, 1200, "Purchases")], {"account": "Purchases", "itc": True, "cash": None}),
        ("S-02", "sales", "SGT/25-26/002", "2025-07-15", me, chennai, [("Copper Wire 1.5 sq mm 90m", 8, 1600, "Sales")], {"account": "Sales", "itc": None, "cash": False}),
        ("P-03", "purchase", "DWS/1187", "2025-08-01", dws, me, [("Laptop i5 16GB", 1, 50000, "Computers")], {"account": "Computers", "itc": True, "cash": None}),
        ("S-03", "sales", "SGT/25-26/003", "2025-09-10", me, walkin, [("LED Bulb 9W", 120, 100, "Sales")], {"account": "Sales", "itc": None, "cash": True}),
        ("P-04", "purchase", "PP/RENT/07", "2025-10-01", prakash, me, [("Shop Rent", 12, 10000, "Rent")], {"account": "Rent", "itc": True, "cash": None}),
        ("P-05", "purchase", "OE/598", "2025-12-12", om, me, [("MCB 32A Single Pole", 50, 140, "Purchases")], {"account": "Purchases", "itc": True, "cash": None}),
        ("S-04", "sales", "SGT/25-26/004", "2026-01-20", me, royal, [("MCB 32A Single Pole", 40, 200, "Sales"), ("Ceiling Fan 1200mm", 5, 2000, "Sales")], {"account": "Sales", "itc": None, "cash": False}),
        ("CN-01", "credit_note", "SGT/CN/001", "2026-02-05", me, royal, [("Ceiling Fan 1200mm", 1, 2000, "Sales Returns")], {"account": "Sales Returns", "itc": None, "cash": False}),
    ]
    DOCS.mkdir(parents=True, exist_ok=True)
    (DOCS / "_clean").mkdir(exist_ok=True)
    docs = []
    for k, (did, kind, no, dt, s, b, lines, dec) in enumerate(spec, 1):
        intra = s["state_code"] == b["state_code"]
        inv = msb.assemble(did, kind, no, D(dt), s, b, [line(i, q, r, intra, a) for i, q, r, a in lines], s.get("template", "T1"), "test")
        if kind == "sales":
            inv["template"] = "T1"
        party = b["name"] if kind in ("sales", "credit_note") else s["name"]
        fname = f"{k:02d}_{did}_{re.sub(r'[^A-Za-z]+', '_', party).strip('_')}{'_SCANNED' if did in SCANNED else ''}.pdf"
        clean = DOCS / "_clean" / fname
        (render_credit_note if kind == "credit_note" else msb.TEMPLATES[inv["template"]])(inv, clean)
        target = DOCS / fname
        if did in SCANNED:
            msb.make_scanned(msb.page_image(clean), random.Random(k), target)
        else:
            target.write_bytes(clean.read_bytes())
        docs.append({"id": did, "kind": kind, "file": str(target), "inv": inv, "decision": dec, "party": party, "our_gstin": me["gstin"]})
    return me, docs


def render_credit_note(inv, path):
    """Same layout as template T1 but titled CREDIT NOTE."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate, Spacer, Table, TableStyle
    f, s, b, Pp, e = msb.fmt_indian, inv["seller"], inv["buyer"], msb.P, msb.e
    doc = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=12 * mm, bottomMargin=12 * mm)
    el = [Pp("<b>CREDIT NOTE</b>", ParagraphStyle("t", parent=msb.BASE, fontSize=14, leading=18, alignment=1)), Spacer(1, 3 * mm), Pp(msb.party_html(s)), Spacer(1, 3 * mm)]
    meta = Table([[Pp("<b>Issued To:</b><br/>" + msb.party_html(b)),
                   Pp(f"Credit Note No: <b>{e(inv['invoice_no'])}</b><br/>Date: {inv['date']:%d-%b-%Y}<br/>Against Invoice: SGT/25-26/004<br/>Reason: goods returned")]],
                 colWidths=[105 * mm, 75 * mm])
    meta.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.6, colors.black), ("INNERGRID", (0, 0), (-1, -1), 0.6, colors.black), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    rows = [["S.No", "Description of Goods Returned", "HSN/SAC", "Qty", "Unit", "Rate (Rs.)", "Amount (Rs.)"]]
    for i, l in enumerate(inv["lines"], 1):
        rows.append([i, Pp(e(l["description"])), l["hsn"], l["qty"], l["unit"], f(l["rate"]), f(l["taxable"])])
    t = Table(rows, colWidths=[11 * mm, 66 * mm, 22 * mm, 13 * mm, 14 * mm, 25 * mm, 29 * mm])
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.black), ("ALIGN", (3, 1), (-1, -1), "RIGHT"), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e6e6e6"))]))
    summ = [["Taxable Value", f(inv["taxable"])], ["CGST @ 9%", f(inv["cgst"])], ["SGST @ 9%", f(inv["sgst"])], ["Total (Rs.)", f(inv["total"])]]
    st = Table(summ, colWidths=[45 * mm, 35 * mm], hAlign="RIGHT")
    st.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.black), ("ALIGN", (1, 0), (1, -1), "RIGHT")]))
    doc.build(el + [meta, Spacer(1, 3 * mm), t, Spacer(1, 2 * mm), st, Spacer(1, 3 * mm), Pp(f"<b>Amount in words:</b> {inv['words']}")])


# ---- 2. S1: read the documents with Marker ----------------------------------------------------------------------------
def run_marker(docs):
    OUT.mkdir(parents=True, exist_ok=True)
    cache = OUT / "marker_text.json"
    if cache.exists() and "--fresh" not in sys.argv:
        got = json.loads(cache.read_text(encoding="utf-8"))
        if all(d["file"] in got for d in docs):
            return got, json.loads((OUT / "marker_seconds.json").read_text())
    paths = OUT / "marker_paths.json"
    paths.write_text(json.dumps([d["file"] for d in docs]), encoding="utf-8")
    t0 = time.perf_counter()
    subprocess.run([str(PROJECT / ".venv-marker" / "Scripts" / "python.exe"), __file__, "--marker-worker", str(paths), str(cache)], check=True)
    secs = round(time.perf_counter() - t0, 1)
    (OUT / "marker_seconds.json").write_text(json.dumps(secs))
    return json.loads(cache.read_text(encoding="utf-8")), secs


NUM = r"(?:\d{1,3}(?:,\d{2,3})+|\d+)(?:\.\d{1,2})?"


def _plain(o):
    "numpy numbers/booleans -> plain Python, so they save as real numbers and true/false"
    return o.item() if hasattr(o, "item") else str(o)


def item_lines(text):
    """Item rows from Marker's markdown: a row with an HSN/SAC code and qty x rate = amount."""
    out = []
    names = list(ITEMS)
    for row in (text or "").splitlines():
        if not re.search(r"(?<![\d.,])\d{6,8}(?![\d.,])", row):
            continue
        nums = [float(x.replace(",", "")) for x in re.findall(NUM, re.sub(r"(?<![\d.,])\d{6,8}(?![\d.,])", " ", row))]
        best = None
        for i, q in enumerate(nums):
            for j, rt in enumerate(nums):
                if i == j or q <= 0 or q != int(q):
                    continue
                for k, amt in enumerate(nums):     # qty, rate and amount must be three different cells (not "1 x total = total")
                    if k not in (i, j) and amt > 0 and abs(q * rt - amt) < 1 and (best is None or amt > best[2]):
                        best = (q, rt, amt)
        if not best:
            continue
        words = re.sub(r"[^A-Za-z0-9. ]+", " ", row)
        name = max(names, key=lambda n: difflib.SequenceMatcher(None, n.lower(), words.lower()).find_longest_match(0, len(n), 0, len(words)).size)
        out.append({"item": name, "qty": best[0], "rate": best[1], "amount": best[2]})
    return out


def read_fields(doc, text, me_gstin, parties):
    f = IP.extract(text)
    kind = "credit_note" if re.search(r"credit\s*note", text or "", re.I) else ("sales" if f["seller_gstin"] == me_gstin else "purchase")
    other = f["buyer_gstin"] if kind in ("sales", "credit_note") else f["seller_gstin"]
    party = parties.get(other) if other else None
    z = lambda v: str(v if v is not None else "0.00")
    fields = {"doc_type": kind, "taxable": z(f["taxable_value"]), "cgst": z(f["cgst"]), "sgst": z(f["sgst"]), "igst": z(f["igst"]),
              "total": z(f["total"]), "date": f["invoice_date"], "number": f["invoice_no"], "seller_gstin": f["seller_gstin"],
              "buyer_gstin": f["buyer_gstin"], "party": party or ("walk-in customer (no GSTIN)" if kind == "sales" and not other else "UNKNOWN")}
    fields["buyer"] = fields["party"] if kind != "purchase" else "Sri Ganesh Traders"
    fields["seller"] = fields["party"] if kind == "purchase" else "Sri Ganesh Traders"
    return fields, item_lines(text)


def true_fields(doc):
    inv = doc["inv"]
    fields = {"doc_type": doc["kind"], "taxable": str(inv["taxable"]), "cgst": str(inv["cgst"]), "sgst": str(inv["sgst"]), "igst": str(inv["igst"]),
              "total": str(inv["total"]), "date": inv["date"].isoformat(), "number": inv["invoice_no"], "seller_gstin": inv["seller"]["gstin"],
              "buyer_gstin": inv["buyer"]["gstin"] or None, "party": doc["party"]}
    fields["buyer"] = doc["party"] if doc["kind"] != "purchase" else "Sri Ganesh Traders"
    fields["seller"] = doc["party"] if doc["kind"] == "purchase" else "Sri Ganesh Traders"
    items = [{"item": l["description"], "qty": float(l["qty"]), "rate": float(l["rate"]), "amount": float(l["taxable"])} for l in inv["lines"]]
    return fields, items


# ---- 3. S2: Qwen 2.5 7B + 5 past examples decides; code writes the entry ------------------------------------------------
def s2_prompt(parties):
    accts = "\n".join(f"- {a}  ({g})" for a, g in {**CHART, **parties}.items())
    return f"""You are an experienced Indian accountant writing the books of Sri Ganesh Traders, a sole proprietor electrical goods
shop in Bengaluru, Karnataka (GSTIN state 29). It buys electrical goods for resale and sells them.

For the document you are given, make the accounting decision. Answer ONLY with JSON:
{{"account": "<one ledger name copied exactly from the chart below>", "itc": true | false | null, "cash": true | false | null}}

What "account" means:
- Sales invoice issued by us: the revenue account. Credit note issued by us: the sales returns account.
- Purchase invoice received by us: the account to DEBIT for what was bought: Purchases for goods bought for resale,
  otherwise the expense account, or the fixed asset account for things kept for use in the business.
"itc": only for purchase invoices: true if GST input tax credit can be claimed, false if it is blocked (s.17(5) CGST Act); otherwise null.
"cash": only for sales invoices and credit notes: true if the buyer is an unregistered walk-in customer paying cash (no GSTIN),
false if it is a credit sale to a registered customer; otherwise null.

Chart of accounts (ledger name, Schedule III group):
{accts}"""


# ---- S2 safeguards (root-cause fix, 14 Dec 2026) ---------------------------------------------------------------------
# What went wrong in the first run: P-01 and P-05 (purchases from Om Electricals) were booked to "Sales".
#   1. The code already knew they were purchases (from the GSTINs) but never told the AI.  (P-01 even lost the seller's
#      name in scanning, so the only business name the AI saw was our own.)
#   2. The "similar past entries" were found by product words (fans, MCBs), so all 5 examples were SALES of fans/MCBs.
#   3. Nothing checked that the AI's account is possible for that kind of document: "Sales" on a purchase bill was posted.
# Fix: (1) code states the document type, seller and buyer at the top; (2) examples come only from the same document type;
#      (3) a rule check allows only accounts that fit the document type; a wrong answer is sent back once with the reason,
#      and if it is still wrong it goes to Suspense + the human review queue - it is never posted silently.
SUSPENSE = "Suspense A/c (review)"
DOC_HEAD = {"purchase": "Purchase invoice (received by us)", "sales": "Sales invoice (issued by us)", "credit_note": "Credit note (issued by us)"}
HIST_KIND = {"purchase": ("invoice", "purchase"), "sales": ("invoice", "sales"), "credit_note": ("credit_note", "credit_note")}


def allowed_accounts(kind):
    """Accounts that are possible for each kind of document (accounting rule, decided by code, not by the AI)."""
    if kind == "sales":
        return {"Sales"}
    if kind == "credit_note":
        return {"Sales Returns"}
    debit_groups = {"Purchases of Stock-in-Trade", "Other Expenses", "Employee Benefits Expense", "Property, Plant and Equipment"}
    return {a for a, g in CHART.items() if g in debit_groups and a not in ("Purchase Returns", "Round Off")}


def run_s2(docs, texts, parties, fields):
    cache = OUT / "s2_decisions_v2.json"           # s2_decisions.json = the first (unguarded) run, kept as evidence
    done = json.loads(cache.read_text(encoding="utf-8")) if cache.exists() and "--fresh" not in sys.argv else {}
    todo = [d for d in docs if d["id"] not in done]
    if todo:
        hist = C.load("history.jsonl")
        head = lambda f: (f"{DOC_HEAD[f['doc_type']]} No. {f['number']}  Date {f['date']}\nSeller: {f['seller']}\n"
                          f"Buyer: {f['buyer']}\n")
        system = s2_prompt(parties)
        names = list(CHART) + list(parties)
        ex = {}
        for kind, (src, dt) in HIST_KIND.items():                   # layer 2: examples of the same document type only
            same = [h for h in hist if h["source"] == src and h["fields"].get("doc_type") == dt]
            cur = [{"id": d["id"], "text": head(fields[d["id"]]) + texts[d["file"]][:1500]} for d in todo if fields[d["id"]]["doc_type"] == kind]
            if cur and same:
                ex.update(C.neighbours(cur, same))
        for d in todo:
            f = fields[d["id"]]
            ok_set = allowed_accounts(f["doc_type"])
            user = "Similar entries from last year's books (another shop, same trade) and the decision taken:\n" + "\n\n".join(
                f"{h['text']}\nDecision: {json.dumps(C.label_of(h))}" for h in ex.get(d["id"], [])) + "\n\n"
            user += (f"Document type (decided from the GSTINs, this is certain): {DOC_HEAD[f['doc_type']]}\n"     # layer 1
                     f"{head(f)}\nDocument (as read by the scanner):\n{texts[d['file']][:2500]}\n\nDecision (JSON only):")
            t0, tries = time.perf_counter(), []
            for attempt in range(2):                                 # layer 3: rule check, one retry with the reason
                raw = C.ollama_chat(MODEL, system, user)
                ans = C.parse_answer(raw, names)
                tries.append(ans["account"])
                if ans["account"] in ok_set:
                    break
                user += (f"\n{raw}\n\nThat is not possible: \"{ans['account']}\" cannot be the account for a "
                         f"{DOC_HEAD[f['doc_type']].lower()}. Choose one of: {', '.join(sorted(ok_set))}.\nDecision (JSON only):")
            guard = "ok" if len(tries) == 1 else ("fixed on retry" if ans["account"] in ok_set else "blocked -> review")
            if ans["account"] not in ok_set:
                ans = {**ans, "account": SUSPENSE}
            done[d["id"]] = {**ans, "raw": raw[:300], "tries": tries, "guard": guard, "seconds": round(time.perf_counter() - t0, 1)}
            print(f"  S2 {d['id']}: {ans['account']}  [{guard}] ({done[d['id']]['seconds']} s)", flush=True)
            cache.write_text(json.dumps(done, indent=1), encoding="utf-8")
    return done


def entry(doc_id, fields, decision):
    r = {"source": "credit_note" if fields["doc_type"] == "credit_note" else "invoice", "fields": fields}
    return [(a, float(dr), float(cr)) for a, dr, cr in C.build_entry(r, decision)]


# ---- 4. books, adjustments, statements (same engine for the AI side and the answer key) --------------------------------
def run_books(label, docs, fields, items, entries, parties):
    chart = {**CHART, **parties}
    for d in docs:
        for a, _, _ in entries[d["id"]]:
            if a not in chart:        # a ledger that does not exist: opened so the books still run, and shown as a difference
                if a == SUSPENSE:      # AI answer blocked by the rule check: held in suspense for human review
                    chart[a] = "Other Current Liabilities"
                    continue
                is_party = a == fields[d["id"]]["party"]
                chart[a] = ("Trade Receivables" if fields[d["id"]]["doc_type"] != "purchase" else "Trade Payables") if is_party else "Other Expenses"
    bk = E.Books(f"Sri Ganesh Traders ({label})", "sole_proprietor", FY_START, FY_END, chart)
    stock_open = sum(q * r for _, q, r in OPENING_STOCK)
    ob = {BANK: 150000.0, "Cash": 20000.0, "Opening Stock": float(stock_open)}
    ob["Capital"] = -sum(ob.values())
    bk.opening(ob)
    for d in docs:
        dt = fields[d["id"]]["date"] or str(FY_END)
        bk.post(dt, entries[d["id"]], f"{d['id']} {fields[d['id']]['doc_type']}", "journal", entry_id=d["id"])
    # stock movements from the item lines read off the documents
    mv = [{"item": i, "kind": "opening", "qty": q, "rate": r} for i, q, r in OPENING_STOCK]
    kind_of = {"purchase": "purchase", "sales": "sale", "credit_note": "sales_return"}
    for d in docs:
        k = fields[d["id"]]["doc_type"]
        for it in items[d["id"]]:
            if it["item"] not in STOCK_ITEMS:
                continue                                                  # laptop / rent are not stock
            mv.append({"item": it["item"], "kind": kind_of[k], "qty": it["qty"], "rate": it["rate"] if k == "purchase" else None})
    gi, gq = FACTS["goods_drawn"]
    mv.append({"item": gi, "kind": "drawings", "qty": gq, "rate": None})
    mv = pd.DataFrame(mv)
    stock = E.closing_stock(mv, bk, FACTS["nrv"])
    avg = float(stock.table.set_index("item").loc[gi, "avg_cost"]) if gi in set(stock.table.item) else 0.0
    bk.apply(E.goods_drawn(gi, gq, avg))
    reg = [{"asset": f"{a} (bought {fields[d['id']]['date']})", "account": a, "date": fields[d["id"]]["date"], "cost": dr,
            "method": FACTS["dep"]["Computers"][0], "rate": FACTS["dep"]["Computers"][1]}
           for d in docs for a, dr, _ in entries[d["id"]] if CHART.get(a) == "Property, Plant and Equipment" and dr]
    if reg:
        dep = E.depreciation(pd.DataFrame(reg), FY_START, FY_END, basis="months")
        bk.apply(dep)
        bk.meta["dep_schedule"] = dep.table
    rent_paid = bk.balance("Rent")
    if rent_paid > 0:
        bk.apply(E.prepaid("Rent", rent_paid, *FACTS["rent_period"], FY_END, "Prepaid Expenses"))
    bk.apply(E.outstanding("Audit Fees", FACTS["audit_fee"], "Outstanding Expenses", "Audit fee for the year Rs 10,000 payable"))
    bk.apply(E.provision_doubtful(bk, FACTS["provision_rate"]))
    bk.apply(E.gst_setoff(bk))
    bk.apply(stock)
    tpl = E.trading_pl(bk)
    bsp = E.balance_sheet_proprietor(bk, tpl["net_profit"])
    s3 = E.schedule_iii(bk, tpl["net_profit"])
    gd = [a for a in bk.adjustments if a.key == "goods_drawn"]
    cf = E.cash_flow(bk, tpl["net_profit"], noncash_drawings=float(gd[0].lines[0][1]) if gd else 0.0)
    E.close_books(bk)
    ck = E.checks(bk, tpl, bsp, s3, cf)
    return {"books": bk, "tpl": tpl, "bsp": bsp, "cf": cf, "checks": ck, "stock": stock.table}


def key_figures(res):
    bk, tpl, bsp = res["books"], res["tpl"], res["bsp"]
    adj = bk.balances(E.Books.STAGES["adjusted"])
    rows = [("Net sales", tpl["net_sales"]), ("Closing stock", -adj.get("Closing Stock (Trading)", 0)), ("Gross profit", tpl["gross_profit"]),
            ("Depreciation", adj.get("Depreciation", 0)), ("Prepaid rent", adj.get("Prepaid Expenses", 0)),
            ("Provision for doubtful debts", -adj.get("Provision for Doubtful Debts", 0)), ("Net profit", tpl["net_profit"]),
            ("Closing capital", bsp["capital_closing"]), ("Balance sheet total", bsp["total_assets"])]
    rows += [(f"Adjusted TB: {a}", float(v)) for a, v in adj.items() if abs(v) > 0.004 and bk.side(a) != "closing"]
    return dict(rows)


# ---- 5. compare + evaluation pack ---------------------------------------------------------------------------------------
def same(a, b, money=False):
    if money:
        try:
            return abs(float(a or 0) - float(b or 0)) < 0.01
        except ValueError:
            return False
    return str(a or "").strip().upper() == str(b or "").strip().upper()


def main():
    t_all = time.perf_counter()
    print("1. Making 10 documents ...")
    me, docs = make_documents()
    parties = {}
    for d in docs:
        other = d["inv"]["buyer"] if d["kind"] != "purchase" else d["inv"]["seller"]
        if other["gstin"]:
            parties[other["name"]] = "Trade Payables" if d["kind"] == "purchase" else "Trade Receivables"
    gst_master = {(d["inv"]["buyer"] if d["kind"] != "purchase" else d["inv"]["seller"])["gstin"]: d["party"] for d in docs}
    gst_master.pop("", None)
    print("2. S1 - Marker reads the documents ...")
    texts, marker_secs = run_marker(docs)
    ai_f, ai_i, gold_f, gold_i = {}, {}, {}, {}
    for d in docs:
        ai_f[d["id"]], ai_i[d["id"]] = read_fields(d, texts[d["file"]], me["gstin"], gst_master)
        gold_f[d["id"]], gold_i[d["id"]] = true_fields(d)
    print("3. S2 - Qwen 2.5 7B decides the accounts ...")
    dec = run_s2(docs, texts, parties, ai_f)
    ai_e = {d["id"]: entry(d["id"], ai_f[d["id"]], dec[d["id"]]) for d in docs}
    gold_e = {d["id"]: entry(d["id"], gold_f[d["id"]], d["decision"]) for d in docs}
    print("4. Books, adjustments and statements ...")
    ai = run_books("AI pipeline", docs, ai_f, ai_i, ai_e, parties)
    key = run_books("answer key", docs, gold_f, gold_i, gold_e, parties)
    # scores per step
    FIELDS = ["date", "number", "seller_gstin", "buyer_gstin", "taxable", "cgst", "sgst", "igst", "total"]
    s1 = []
    for d in docs:
        for k in FIELDS:
            s1.append({"doc": d["id"], "field": k, "ai": ai_f[d["id"]][k], "key": gold_f[d["id"]][k],
                       "ok": same(ai_f[d["id"]][k], gold_f[d["id"]][k], k in ("taxable", "cgst", "sgst", "igst", "total"))})
        gi = sorted((x["item"], x["qty"], x["rate"]) for x in gold_i[d["id"]])
        ii = sorted((x["item"], x["qty"], x["rate"]) for x in ai_i[d["id"]])
        s1.append({"doc": d["id"], "field": "item lines", "ai": "; ".join(f"{a} {q:g} x {r:g}" for a, q, r in ii) or "(none)",
                   "key": "; ".join(f"{a} {q:g} x {r:g}" for a, q, r in gi), "ok": gi == ii})
    s2 = []
    for d in docs:
        ok_dec = all(dec[d["id"]].get(k) == d["decision"][k] for k in ("account", "itc", "cash"))
        s2.append({"doc": d["id"], "ai_decision": f"{dec[d['id']]['account']} | itc={dec[d['id']]['itc']} | cash={dec[d['id']]['cash']}",
                   "key_decision": f"{d['decision']['account']} | itc={d['decision']['itc']} | cash={d['decision']['cash']}",
                   "decision_ok": ok_dec, "entry_ok": sorted(ai_e[d["id"]]) == sorted(gold_e[d["id"]]),
                   "ai_entry": ai_e[d["id"]], "key_entry": gold_e[d["id"]], "seconds": dec[d["id"]].get("seconds"),
                   "guard": dec[d["id"]].get("guard", "-"), "tries": dec[d["id"]].get("tries", [])})
    kf_ai, kf_key = key_figures(ai), key_figures(key)
    final = [{"item": k, "ai": kf_ai.get(k, 0.0), "key": kf_key.get(k, 0.0), "ok": abs(kf_ai.get(k, 0.0) - kf_key.get(k, 0.0)) < 0.01}
             for k in dict.fromkeys(list(kf_key) + list(kf_ai))]
    summary = {"s1_fields": [sum(x["ok"] for x in s1 if x["field"] != "item lines"), sum(1 for x in s1 if x["field"] != "item lines")],
               "s1_items": [sum(x["ok"] for x in s1 if x["field"] == "item lines"), len(docs)],
               "s2_decisions": [sum(x["decision_ok"] for x in s2), len(docs)], "s2_entries": [sum(x["entry_ok"] for x in s2), len(docs)],
               "final": [sum(x["ok"] for x in final), len(final)], "checks_ai": [sum(c["pass"] for c in ai["checks"]), len(ai["checks"])],
               "checks_key": [sum(c["pass"] for c in key["checks"]), len(key["checks"])], "marker_seconds": marker_secs,
               "s2_seconds": round(sum(x["seconds"] or 0 for x in s2), 1),
               "guard_fixed": sum(x["guard"] == "fixed on retry" for x in s2), "guard_blocked": sum(x["guard"].startswith("blocked") for x in s2), "total_seconds": round(time.perf_counter() - t_all, 1)}
    (OUT / "summary.json").write_text(json.dumps({"summary": summary, "s1": s1, "s2": s2, "final": final}, indent=1, default=_plain), encoding="utf-8")
    print("5. Evaluation pack ...")
    (PACK / "2_year_end_information.txt").write_text(NOTES, encoding="utf-8")
    write_workbook(docs, s1, s2, final, ai, key)
    write_report(docs, texts, s1, s2, final, ai, key, summary)
    print(json.dumps(summary, indent=1, default=_plain))
    if "--no-open" not in sys.argv:
        webbrowser.open(REPORT.as_uri())


def write_workbook(docs, s1, s2, final, ai, key):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    wb = Workbook()
    hd, yel = Font(bold=True), PatternFill("solid", fgColor="FFF4CC")
    ws = wb.active
    ws.title = "Read me"
    for r in ["MINI TEST - human evaluation (Sri Ganesh Traders, FY 2025-26)", "",
              "Folder 1_documents: the 10 documents exactly as the AI saw them (3 are scanned copies).",
              "File 2_year_end_information.txt: opening balances and year-end adjustments.", "",
              "Option A - judge the AI: on sheets S1 and S2, mark each AI answer Right / Wrong (yellow column).",
              "Option B - do it yourself first: on sheet 'Final accounts', type your own figures in the yellow column,",
              "           then unhide column D (answer key) to see the differences.", "",
              "Pipeline: S1 Marker reads the PDF -> S2 Qwen 2.5 7B + 5 past examples chooses the account -> code writes the entry",
              "-> accounting engine (code) posts, adjusts and prepares the statements."]:
        ws.append([r])
    ws["A1"].font = Font(bold=True, size=13)
    ws.column_dimensions["A"].width = 110
    a = wb.create_sheet("S1 Reading")
    a.append(["Document", "Field", "AI read", "Answer key", "AI = key?", "Your judgement (Right/Wrong)", "Comment"])
    for x in s1:
        a.append([x["doc"], x["field"], str(x["ai"]), str(x["key"]), "Yes" if x["ok"] else "NO", "", ""])
    b = wb.create_sheet("S2 Journal")
    b.append(["Document", "AI decision", "Correct decision", "Account", "AI Dr", "AI Cr", "Key Dr", "Key Cr", "Entry same?", "Your judgement (Right/Wrong)", "Comment"])
    for x in s2:
        accts = list(dict.fromkeys([e[0] for e in x["key_entry"]] + [e[0] for e in x["ai_entry"]]))
        for i, acc in enumerate(accts):
            ae = next((e for e in x["ai_entry"] if e[0] == acc), (acc, 0, 0))
            ke = next((e for e in x["key_entry"] if e[0] == acc), (acc, 0, 0))
            b.append([x["doc"] if i == 0 else "", x["ai_decision"] if i == 0 else "", x["key_decision"] if i == 0 else "", acc,
                      ae[1] or None, ae[2] or None, ke[1] or None, ke[2] or None, ("Yes" if x["entry_ok"] else "NO") if i == 0 else "", "", ""])
    c = wb.create_sheet("Adjustments (AI)")
    c.append(["Adjustment", "Rule", "Working", "Account", "Dr", "Cr", "Your judgement (Right/Wrong)"])
    for adj in ai["books"].adjustments:
        for i, (acc, dr, cr) in enumerate(adj.lines):
            c.append([adj.title if i == 0 else "", adj.rule if i == 0 else "", " | ".join(adj.working) if i == 0 else "", acc, dr or None, cr or None, ""])
    d = wb.create_sheet("Final accounts")
    d.append(["Item", "Your figure (type here)", "AI pipeline", "Answer key (hidden - unhide after you finish)", "You - key", "AI - key"])
    for i, x in enumerate(final, start=2):
        d.append([x["item"], None, round(x["ai"], 2), round(x["key"], 2), f'=IF(B{i}="","",B{i}-D{i})', f"=C{i}-D{i}"])
    d.column_dimensions["D"].hidden = True
    for sh in (a, b, c, d):
        for cell in sh[1]:
            cell.font = hd
            cell.alignment = Alignment(wrap_text=True, vertical="top")
        for col in sh.columns:
            sh.column_dimensions[col[0].column_letter].width = 22
        for row in sh.iter_rows(min_row=2):
            for cell in row:
                if "Your" in str(sh.cell(1, cell.column).value):
                    cell.fill = yel
                if isinstance(cell.value, float):
                    cell.number_format = "#,##,##0.00"
    a.column_dimensions["C"].width = b.column_dimensions["B"].width = b.column_dimensions["C"].width = 40
    c.column_dimensions["C"].width = 60
    d.column_dimensions["A"].width = 42
    wb.save(PACK / "3_human_evaluation.xlsx")


def write_report(docs, texts, s1, s2, final, ai, key, summary):
    f = lambda v: inr(v).replace("₹", "") if isinstance(v, (int, float)) else ("" if v is None else str(v))
    pct = lambda p: f"{p[0]}/{p[1]}"
    cards = ""
    for d in docs:
        img = msb.page_image(Path(d["file"]), dpi=60)
        from io import BytesIO
        buf = BytesIO()
        img.save(buf, "PNG")
        b64 = base64.b64encode(buf.getvalue()).decode()
        rows = "".join(f"<tr class='{'' if x['ok'] else 'bad'}'><td>{x['field']}</td><td>{f(x['ai'])}</td><td>{f(x['key'])}</td><td>{'✅' if x['ok'] else '❌'}</td></tr>"
                       for x in s1 if x["doc"] == d["id"])
        x2 = next(x for x in s2 if x["doc"] == d["id"])
        ent = lambda e: "".join(f"<div>{a}{' Dr' if dr else ''}<span>{f(dr) if dr else f(cr)}</span></div>" for a, dr, cr in e)
        cards += (f"<div class='doc'><div class='dh'><b>{d['id']}</b> · {d['kind'].replace('_', ' ')} · {d['party']}"
                  f"{' · <i>scanned copy</i>' if d['id'] in SCANNED else ''}</div><div class='dg'>"
                  f"<a href='mini_test_pack/1_documents/{Path(d['file']).name}' target='_blank'><img src='data:image/png;base64,{b64}' alt='{d['id']}'></a>"
                  f"<div><h4>S1 · what Marker read</h4><table><tr><th>Field</th><th>AI</th><th>Answer key</th><th></th></tr>{rows}</table>"
                  f"<h4>S2 · account decision {'✅' if x2['decision_ok'] else '❌'} · entry {'✅' if x2['entry_ok'] else '❌'}</h4>"
                  f"<div class='two'><div class='je'><b>AI</b> ({x2['ai_decision']}){ent(x2['ai_entry'])}</div>"
                  f"<div class='je'><b>Answer key</b> ({x2['key_decision']}){ent(x2['key_entry'])}</div></div></div></div></div>")
    fin = "".join(f"<tr class='{'' if x['ok'] else 'bad'}'><td>{x['item']}</td><td class='n'>{f(x['ai'])}</td><td class='n'>{f(x['key'])}</td>"
                  f"<td class='n'>{f(x['ai'] - x['key']) if not x['ok'] else ''}</td><td>{'✅' if x['ok'] else '❌'}</td></tr>" for x in final)
    def tacc(res, l, r):
        L, R = res["tpl"][l], res["tpl"][r]
        n = max(len(L), len(R))
        L, R = L + [("", None)] * (n - len(L)), R + [("", None)] * (n - len(R))
        return "<table class='tac'>" + "".join(f"<tr><td>{a}</td><td class='n'>{f(x)}</td><td>{b}</td><td class='n'>{f(y)}</td></tr>" for (a, x), (b, y) in zip(L, R)) + "</table>"
    def bs(res):
        side = lambda items: [(f"<b>{t}</b>", tot) for t, _, sub, tot in items]
        L, R = side(res["bsp"]["liabilities"]), side(res["bsp"]["assets"])
        n = max(len(L), len(R))
        L, R = L + [("", None)] * (n - len(L)), R + [("", None)] * (n - len(R))
        return ("<table class='tac'><tr><th>Liabilities</th><th>₹</th><th>Assets</th><th>₹</th></tr>" + "".join(
            f"<tr><td>{a}</td><td class='n'>{f(x)}</td><td>{b}</td><td class='n'>{f(y)}</td></tr>" for (a, x), (b, y) in zip(L, R))
            + f"<tr class='tot'><td>Total</td><td class='n'>{f(res['bsp']['total_liabilities'])}</td><td>Total</td><td class='n'>{f(res['bsp']['total_assets'])}</td></tr></table>")
    adj = "".join(f"<div class='adj'><b>{a.title}</b> <span>{a.rule}</span><ul>{''.join(f'<li>{w}</li>' for w in a.working)}</ul></div>" for a in ai["books"].adjustments)
    css = """:root{--ink:#1d2430;--navy:#12324f;--mute:#55616f;--line:#c9d2dc;--bg:#fff;--soft:#f5f8fb;--bad:#fdeeee;--g:#2f7a3b}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--ink:#e6edf7;--navy:#8cc4ff;--mute:#9aabc2;--line:#2c3c5a;--bg:#0d1526;--soft:#121d33;--bad:#3a1b1b;color-scheme:dark}}
body{font-family:"Segoe UI",Arial,sans-serif;color:var(--ink);background:var(--bg);margin:0;font-size:14px;line-height:1.45}
.w{max-width:1150px;margin:0 auto;padding:22px max(16px,env(safe-area-inset-left)) 50px max(16px,env(safe-area-inset-right))}
h1{color:var(--navy);margin:0;font-size:25px}.sub{color:var(--mute);margin:4px 0 14px}h2{color:var(--navy);border-bottom:2px solid var(--navy);padding-bottom:3px;margin:28px 0 10px;font-size:19px}
h4{margin:8px 0 4px;color:var(--navy);font-size:13.5px}.kpi{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px}
.k{background:var(--soft);border:1px solid var(--line);border-radius:8px;padding:9px 12px}.k b{display:block;font-size:20px;color:var(--navy)}.k span{color:var(--mute);font-size:12px}
table{border-collapse:collapse;width:100%;font-size:12.5px;margin:4px 0 10px}th,td{border:1px solid var(--line);padding:3px 7px;text-align:left;vertical-align:top}th{background:var(--soft);color:var(--navy)}
td.n{text-align:right;white-space:nowrap}tr.bad td{background:var(--bad)}tr.tot td{font-weight:700;border-top:2px solid var(--navy)}.tac td:nth-child(3){border-left:2px solid var(--navy)}
.doc{border:1px solid var(--line);border-radius:8px;margin:12px 0;overflow:hidden}.dh{background:var(--soft);padding:6px 12px;border-bottom:1px solid var(--line)}
.dg{display:grid;grid-template-columns:200px minmax(0,1fr);gap:14px;padding:10px 12px}.dg img{width:200px;border:1px solid var(--line);border-radius:4px}
@media (max-width:700px){.dg{grid-template-columns:1fr}}.two{display:grid;grid-template-columns:1fr 1fr;gap:10px}.je{background:var(--soft);border:1px solid var(--line);border-radius:6px;padding:6px 9px;font-size:12.5px}
.je div{display:flex;justify-content:space-between;gap:8px;border-bottom:1px dotted var(--line)}.adj{border-left:4px solid var(--navy);background:var(--soft);padding:6px 10px;margin:8px 0;border-radius:4px}.adj span{color:var(--mute);font-size:12px}.adj ul{margin:3px 0 0 18px;padding:0}
.box{border:1px solid var(--line);border-left:4px solid #b5741a;background:var(--soft);padding:9px 12px;border-radius:6px;margin:10px 0}.cols{display:grid;grid-template-columns:1fr 1fr;gap:14px}@media (max-width:800px){.cols{grid-template-columns:1fr}}"""
    s = summary
    html = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Mini Test — Sri Ganesh Traders</title><style>{css}</style></head><body><div class="w">
<h1>Mini test — 10 documents, the whole pipeline</h1>
<div class="sub">Sri Ganesh Traders (sole proprietor, Bengaluru) · FY 2025-26 · S1 Marker → S2 Qwen 2.5 7B + past examples → accounting engine → statements · total run time {s['total_seconds']:.0f} s</div>
<div class="kpi"><div class="k"><span>S1 fields read right</span><b>{pct(s['s1_fields'])}</b></div><div class="k"><span>S1 item lines right</span><b>{pct(s['s1_items'])}</b></div>
<div class="k"><span>S2 account decisions right</span><b>{pct(s['s2_decisions'])}</b></div><div class="k"><span>S2 journal entries exactly right</span><b>{pct(s['s2_entries'])}</b></div>
<div class="k"><span>Final figures = answer key</span><b>{pct(s['final'])}</b></div><div class="k"><span>Checks passed (AI books)</span><b>{pct(s['checks_ai'])}</b></div></div>
<div class="box"><b>Human evaluation:</b> open the folder <a href="mini_test_pack/">reports/mini_test_pack</a> — <b>1_documents</b> (what the AI saw), <b>2_year_end_information.txt</b>, and <b>3_human_evaluation.xlsx</b> (mark each AI answer Right/Wrong, or type your own final figures first and compare).</div>

<h2>1. Final figures: AI pipeline vs answer key</h2><table><tr><th>Item</th><th>AI pipeline ₹</th><th>Answer key ₹</th><th>Difference</th><th></th></tr>{fin}</table>

<h2>2. Each document: what the AI read and the entry it wrote</h2>{cards}

<h2>3. Year-end adjustments (AI pipeline books)</h2>{adj}

<h2>4. Statements prepared from the AI pipeline's books</h2>
<div class="cols"><div><h4>Trading A/c</h4>{tacc(ai, 'trading_dr', 'trading_cr')}</div><div><h4>Profit &amp; Loss A/c</h4>{tacc(ai, 'pl_dr', 'pl_cr')}</div></div>
<h4>Balance Sheet as at 31 March 2026</h4>{bs(ai)}
<h4>Checks</h4><table>{''.join(f"<tr><td>{'✅' if c['pass'] else '❌'}</td><td>{c['check']}</td><td>{c['detail']}</td></tr>" for c in ai['checks'])}</table>
<p style="color:var(--mute)">Script: scripts/mini_test.py · engine: scripts/accounts_engine.py · data: results/mini_test/</p>
</div></body></html>"""
    REPORT.write_text(html, encoding="utf-8")


if __name__ == "__main__":
    main()
