"""Raw books -> final accounts (17 Dec 2026).

The user: "in business you won't have everything detailed like ICAI. It will be somewhat in the books or in invoice form. Take real business
data, build the statements from journal to balance sheet, and match their answers." Real test: FreeCAD Project Association (Belgian non-profit)
publishes its raw monthly books (accounting-software payment reports + month-end balances), its VAT workbook and its filed accounts.

What a real accountant does, and what this module does:
  1. look at each document and say what it is          -> detect()      (opening statement / payment report / balance report / VAT workbook)
  2. read the figures out of it                         -> read_*()      (PDF text + the position of each amount on the page)
  3. put every payment under a heading (AI decides WHAT) -> classify_payment()  (rules here; an AI model can be compared at this step)
  4. build the trial balance; money received that is not itemised = closing cash - opening cash + money paid (code decides HOW MUCH)
  5. ask about what the documents cannot tell           -> questions (fees, exchange differences, assets that disappeared)
  6. final accounts with live formulas                  -> final_accounts_general (Non-profit: Income & Expenditure) + Receipts & Payments here
"""
import re
from datetime import date
from pathlib import Path

DOC_TYPES = ("opening statement", "payment report", "balance report", "VAT workbook")


# ---- 1. numbers and text --------------------------------------------------------------------------------------------------------------
def money(s):
    """'€1,234.56', '2 016,51 €', '0.00 €', '-€20.71', '(1,234.56)', '1.011,94' -> float; None if not an amount."""
    t = str(s).strip().replace(" ", " ").replace("\xa0", " ")
    neg = t.startswith("-") or t.startswith("(") or "-€" in t
    t = re.sub(r"[€$₹£()\-\s]|EUR|USD|INR", "", t)
    if not re.fullmatch(r"\d[\d.,]*", t or "x"):
        return None
    if "," in t and "." in t:
        dec = "," if t.rfind(",") > t.rfind(".") else "."
    elif "," in t:
        dec = None if re.fullmatch(r"\d{1,3}(,\d{3})+", t) else ","        # '1,234' = thousands; '1915,7542' / '0,5' = decimals
    elif "." in t:
        dec = None if re.fullmatch(r"\d{1,3}(\.\d{3})+", t) else "."    # '1.011' = thousands (European); '1915.7542' = decimals
    else:
        dec = None
    if dec == ",":
        t = t.replace(".", "").replace(",", ".")
    else:
        t = t.replace(",", "")
        if dec is None:
            t = t.replace(".", "")
    try:
        v = float(t)
    except ValueError:
        return None
    return -v if neg else v


def is_amount(line):
    """A money figure printed in a statement: always with 2 decimals ('€1,234.56', '2 016,51 €'). A row broken by a page break prints
    '€1 044 00' (no decimal point): not an amount."""
    l = line.strip()
    return bool(re.search(r"\d[.,]\d\d\s*€?\)?$", l)) and money(l) is not None and len(l) <= 22


def pdf_lines(path):
    import warnings
    warnings.filterwarnings("ignore")
    import fitz
    return [l.strip() for p in fitz.open(str(path)) for l in p.get_text().splitlines() if l.strip()]


def text_of(path):
    p = Path(path)
    if p.suffix.lower() == ".pdf":
        return "\n".join(pdf_lines(p))
    if p.suffix.lower() in (".md", ".txt", ".csv", ".html", ".htm"):
        return p.read_text(encoding="utf-8", errors="replace")
    if p.suffix.lower() in (".ods", ".xlsx", ".xls"):
        import pandas as pd
        try:
            sheets = pd.read_excel(p, sheet_name=None, header=None, engine="odf" if p.suffix.lower() == ".ods" else None)
        except Exception:
            return ""
        return "\n".join(" | ".join(str(x) for x in r if str(x) != "nan") for v in sheets.values() for r in v.values.tolist())
    return ""


DATE_WORDS = {"janvier": 1, "january": 1, "février": 2, "fevrier": 2, "february": 2, "mars": 3, "march": 3, "avril": 4, "april": 4, "mai": 5, "may": 5,
              "juin": 6, "june": 6, "juillet": 7, "july": 7, "août": 8, "aout": 8, "august": 8, "septembre": 9, "september": 9, "octobre": 10,
              "october": 10, "novembre": 11, "november": 11, "décembre": 12, "decembre": 12, "december": 12}


def find_date(text):
    """First date in the text: 2025-12-31, 31.12.2025, '1er janvier 2026', '1 January 2026'."""
    m = re.search(r"(20\d\d)-(\d\d)-(\d\d)", text)
    if m:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = re.search(r"(\d{1,2})(?:er|st|nd|rd|th)?\s+(" + "|".join(DATE_WORDS) + r")\s+(20\d\d)", text, re.I)
    if m:
        return date(int(m.group(3)), DATE_WORDS[m.group(2).lower()], int(m.group(1)))
    m = re.search(r"\b(\d{1,2})[./](\d{1,2})[./](20\d\d)\b", text)
    if m:
        return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    return None


# ---- 2. what is each document? ------------------------------------------------------------------------------------------------------
def detect(path):
    """(type, text). Types: opening statement / payment report / balance report / VAT workbook / other."""
    if Path(path).suffix.lower() in (".xlsx", ".xlsm"):
        import final_accounts_general as FG             # 18 Dec (user): a books workbook (trial balance / incomplete records) is NOT a
        if FG.is_template(path):                        # raw document - its words 'Payment', 'Opening', 'Closing' sent it to this reader
            return "books file", ""
    t = text_of(path)
    low = t.lower()
    if re.search(r"reverse-charged|case 55|case 71|\bvat\b.*\bq[1-4]\b|tva", low) and Path(path).suffix.lower() in (".ods", ".xlsx", ".xls"):
        return "VAT workbook", t
    if re.search(r"trial balance", low[:400]) and Path(path).suffix.lower() == ".pdf":
        return "trial balance", t
    if Path(path).suffix.lower() in (".md", ".csv", ".txt") and re.search(r"^\|?\s*(nr|no|sl)?.*\bdate\b.*\b(out|payments?|paid|debit)\b", low, re.M):
        return "cash book", t
    if re.search(r"opening", Path(path).stem.lower()) and re.search(r"balance sheet|patrimoine|bilan|assets", low):
        return "opening statement", t            # the user named it: the title inside may carry a wrong date (FreeCAD's 2022 sheet says 2023-12-31)
    if re.search(r"spending report|transaction report|payments? (report|register)|cash ?book", low) or \
            (re.search(r"\bdebit\b", low) and re.search(r"\bcredit\b", low) and len(re.findall(r"^20\d\d-\d\d-\d\d ", t, re.M)) >= 3):
        return "payment report", t
    if re.search(r"balance report|balance sheet|état du patrimoine|etat du patrimoine|statement of (assets|affairs)|bilan", low):
        head = low[:600]
        if re.search(r"bilan|état du patrimoine au|etat du patrimoine au|statement of affairs|opening", head) and not re.search(r"balance report|balance sheet \d", head):
            return "opening statement", t
        return "balance report", t
    return "other", t


# ---- 3. reading the figures -----------------------------------------------------------------------------------------------------------
def read_payments(path):
    """A payment / spending report: one row per payment. Amounts in the Credit column (money received back) are negative.
    The column is decided by where the amount sits on the page (halfway between the Debit and Credit headings)."""
    import warnings
    warnings.filterwarnings("ignore")
    import fitz
    flags, cut = [], 540.0
    for p in fitz.open(str(path)):
        ws = p.get_text("words")
        d = [w[2] for w in ws if w[4].lower().startswith("debit")]
        c = [w[2] for w in ws if w[4].lower().startswith("credit")]
        if d and c:
            cut = (d[0] + c[0]) / 2
        flags += [w[2] > cut for w in ws if is_amount(w[4])]
    flags = iter(flags)
    rows, cur, grand = [], None, None
    lines = pdf_lines(path)
    for i, l in enumerate(lines):
        if l.lower().startswith("grand total") or l.lower() == "total":
            nxt = lines[i + 1] if i + 1 < len(lines) else ""
            grand = money(nxt) if is_amount(nxt) else None
            break
        m = re.match(r"^(20\d\d-\d\d-\d\d) (.*)$", l)
        if m:
            cur = {"date": m.group(1), "description": m.group(2).strip(), "paid_from": ""}
            continue
        if is_amount(l):
            cr = next(flags, False)
            if cur is not None:
                v = money(l)
                cur["amount"] = -v if cr else v
                cur["column"] = "Credit (received back)" if cr else "Debit (paid)"
                rows.append(cur)
                cur = None
            continue
        if cur is None:
            continue
        if l in ("Split", "Transaction"):
            cur["paid_from"] = "several accounts (split)"
        elif re.fullmatch(r"(BNP|PayPal( EUR| USD)?|OpenCollective|Open Collective|Bank|Cash|Mastercard|Visa|Stripe)", l):
            cur["paid_from"] = l
        elif re.match(r"^\W?\d[\d ]* \d\d$", l) or re.match(r"^20\d\d \d\d \d\d ", l):
            # a row cut by a page break prints a broken copy ('€1 044 00', '2025 12 19 ...'): skip it
            continue
        else:
            cur["description"] += " " + l
    for r in rows:
        r["description"] = re.sub(r"\s+", " ", r["description"]).strip()
    return rows, grand


def read_pairs(text):
    """(label, amount) pairs from a statement: a label line followed by an amount line (PDF text) or 'label | amount' (tables)."""
    out = []
    lines = [l.strip(" |") for l in text.splitlines() if l.strip(" |")]
    for i, l in enumerate(lines):
        cells = [c.strip() for c in l.split("|") if c.strip()]
        if len(cells) >= 2:                      # markdown / table row: label | amount | label | amount
            for j in range(len(cells) - 1):
                if not is_amount(cells[j]) and is_amount(cells[j + 1]):
                    out.append((cells[j].strip("* "), money(cells[j + 1])))
            continue
        if is_amount(l) and i and not is_amount(lines[i - 1]):
            out.append((lines[i - 1].strip("* "), money(l)))
    return out


# statement lines -> (group in the final accounts, plain-English account name). Belgian 'Annexe 8' (simplified accounts of associations) + English.
STATEMENT_LABELS = [
    (r"immeubles|buildings?|land", "Property, plant and equipment", "Buildings"),
    (r"machines|installations|outillage|equipment|machinery|tools", "Property, plant and equipment", "Equipment (machines, installations, tools)"),
    (r"mobilier|matériel roulant|materiel roulant|furniture|vehicles?", "Property, plant and equipment", "Furniture and vehicles"),
    (r"^stocks?$|inventor", "Inventories", "Stock (merchandise)"),
    (r"créances|creances|receivables|debtors", "Trade receivables", "Amounts receivable"),
    (r"placements de trésorerie|placements de tresorerie|short-term investments|term deposits?|current investments", "Current investments", "Short-term investments (deposits)"),
    (r"fonds de roulement|valeurs disponibles|cash and bank|cash at bank|bank balances?|liquid", "Cash and bank", "Cash and bank balances"),
    (r"autres avoirs|other assets", "Other current assets", "Other assets"),
    (r"dettes financières|dettes financieres|borrowings|loans", "Short-term borrowings", "Borrowings"),
    (r"fournisseurs|suppliers|trade payables|creditors", "Trade payables", "Amounts owed to suppliers"),
    (r"membres|members", "Other current liabilities", "Amounts owed to members"),
    (r"fiscales|salariales|sociales?|taxes|tax payable|vat payable|duties", "Other current liabilities", "Taxes payable (VAT)"),
    (r"autres dettes|other liabilities|other payables", "Other current liabilities", "Other liabilities"),
]
SKIP_LABEL = r"^total|subsides promis|dons promis|autres droits|hypoth|garanties|guaranties|autres engagements|^engagements$|^droits$|^avoirs$|^dettes$|capitaux|equity|opening balance|retained|liabilities & equity"


def statement_lines(text):
    """{plain name: (group, amount)} from a statement of assets and liabilities (top-level lines only)."""
    out = {}
    for label, v in read_pairs(text):
        lab = label.strip().lower()
        if re.search(SKIP_LABEL, lab) or v is None:
            continue
        for rx, g, name in STATEMENT_LABELS:
            if re.search(rx, lab, re.I):
                if name not in out:                      # the first (top-level) line wins; sub-accounts follow it
                    out[name] = (g, round(v, 2), label.strip())
                break
    return out


def read_vat_workbook(path):
    """Quarterly VAT blocks: the VAT due for each quarter (case 71) and the return date. Belgian layout; other layouts -> []."""
    import pandas as pd
    p = Path(path)
    v = pd.read_excel(p, header=None, engine="odf" if p.suffix.lower() == ".ods" else None)
    out, cur = [], None
    for r in v.values.tolist():
        cells = [str(x).strip() for x in r if str(x) != "nan"]
        if not cells:
            continue
        m = re.match(r"^(Q[1-4])\s*[–-]\s*(\d\d)\.(\d\d)\.(20\d\d)", cells[0])
        if m:
            cur = {"quarter": m.group(1), "return_date": date(int(m.group(4)), int(m.group(3)), int(m.group(2)))}
            out.append(cur)
            continue
        if cur is None:
            continue
        joined = " ".join(cells).lower()
        num = next((float(c) for c in reversed(cells) if re.fullmatch(r"-?\d+(\.\d+)?", c)), None)
        if "case 71" in joined:
            cur["vat_due"] = round(num or 0, 2)
        elif "case 55" in joined:
            cur["reverse_charge_vat"] = round(num or 0, 2)
        elif "case 59" in joined:
            cur["vat_paid_on_purchases"] = round(num or 0, 2)
    return [q for q in out if "vat_due" in q]


def read_trial_balance(path):
    """A trial balance printed as PDF (accounting software report): one row per account = optional code, name, then 2 / 4 / 6 amounts
    (closing Dr/Cr; or opening, period, closing Dr/Cr). Returns rows with the closing debit / credit, and the report's own totals.
    17 Dec 2026: Kerala panchayat ILGMS trial balance (358 heads); an account is really called 'Total Sanitation Campaign', so only a line
    that is exactly 'Total' ends the table."""
    NUM = re.compile(r"-?\d[\d,]*\.\d\d")
    lines = pdf_lines(path)
    rows, cur, totals = [], None, None
    for i, l in enumerate(lines):
        if re.fullmatch(r"\d{4,10}", l):                                     # an account code starts a row
            if cur:
                rows.append(cur)
            cur = {"code": l, "name": "", "nums": []}
            continue
        if l.lower() in ("total", "grand total"):
            if cur:
                rows.append(cur)
            cur = None
            totals = [money(x) for x in lines[i + 1:i + 7] if NUM.fullmatch(x.strip())]
            break
        if cur is None or re.match(r"^(Digitally signed|Date:|Reason:|Location:|Page No|Page \d)", l, re.I):
            continue
        nums = NUM.findall(l)
        txt = NUM.sub("", l).strip()
        if txt and not cur["nums"]:
            cur["name"] = (cur["name"] + " " + txt).strip()
        cur["nums"] += [money(x) for x in nums]
    if cur:
        rows.append(cur)
    out = []
    for r in rows:
        n = r["nums"]
        if len(n) < 2:
            continue
        cd, cc = n[-2], n[-1]                       # the last two amounts = closing debit, closing credit
        out.append({"code": r["code"], "account": re.sub(r"\s+", " ", r["name"]), "debit": round(cd, 2), "credit": round(cc, 2),
                    "opening_dr": n[0] if len(n) == 6 else None, "opening_cr": n[1] if len(n) == 6 else None})
    return out, totals


# 18 Dec 2026 fix 1: the account CODE says what an account is. Indian local bodies use the National Municipal Accounts Manual (NMAM) chart:
# 1 income, 2 expenditure, 3 liabilities, 4 assets, and the next digits the head. Reading only the NAME put 'Black Topped Roads' nowhere and
# 'Property Tax on Residential Buildings' under buildings (Kerala panchayat FY2025-26: 83 of 358 accounts unplaced).
NMAM = [("110", "Revenue from operations (other)"), ("11", "Revenue from operations (other)"), ("13", "Revenue from operations (other)"),
        ("14", "Revenue from operations (other)"), ("15", "Revenue from operations (other)"), ("16", "Revenue from operations (other)"),
        ("17", "Other income"), ("18", "Other income"),
        ("21", "Employee benefits"), ("24", "Finance costs"), ("25", "Grants and programme payments"), ("272", "Depreciation"),
        ("27", "Bad debts and provisions"), ("22", "Other expenses"), ("23", "Other expenses"), ("26", "Other expenses"), ("28", "Other expenses"),
        ("310", "Capital"), ("311", "Reserves and surplus"), ("312", "Reserves and surplus"), ("32", "Grants and funds for specific purposes"),
        ("33", "Long-term borrowings"), ("34", "Other current liabilities"), ("35", "Other current liabilities"),
        ("410", "Property, plant and equipment"), ("411", "Accumulated depreciation"), ("42", "Non-current investments"),
        ("430", "Inventories"), ("431", "Trade receivables"), ("44", "Other current assets"), ("45", "Cash and bank"), ("46", "Loans and advances")]


def group_from_code(code):
    return next((g for pre, g in NMAM if str(code).startswith(pre)), None)


def is_nmam_chart(rows):
    """7-digit codes whose first digit is 1-4 on (nearly) every account, with all four classes present."""
    codes = [r["code"] for r in rows if r.get("code")]
    ok = [c for c in codes if re.fullmatch(r"[1-4]\d{6}", c)]
    return len(codes) >= 20 and len(ok) >= 0.95 * len(codes) and {c[0] for c in ok} == {"1", "2", "3", "4"}


def build_from_trial_balance(path, answers=None):
    """Trial balance PDF -> case for the final-accounts engine (closing balances; the engine groups each account by its NAME)."""
    answers = answers or {}
    rows, totals = read_trial_balance(path)
    t = text_of(path)
    head = t[:400]
    m = re.search(r"^(.*?(panchayat|municipal|corporation|ltd|limited|llp|association|trust|society|traders|enterprises)[^\n]*)", head, re.I | re.M)
    name = re.sub(r"\s+office$", "", m.group(1).strip(), flags=re.I) if m else Path(path).stem
    d = re.findall(r"(20\d\d-\d\d-\d\d)", head)
    year_end = d[-1] if d else ""
    kind = answers.get("type") or ("Non-profit" if re.search(r"panchayat|municipal|trust|society|association|foundation", name, re.I) else "")
    nmam = is_nmam_chart(rows) and not answers.get("names_only")
    tb = [{"account": f"{r['account']} ({r['code']})", "debit": r["debit"], "credit": r["credit"],
           "group": (answers.get("groups") or {}).get(r["code"]) or (group_from_code(r["code"]) if nmam else "") or ""}
          for r in rows if r["debit"] or r["credit"]]
    dr, cr = round(sum(r["debit"] for r in rows), 2), round(sum(r["credit"] for r in rows), 2)
    notes = (["Account codes follow the National Municipal Accounts Manual chart (1 income, 2 expenditure, 3 liabilities, 4 assets): "
              "each account is grouped by its code, not by its name."] if nmam else []) + [f"Trial balance read from {Path(path).name}: {len(rows)} accounts, closing debits {dr:,.2f} = credits {cr:,.2f}"
             + (f"; the report's own totals {totals[-2]:,.2f} / {totals[-1]:,.2f}" if totals and len(totals) >= 2 else "")]
    case = {"business": {"type": kind, "name": name, "year_end": "-".join(reversed(year_end.split("-"))) if year_end else "", "currency": "₹"},
            "trial_balance": tb, "journal": [], "adjustments": [], "partners": []}
    return {"case": case, "rows": rows, "totals": totals, "notes": notes, "dr": dr, "cr": cr}


def _date(s):
    """'2023.01.04', '2023/03.02' (a typing slip in the real ledger), '2023-01-04', '04/01/2023' -> 'YYYY-MM-DD'."""
    m = re.search(r"(20\d\d)[./-](\d{1,2})[./-](\d{1,2})", s)
    if m:
        return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    m = re.search(r"(\d{1,2})[./-](\d{1,2})[./-](20\d\d)", s)
    return f"{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}" if m else ""


def read_cashbook(path):
    """A cash book kept as a table (markdown / CSV): Date, Description, Currency, In, Out (+ 'Info' rows with month-end balances).
    Returns payments, receipts, balance reports [{date, parts: [(account, amount, currency)], total_usd}] and the exchange rates
    implied by each balance report (its parts in EUR and USD plus its USD total -> USD per EUR)."""
    rows = []
    for l in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
        if l.strip().startswith("|"):
            rows.append([c.strip() for c in l.strip().strip("|").split("|")])
        elif "," in l and Path(path).suffix.lower() == ".csv":
            rows.append([c.strip() for c in l.split(",")])
    hi = next((i for i, r in enumerate(rows) if any(re.fullmatch(r"date", c, re.I) for c in r)), None)
    if hi is None:
        return {"payments": [], "receipts": [], "reports": []}
    h = [c.lower() for c in rows[hi]]
    col = lambda *names: next((i for i, c in enumerate(h) if c in names), None)
    cD, cT, cDesc, cCur, cInfo, cIn, cOut = col("date"), col("type"), col("description", "particulars", "narration"), col("currency", "cur"), \
        col("info", "balance"), col("in", "receipts", "received", "credit"), col("out", "payments", "paid", "debit")
    pays, recs, reps, recurring = [], [], [], []
    for r in rows[hi + 1:]:
        if len(r) < len(h) or set("".join(r)) <= set("-: "):
            continue
        desc = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", r[cDesc])            # markdown links -> their text
        desc = re.sub(r"\*+", "", desc).strip()
        cur = (r[cCur] if cCur is not None else "").upper()
        typ = (r[cT] if cT is not None else "").lower()
        d = _date(r[cD])
        out = money(r[cOut]) if cOut is not None and r[cOut] else None
        inn = money(r[cIn]) if cIn is not None and r[cIn] else None
        if typ == "info" or (out is None and inn is None):
            if re.search(r"recurring payments", desc, re.I):
                # 18 Dec fix 2: a summary of the month's regular payments. Payees that also have their own payment row are NOT added again
                # (Adrian / Concretedog / the chair's stipend appear both ways); the others are (Codeberg 10 USD a month); 'TBD' = amount not known.
                for payee, v, c in re.findall(r"([A-Za-z0-9][\w .]*?):\s*([\d.,]+|TBD)\s*(USD|EUR|INR)?", desc.split(":", 1)[-1]):
                    recurring.append({"date": d, "payee": payee.strip(), "amount_cur": money(v) if v != "TBD" else None, "currency": (c or cur or "").upper()})
                continue
            if re.search(r"\breport\b", desc, re.I):
                parts = [(a.strip(), money(v), c.upper()) for a, v, c in re.findall(r"([A-Za-z][\w ]*?):\s*([\d.,]+)\s*(?:\(\w+\)\s*)?(USD|EUR|INR)", desc)]
                parts = [(a, v, c) for a, v, c in parts if v is not None and a.lower() not in ("gain", "loss")]
                total = money(r[cInfo]) if cInfo is not None and r[cInfo] else None
                usd = sum(v for a, v, c in parts if c == "USD")
                eur = sum(v for a, v, c in parts if c == "EUR")
                rate = round((total - usd) / eur, 4) if total and eur else None     # USD per 1 EUR
                reps.append({"date": d, "label": desc.split(":")[0][:40], "parts": parts, "total_usd": total, "usd_per_eur": rate})
            continue
        if out:
            pays.append({"date": d, "description": desc, "paid_from": re.search(r"via (\w+)", desc).group(1) if re.search(r"via (\w+)", desc) else "",
                         "currency": cur, "amount_cur": out, "column": "Out", "file": Path(path).name})
        if inn:
            recs.append({"date": d, "description": desc, "currency": cur, "amount_cur": inn, "file": Path(path).name})
    own = " ".join(p["description"].lower() for p in pays)
    tbd = sorted({r["payee"] for r in recurring if r["amount_cur"] is None})
    for r in recurring:
        first = r["payee"].lower().split()[0]
        if r["amount_cur"] is None or first in own:
            continue
        pays.append({"date": r["date"], "description": f"{r['payee']} (recurring payment, listed only in the month's summary line)",
                     "paid_from": "", "currency": r["currency"], "amount_cur": r["amount_cur"], "column": "Out (recurring)", "file": Path(path).name})
    only_summary = sorted({r["payee"] for r in recurring if r["amount_cur"] is not None and r["payee"].lower().split()[0] not in own})
    return {"payments": pays, "receipts": recs, "reports": reps, "tbd": tbd, "only_summary": only_summary}


# ---- 4. every payment under a heading (the AI step; rules first) --------------------------------------------------------------------
# A non-profit's headings (Belgian Annexe 8 / Indian NGO Income & Expenditure): remuneration, services and supplies, grants and programme payments.
PAY_RULES = [
    (r"stipend for (the )?(fpa )?(chair|president|treasurer|secretary|board)|salar(y|ies)|payroll|wages", "Employee benefits",
     "remuneration of the organisation's own officers / staff"),
    (r"\bgrant\b|bount(y|ies)|bugfix|reward|\bgsoc\b|mentor|stipend|travel|liaison|coordinat|triage|maintenance|release support|development|"
     r"refactor|documentation|translation review|ecosystem|technical lead|infrastructure management|blog content|blog|wiki|manual|homebrew|"
     r"payment to [a-z]|\bfor (the )?[a-z]+ (project|work)\b|^[a-z0-9_-]+ - ", "Grants and programme payments",
     "money paid to people for FreeCAD work (grants, contracts, bounties, travel support)"),
    (r"donation to|monthly donation", "Grants and programme payments", "a donation given to another organisation"),
    (r"hosting|server|domain|mailbox|subscription|software|licen[cs]e|certificate|e-invoic|1password|digitalocean|gandi|codeberg|"
     r"sticker|t-shirt|print|merch|room|venue|catering|coffee|restaurant|dinner|lunch|pizza|tanneurs|lefevere|bavet|fosdem|freecad day|"
     r"official translation|notary|accountant|bank (fee|charge)|insurance|postage|shipping|iso\b|standard|\[purchase\]|purchase", "Other expenses",
     "services and supplies bought for the organisation (hosting, software, events, printing)"),
    (r"paiement par carte|card payment|credit card", "Other expenses", "a card bill: what was bought is not in the report"),
    (r"reimburse", "Other expenses", "costs paid by a volunteer and paid back (services and supplies)"),
    (r"#\s?\d{2,4}", "Grants and programme payments", "work on the project paid against an issue number (#...)"),
]


def classify_payment(desc):
    """(group, reason). The order matters: officers' stipends before other stipends; event costs after grants (a FOSDEM *travel grant* is a grant)."""
    d = desc.lower()
    if re.search(r"fosdem|freecad day", d) and not re.search(r"travel|grant", d):
        return "Other expenses", "event costs (room, catering) - services and supplies"
    for rx, g, why in PAY_RULES:
        if re.search(rx, d):
            return g, why
    return None, "not sure"


# ---- 5. the whole folder -> a case for the final-accounts engine ----------------------------------------------------------------------
def read_folder(folder):
    folder = Path(folder)
    files = sorted(f for f in folder.rglob("*") if f.is_file() and f.suffix.lower() in (".pdf", ".md", ".txt", ".ods", ".xlsx", ".xls", ".csv", ".html"))
    docs, payments, balances, opening, vat = [], [], [], None, []
    for f in files:
        try:
            typ, t = detect(f)
        except Exception as e:
            docs.append({"file": f.name, "type": "unreadable", "detail": str(e)[:120]})
            continue
        d = {"file": f.name, "type": typ, "date": find_date(t)}
        if typ == "payment report":
            rows, grand = read_payments(f)
            s = round(sum(r["amount"] for r in rows), 2)
            d.update(rows=len(rows), total=s, report_total=grand, agrees=grand is not None and abs(s - grand) < 0.01)
            for r in rows:
                r["file"] = f.name
            payments += rows
        elif typ in ("balance report", "opening statement"):
            d["lines"] = statement_lines(t)
            d["pairs"] = read_pairs(t)
            if typ == "opening statement":
                opening = d
            else:
                balances.append(d)
        elif typ == "VAT workbook":
            vat = read_vat_workbook(f)
            d["quarters"] = len(vat)
        elif typ == "cash book":
            cb = read_cashbook(f)
            reps = [r for r in cb["reports"] if r["usd_per_eur"]]
            def rate_for(day):                  # the first month-end report on or after the payment (else the last one)
                nxt = [r for r in reps if r["date"] >= day]
                return (nxt[0] if nxt else reps[-1])["usd_per_eur"] if reps else None
            for x in cb["payments"] + cb["receipts"]:
                r = rate_for(x["date"]) if x["currency"] == "USD" else None
                x["amount"] = round(x["amount_cur"] / r, 2) if r else x["amount_cur"]
                x["paid_from"] = (x.get("paid_from", "") + (f" (USD {x['amount_cur']:,.2f} at {r} USD/EUR)" if r else "")).strip()
            payments += cb["payments"]
            if cb.get("tbd"):
                d["tbd"] = cb["tbd"]
            if cb.get("only_summary"):
                d["only_summary"] = cb["only_summary"]
            if reps:
                last = reps[-1]
                rd = date.fromisoformat(last["date"])
                month_end = date(rd.year, rd.month, 1).fromordinal(date(rd.year, rd.month, 1).toordinal() - 1)   # 'December report' dated 8 Jan
                cash = sum(v if c == "EUR" else v / last["usd_per_eur"] for a, v, c in last["parts"])
                balances.append({"file": f.name, "type": "balance report", "date": month_end, "closing": True, "pairs": [],
                                 "lines": {"Cash and bank balances": ("Cash and bank", round(cash, 2), last["label"])},
                                 "rates": [(r["label"], r["usd_per_eur"]) for r in reps]})
            d.update(rows=len(cb["payments"]), total=round(sum(x["amount"] for x in cb["payments"]), 2), report_total=None, agrees=True,
                     reports=len(cb["reports"]), receipts=len(cb["receipts"]))
        docs.append(d)
    return {"docs": docs, "payments": payments, "balances": balances, "opening": opening, "vat": vat, "folder": folder}


def is_raw_books(folder):
    """A folder of raw documents (opening statement + payment reports) rather than invoices or a books template."""
    p = Path(str(folder).strip('"'))
    if p.is_file() and p.suffix.lower() == ".pdf":
        try:
            return detect(p)[0] == "trial balance"
        except Exception:
            return False
    if not p.is_dir():
        return False
    kinds = []
    for f in sorted(p.rglob("*"))[:80]:
        if f.is_file() and f.suffix.lower() in (".pdf", ".md", ".ods", ".xlsx"):
            try:
                kinds.append(detect(f)[0])
            except Exception:
                pass
    if "books file" in kinds:
        return False                                    # books workbooks go to the final-accounts engine, one set per file
    return ("payment report" in kinds or "cash book" in kinds) and ("opening statement" in kinds or "balance report" in kinds or "cash book" in kinds)


def build_case(folder, answers=None):
    """Raw documents -> {case for final_accounts_general, receipts & payments, questions, notes, payments with headings}."""
    answers = answers or {}
    R = read_folder(folder)
    qs, notes = [], []
    op = R["opening"]
    if op is None:
        qs.append("I found no opening statement of assets and liabilities (last year's balance sheet). Please attach it: the opening balances come from it.")
    open_lines = (op or {}).get("lines", {})
    open_date = (op or {}).get("date")
    # the year-end statement: the latest balance report that lists statement lines (stock, investments...)
    full = [b for b in R["balances"] if b.get("date") and (len(b["lines"]) >= 2 or b.get("closing"))]
    close = max(full, key=lambda b: b["date"]) if full else None
    year_end = close["date"] if close else max((b["date"] for b in R["balances"] if b.get("date")), default=None)
    if close is None:
        qs.append("I found no year-end balance sheet (stock, investments, bank balances at the year end). Please attach it.")
    close_lines = (close or {}).get("lines", {})
    if open_date and year_end and open_date >= year_end:
        notes.append(f"The opening statement ({op['file']}) is dated {open_date} in its own title, which is not before the year end {year_end}: "
                     f"I took it as the position at the START of the year (1 Jan {year_end.year}).")
        qs.append(f"Your opening balance sheet says '{open_date}' in its title, but it should be the position at the start of {year_end.year}. "
                  "I have used it as the opening position - is that right?")
        open_date = None
    first = open_date or (date(year_end.year, 1, 1) if year_end else None)

    for b_ in R["balances"]:
        if b_.get("rates"):
            rs = [r for _, r in b_["rates"]]
            notes.append(f"Foreign currency: US-dollar payments and balances were turned into euros at the rate each month-end report of the cash book implies "
                         f"(its parts in EUR and USD and its USD total): {min(rs)} to {max(rs)} USD per EUR. Year-end rate used: {b_['rates'][-1][1]}.")
            if not answers.get("fx_answered"):
                qs.append(f"I turned US dollars into euros at the rates your own monthly reports imply ({min(rs)}-{max(rs)} USD per EUR). "
                          "Is that right, or do you use another rate (for example the bank's or the ECB's)?")
    tbd = sorted({x for d_ in R["docs"] for x in d_.get("tbd", [])})
    if tbd and not answers.get("tbd_answered"):
        qs.append("Your cash book lists regular bills with no amount ('TBD'): " + ", ".join(tbd) + ". What did they cost in the year? "
                  "Until you tell me they are not in the payments.")
    only = sorted({x for d_ in R["docs"] for x in d_.get("only_summary", [])})
    if only and not answers.get("summary_answered"):
        qs.append("These regular payments appear only in the monthly summary lines, not as payment rows, so I added them: " + ", ".join(only)
                  + ". If any of them is the same as a payment row under another name (for example a stipend), tell me and I will take it out.")
    # payments of the year only
    pays = [p for p in R["payments"] if not first or not year_end or first.isoformat() <= p["date"] <= year_end.isoformat()]
    unsure = []
    for p in pays:
        g, why = classify_payment(p["description"])
        given = (answers.get("payment_groups") or {}).get(p["description"])
        if given:
            g, why = given, "as you told me"
        p["group"], p["why"] = g or "Other expenses", why
        if g is None:
            unsure.append(p["description"])
    if unsure:
        qs.append(f"I was not sure where {len(unsure)} payment(s) go, so I put them under Other expenses: " + "; ".join(sorted(set(unsure))[:6])
                  + ". Tell me if any is a grant, remuneration or an asset bought.")

    # ---- trial balance at the year end
    tb, adj = [], []
    def add(acc, group, dr=0.0, cr=0.0):
        net = round(dr - cr, 2)                       # a negative payment (money received back) goes to the credit side
        tb.append({"account": acc, "group": group, "debit": net if net > 0 else 0, "credit": -net if net < 0 else 0})

    cash_close = sum(v for g, v, _ in close_lines.values() if g == "Cash and bank")
    inv_close = sum(v for g, v, _ in close_lines.values() if g == "Current investments")
    opening_net = 0.0
    for name, (g, v, label) in open_lines.items():
        asset = g in ("Property, plant and equipment", "Inventories", "Trade receivables", "Current investments", "Cash and bank", "Other current assets")
        opening_net += v if asset else -v
        if not v and name not in [n for n in close_lines]:
            continue
        if g in ("Cash and bank", "Current investments"):
            continue                                                      # bank and deposits: the year-end balance goes in the trial balance
        if g == "Inventories":
            add("Opening stock (merchandise)", "Opening stock", dr=v)       # closing stock comes as a year-end adjustment
            continue
        if g == "Property, plant and equipment":
            cv = close_lines.get(name, (g, v, ""))[1]
            add(name, g, dr=cv)
            if abs(cv - v) >= 0.01:
                notes.append(f"{name}: {v:,.2f} at the start, {cv:,.2f} at the year end; the difference {cv - v:,.2f} was bought during the year "
                             "(the payment is not in the payment reports). No depreciation is in the books.")
            continue
        if g == "Other current liabilities" and re.search(r"tax|vat", name, re.I):
            continue                                                      # worked out with the VAT workbook below
        if asset:
            add(name, g, dr=v)
            if name not in close_lines and v:
                choice = str(answers.get("other_assets") or "").lower()
                if choice.startswith("collect"):
                    adj.append({"type": "entry", "account": "Cash and bank balances", "other_account": name, "amount": v,
                                "text": f"{name} {v:,.2f} collected in cash during the year (as you told me)"})
                    notes.append(f"{name} {v:,.2f}: collected in cash (your answer).")
                else:
                    add(f"{name} written off", "Other expenses")             # nil in the trial balance; the adjustment fills it
                    adj.append({"type": "entry", "account": f"{name} written off", "other_account": name, "amount": v,
                                "text": f"{name} {v:,.2f} at the start is not in the year-end balance sheet: written off"})
                    if not choice:
                        qs.append(f"'{label}' of {v:,.2f} was in the opening balance sheet but is not in the year-end one. Was it A) collected in cash, "
                                  f"B) written off / lost (for example money stuck on a closed platform)? I have assumed B.")
        else:
            add(name, g, cr=v)
    for name, (g, v, label) in close_lines.items():
        if g in ("Cash and bank", "Current investments"):
            add(name, g, dr=v)
        elif g == "Property, plant and equipment" and name not in open_lines:
            add(name, g, dr=v)
            notes.append(f"{name} {v:,.2f}: new at the year end (bought during the year).")

    # VAT: what was due for the year's quarters; the last quarter is still unpaid at the year end
    vat_open = sum(v for n, (g, v, _) in open_lines.items() if g == "Other current liabilities" and re.search(r"tax|vat", n, re.I))
    if R["vat"]:
        due = round(sum(q["vat_due"] for q in R["vat"]), 2)
        unpaid = round(sum(q["vat_due"] for q in R["vat"] if year_end and q["return_date"] > year_end), 2)
        paid = round(vat_open + due - unpaid, 2)
        add("VAT that cannot be reclaimed (reverse charge on services from abroad)", "Other expenses", dr=due)
        add("Taxes payable (VAT)", "Other current liabilities", cr=unpaid)
        notes.append(f"VAT: due for the year {due:,.2f} (sum of the quarters' 'amount to be paid', case 71); still unpaid at the year end "
                     f"{unpaid:,.2f} (returns filed after {year_end}); so paid in the year {paid:,.2f} = opening {vat_open:,.2f} + due - unpaid. "
                     "The VAT payments are not in the payment reports.")
    else:
        paid = 0.0
        if vat_open:
            add("Taxes payable (VAT)", "Other current liabilities", cr=vat_open)
            qs.append(f"Taxes payable of {vat_open:,.2f} at the start: were they paid during the year, and is any VAT owed at the year end? Attach the VAT returns if you have them.")

    # payments by heading
    by = {}
    for p in pays:
        k = (p["group"], p["why"])
        by[k] = round(by.get(k, 0) + p["amount"], 2)
    for (g, why), v in sorted(by.items(), key=lambda kv: kv[0]):
        label = {"Employee benefits": "Remuneration (officers' stipends)", "Grants and programme payments": "Grants and programme payments"}.get(g, "")
        add(label or f"Services and supplies: {why.split(' - ')[0][:60]}", g, dr=v)

    fees = float(answers.get("fees") or 0)
    if fees:
        add("Bank, PayPal and platform fees", "Other expenses", dr=fees)
    fx = float(answers.get("exchange_loss") or 0)
    if fx:
        add("Exchange difference on foreign-currency balances", "Other expenses", dr=fx) if fx > 0 else add("Exchange difference on foreign-currency balances", "Other income", cr=-fx)

    # capital fund = opening net assets; money received = the figure that makes the bank balances agree
    add("Capital fund (opening net assets)", "Capital", cr=opening_net)
    dr = sum(r["debit"] for r in tb)
    cr = sum(r["credit"] for r in tb)
    received = round(dr - cr, 2)
    add("Donations received (worked out from the bank balances)", "Donations received", cr=received)
    if not answers.get("fees_answered"):
        qs.append("Donations arrive through platforms (PayPal, Open Collective, GitHub, Stripe) that keep a fee. The payment reports show only what was paid out, "
                  "so donations here are NET of fees and bank charges. Do you have the platforms' fee totals for the year? (Type the total, or 0.)")
    if not answers.get("fx_answered"):
        usd = [p for p in R["payments"] if "USD" in p.get("paid_from", "")] or [b for b in R["balances"] if any("USD" in str(x[0]) for x in b["pairs"])]
        if usd:
            qs.append("Some money is held in US dollars (PayPal USD, Open Collective). Changes in the exchange rate are not in the payment reports, so they are "
                      "inside the donations figure. Do you know the exchange gain or loss for the year? (Type it, or 0.)")

    # closing stock: a year-end adjustment
    stock_close = sum(v for g, v, _ in close_lines.values() if g == "Inventories")
    if any(g == "Inventories" for g, _, _ in open_lines.values()) or stock_close:
        adj.append({"type": "closing_stock", "account": "Closing stock (merchandise)", "amount": stock_close,
                    "text": f"Closing stock {stock_close:,.2f} (year-end balance sheet)"})

    ftxt = detect(next(R["folder"].rglob(op["file"])))[1] if op else ""
    m = re.search(r"([A-Z][\w' ]+(?:association|foundation|trust|society|asbl|aisbl)[\w ]*)", ftxt, re.I)
    name = (m.group(1).strip() if m else "") or "The organisation"
    cur = "€" if "€" in ftxt or any("€" in str(p) for p in (close or {}).get("pairs", [])) else "₹"
    case = {"business": {"type": "Non-profit", "name": name, "year_end": year_end.strftime("%d-%m-%Y") if year_end else "", "currency": cur},
            "trial_balance": tb, "journal": [], "adjustments": adj, "partners": []}
    rp = {"opening_cash": round(sum(v for g, v, _ in open_lines.values() if g in ("Cash and bank", "Current investments")), 2),
          "closing_cash": round(cash_close + inv_close, 2), "received": received, "vat_paid": paid, "fees": fees, "fx": fx,
          "payments_by_group": {}, "equipment_bought": round(sum(close_lines.get(n, (0, 0))[1] - v for n, (g, v, _) in open_lines.items()
                                                                 if g == "Property, plant and equipment"), 2)}
    for p in pays:
        rp["payments_by_group"][p["group"]] = round(rp["payments_by_group"].get(p["group"], 0) + p["amount"], 2)
    return {"case": case, "rp": rp, "questions": qs, "notes": notes, "payments": pays, "docs": R["docs"], "opening": op, "close": close}


def run_folder(folder, outdir, answers=None, name="final_accounts.xlsx"):
    """Raw documents -> final accounts workbook (Income & Expenditure, Balance Sheet, Receipts & Payments, payment ledger, documents read)."""
    import final_accounts_general as FG
    b = build_case(folder, answers)
    m = FG.model_from(b["case"])
    m.notes += b["notes"]
    out = Path(outdir) / name
    FG.write_excel(m, out)
    add_raw_sheets(out, m, b)
    return m, out, b


def add_raw_sheets(path, m, b):
    """Payments ledger (every payment, its heading and why), Receipts & Payments account (formulas over the ledger), Documents read."""
    from openpyxl import load_workbook
    from openpyxl.styles import Font, PatternFill
    B, H, NOTE, BLUE = Font(bold=True), PatternFill("solid", fgColor="E8EEF8"), Font(italic=True, color="7A5B00"), Font(color="1F4E9E")
    NUM = '#,##0.00;(#,##0.00);"-"'
    cur = m.biz.get("currency") or "₹"
    wb = load_workbook(path)
    pl = wb.create_sheet("Payments ledger", 0)
    pl.append(["Every payment read from the payment reports, with the heading it was put under and why"])
    pl["A1"].font = Font(bold=True, size=12)
    pl.append(["Blue = read from your documents. Negative = money received back (Credit column of the report)."])
    pl["A2"].font = NOTE
    pl.append(["Date", "Description", "Paid from", "Amount " + cur, "Heading", "Why", "Document"])
    for c in pl[3]:
        c.font, c.fill = B, H
    for p in b["payments"]:
        pl.append([p["date"], p["description"], p.get("paid_from", ""), p["amount"], p["group"], p["why"], p.get("file", "")])
        pl[f"D{pl.max_row}"].font = BLUE
        pl[f"D{pl.max_row}"].number_format = NUM
    last = pl.max_row
    pl.append(["Total", None, None, f"=ROUND(SUM(D4:D{last}),2)"])
    pl[f"D{pl.max_row}"].number_format = NUM
    for col, w in zip("ABCDEFG", (11, 60, 18, 14, 28, 50, 40)):
        pl.column_dimensions[col].width = w

    rp = wb.create_sheet("Receipts & Payments", 1)
    r = b["rp"]
    rp.append([f"{m.biz.get('name')}: Receipts and Payments account (cash basis) for the year ended {m.biz.get('year_end')}"])
    rp["A1"].font = Font(bold=True, size=12)
    rp.append(["Cash basis = money in and money out, as in a non-profit's simplified accounts (Belgian Annexe 8 'recettes et dépenses'; Indian NGO Receipts & Payments)."])
    rp["A2"].font = NOTE
    rp.append(["Particulars", cur])
    for c in rp[3]:
        c.font, c.fill = B, H
    rows = {}
    def put(label, f, bold=False, key=None):
        rp.append([label, f])
        rr = rp.max_row
        rp[f"B{rr}"].number_format = NUM
        if bold:
            rp[f"A{rr}"].font = rp[f"B{rr}"].font = B
        if key:
            rows[key] = rr
        return rr
    put("Opening cash, bank and deposits", r["opening_cash"], key="open")
    rp[f"B{rows['open']}"].font = BLUE
    rp.append(["RECEIPTS"])
    rp[f"A{rp.max_row}"].font = B
    put("Donations received (net, worked out: closing - opening + payments" + (" + exchange loss" if r["fx"] else "") + ")", None, key="don")
    rp.append(["PAYMENTS"])
    rp[f"A{rp.max_row}"].font = B
    pay_rows = []
    for g in ("Employee benefits", "Other expenses", "Grants and programme payments"):
        lab = {"Employee benefits": "Remuneration (Rémunérations)", "Other expenses": "Services and supplies (Services et biens divers)",
               "Grants and programme payments": "Grants and programme payments"}[g]
        pay_rows.append(put("  " + lab, f"=ROUND(SUMIFS('Payments ledger'!$D$4:$D${last},'Payments ledger'!$E$4:$E${last},\"{g}\"),2)"))
    pay_rows.append(put("  VAT paid to the tax office (from the VAT workbook)", r["vat_paid"]))
    if r["fees"]:
        pay_rows.append(put("  Bank, PayPal and platform fees (your answer)", r["fees"]))
    if r["equipment_bought"]:
        pay_rows.append(put("  Equipment bought (balance sheet increase)", r["equipment_bought"]))
    tp = put("Total payments", "=ROUND(" + "+".join(f"B{x}" for x in pay_rows) + ",2)", True, "tp")
    fx = put("Exchange difference on foreign-currency balances (your answer)", r["fx"]) if r["fx"] else None
    put("Closing cash, bank and deposits (year-end balance sheet)", r["closing_cash"], True, "close")
    rp[f"B{rows['close']}"].font = BLUE
    rp[f"B{rows['don']}"] = f"=ROUND(B{rows['close']}-B{rows['open']}+B{tp}" + (f"+B{fx}" if fx else "") + ",2)"
    rp[f"B{rows['don']}"].number_format = NUM
    put("Surplus / (deficit) of receipts over payments", f"=ROUND(B{rows['don']}-B{tp},2)", True)
    put("Check: opening + receipts - payments" + (" - exchange difference" if fx else "") + " = closing",
        f"=IF(ABS(B{rows['open']}+B{rows['don']}-B{tp}" + (f"-B{fx}" if fx else "") + f"-B{rows['close']})<0.01,\"OK\",\"CHECK\")")
    rp.column_dimensions["A"].width, rp.column_dimensions["B"].width = 100, 18

    dr = wb.create_sheet("Documents read", 2)
    dr.append(["Each document in the folder: what I took it to be and what I read from it"])
    dr["A1"].font = Font(bold=True, size=12)
    dr.append(["File", "Type", "Date", "What was read", "Check"])
    for c in dr[2]:
        c.font, c.fill = B, H
    for d in b["docs"]:
        what, chk = "", ""
        if d["type"] == "payment report":
            what = f"{d['rows']} payments, total {d['total']:,.2f}"
            chk = "rows add up to the report's own total" if d.get("agrees") else f"CHECK: report total {d.get('report_total')}"
        elif d["type"] in ("opening statement", "balance report"):
            what = "; ".join(f"{n} {v:,.2f}" for n, (g, v, _) in d.get("lines", {}).items())[:250] or f"{len(d.get('pairs', []))} balances"
        elif d["type"] == "VAT workbook":
            what = f"{d.get('quarters')} quarters of VAT returns"
        dr.append([d["file"], d["type"], str(d.get("date") or ""), what, chk])
    for col, w in zip("ABCDE", (50, 18, 12, 100, 40)):
        dr.column_dimensions[col].width = w
    wb.save(path)
