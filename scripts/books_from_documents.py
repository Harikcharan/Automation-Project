"""Business documents -> books of account -> final accounts (18 Dec 2026).

Why: the user's Godavari Hardware test (run 1). A real client hands the accountant a FOLDER - bills (digital, scanned, phone photos),
last year's balance sheet, the bank statement, a petty cash book and a note from the owner - not a trial balance. Run 1 read only the
bills: 0 of 13 headline figures right. What an accountant does, and what this module does:
  1. say what each document is                                   -> kind_of()            (every file listed; nothing dropped silently)
  2. open the books from last year's balance sheet               -> read_balance_sheet()
  3. post every bill (sales, purchases, expenses, assets, GST)   -> invoice_register.rows_from()
  4. post every bank line: a party, an opening balance, the owner, a heading -> read_bank() + Books.post_bank()
  5. post the petty cash book                                    -> read_cash_book()
  6. turn the owner's year-end note into adjustments             -> read_note()
  7. prove it: opening balance sheet totals, bank closing = statement, cash = cash counted, GST = what the owner says
  8. trial balance + adjustments -> final_accounts_general (Trading, P&L, Balance Sheet, live formulas) + the working sheets here
Rules decide WHAT; code decides HOW MUCH. Anything not understood (a bank line, a sentence of the note, a bill) becomes a question;
nothing is guessed silently.
"""
import re
import sys
import tempfile
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
for _p in (SCRIPTS, SCRIPTS / "automations"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
import final_accounts_general as FG          # noqa: E402
import invoice_register as INV               # noqa: E402

AMT = r"\(?-?(?:\d{1,3}(?:,\d{2,3})+|\d+)\.\d{2}\)?"
SHEETS = {".xlsx", ".xlsm", ".xls", ".csv"}
NOTE_EXT = {".txt", ".eml", ".md", ".docx"}      # a client's email / note (18 Dec, Vaigai blind run: the partners' e-mail was a .txt)


def note_text(path):
    """The text of an e-mail / note file (.txt, .eml, .md, .docx)."""
    path = Path(path)
    if path.suffix.lower() == ".docx":
        try:
            import docx
            return "\n".join(p.text for p in docx.Document(str(path)).paragraphs)
        except Exception:
            return ""
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return ""
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


# ---- small helpers -----------------------------------------------------------------------------------------------------------------
def num(s):
    t = str(s).strip()
    neg = t.startswith("(") or t.startswith("-")
    t = re.sub(r"[^\d.]", "", t)
    try:
        v = float(t)
    except ValueError:
        return None
    return -v if neg else v


def rs_amounts(text):
    """Every 'Rs 7,420.00' / 'Rs. 15,000' / '₹ 1,500' / 'Rs 2 lakh' / 'Rs 10.5 lakh' in a sentence."""
    out = []
    for m in re.finditer(r"(?:rs\.?|₹|inr)\s*([\d,]+(?:\.\d{1,2})?)(\s*(?:lakhs?|lacs?|crores?)\b)?", text, re.I):
        v = num(m.group(1))
        if v is None:
            continue
        unit = (m.group(2) or "").strip().lower()
        out.append(round(v * (10 ** 7 if unit.startswith("crore") else 10 ** 5 if unit else 1), 2))
    return out


def dates_in(text):
    """(position, date, day_given) for '05-04-2025', '1-10-2025', '2025-04-05', '7th April 2026', '20-Apr-2025', 'November 2025'."""
    out = []
    for m in re.finditer(r"\b(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})\b", text):
        d, mo, y = map(int, m.groups())
        if 1 <= mo <= 12 and 1 <= d <= 31:
            out.append((m.start(), _safe(y, mo, d), True))
    for m in re.finditer(r"(?<![\d/.-])(\d{1,2})[-/.](\d{1,2})[-/.](\d{2})(?![\d/.-])", text):      # 02/04/25 (bank statements)
        d, mo, y = map(int, m.groups())
        if 1 <= mo <= 12 and 1 <= d <= 31:
            out.append((m.start(), _safe(2000 + y, mo, d), True))
    for m in re.finditer(r"\b(\d{4})-(\d{2})-(\d{2})\b", text):
        y, mo, d = map(int, m.groups())
        if 1 <= mo <= 12 and 1 <= d <= 31:
            out.append((m.start(), _safe(y, mo, d), True))
    for m in re.finditer(r"\b(\d{1,2})(?:st|nd|rd|th)?[\s\-]+([A-Za-z]{3,9})[\s\-,]+(\d{4})\b", text):
        mo = MONTHS.get(m.group(2)[:3].lower())
        if mo:
            out.append((m.start(), _safe(int(m.group(3)), mo, int(m.group(1))), True))
    for m in re.finditer(r"\b([A-Za-z]{3,9})\s+(\d{4})\b", text):
        mo = MONTHS.get(m.group(1)[:3].lower())
        if mo and not any(abs(p - m.start()) < 12 for p, _, _ in out):
            out.append((m.start(), _safe(int(m.group(2)), mo, 1), False))
    return sorted((p, d, g) for p, d, g in out if d)


def _safe(y, m, d):
    try:
        return date(y, m, d)
    except ValueError:
        return None


def words(s):
    return [w for w in re.findall(r"[a-z0-9]+", str(s).lower().replace("&", " and "))]


STOP = {"pvt", "private", "ltd", "limited", "llp", "the", "and", "co", "m", "s", "ms", "landlord", "a", "c", "ac", "of", "for", "to"}


def key_words(name):
    return [w[:6] for w in words(name) if w not in STOP and len(w) > 1]


def same_party(a, b):
    """'Nirmal interiors' = 'Nirmal Interiors'; 'Ramnagar Estates (Landlord)' = 'Ramnagar Estates'; 'Balaji Paint Distribut' (a bank
    narration cut short) = 'Balaji Paint Distributors'."""
    ka, kb = key_words(a), key_words(b)
    if not ka or not kb:
        return False
    short, long_ = (ka, kb) if len(ka) <= len(kb) else (kb, ka)
    hit = sum(any(x.startswith(w[:5]) or w.startswith(x[:5]) for x in long_) for w in short)
    return hit == len(short) and (hit >= 2 or len(long_) == 1)


def in_narration(party, narr):
    """A party named in a bank narration ('NEFT-BALAJI PAINT DISTRIBUT-BPD/587'): at least two of its words (or its only word)."""
    kw = key_words(party)
    hit = sum(narr_hits(party, narr))
    return hit >= min(2, len(kw)) and hit >= 1


BANK_WORDS = {"neft", "imps", "rtgs", "upi", "paid", "bank", "cash", "self", "chq", "from", "inw", "trf", "clg", "ach", "dr", "cr", "by", "to"}


def narr_hits(party, narr):
    """For each key word of the party: is it in the narration? Banks shorten names ('SHAKTI SWGR DIST', 'KALAIVANI WIRI',
    'RNATARAJAN AND AS'), so a narration word that starts the party's word (4+ letters), or contains it, counts (18 Dec, Vaigai)."""
    nw = [x for x in words(narr) if x not in BANK_WORDS]
    return [any((x.startswith(w[:5]) and len(x) >= min(5, len(w))) or (len(x) >= 4 and w.startswith(x)) or (len(w) >= 5 and w in x)
                for x in nw) for w in key_words(party)]


GENERIC = {"electr", "trader", "enterp", "agenci", "indust", "hardwa", "constr", "builde", "distri", "switch", "power", "cables", "sales",
           "store", "stores", "system", "servic", "shree", "sri", "new", "india", "indian", "nation", "madura", "chenna", "tamil", "global"}


def party_in(parties, narr):
    """The party a bank / cash line names: all (or two) of its words; else its first, distinctive word when no other party has it."""
    strong = [p for p in parties if in_narration(p, narr)]
    if strong:
        return max(strong, key=lambda p: sum(narr_hits(p, narr)))
    weak = [p for p in parties if (h := narr_hits(p, narr)) and h[0] and key_words(p)[0] not in GENERIC and len(key_words(p)[0]) >= 5]
    return weak[0] if len(weak) == 1 else None


def norm_no(s):
    return re.sub(r"[^a-z0-9]", "", str(s).lower())


def year_end_of(d):
    return date(d.year if d.month <= 3 else d.year + 1, 3, 31)


def months_used(bought, ye):
    """Months the asset was used in the year, counting the month it was bought (Nov to Mar = 5)."""
    return (ye.year - bought.year) * 12 + ye.month - bought.month + 1


# ---- 1. what is each document ------------------------------------------------------------------------------------------------------
def sheet_rows(path):
    import pandas as pd
    if path.suffix.lower() == ".csv":
        return [list(r) for r in pd.read_csv(path, header=None, dtype=str).fillna("").values]
    out = []
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    for ws in wb.worksheets:
        for r in ws.iter_rows(values_only=True):
            out.append(["" if v is None else v for v in r])
    wb.close()
    return out


def cash_book_header(rows):
    """The header row of a cash book: a date column, a 'paid for / particulars' column and an amount (or receipts / payments) column."""
    for i, r in enumerate(rows[:10]):
        h = [str(c).strip().lower() for c in r]
        di = next((j for j, c in enumerate(h) if re.search(r"\bdate\b|^dt\.?$|^dated$", c)), None)
        pi = next((j for j, c in enumerate(h) if re.search(r"paid for|particulars|description|details|narration|purpose|item|expense", c)), None)
        ai = next((j for j, c in enumerate(h) if re.search(r"amount|payment|paid|debit|withdrawal|\brs\b|\bout\b", c) and j != pi), None)
        ri = next((j for j, c in enumerate(h) if re.search(r"receipt|received|credit\b|\bin\b|deposit", c) and j not in (pi, ai)), None)
        if di is not None and pi is not None and (ai is not None or ri is not None):
            return i, di, pi, ai, ri
    return None


def kind_of(path, text, fields):
    suf = path.suffix.lower()
    if suf in SHEETS:
        try:
            if suf != ".csv" and FG.is_template(path):
                return "books file"
            if cash_book_header(sheet_rows(path)):
                return "cash book"
        except Exception:
            return "unreadable spreadsheet"
        return "other spreadsheet"
    t = (text or "").lower()
    dated = len(re.findall(r"(?m)^\s*\d{2}[-/.]\d{2}[-/.](?:\d{4}|\d{2})\b", text or ""))
    if dated >= 8 and "balance" in t and re.search(r"withdrawal|debit|deposit|credit|narration|particulars", t):
        return "bank statement"
    if re.search(r"balance\s*sheet\s*(as\s*(at|on)|for)", t) and re.search(r"liabilit", t) and re.search(r"\bassets\b", t):
        return "balance sheet"
    if INV.proves(fields) or (fields.get("total") is not None and (fields.get("invoice_no") or INV.gstins_in(text))):
        return "bill"
    if len(re.findall(r"[a-z]{3,}[.!?](\s|$)", t)) >= 3 and len(t) > 200:
        return "note"
    if suf in NOTE_EXT and len(t) > 100:
        return "note"
    return "unknown"


def ocr_layout(path, tmp):
    """A scanned statement / balance sheet: OCR in column mode (psm 4) keeps each row on one line ('Capital ... 11,13,000.00 | Furniture')."""
    from PIL import ImageOps, Image
    pages, dpi = [], None
    if path.suffix.lower() == ".pdf":
        dpi = 300
        import pymupdf
        with pymupdf.open(path) as d:
            for pg in d:
                pix = pg.get_pixmap(dpi=300)
                pages.append(Image.open(__import__("io").BytesIO(pix.tobytes("png"))).convert("RGB"))   # not frombytes: row padding skews it
    else:
        pages = [ImageOps.exif_transpose(Image.open(path)).convert("RGB")]
    out = []
    for im in pages:      # colour and grey both tried: on the Godavari scan grey lost every row, colour read all of them
        tries = [INV._ocr(im, 4, tmp, dpi), INV._ocr(ImageOps.grayscale(im), 4, tmp, dpi), INV._ocr(im, 6, tmp, dpi)]
        out.append(max(tries, key=lambda t: len(re.findall(AMT, t))))
    return "\n".join(out)


# ---- 2. last year's balance sheet --------------------------------------------------------------------------------------------------
ASSET_WORDS = r"cash|bank|stock|inventor|debtor|receivable|deposit|advance|prepaid|furniture|fitting|computer|van|vehicle|car\b|machin|" \
              r"plant|building|land|investment|equipment|fixture|goodwill|input|accrued|loose tools"


def read_balance_sheet(text):
    """[{name, amount, side}], printed total, as-at date. Two-column lines ('Capital 11,13,000.00 | Furniture 1,35,000.00') give one
    liability and one asset; a line with one item is placed by what it is (cash, stock, debtors ... are assets)."""
    items, totals, started = [], [], False
    as_at = next((d for _, d, _ in dates_in(text[:400])), None)
    m = re.search(r"as\s*(?:at|on)\s*(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]+)\s*,?\s*(\d{4})", text, re.I)
    if m and MONTHS.get(m.group(2)[:3].lower()):
        as_at = _safe(int(m.group(3)), MONTHS[m.group(2)[:3].lower()], int(m.group(1)))
    if is_vertical_bs(text):
        items, totals = read_vertical_bs(text)
        return items, totals, as_at
    for line in text.splitlines():
        l = line.strip()
        low = l.lower()
        if re.search(r"liabilit", low) and re.search(r"assets", low):
            started = True
            continue
        if re.match(r"^(schedule|notes? to|stock in trade as on|annexure)", low):
            break
        if not started:
            continue
        pairs = re.findall(r"([A-Za-z][^|]*?)\s+(" + AMT + r")(?=\s|\||$)", l)
        for k, (name, amt) in enumerate(pairs):
            name = name.strip(" |:-")
            if re.match(r"^total\b", name, re.I):
                totals.append(num(amt))
                continue
            if len(pairs) == 2:
                side = "L" if k == 0 else "A"
            else:
                side = "A" if re.search(ASSET_WORDS, name.lower()) and not re.search(r"payable|loan|creditor|capital|overdraft", name.lower()) else "L"
            items.append({"name": name, "amount": num(amt), "side": side})
    return items, totals, as_at


def _line_amounts(l):
    """('name', [amounts], schedule letter) for a balance-sheet line; '-' placeholders are kept as None."""
    toks = list(re.finditer(r"(?<![\d./-])\(?-?(?:\d{1,3}(?:,\d{2,3})+|\d+)\.\d{2}\)?(?![\d./-])|(?<=\s)[-–](?=\s|$)", l))   # not a date 01.04.2023
    first = next((k for k, t in enumerate(toks) if t.group(0) not in "-–"), None)
    toks = toks[first:] if first is not None else []          # a dash before the first figure is part of the name ('Sundry creditors - X')
    if not toks:
        return l.strip(), [], None
    name = l[:toks[0].start()].strip()
    vals = [None if t.group(0) in "-–" else num(t.group(0)) for t in toks]
    sch = None
    m = re.search(r"\s([A-H])[a-z]?$", name)               # the schedule column ('A', OCR 'Cc')
    if m and not re.search(r"\b(and|of|with|in|to|&)\s+[A-H][a-z]?$", name, re.I):
        sch, name = m.group(1), name[:m.start()].strip()
    return name, vals, sch


def is_vertical_bs(text):
    return bool(re.search(r"sources of funds|equity and liabilities", text, re.I) and re.search(r"application of funds|\bassets\b", text, re.I))


def partners_from_bs(text):
    """The partners' schedule: names from its heading, 'Capital account ... 10,50,000.00 7,00,000.00 17,50,000.00', 'Current account ...',
    'Profit sharing ratio 3 2' -> [{name, capital, current, share}] (18 Dec, Vaigai: a partnership's audited balance sheet)."""
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    for i, l in enumerate(lines):
        m = re.match(r"schedule\s+[A-Z]\s*[-–:]\s*partners.{0,30}?accounts?\s*(.*)$", l, re.I)
        if not m:
            continue
        head = re.sub(r"\btotal\b.*$", "", m.group(1), flags=re.I)
        names = re.findall(r"(?:[A-Z]\.\s*)+[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?|[A-Z][a-z]+(?:\s+[A-Z]\.?)?(?=\s|$)", head)
        names = [n.strip() for n in names if len(n.strip()) > 2]
        if len(names) < 2:
            return []
        out = [{"name": n} for n in names]
        for l2 in lines[i + 1:i + 8]:
            if re.match(r"schedule\b", l2, re.I):
                break
            low = l2.lower()
            nm, vals, _ = _line_amounts(l2)
            vals = [v for v in vals if v is not None]
            if "ratio" in low:
                r = re.findall(r"(\d+(?:\.\d+)?)", l2.split("ratio", 1)[-1] if "ratio" in l2 else l2[low.index("ratio"):])
                for p, x in zip(out, r):
                    p["share"] = float(x)
            elif len(vals) >= len(names):
                key = "capital" if "capital" in low else "current" if "current" in low else "drawings" if "drawing" in low else None
                if key:
                    sign = -1 if re.search(r"\(dr\)|debit", low) and key == "current" else 1
                    for p, v in zip(out, vals):
                        p[key] = sign * v
                    if "fixed" in low:
                        for p in out:
                            p["capital_type"] = "fixed"
        return out
    return []


def read_vertical_bs(text):
    """A vertical balance sheet ('SOURCES OF FUNDS ... APPLICATION OF FUNDS' or Schedule III 'EQUITY AND LIABILITIES ... ASSETS') whose
    lines point to schedules A, B, C... The main page gives one figure per line (this year first, last year's comparative after it);
    each schedule's lines replace its main-page line when they add up to it. Returns ([{name, amount, side, account?, cost?}], totals)."""
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    side, main, totals, pending = None, [], [], ""
    i0 = next((i for i, l in enumerate(lines) if re.search(r"sources of funds|equity and liabilities", l, re.I)), 0)
    for l in lines[i0:]:
        low = l.lower()
        if re.search(r"sources of funds|equity and liabilities", low):
            side = "L"
            continue
        if re.search(r"application of funds|^\W*(ii\.?|ll\.?|2\.?)?\s*assets\s*$", low):
            side = "A"
            continue
        if re.match(r"^schedules?\b.*(integral|form part)|^schedule\s+[a-z]\s*[-–:]|^as per our report|^notes? \d", low):
            break
        nm, vals, sch = _line_amounts(l)
        if not vals:
            pending = "" if re.match(r"^\(?([ivxl]+|\d+|[a-h])[.)]\s", nm, re.I) else (pending + " " + nm).strip()   # a numbered heading starts afresh
            continue
        nm = re.sub(r"^\(?[a-z0-9ivx]{1,4}[.)]\s*", "", nm, flags=re.I).strip()
        if nm.startswith("(") and pending:
            nm = pending                                      # 'Term loan from ...' then '(hypothecation of stock ...) 3,20,000.00'
        elif not nm and pending:
            nm = pending
        pending = ""
        if re.match(r"^total\b", nm, re.I):
            totals.append(vals[0])
            continue
        if side and vals[0] is not None:
            main.append({"name": nm, "amount": vals[0], "side": side, "sch": sch})
    # the schedules
    sched, cur = {}, None
    for l in lines:
        m = re.match(r"^schedule\s+([A-Z])\s*[-–:]\s*(.*)$", l, re.I)
        if m:
            cur = m.group(1).upper()
            sched[cur] = {"title": m.group(2), "lines": []}
            continue
        if cur:
            sched[cur]["lines"].append(l)
    items = []
    partners = partners_from_bs(text)
    for it in main:
        s = sched.get(it["sch"] or "")
        detail = []
        if s and re.search(r"partner", s["title"], re.I) and partners:
            low = it["name"].lower()
            key = "capital" if "capital" in low else "current" if "current" in low else None
            for p in partners:
                if key and p.get(key) is not None:
                    detail.append({"name": f"{p['name']} - {'Capital' if key == 'capital' else 'Current'}", "amount": abs(p[key]),
                                   "side": "L" if p[key] >= 0 else "A", "account": f"{p['name']} - {'Capital' if key == 'capital' else 'Current'}"})
        elif s:
            for l in s["lines"]:
                nm, vals, _ = _line_amounts(l)
                vals_n = [v for v in vals if v is not None]
                if not vals_n or re.match(r"^total\b", nm, re.I) or re.search(r"ratio", nm, re.I):
                    continue
                if re.match(r"^(gross|particulars|qty)\b", nm, re.I):
                    continue
                amt = vals_n[-1]
                d = {"name": nm, "amount": amt, "side": it["side"]}      # 'Less: provision (5,000.00)' stays a minus on its side
                if len(vals) >= 3 and vals[0] is not None and vals[1] is not None:
                    d["cost"], d["acc_dep"] = vals[0], vals[1]      # fixed assets: gross / depreciation to date / net block
                detail.append(d)
        net = round(sum(d["amount"] if d["side"] == it["side"] else -d["amount"] for d in detail), 2)
        for d in detail:
            if d["amount"] < 0:
                d["name"] = re.sub(r"^less\s*:?\s*", "", d["name"], flags=re.I)
        if detail and abs(net - it["amount"]) < 1:
            items += detail
        else:
            items.append({"name": it["name"], "amount": it["amount"], "side": it["side"]})
    return items, totals[:1] + [t for t in totals[1:] if t == totals[0]][:1]


def bs_account(name, side):
    """The ledger account for a balance-sheet line: ('party', 'Balaji Paint Distributors') for 'Sundry creditors: Balaji ...'."""
    n = re.sub(r"\s+", " ", name).strip(" :-")
    n = re.sub(r"^investments?\s*:\s*", "", n, flags=re.I)
    n = re.sub(r"\s*[-–]\s*(bought|purchased|acquired|added|installed)\b.*$", "", n, flags=re.I)
    if re.search(r"\s[-–]\s(capital|current)$", n, re.I):
        return n, None                                         # a partner's capital / current account
    m = re.match(r"(?:sundry\s+)?(creditors?|debtors?|trade\s+payables?|trade\s+receivables?)\s*[:\-–]\s*(.+)", n, re.I)
    if m:
        return "party", m.group(2).strip()
    low = n.lower()
    if side == "L" and re.search(r"capital", low):
        return "Capital", None
    if side == "A" and re.search(r"cash in hand|cash on hand|cash balance|petty cash", low):
        return "Cash in hand", None
    if side == "A" and re.search(r"bank|current a/?c", low) and not re.search(r"fixed deposit|\bfd\b|deposit with|term deposit|investment", low):
        return "Bank", None
    if side == "A" and re.search(r"stock|inventor", low):
        return "Opening stock", None
    if re.search(r"\bgst\b|gstr|cgst|sgst|igst", low):
        return "GST", None
    return re.sub(r"\s*\([^)]*\)", "", n).strip(), None


# ---- 3. the bank statement ---------------------------------------------------------------------------------------------------------
DATE_LINE = re.compile(r"^(\d{2}[-/.]\d{2}[-/.](?:\d{4}|\d{2}))(?![\d/.-])\s*(.*)$")
AMT_CR = r"(" + AMT + r")\s*(cr|dr)?\.?"
BANK_HEAD = re.compile(r"^(date|narration|particulars|description|withdrawals?|deposits?|balance|debit|credit|cheque|chq|value date|ref|"
                       r"tran(saction)?\s*date|txn\s*date|chq\s*/?\s*ref\.?\s*no\.?|ref\.?\s*no\.?|cheque\s*no\.?)\b\.?$", re.I)


def _amt_cr(s):
    """'11,22,415.00 Cr' -> 1122415.0; '2,000.00 Dr' as a balance -> -2000.0 (overdrawn)."""
    m = re.fullmatch(r"\s*" + AMT_CR + r"\s*", s, re.I)
    if not m:
        return None
    v = num(m.group(1))
    return -v if (m.group(2) or "").lower() == "dr" else v


def read_bank(text):
    """Statement text -> opening, rows [{date, narration, withdrawal, deposit, balance}], closing, period end. Withdrawal or deposit is
    told by the running balance (balance before - amount = balance after), not by column position, which PDF text loses.
    Layouts seen: one line per entry ('05-04-2025 NEFT ... 7,420.00 1,02,580.00'); one field per line with the date printed twice
    (transaction date + value date), dd/mm/yy, balances ending in 'Cr' and the opening / closing in a summary box at the top
    (18 Dec, Vaigai blind run: the statement was 'not recognised' at all)."""
    recs, cur = [], None
    closing = None
    box_labels, box_vals, box = [], [], {}
    for raw in text.splitlines():
        l = raw.strip()
        if not l:
            continue
        if re.match(r"^\*\*|.*end of statement|^page \d+\s*(of|/)\s*\d+$", l, re.I):
            continue
        m = DATE_LINE.match(l)
        if m:
            rest = m.group(2)
            if DATE_LINE.match(rest):                          # 'tran date  value date  narration' on one line
                rest = DATE_LINE.match(rest).group(2)
            if cur is not None and not cur.get("closing") and not cur["narr"] and not cur["amts"] and not rest.strip():
                continue                                       # the value date printed under the transaction date
            cur = {"date": dates_in(m.group(1))[0][1], "narr": [], "amts": []}
            recs.append(cur)
            while (mm := re.search(r"\s*" + AMT_CR + r"\s*$", rest, re.I)):
                cur["amts"].insert(0, _amt_cr(mm.group(0)))
                rest = rest[:mm.start()]
            if rest.strip():
                cur["narr"].append(rest.strip())
            continue
        v = _amt_cr(l.replace(" ", "") if not re.search(r"(cr|dr)\.?$", l, re.I) else l)
        if v is not None:
            if cur is not None:
                cur["amts"].append(v)
            elif box_labels:
                box_vals.append(v)                             # the summary box: labels first, then the figures in the same order
            continue
        lab = re.match(r"^(opening balance|closing balance|total debits?|total credits?|total withdrawals?|total deposits?)\b\s*:?\s*(.*)$", l, re.I)
        if lab and cur is None:
            k = lab.group(1).lower()
            if lab.group(2) and _amt_cr(lab.group(2)) is not None:
                box[k] = _amt_cr(lab.group(2))
            else:
                box_labels.append(k)
            continue
        if BANK_HEAD.match(l):
            continue
        if re.search(r"closing balance", l, re.I):
            if cur is not None and not cur.get("closing") and not cur["narr"] and not cur["amts"]:
                recs.pop()                                     # the date printed in front of 'CLOSING BALANCE'
            closing = (num(re.findall(AMT, l)[-1]) if re.findall(AMT, l) else None)
            cur = {"closing": True, "narr": [], "amts": []}
            recs.append(cur)
            continue
        if cur is not None and not cur.get("closing"):
            cur["narr"].append(l)
    if box_labels and len(box_vals) >= len(box_labels):
        box.update(zip(box_labels, box_vals))
    opening, rows, prev, unclear = box.get("opening balance"), [], box.get("opening balance"), []
    for r in recs:
        if r.get("closing"):
            if closing is None and r["amts"]:
                closing = r["amts"][-1]
            continue
        narr = " ".join(r["narr"]).strip()
        if re.search(r"opening balance|balance (b/f|brought forward)", narr, re.I):
            opening = prev = r["amts"][-1] if r["amts"] else None
            continue
        if len(r["amts"]) < 2 or prev is None:
            unclear.append(f"{r['date']} {narr}")
            continue
        a, bal = abs(r["amts"][0]), r["amts"][-1]
        if abs(prev - a - bal) < 0.011:
            w, d = a, 0.0
        elif abs(prev + a - bal) < 0.011:
            w, d = 0.0, a
        else:
            unclear.append(f"{r['date']} {narr} (amount {a} does not fit the running balance)")
            w, d = (a, 0.0) if bal < prev else (0.0, a)
        rows.append({"date": r["date"], "narration": narr, "withdrawal": w, "deposit": d, "balance": bal})
        prev = bal
    if closing is None and box.get("closing balance") is not None:
        closing = box["closing balance"]
    end = rows[-1]["date"] if rows else None
    m = re.search(r"(?:period|from)[^\n]*?\bto\s+([^\n]{6,20})", text[:1500], re.I) or re.search(r"to\s+(\d{2}[-/]\d{2}[-/]\d{4})", text[:600])
    if m and dates_in(m.group(1)):
        end = dates_in(m.group(1))[0][1]
    return {"opening": opening, "rows": rows, "closing": closing if closing is not None else (prev if rows else None), "end": end, "unclear": unclear,
            "totals": {k: v for k, v in box.items() if k.startswith("total")}}


# ---- 5. a cash book ----------------------------------------------------------------------------------------------------------------
def read_cash_book(path):
    """[{date, what, head, payment, receipt, balance}] + the opening / closing rows ('B/F Opening cash', 'C/F Closing cash') as
    {"opening": v} / {"closing": v}. A 'Head' column is the client's own heading (18 Dec, Vaigai: Dt / Vr No / Head / Details /
    Cash In / Cash Out / Bal, read as 'other spreadsheet' in the blind run)."""
    rows = sheet_rows(path)
    h = cash_book_header(rows)
    if not h:
        return []
    i, di, pi, ai, ri = h
    hdr = [str(c).strip().lower() for c in rows[i]]
    hi = next((j for j, c in enumerate(hdr) if re.search(r"^head|^account|^ledger|^category", c) and j not in (pi, ai, ri, di)), None)
    bi = next((j for j, c in enumerate(hdr) if re.search(r"^bal(ance)?\.?$|balance", c) and j not in (pi, ai, ri, di)), None)
    cell = lambda r, j: r[j] if j is not None and j < len(r) else ""
    out = []
    for r in rows[i + 1:]:
        what, head = str(cell(r, pi)).strip(), str(cell(r, hi)).strip()
        if not what and not head:
            continue
        dv = cell(r, di)
        d = dv.date() if hasattr(dv, "date") else (dates_in(str(dv))[0][1] if dates_in(str(dv)) else None)
        pay = num(cell(r, ai)) if str(cell(r, ai)).strip() else None
        rec = num(cell(r, ri)) if str(cell(r, ri)).strip() else None
        bal = num(cell(r, bi)) if str(cell(r, bi)).strip() else None
        if not pay and not rec:
            if bal is not None and re.search(r"\bb/?f\b|opening|brought forward", head + " " + what, re.I):
                out.append({"opening": bal, "date": d})
            elif bal is not None and re.search(r"\bc/?f\b|closing|carried forward", head + " " + what, re.I):
                out.append({"closing": bal, "date": d})
            continue
        if d is None:
            continue
        out.append({"date": d, "what": what, "head": head, "payment": pay or 0.0, "receipt": rec or 0.0, "balance": bal})
    return out


def tidy_head(head):
    """The client's own cash-book heading as an account name: 'Shop exp' -> 'Shop expenses'."""
    h = re.sub(r"\s+", " ", str(head)).strip()
    h = re.sub(r"\bexps?\.?$", "expenses", h, flags=re.I)
    h = re.sub(r"\bmisc\.?\b", "Miscellaneous", h, flags=re.I)
    return h[:1].upper() + h[1:] if h else h


# headings for money paid out of the bank or the cash box (first match wins)
HEADS = [
    (r"\bpersonal\b|for (my |the )?home|household|family|drawings?|owner", "Drawings"),
    (r"\bwages\b", "Wages"),
    (r"salar|staff pay", "Salaries"),
    (r"\binterest\b.*\b(fd|fixed deposit|deposit)\b|\bint\.?\s*pd\b.*\bfd\b|\bfd\b.*\binterest\b", "Interest on fixed deposit"),
    (r"electric|\belec\b|tgspdcl|apspdcl|bescom|tneb|msedcl|discom|power bill|cesc|tata power", "Electricity"),
    (r"service charges|bank charges|sms charges|chgs\b|chrgs|cash handling|che?q(ue)? book|sms alert|ledger folio|min bal|annual fee|commission", "Bank charges"),
    (r"insurance|premium", "Insurance"),
    (r"\brent\b", "Rent"),
    (r"tea|snack|refreshment|staff welfare|lunch|canteen", "Staff tea and refreshments"),
    (r"clean|sweep|housekeep", "Shop cleaning"),
    (r"auto\b|delivery|conveyance|travel|petrol|fuel|cartage|porter|freight", "Conveyance"),
    (r"stationery|pens?\b|paper|bill books?|printing|xerox|photocop", "Printing and stationery"),
    (r"telephone|mobile|broadband|internet|recharge", "Telephone and internet"),
    (r"repair|maintenance|servic", "Repairs and maintenance"),
    (r"postage|courier", "Postage and courier"),
    (r"income tax|advance tax|self assessment tax", "Drawings"),
]


def head_of(text):
    for rx, acc in HEADS:
        if re.search(rx, text, re.I):
            return acc
    return None


# ---- 6. the owner's note -----------------------------------------------------------------------------------------------------------
def note_points(text):
    """The points of a note: numbered points ('1. ...'); else paragraphs, and each bullet ('- ...') of a paragraph on its own with the
    paragraph's lead-in in front ('Paid only after 31st March: - March rent ...'). E-mail headers and greetings are dropped
    (18 Dec, Vaigai: a prose e-mail with no numbers was read as one point)."""
    t = re.sub(r"[ \t]+", " ", text.replace("\r", ""))
    if len(re.findall(r"(?m)^\s*\d{1,2}[.)]\s", t)) >= 2:
        parts = re.split(r"\n\s*(?=\d{1,2}[.)]\s)", "\n" + t)
        return [re.sub(r"\s*\n\s*", " ", p).strip() for p in parts if p.strip()]
    t = re.sub(r"(?mi)^(from|to|cc|bcc|date|sent|subject)\s*:.*$", "", t)
    out = []
    for para in re.split(r"\n\s*\n", t):
        ls = [l.strip() for l in para.splitlines() if l.strip()]
        if not ls:
            continue
        if re.match(r"^(dear|hi|hello|regards|thanks|thank you|warm regards|yours)\b", ls[0], re.I) and len(" ".join(ls)) < 60:
            continue
        bullets = [k for k, l in enumerate(ls) if re.match(r"^[-•*]\s+", l)]
        if bullets and bullets[0] > 0:
            lead = " ".join(ls[:bullets[0]])
            for a, b in zip(bullets, bullets[1:] + [len(ls)]):
                out.append(lead + " " + re.sub(r"^[-•*]\s+", "", " ".join(ls[a:b])))
        else:
            out.append(" ".join(ls))
    return out


EXPENSE_WORDS = [(r"salar|wages", "Salaries", r"salar|wages"), (r"electric", "Electricity"), (r"\brent\b", "Rent"), (r"telephone|phone|internet|broadband", "Telephone and internet"),
                 (r"audit", "Audit fees"), (r"professional|legal|consult", "Professional fees"), (r"water", "Water charges"), (r"interest", "Interest")]


class Books:
    """A plain double-entry ledger built from the documents."""

    def __init__(self):
        self.lines = []          # {date, ref, account, dr, cr, narration, source, kind}
        self.parties = {}        # name -> {"gstin", "b2c", "bills": [no], "role": debtor/creditor}
        self.groups = {}         # account -> group for the trial balance (fixed ones)
        self.questions, self.notes, self.checks, self.used = [], [], [], {}
        self.qs = []             # 18 Dec: the same questions with an id + options: the question card sends answers back by id
        self.additions = defaultdict(list)      # fixed asset -> [(date, amount)]
        self.opening = {}        # account -> opening balance (+ debit)

    def ask(self, qid, text, options=None, kind="choice"):
        """A question the user answers in the question card; the answer comes back as answers[qid] on the next run."""
        if any(q["id"] == qid for q in self.qs):
            return
        self.questions.append(text)
        self.qs.append({"id": qid, "text": text, "options": list(options or []), "kind": kind})

    def post(self, d, ref, entries, narration, source, kind):
        dr = round(sum(e[1] for e in entries), 2)
        cr = round(sum(e[2] for e in entries), 2)
        if abs(dr - cr) > 0.011:
            raise ValueError(f"entry not balanced: {narration} {dr} vs {cr}")
        for acc, a, b in entries:
            if a or b:
                self.lines.append({"date": d, "ref": ref, "account": acc, "dr": round(a, 2), "cr": round(b, 2), "narration": narration,
                                   "source": source, "kind": kind})

    def bal(self, acc):
        return round(sum(l["dr"] - l["cr"] for l in self.lines if l["account"] == acc), 2)

    def party(self, name, gstin="", b2c=False, clean=False):
        """The ledger name for a party. Same party: same words, the same GSTIN (OCR slips allowed) or a name one or two letters off
        ('Kalaivani Witing Works' read from a photo = 'Kalaivani Wiring Works'). A clean reading (a text PDF / a GSTIN) renames the
        party when the first name came from a photo."""
        import difflib
        for p in list(self.parties):
            g = self.parties[p]["gstin"]
            close = difflib.SequenceMatcher(None, INV._nkey(p), INV._nkey(name)).ratio() >= 0.9 and len(INV._nkey(name)) >= 8
            if same_party(p, name) or close or (gstin and g and (g == gstin or INV.has_gstin(g, gstin, 2))):
                if gstin and not g:
                    self.parties[p]["gstin"] = gstin
                if clean and p != name and not self.parties[p].get("clean") and name not in self.parties:
                    self.rename(p, name)
                    p = name
                self.parties[p]["clean"] = self.parties[p].get("clean") or clean
                return p
        self.parties[name] = {"gstin": gstin, "b2c": b2c, "bills": [], "clean": clean}
        return name

    def rename(self, old, new):
        self.parties[new] = self.parties.pop(old)
        for l in self.lines:
            if l["account"] == old:
                l["account"] = new
        if old in self.opening:
            self.opening[new] = self.opening.pop(old)

    def merge(self, old, into, why, d=None):
        """Move one party's balance into another (the same customer under two names): a journal line, so the Books journal shows it."""
        v = self.bal(old)
        if abs(v) > 0.005:
            self.post(d, "Merge", [(into, v, 0.0), (old, 0.0, v)] if v > 0 else [(old, -v, 0.0), (into, 0.0, -v)], why, "-", "merge")
        self.parties[into]["bills"] += self.parties[old]["bills"]
        self.parties[into].setdefault("open", []).extend(self.parties[old].get("open", []))
        self.notes.append(why)

    def accounts(self):
        return sorted({l["account"] for l in self.lines})


# ---- people: the owner or the partners -------------------------------------------------------------------------------------------
def person_in(people, text):
    """The owner / partner a line names ('SENTHILNATHAN K', 'P REVATHI-REMUNERATION', 'Revathi madam - personal', 'Senthil took ...')."""
    tw = words(text)
    for p in people:
        kw = [w for w in words(p["name"]) if len(w) >= 4]
        hit = sum(any(x.startswith(w[:5]) or (len(x) >= 5 and w.startswith(x)) for x in tw) for w in kw)
        if kw and hit >= min(2, len(kw)):
            return p
    return None


# ---- the stock list in a note ------------------------------------------------------------------------------------------------------
STOCK_LINE = re.compile(r"^\s*[-•*]?\s*(?P<name>[A-Za-z0-9][^\n]*?)\s+(?P<qty>\d+(?:\.\d+)?)\s+(?P<unit>[A-Za-z]{1,8})\.?\s+(?:@|at|cost|rate|of)?\s*"
                        r"(?:rs\.?|₹)?\s*(?P<rate>[\d,]+\.\d{2})\s*(?:each|per\s+\w+|/-)?\s*(?:=?\s*(?:rs\.?|₹)?\s*(?P<val>[\d,]+\.\d{2}))?\s*$", re.I)


def stock_table(text):
    """[{name, qty, unit, rate, value}] from lines 'FR PVC Wire 1.5 sq mm - 90 m coil   37 Coil   cost Rs 1,180.00 each'."""
    out = []
    for l in text.splitlines():
        m = STOCK_LINE.match(l)
        if not m or not re.search(r"[A-Za-z]{3}", m.group("name")):
            continue
        q, r = float(m.group("qty")), num(m.group("rate"))
        v = num(m.group("val")) if m.group("val") else round(q * r, 2)
        if m.group("val") and abs(q * r - v) > 1:
            r, v = round(v / q, 2) if q else r, v                # 'qty  rate  value' where the value is printed: trust the value
        out.append({"name": m.group("name").strip(" -:"), "qty": q, "unit": m.group("unit"), "rate": r, "value": round(v, 2)})
    return out


def _stem(w):
    return w[:-2] if w.endswith("es") and len(w) > 4 and not w.endswith("ses") else w[:-1] if w.endswith("s") and len(w) > 3 else w


def item_match(items, phrase):
    """The stock item a phrase means ('ceiling fans' -> 'Ceiling Fan 1200 mm Sweep'; 'coils of 2.5 sq mm wire' -> the 2.5 sq mm wire)."""
    pw = {_stem(w) for w in re.findall(r"[a-z]+|\d+(?:\.\d+)?", phrase.lower())} - {"of", "the", "and", "a", "an", "piece", "pc", "no", "nos"}
    best, score = None, 0
    for it in items:
        iw = {_stem(w) for w in re.findall(r"[a-z]+|\d+(?:\.\d+)?", it["name"].lower())}
        sc = len(pw & iw) + (2 if any(re.fullmatch(r"\d+\.\d+", w) for w in pw & iw) else 0)
        if sc > score:
            best, score = it, sc
    return best if score >= 1 else None


def write_downs(text, items):
    """Items to be valued below cost (AS 2: lower of cost and net realisable value): sentences such as 'Out of the ceiling fans, 18
    pieces are the old model ... best offer Rs 1,100.00 a piece' or '30 spike guards had their cartons damaged ... sell them at about
    Rs 240.00 each'. Returns [(item, qty, nrv_each, write_down)]."""
    out = []
    flat = re.sub(r"\s+", " ", text)
    for sent in re.split(r"(?<=[a-z0-9)])\.\s+(?=[A-Z])", flat):
        low = sent.lower()
        if not re.search(r"offer|sell|realis|realiz|fetch|worth|get only|can get", low) or not re.search(r"each|a piece|per piece|per unit|apiece|per \w+", low):
            continue
        if not re.search(r"damag|obsolete|old|non-star|slow|expired|broken|defective|nobody wants|out of fashion|spoil|outdated", low):
            continue
        amts = rs_amounts(sent)
        if not amts:
            continue
        nrv = amts[-1]
        body = re.sub(r"(?:rs\.?|₹)\s*[\d,]+(?:\.\d+)?", " ", sent, flags=re.I)
        qm = re.search(r"\b(\d{1,5})\s+(?:pieces?|pcs|nos|units?|numbers?|items?|[a-z]+)", body, re.I)
        it = item_match(items, body)
        if not qm or not it:
            continue
        q = float(qm.group(1))
        if nrv < it["rate"] and q <= it["qty"]:
            out.append((it, q, nrv, round(q * (it["rate"] - nrv), 2)))
    return out


def deed_terms(text, partners, sender=None):
    """Partnership deed terms from a note: ratio 'shared 3:2 between Senthil and me', 'carry 6% interest', 'I get Rs 12,000.00 per
    month as working partner's salary', 'no interest is charged on drawings'. Fills the partners list; returns what it understood."""
    did = []
    flat = re.sub(r"\s+", " ", text)
    m = re.search(r"(\d+(?:\.\d+)?)\s*:\s*(\d+(?:\.\d+)?)(?:\s*:\s*(\d+(?:\.\d+)?))?\s*(?:between|among|by)?\s*([^;.]*)", flat)
    if m and re.search(r"shar|ratio|profit", flat[max(0, m.start() - 60):m.start()], re.I):
        ratio = [float(x) for x in m.groups()[:3] if x]
        who = re.split(r",|\band\b", m.group(4))
        order = []
        for w in who:
            w = w.strip()
            p = sender if re.fullmatch(r"(me|myself|i)", w, re.I) else person_in(partners, w)
            if p:
                order.append(p)
        if len(order) == len(ratio):
            for p, r in zip(order, ratio):
                if p.get("share") and abs(p["share"] / sum(x["share"] for x in order) - r / sum(ratio)) > 1e-6:
                    did.append(f"CHECK: the note's ratio for {p['name']} differs from last year's balance sheet - the note is used")
                p["share"] = r
            did.append("profit-sharing ratio " + ":".join(f"{r:g}" for r in ratio))
    m = re.search(r"(\d+(?:\.\d+)?)\s*%\s*(?:p\.?a\.?\s*)?interest|interest\s*(?:@|at|of)\s*(\d+(?:\.\d+)?)\s*%", flat, re.I)
    if m and re.search(r"capital", flat[max(0, m.start() - 80):m.end() + 40], re.I):
        r = float(m.group(1) or m.group(2))
        for p in partners:
            p["interest_on_capital_pct"] = r
        did.append(f"interest on capital {r:g}%")
    for sm in re.finditer(r"(?:[^;.]|\.(?=\d))*(?:salary|remuneration)(?:[^;.]|\.(?=\d))*", flat, re.I):      # '12,000.00' is not a full stop
        sent = sm.group(0)
        amts = rs_amounts(sent)
        if not amts:
            continue
        p = person_in(partners, sent) or (sender if re.search(r"\b(i|me|my)\b", sent, re.I) else None)
        if not p:
            continue
        mult = 12 if re.search(r"per month|monthly|p\.?\s*m\.?\b|a month", sent, re.I) else 1
        p["salary"] = round(amts[0] * mult, 2)
        did.append(f"salary to {p['name']} ₹{p['salary']:,.2f} a year")
    if re.search(r"no interest (is )?(charged|on) (on )?drawings", flat, re.I):
        did.append("no interest on drawings")
    return did

SENT = r"(?<=[a-z0-9)])\.\s+(?=[A-Z])"


ATTACH = "I'll attach it now (use 📎 in the chat)"


def qkey(*parts):
    import hashlib
    return hashlib.sha1("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:10]


def narr_pattern(n):
    """The same kind of bank line every month ('NEFT TO P REVATHI-REMUNERATION APR25 N206664452') -> one pattern."""
    t = re.sub(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\s*'?\d{0,4}\b", " ", n.lower())
    t = re.sub(r"[a-z]*\d[\w]*", " ", t)
    return " ".join(re.sub(r"[^a-z ]+", " ", t).split())


def bank_options(people, btype, paid_out):
    if paid_out:
        own = [f"{p['name']}: drawings / salary taken" for p in people] or (["Owner's drawings"] if btype == "Sole proprietor" else [])
        return own + ["Salaries and wages", "Rent", "Repairs and maintenance", "Loan repayment", "Payment to a supplier"]
    own = [f"{p['name']}: money brought in" for p in people] or (["Owner's capital brought in"] if btype == "Sole proprietor" else [])
    return own + ["Money from a customer (sale)", "Loan received", "Interest received"]


def account_from_answer(ans, people, paid_out, loan_accs):
    a = (ans or "").strip()
    low = a.lower()
    per = person_in(people, a) if people else None
    if per:
        return per["drawings"] if paid_out else per["capital"]
    fixed = {"owner's drawings": "Drawings", "owner's capital brought in": "Capital", "salaries and wages": "Salaries",
             "payment to a supplier": "Sundry creditors", "money from a customer (sale)": "Sales", "loan received": (loan_accs or ["Loan"])[0],
             "loan repayment": (loan_accs or ["Loan"])[0], "interest received": "Interest received"}
    if low in fixed:
        return fixed[low]
    return head_of(a) or tidy_head(a) or a[:60]


def note_adjustments(B, by, note_txt, people, sender, ye, loan_accs, btype, prepaid_bills, answers=None):
    """The owner's / partners' note -> year-end adjustments. Every point is either used (and says how) or becomes a question.
    Returns (adjustments, cash counted, GST position, (loan, stated closing, interest))."""
    adjs = list(prepaid_bills)
    cash_counted = gst_note = loan_stated = None
    stock_items = stock_table(note_txt)
    stock_done = False

    def usual(acc):
        """The usual (most frequent) payment to an expense: a month's salary or rent when the note gives no amount."""
        c = Counter(round(l["dr"], 2) for l in B.lines if l["account"] == acc and l["dr"] > 0 and l["kind"] in ("bank", "cash"))
        return c.most_common(1)[0][0] if c else None

    def expense_acc(word_rx, default):
        cands = [a for a in B.accounts() if re.search(word_rx, a, re.I) and a not in B.parties and
                 not re.search(r"provision|payable|outstanding|prepaid|accrued|advance|deposit|capital|current|drawings", a, re.I)]
        return max(cands, key=lambda a: sum(l["dr"] for l in B.lines if l["account"] == a)) if cands else default

    for d in by["note"]:
        pts = note_points(d["text"])
        rep = []
        for pt in pts:
            pid = qkey("note", pt[:160])
            if (answers or {}).get(pid):                      # 18 Dec: the user's answer to a question about this point is read with it
                pt = pt.rstrip(". ") + ". " + str(answers[pid]).strip()
            low = pt.lower()
            did = []
            amts = rs_amounts(pt)
            dts = dates_in(pt)
            # stock count, valued at cost, damaged / obsolete items at net realisable value (AS 2)
            if re.search(r"\bstock\b", low) and re.search(r"count|valued|taken|physical|on hand|closing", low) and not stock_done:
                items = re.findall(r"-\s*([^:\n]+?):\s*(\d+(?:\.\d+)?)\s*([A-Za-z]+)[^-]*?rs\.?\s*([\d,]+(?:\.\d{1,2})?)", pt, re.I)
                tot = re.search(r"total[^.]*?rs\.?\s*([\d,]+(?:\.\d{1,2})?)", pt, re.I)
                if items:
                    cost = num(tot.group(1)) if tot else round(sum(num(x[3]) for x in items), 2)
                    if tot and abs(sum(num(x[3]) for x in items) - cost) > 1:
                        B.questions.append(f"The stock items add up to ₹{sum(num(x[3]) for x in items):,.2f} but the note says total ₹{cost:,.2f}. Which is right?")
                elif stock_items:
                    cost = round(sum(x["value"] for x in stock_items), 2)
                    if tot and abs(num(tot.group(1)) - cost) > 1:
                        B.questions.append(f"The stock list adds up to ₹{cost:,.2f} but the note says total ₹{num(tot.group(1)):,.2f}. Which is right?")
                else:
                    cost = num(tot.group(1)) if tot else 0.0
                wd, wd_text = 0.0, ""
                dm = re.search(r"(?:out of (?:the )?([a-z ]+?)[, ]+)?(\d+)\s+(\w+)\s+(?:are|is|were)\s+(?:damaged|obsolete|spoilt|expired|broken|defective)"
                               r".*?(?:sell|realise|realize|fetch|worth|get)[^.]*?rs\.?\s*([\d,]+(?:\.\d{1,2})?)\s*(each|per \w+|in all|in total)?", pt, re.I)
                if dm and items:
                    nq, nrv = float(dm.group(2)), num(dm.group(4))
                    hint = (dm.group(1) or "") + " " + dm.group(3)
                    it = max(items, key=lambda x: len(set(key_words(x[0])) & set(key_words(hint))))
                    unit = num(it[3]) / float(it[1])
                    each = nrv if (dm.group(5) or "each").lower().startswith(("each", "per")) else nrv / nq
                    if each < unit:
                        wd = round(nq * (unit - each), 2)
                        wd_text = (f"; {nq:g} {dm.group(3)} of {it[0].strip()} damaged: cost {unit:,.2f} each, can be sold for {each:,.2f} each, "
                                   f"so valued at the lower (AS 2), writing down {wd:,.2f}")
                elif stock_items and not items:
                    for it, q, nrv, w_ in write_downs(note_txt, stock_items):
                        wd += w_
                        wd_text += (f"; {q:g} of {it['name']}: cost {it['rate']:,.2f} each, can be sold for {nrv:,.2f} each, so valued at the lower "
                                    f"(AS 2), writing down {w_:,.2f}")
                    wd = round(wd, 2)
                if cost:
                    adjs.append({"type": "closing_stock", "amount": round(cost - wd, 2),
                                 "text": f"Closing stock at cost {cost:,.2f}{wd_text} = {cost - wd:,.2f} (note)"})
                    did.append(f"closing stock ₹{cost - wd:,.2f}" + (f" (after writing down ₹{wd:,.2f} to net realisable value)" if wd else ""))
                    stock_done = True
            elif stock_items and (len(stock_table(pt.replace(" each ", " each\n"))) >= 2 or write_downs(pt, stock_items)):
                did.append("stock list / value below cost: used in the closing stock")
            # goods taken by the owner / a partner
            if re.search(r"\b(took|taken|take|withdrew|used)\b", low) and re.search(r"\bhome\b|personal|own use|\b(my|his|her|new) house|family", low) and \
                    not re.search(r"transfers?|imps|neft|savings", low):
                per = person_in(people, pt) if people else None
                cost, how = None, ""
                if stock_items:
                    body = re.split(SENT, pt)[0]
                    parts = []
                    for qm in re.finditer(r"\b(\d{1,4})\s+([a-z][a-z0-9 .]*?)(?=\s+(?:and|for|from|to|on)\b|,|\.\s|$)", body, re.I):
                        it = item_match(stock_items, qm.group(2))
                        if it:
                            parts.append((float(qm.group(1)), it))
                    if parts:
                        cost = round(sum(q * it["rate"] for q, it in parts), 2)
                        how = " + ".join(f"{q:g} x {it['rate']:,.2f} ({it['name']})" for q, it in parts)
                if cost is None and re.search(r"cost", low) and amts:
                    cost, how = amts[-1], "cost given in the note"
                if cost:
                    itc = None
                    if re.search(r"(?:input (?:tax )?credit|itc)[^.]*?revers|revers[^.]*?(?:input (?:tax )?credit|itc)", pt, re.I):
                        sent = next((s_ for s_ in re.split(SENT, pt) if re.search(r"revers", s_, re.I)), "")
                        ia = rs_amounts(sent)
                        itc = ia[0] if ia else None
                    if per and per.get("partner"):
                        adjs.append({"type": "entry", "account": per["drawings"], "other_account": "Purchases", "amount": cost,
                                     "text": f"Goods taken by {per['name']} at cost: {how} = {cost:,.2f}"})
                    else:
                        adjs.append({"type": "goods_drawn", "amount": cost, "text": pt[:200]})
                    did.append(f"goods taken by {per['name'] if per else 'the owner'} ₹{cost:,.2f} at cost")
                    if itc:
                        adjs.append({"type": "entry", "account": per["drawings"] if per else "Drawings", "other_account": "GST", "amount": itc,
                                     "text": f"GST input credit reversed on the goods taken ({itc:,.2f}) - charged to {per['name'] if per else 'the owner'}"})
                        did.append(f"input credit reversed ₹{itc:,.2f} charged to {per['name'] if per else 'the owner'}")
                else:
                    B.questions.append(f"Goods taken for personal use: \"{pt[:120]}\" - at what cost?")
            elif re.search(r"transfers?|imps|neft|savings|cash .* (personal|mine)|marked personal|withdrawals?", low) and \
                    re.search(r"family|personal|mine|household|drawings", low) and not re.search(r"salary|remunerat|deed", low):
                drw = round(sum(B.bal(p["drawings"]) for p in people) if people else B.bal("Drawings"), 2)
                did.append(f"drawings (bank and cash) ₹{drw:,.2f}" if drw else "")
                if not drw:
                    B.questions.append("Your note says money was taken for personal use, but I found no such bank or cash lines. Which lines are they?")
            # expenses of this year paid / billed after the year end
            exp = next((pair for pair in EXPENSE_WORDS if re.search(pair[0], low)), None)
            after = [dt for _, dt, _ in dts if dt > ye]
            paid_later = re.search(r"not (yet )?paid|unpaid|outstanding|still due|is due|paid (only )?(on|after)|handed over|send the bill later|"
                                   r"take it in this year|provide for|to be provided|bill (is )?(yet to|will) come", low)
            if exp and (after or paid_later) and not re.search(r"\bloan\b|\bemi\b|income[- ]tax|\binterest\b", low) and not did:
                acc = expense_acc(exp[2] if len(exp) > 2 else exp[0], exp[1])
                v = amts[0] if amts else usual(acc)
                if v:
                    adjs.append({"type": "outstanding_expense", "account": acc, "amount": v,
                                 "text": pt[:200] + ("" if amts else f" [amount: the usual payment in the books, ₹{v:,.2f}]")})
                    did.append(f"outstanding {acc.lower()} ₹{v:,.2f}" + ("" if amts else " (the usual payment in the books)"))
                else:
                    B.ask(qkey("note", pt[:160]), f"How much is still unpaid for: \"{pt[:120]}\"? (type the amount, e.g. Rs 15,000)", [], "text")
            # loan interest inside the instalments
            if re.search(r"\bloan\b", low) and re.search(r"interest", low) and amts and re.search(r"emi|instal", low):
                la = max(loan_accs, key=lambda a: len(set(key_words(a)) & set(key_words(pt)))) if loan_accs else "Loan"
                ia = "Interest on " + re.sub(r"\s+from bank.*$", "", la, flags=re.I)
                ia = "Interest on " + la[:1].lower() + la[1:] if ia == "Interest on " + la else ia.lower().capitalize()
                adjs.append({"type": "entry", "account": ia, "other_account": la, "amount": amts[0],
                             "text": f"Interest {amts[0]:,.2f} on {la} for the year: the instalments (debited to the loan) include it"})
                did.append(f"loan interest ₹{amts[0]:,.2f}")
                bm = re.search(r"(?:outstanding|closing|balance)[^.]*?(?:rs\.?|₹)\s*([\d,]+(?:\.\d{1,2})?)", pt, re.I)
                if bm and num(bm.group(1)) != amts[0]:
                    loan_stated = (la, num(bm.group(1)), amts[0])
            # an expense paid for a period running past the year end
            if re.search(r"insurance|policy|subscription|annual maintenance|\bamc\b|licen[cs]e", low):
                full = [x[1] for x in dts if x[2]]
                if len(full) == 1 and re.search(r"for (one|1|a) year|for 12 months|annual", low):
                    d1 = full[0]
                    full.append(date(d1.year + 1, d1.month, d1.day) - __import__("datetime").timedelta(days=1))
                if len(full) >= 2:
                    d1, d2 = full[:2]
                    if d2 > ye >= d1:
                        of = (d2.year - d1.year) * 12 + d2.month - d1.month + 1
                        mo = (d2.year - ye.year) * 12 + d2.month - ye.month
                        acc = next((a for a in B.accounts() if re.search(r"insurance|subscription|maintenance|licen", a, re.I)
                                    and re.search(r"insurance|subscription|maintenance|licen", low) and
                                    re.search(re.escape(a.lower()[:5]), low) and not re.search(r"prepaid", a, re.I)), "Insurance")
                        if any(x["type"] == "prepaid_expense" and x["account"] == acc for x in adjs):
                            did.append(f"prepaid {acc.lower()} - already taken from the bill's own period")
                        else:
                            adjs.append({"type": "prepaid_expense", "account": acc, "months": mo, "of_months": of,
                                         "text": f"{acc} for {d1:%d-%m-%Y} to {d2:%d-%m-%Y}: {mo} of {of} months belong to next year"})
                            did.append(f"prepaid {acc.lower()} ({mo} of {of} months)")
            # income earned but not yet received (interest on a deposit)
            if re.search(r"interest", low) and not re.search(r"\bloan\b|\bemi\b", low) and \
                    re.search(r"comes? (in|into)|will (come|be (received|credited))|receivable|not (yet )?(received|credited)|accrued|not in the statement|due but", low):
                sent = next((s_ for s_ in re.split(SENT, pt) if re.search(r"interest (for|of|on)|not in the statement|comes", s_, re.I) and rs_amounts(s_)), "")
                ia = rs_amounts(sent)
                if ia:
                    inc = next((a for a in B.accounts() if re.search(r"interest", a, re.I) and re.search(r"deposit|\bfd\b|received|income", a, re.I)
                                and not re.search(r"accrued|loan", a, re.I)), "Interest received")
                    adjs.append({"type": "accrued_income", "account": inc, "amount": ia[-1], "text": sent[:200]})
                    did.append(f"interest earned, not yet received ₹{ia[-1]:,.2f}")
            # a bad debt, and the provision for doubtful debts
            if re.search(r"will not (come|be (received|recovered|paid))|irrecoverable|not recoverable|bad debt|write (it |this )?off|written off|insolvent", low) and amts:
                who = next((p for p in B.parties if in_narration(p, pt)), None)
                if who and abs(B.bal(who) - amts[0]) > 1:
                    B.questions.append(f"The note writes off ₹{amts[0]:,.2f} from {who}, but the books show {who} owes ₹{B.bal(who):,.2f}. Which is right?")
                adjs.append({"type": "bad_debts", "amount": amts[0], "text": pt[:200]})
                did.append(f"bad debt ₹{amts[0]:,.2f}" + (f" ({who})" if who else ""))
            pm = re.search(r"provision[^.]*?(\d+(?:\.\d+)?)\s*%|(\d+(?:\.\d+)?)\s*%[^.]*?provision", pt, re.I)
            if pm and re.search(r"debtor|customer|receivable|due from|doubtful", low):
                rt = float(pm.group(1) or pm.group(2))
                adjs.append({"type": "provision_doubtful_debts", "rate_pct": rt, "text": pt[:200]})
                did.append(f"provision for doubtful debts {rt:g}% of debtors")
            # depreciation: each asset with its own rate and method
            if re.search(r"depreciation", low) and re.search(r"\d+(?:\.\d+)?\s*%", pt):
                did += depreciation_from(B, pt, low, ye, adjs)
            # partnership deed
            if people and re.search(r"deed|profit[- ]sharing|shared?\s+\d|interest on capital|carry \d+(\.\d+)?\s*% interest|partner'?s? salary", low):
                did += deed_terms(pt, [p["partner"] for p in people if p.get("partner")], sender.get("partner") if sender else None)
                if re.search(r"drawings", low):
                    did.append("partners' drawings: their own bank / cash lines")
            # cash counted
            if re.search(r"cash", low) and re.search(r"counted|in hand|physically|cash balance|drawer|cash on hand|closing cash", low) and amts and \
                    not re.search(r"petty cash book", low):
                cash_counted = amts[-1]
                did.append(f"cash counted ₹{cash_counted:,.2f}")
            # GST position; income tax
            if re.search(r"\bgst\b|gstr", low) and not re.search(r"input credit on these|reversed the input|took|taken", low):
                gst_note = "credit" if re.search(r"carried forward|more than the output|excess (input )?credit|credit balance|nothing (was )?payable", low) else \
                           "payable" if re.search(r"payable|\bdue\b|to be paid|will be paid|paid along with|pay(ing)? (it )?(in|with)", low) else None
                did.append("GST position: " + (gst_note or "noted"))
            if re.search(r"income[- ]tax", low) and re.search(r"do not|don'?t|no provision|not to provide", low):
                did.append("no income-tax provision (as the note says)")
            # type of business, folder contents, the request itself, courtesy
            if re.search(r"proprietor|partnership|\bllp\b|company", low) and not did:
                did.append(f"type of business: {btype}")
            if re.search(r"in (this|the|one) folder|into (one|this|the) folder|is (also )?there|attached|enclosed|please prepare|to our accountant", low) and not did:
                did.append("noted (what is in the folder / what to prepare)")
            if not did and re.search(r"^(regards|thanks|thank you|hope you|call me|let me know|warm regards|yours)\b", low) and len(pt) < 200:
                did.append("(greeting)")
            if not did and re.search(r"\bstock\b", low) and stock_done:
                did.append("stock: used in the closing stock")
            did = [x for x in did if x]
            if not did:
                B.ask(qkey("note", pt[:160]), f"From your note I could not use: \"{pt[:160]}\". How should it go into the accounts? "
                      "(write it like a note line, e.g. 'rent of Rs 15,000 for March is unpaid')", ["Ignore this point - it does not change the accounts"], "text")
            rep.append({"point": pt, "did": "; ".join(did) or "NOT USED - asked you"})
        d.update(used_for=f"{len(adjs)} year-end adjustments", status="used", points=rep)
    if not by["note"] and not (answers or {}).get("missing:note"):
        B.ask("missing:note", "I found no note of the year-end details (stock count, unpaid bills, depreciation, cash counted). "
              "Attach it, or answer the questions below.", [ATTACH, "Answer the questions below instead"])
    if not stock_done and not any(a["type"] == "closing_stock" for a in adjs) and not (answers or {}).get("year:closing_stock"):
        B.ask("year:closing_stock", "What was the closing stock on the last day of the year (value at cost, or lower if damaged)? Type the amount.",
              ["There was no stock left"], "text")
    if cash_counted is None and not (answers or {}).get("year:cash_counted"):
        B.ask("year:cash_counted", "How much cash was counted in the cash box on the last day? Type the amount.", ["No cash in hand"], "text")
    return adjs, cash_counted, gst_note, loan_stated


def depreciation_from(B, pt, low, ye, adjs):
    """'furniture 10% and computers 40% on written down value, and the goods carrier 15% on its original cost of Rs 4,80,000.00 (straight
    line)': each asset its own rate and method; a method said once for two assets ('A 10% and B 40% on WDV') is shared; straight line on
    the cost in the note or in last year's balance sheet; assets bought in the year by the months used."""
    did = []
    rates = list(re.finditer(r"([A-Za-z][A-Za-z &]*?)\s+(\d+(?:\.\d+)?)\s*%", pt))
    fixed = [a for a in B.opening if a in B.fixed or FG.classify(a, 1, 0) == "Property, plant and equipment"] + \
            [a for a in B.additions if a not in B.opening]
    segs = []
    for k, rm in enumerate(rates):
        seg = pt[rm.end(): rates[k + 1].start() if k + 1 < len(rates) else len(pt)]
        seg_own = re.split(r",|;", seg)[0] if k + 1 < len(rates) else seg
        meth = "WDV" if re.search(r"written down|\bwdv\b|reducing", seg_own, re.I) else \
               "SLM" if re.search(r"straight line|\bslm\b|original cost|on (the |its )?cost", seg_own, re.I) else None
        segs.append([rm.group(1), float(rm.group(2)), meth, seg])
    for k in range(len(segs) - 2, -1, -1):      # 'furniture 10% and computers 40% on WDV': furniture shares the method said after computers
        if segs[k][2] is None and segs[k + 1][2] and re.fullmatch(r"\s*(and|&)?\s*", segs[k][3]):
            segs[k][2] = segs[k + 1][2]
    said = {x[2] for x in segs if x[2]}
    for x in segs:
        if x[2] is None and len(said) == 1:
            x[2] = next(iter(said))
        elif x[2] is None and not said and re.search(r"written down|\bwdv\b|reducing", low):
            x[2] = "WDV"
    for nm, rt, meth, seg in segs:
        nm_w = key_words(nm)[-1:] if key_words(nm) else []
        acc = next((a for a in fixed if any(k[:4] in a.lower() or a.lower()[:4] in k for k in nm_w)), None)
        if not acc:
            B.questions.append(f"Depreciation {rt:g}% on '{nm.strip()}': I cannot find that asset in the books.")
            continue
        if meth is None:
            B.questions.append(f"Depreciation {rt:g}% on {acc}: on the written down value or on the original cost (straight line)?")
            continue
        if meth == "SLM":
            cost_ = (rs_amounts(re.split(SENT, seg)[0]) or [None])[0] or B.cost.get(acc)
            if not cost_:
                B.questions.append(f"Depreciation on {acc} is on the original cost (straight line): what did it cost?")
                continue
            adjs.append({"type": "depreciation", "account": acc, "amount": round(cost_, 2), "rate_pct": rt, "months": 12,
                         "text": f"Depreciation {rt:g}% (straight line) on the original cost of {acc} {cost_:,.2f} - full year"})
        else:
            base = B.opening.get(acc, 0.0)
            if base:
                adjs.append({"type": "depreciation", "account": acc, "amount": round(base, 2), "rate_pct": rt, "months": 12,
                             "text": f"Depreciation {rt:g}% (written down value) on {acc} {base:,.2f} - full year"})
        for bd, amt in B.additions.get(acc, []):
            mo = months_used(bd, ye)
            adjs.append({"type": "depreciation", "account": acc, "amount": round(amt, 2), "rate_pct": rt, "months": mo,
                         "text": f"Depreciation {rt:g}% on the {acc.lower()} bought on {bd:%d-%m-%Y} ({amt:,.2f}) for {mo} months"})
        did.append(f"depreciation {acc.lower()} {rt:g}% ({'written down value' if meth == 'WDV' else 'straight line'})")
    return did

LIAB_STOP = ("payabl", "provis", "bill", "outsta", "due", "expens", "creditor", "for", "fee", "fees", "march", "april", "januar", "februa",
             "june", "july", "august", "septem", "octobe", "novemb", "decemb", "sundry", "advanc", "accrue", "prepai")


def liab_words(name):
    return [k for k in key_words(name) if k not in LIAB_STOP and not k.isdigit() and len(k) >= 4]


def build(folder, answers=None, tmp=None):
    """The whole job. Returns a dict for write(): books, model inputs (case), document list, checks, questions."""
    folder = Path(str(folder).strip().strip('"'))
    own_tmp = tmp is None
    tmp = tmp or tempfile.mkdtemp()
    B = Books()
    files = sorted(f for f in folder.rglob("*") if f.is_file() and not f.name.startswith((".", "~$")) and not f.name.endswith(".view.json"))
    docs = []
    for f in files:
        d = {"file": f.name, "path": f, "kind": "", "read_by": "", "used_for": "", "status": ""}
        suf = f.suffix.lower()
        if suf in INV.READABLE:
            r = INV.read_doc(f, tmp)
            d.update(read_by=r["how"], text=r["text"], reading=r)
            d["kind"] = kind_of(f, r["text"], r)
            if d["kind"] in ("unknown", "note", "balance sheet", "bank statement") and r["how"].startswith("OCR"):
                lay = ocr_layout(f, tmp)                       # a scanned balance sheet / statement: every page, in column mode
                k2 = kind_of(f, lay, r)
                if k2 in ("balance sheet", "bank statement"):
                    d.update(kind=k2, text=lay, read_by="OCR (column mode, every page)")
        elif suf in SHEETS:
            d.update(kind=kind_of(f, "", {}), read_by="spreadsheet")
        elif suf in NOTE_EXT:
            t = note_text(f)
            d.update(text=t, read_by="text file", kind=kind_of(f, t, {}) if t else "unknown")
            if d["kind"] == "bill":
                d["kind"] = "note"                             # a typed note is never a bill
        else:
            d.update(kind="not a document type I can read", read_by="-")
        docs.append(d)
    by = defaultdict(list)
    for d in docs:
        by[d["kind"]].append(d)

    # ---- facts: our name, the owner / partners, the business type, the year end
    answers = dict(answers or {})
    # 18 Dec (user: "it should ask like Claude - click an option or type, Submit - and then it works"): the answers come back by id
    yl = []
    for qid, line in (("year:closing_stock", "Closing stock counted on the last day: total value Rs {}."),
                      ("year:cash_counted", "Cash in hand counted on the last day: Rs {}.")):
        a = str(answers.get(qid) or "").strip()
        if a:
            nums = rs_amounts("Rs " + a) if not re.search(r"\bno\b|none|nil", a, re.I) else [0.0]
            if nums:
                yl.append(line.format(f"{nums[-1]:,.2f}"))
    if yl:
        by["note"].append({"file": "(your answers in the chat)", "kind": "note", "text": "\n\n".join(yl), "path": None, "status": "", "used_for": ""})
    note_txt = "\n".join(d["text"] for d in by["note"])
    bills = [d["reading"] for d in by["bill"]]
    sides = {}
    for k, v in answers.items():
        if k.startswith("side:"):
            sides[k[5:]] = "seller" if re.search(r"\bsale\b|sold|seller|we issued", str(v), re.I) else "buyer" if re.search(r"purchase|bought|buyer|we received", str(v), re.I) else None
    rows, bad, ours = INV.rows_from(bills, sides={k: v for k, v in sides.items() if v})
    _, our_name = INV.our_identity(bills, ours)
    owner = ""
    m = re.search(r"proprietor\s*:?\s*([A-Z][A-Za-z.]*(?:\s+[A-Z][A-Za-z.]*){0,3})", note_txt + "\n" + "\n".join(d["text"] for d in by["balance sheet"]))
    if m:
        owner = m.group(1).strip(" .,")
    alltext = (note_txt + "\n" + "\n".join(d["text"][:800] for d in by["balance sheet"])).lower()
    bs_text = by["balance sheet"][0]["text"] if by["balance sheet"] else ""
    partners = partners_from_bs(bs_text) if bs_text else []
    btype = ("Partnership firm" if partners or re.search(r"\bpartnership\b|partnership deed|\bpartners'? (capital|current)", alltext) else
             "Sole proprietor" if re.search(r"\bproprietor|proprietorship|\bmy (shop|business)\b", alltext) else
             "LLP" if re.search(r"\bllp\b", alltext) else
             "Company" if re.search(r"private limited|pvt\.? ltd|\blimited\b", alltext) else "not given")
    btype = (answers or {}).get("business_type") or btype
    people = []
    if btype == "Partnership firm" and not partners and answers.get("partners"):
        for m_ in re.finditer(r"([A-Za-z][A-Za-z. ]*?)\s*[,:]?\s+(\d+(?:\.\d+)?)\s*[,:]?\s+(?:rs\.?\s*|₹\s*)?([\d,]+(?:\.\d+)?)", str(answers["partners"]), re.I):
            partners.append({"name": m_.group(1).strip(" ,.;"), "share": float(m_.group(2)), "capital": num(m_.group(3)), "capital_type": "fixed"})
    if btype == "Partnership firm":
        for p in partners:
            p.setdefault("capital_type", "fixed")
            people.append({"name": p["name"], "drawings": f"{p['name']} - Drawings", "capital": f"{p['name']} - Current", "partner": p})
    sender = None
    m = re.search(r"(?mi)^from\s*:\s*([^<\n]+)", note_txt) or re.search(r"(?si)(?:regards|thanks|sincerely)[,.\s]*\n\s*([A-Z][A-Za-z.]+(?: [A-Z][A-Za-z.]+)?)", note_txt)
    if m and people:
        sender = person_in(people, m.group(1))

    # ---- 2. opening balances
    bs_items, bs_totals, as_at = [], [], None
    opening_date = None
    B.fixed, B.cost = set(), {}
    if by["balance sheet"]:
        bsd = by["balance sheet"][0]
        bs_items, bs_totals, as_at = read_balance_sheet(bsd["text"])
        L = round(sum(i["amount"] for i in bs_items if i["side"] == "L"), 2)
        A = round(sum(i["amount"] for i in bs_items if i["side"] == "A"), 2)
        ok = bool(bs_items) and abs(L - A) < 0.011 and (not bs_totals or all(abs(t - L) < 0.011 for t in bs_totals))
        B.checks.append({"check": "Last year's balance sheet read: liabilities = assets = its printed total", "pass": ok,
                         "detail": f"₹{L:,.2f} = ₹{A:,.2f}" + (f" (printed {bs_totals[0]:,.2f})" if bs_totals else ""), "key": True})
        if not ok:
            B.questions.append(f"I read last year's balance sheet ({bsd['file']}) but its two sides do not agree (liabilities ₹{L:,.2f}, assets ₹{A:,.2f}). "
                               "Please check the opening balances on the 'Opening balances' sheet.")
        opening_date = date(as_at.year, as_at.month, as_at.day) if as_at else None
        for it in bs_items:
            acc, pname = (it["account"], None) if it.get("account") else bs_account(it["name"], it["side"])
            amt = it["amount"] if it["side"] == "A" else -it["amount"]
            if acc == "party":
                acc = B.party(pname)
            if acc == "Capital" and not owner:
                mm = re.search(r"\(([^)]+)\)", it["name"])
                owner = mm.group(1) if mm else owner
            it["account"] = acc
            if it.get("cost"):
                B.cost[acc] = it["cost"]
            if re.search(r"wdv|slm|straight line|written down|net block|depreciation", it["name"], re.I) or it.get("cost"):
                B.fixed.add(acc)
            B.opening[acc] = B.opening.get(acc, 0) + amt
        entries = [(a, v, 0.0) if v > 0 else (a, 0.0, -v) for a, v in B.opening.items()]
        B.post(opening_date, "Opening", entries, f"Opening balances from the balance sheet as at {as_at}", bsd["file"], "opening")
        bsd.update(used_for="opening balances", status="used")
        # last year's prepaid expenses belong to this year: expensed on the first day (18 Dec, Vaigai: prepaid insurance Apr-Jul)
        for a, v in list(B.opening.items()):
            if v > 0 and re.match(r"prepaid\s+", a, re.I):
                exp = re.sub(r"^prepaid\s+", "", a, flags=re.I).strip()
                exp = exp[:1].upper() + exp[1:]
                B.post(opening_date, "Opening", [(exp, v, 0.0), (a, 0.0, v)], f"{a} of last year used up this year", bsd["file"], "opening")
                B.notes.append(f"Last year's {a.lower()} (₹{v:,.2f}) is this year's {exp.lower()} expense.")
    else:
        if not re.match(r"this is the first year", str(answers.get("missing:bs", "")), re.I):
            B.ask("missing:bs", "I found no balance sheet of last year in the folder, so the books start from nil. Attach last year's balance sheet, "
                  "or tell me this is the business's first year.", [ATTACH, "This is the first year: no opening balances"])
    if btype == "Sole proprietor" and owner:
        people.append({"name": owner, "drawings": "Drawings", "capital": "Capital"})

    # year end
    ye = None
    for d in by["bank statement"]:
        bk = read_bank(d["text"])
        ye = ye or (bk["end"] and year_end_of(bk["end"]))
    if not ye and opening_date:
        ye = date(opening_date.year + 1, 3, 31)
    if not ye and rows:
        ye = year_end_of(max(dates_in(r["date"])[0][1] for r in rows if dates_in(r["date"])))
    ye = ye or date.today()

    loan_accs = [a for a in B.opening if re.search(r"\bloan\b", a, re.I) and B.opening[a] < 0]
    open_liab = {a: -v for a, v in B.opening.items() if v < 0 and a not in B.parties and a not in loan_accs
                 and not re.search(r"capital|current$|^gst$|provision for (doubtful|bad)", a, re.I)}

    def settle_liab(text, amount):
        """Last year's unpaid expense / provision paid now ('Salary Mar-25' paid in April; last year's audit fee billed in June)."""
        low = str(text).lower()
        for a, left in open_liab.items():
            kw = liab_words(a)
            if left > 0.5 and abs(amount - left) < 1 and kw and any(k[:5] in low for k in kw):
                open_liab[a] = left - amount
                return a
        return None

    # ---- 3. bills
    for b in bad:
        dd = next(x for x in docs if x["file"] == b["file"])
        if dd["kind"] == "bill":
            dd.update(status="NOT USED - " + b["why"], used_for="-")
            B.questions.append(f"I could not read the amounts on {b['file']} ({b['why']}). Please type its taxable value, GST and total, or attach a clearer copy.")
    unknown, prepaid_bills = [], []
    for r in rows:
        dd = next(x for x in docs if x["file"] == r["file"])
        if r["kind"].startswith("Unknown"):
            unknown.append(r)
            dd.update(status="NOT USED - I could not tell if it is a sale or a purchase", used_for="-")
            B.ask("side:" + r["file"], f"{r['file']}: is this a SALE by you or a PURCHASE by you? (total ₹{r['total']:,.2f}; I could not find your name or GSTIN on it)",
                  ["A sale by us", "A purchase by us"])
            continue
        p = B.party(r["party"] or r["party_gstin"] or f"Party of {r['file']}", r["party_gstin"], r.get("b2c", False),
                    clean=r["how"] == "text" or r["how"].startswith("text") or bool(r["party_gstin"]))
        B.parties[p]["bills"].append(r["invoice_no"])
        d0 = dates_in(r["date"])[0][1] if dates_in(r["date"]) else ye
        B.parties[p].setdefault("open", []).append({"no": r["invoice_no"], "total": r["total"], "date": d0 if dates_in(r["date"]) else None,
                                                     "account": r["account"], "kind": r["kind"]})
        if r.get("b2c"):
            B.parties[p]["b2c"] = True
        ents = []
        fixed = INV.group_of(r["account"]) == "Fixed assets" and r["kind"] == "Purchase"
        target = r["account"]
        if fixed:          # an asset bill goes to the same asset account as last year's balance sheet (Computers -> 'Computers (WDV)')
            target = next((a for a in B.opening if a.lower()[:5] == r["account"].lower()[:5]), r["account"])
            B.additions[target].append((d0, r["taxable"]))
        settled = None
        if r["kind"] == "Purchase" and not fixed and r["account"] != "Purchases":
            settled = settle_liab(dd.get("text", "") + " " + r["account"], r["taxable"])     # last year's provision (audit fee) billed now
        for acc, _, _, dv, cv in INV.journal_lines(r, 0, p):
            acc = "GST" if acc.startswith(("Output ", "Input ")) else {"Round Off": "Round off", "Sales Returns": "Sales returns",
                                                                         "Purchase Returns": "Purchase returns", "Telephone & Internet": "Telephone and internet",
                                                                         "Repairs & Maintenance": "Repairs and maintenance"}.get(acc, acc)
            if settled and acc == r["account"]:
                acc = settled
            ents.append((target if fixed and acc == r["account"] else acc, dv, cv))
        B.post(d0, r["invoice_no"], ents, f"{r['kind']} - {p}" + (f" (settles last year's {settled.lower()})" if settled else ""), r["file"], "bill")
        dd.update(status="used" if "please check" not in r["how"] else "used - figures worked out, please check",
                  used_for=f"{r['kind']} {r['invoice_no']}" + (f" - against last year's {settled.lower()}" if settled else ""))
        if settled:
            B.notes.append(f"{r['file']}: last year's {settled.lower()} (₹{r['taxable']:,.2f}) was billed this year - debited to that provision, "
                           "not to this year's expense.")
        # a bill for a period running past the year end (insurance, AMC): the part for next year is prepaid
        if r["kind"] == "Purchase" and not fixed and r["account"] != "Purchases" and not settled:
            txt = dd.get("text", "")
            for pm in re.finditer(r"period|valid(ity)?|covering|contract for", txt, re.I):
                ds = [x[1] for x in dates_in(txt[pm.end():pm.end() + 120]) if x[2]]
                if len(ds) >= 2 and ds[1] > ye >= ds[0]:
                    of = (ds[1].year - ds[0].year) * 12 + ds[1].month - ds[0].month + 1
                    mo = (ds[1].year - ye.year) * 12 + ds[1].month - ye.month
                    acc = {"Repairs & Maintenance": "Repairs and maintenance", "Telephone & Internet": "Telephone and internet"}.get(r["account"], r["account"])
                    prepaid_bills.append({"type": "prepaid_expense", "account": acc, "amount": round(r["taxable"] * mo / of, 2),
                                          "text": f"{r['file']}: {acc} for {ds[0]:%d-%m-%Y} to {ds[1]:%d-%m-%Y} - {mo} of {of} months belong to next year "
                                                  f"({r['taxable']:,.2f} x {mo}/{of})"})
                    break

    def open_bill(amount, when, head=None):
        """An unpaid bill of exactly this amount, dated before the payment (power bills paid by BBPS name no party)."""
        from datetime import timedelta
        hits = []
        for p, info in B.parties.items():
            for ob in info.get("open", []):
                if abs(ob["total"] - amount) < 0.51 and B.bal(p) < -0.5 and (ob["date"] is None or ob["date"] <= when <= ob["date"] + timedelta(days=75)) \
                        and (head is None or head.lower()[:5] in ob["account"].lower() or ob["account"].lower()[:5] in head.lower()):
                    hits.append(p)
        return hits[0] if len(set(hits)) == 1 else None

    # ---- 4. bank
    owner_words = [w for w in words(owner) if len(w) >= 3]
    bank_rows, bank_info = [], None
    for d in by["bank statement"]:
        bk = read_bank(d["text"])
        bank_info = bk
        if B.opening.get("Bank") is not None and bk["opening"] is not None:
            B.checks.append({"check": "Bank statement opening balance = last year's balance sheet", "pass": abs(B.opening["Bank"] - bk["opening"]) < 0.011,
                             "detail": f"statement ₹{bk['opening']:,.2f}, balance sheet ₹{B.opening['Bank']:,.2f}", "key": True})
        if bk.get("totals"):
            td = bk["totals"].get("total debits", bk["totals"].get("total withdrawals"))
            tc = bk["totals"].get("total credits", bk["totals"].get("total deposits"))
            sw, sd = round(sum(x["withdrawal"] for x in bk["rows"]), 2), round(sum(x["deposit"] for x in bk["rows"]), 2)
            B.checks.append({"check": "Every bank line read: my totals = the statement's own totals",
                             "pass": (td is None or abs(td - sw) < 0.011) and (tc is None or abs(tc - sd) < 0.011),
                             "detail": f"paid out ₹{sw:,.2f} (statement {'-' if td is None else format(td, ',.2f')}), "
                                       f"received ₹{sd:,.2f} (statement {'-' if tc is None else format(tc, ',.2f')})", "key": True})
        for u in bk["unclear"]:
            B.questions.append(f"Bank statement line not clear: {u}. Is it money paid out or received?")
        for row in bk["rows"]:
            n, w, dep = row["narration"], row["withdrawal"], row["deposit"]
            amt = w or dep
            low = n.lower()
            acc, why = None, ""
            per = person_in(people, n) if people else None
            if per:
                acc, why = (per["drawings"], f"paid to {per['name']} (drawings" + (", working partner's salary taken monthly" if re.search(r"salar|remunerat", low) else "") + ")") \
                    if w else (per["capital"], f"money brought in by {per['name']}")
            elif re.search(r"cash dep|by cash|cash deposit", low) and dep:
                acc, why = "Cash in hand", "cash from the cash box paid into the bank"
            elif re.search(r"\bself\b|petty cash|cash wdl|atm\b|cash withdrawal", low) and w and not re.search(r"\b(upi|neft|imps|rtgs)\b", low):
                acc, why = "Cash in hand", "cash taken out of the bank for the cash box"
            elif owner_words and all(any(x.startswith(o[:5]) for x in words(n)) for o in owner_words[-2:]):
                acc, why = ("Drawings", f"paid to the owner ({owner})") if w else ("Capital", f"money brought in by the owner ({owner})")
            if acc is None:
                byno = [p for p in B.parties if any(len(norm_no(b)) >= 5 and re.search(r"\d", b) and norm_no(b) in norm_no(n) for b in B.parties[p]["bills"])]
                hit = party_in(list(B.parties), n)
                cands = ([hit] if hit else []) or byno
                if cands:
                    acc, why = cands[0], "bill / party named in the narration"
            if acc is None and w:
                a = settle_liab(n, w)
                if a:
                    acc, why = a, "pays last year's balance"
            if acc is None and re.search(r"\bemi\b|loan", low) and w:
                acc = next((a for a in loan_accs if any(k[:4] in low for k in key_words(a) if k not in ("loan", "from", "bank"))), loan_accs[0] if loan_accs else None)
                why = "loan instalment (EMI)" if acc else ""
                if acc is None:
                    acc, why = "Loan", "loan instalment - no loan in last year's balance sheet"
                    B.questions.append(f"The bank pays a loan instalment ({n}) but last year's balance sheet shows no loan. Which loan is it?")
            if acc is None and re.search(r"cpin|gstr|challan|gst\s*(pmt|payment|paid|deposit)|tax payment", low):
                acc, why = "GST", "GST paid by challan"
            if acc is None and w:
                ob = open_bill(w, row["date"], head_of(n))
                if ob:
                    acc, why = ob, "pays an unpaid bill of the same amount"
            if acc is None:
                h = head_of(n)
                if h:
                    acc, why = h, "heading from the narration"
            bq = "bank:" + qkey(narr_pattern(n), "out" if w else "in")
            if acc is None and answers.get(bq):
                acc, why = account_from_answer(answers[bq], people, bool(w), loan_accs), f"your answer: {answers[bq]}"
            if acc is None:
                acc = "Suspense"
                why = "NOT EXPLAINED"
                same = [x for x in bk["rows"] if narr_pattern(x["narration"]) == narr_pattern(n) and bool(x["withdrawal"]) == bool(w)]
                tot = sum((x["withdrawal"] or x["deposit"]) for x in same)
                B.ask(bq, (f"Bank {row['date']:%d-%m-%Y}: '{n}' ₹{amt:,.2f} {'paid out' if w else 'received'} - what is it for?" if len(same) == 1 else
                           f"{len(same)} bank lines like '{n}' ({'paid out' if w else 'received'}, ₹{tot:,.2f} in all, first on {same[0]['date']:%d-%m-%Y}) - what are they for?"),
                      bank_options(people, btype, bool(w)))
            row.update(account=acc, why=why)
            bank_rows.append(row)
            if w:
                B.post(row["date"], "Bank", [(acc, w, 0.0), ("Bank", 0.0, w)], n, d["file"], "bank")
            else:
                B.post(row["date"], "Bank", [("Bank", dep, 0.0), (acc, 0.0, dep)], n, d["file"], "bank")
        d.update(used_for=f"{len(bk['rows'])} bank lines", status="used")
        if bk["closing"] is not None:
            B.checks.append({"check": "Bank balance in the books = closing balance on the statement", "pass": abs(B.bal("Bank") - bk["closing"]) < 0.011,
                             "detail": f"books ₹{B.bal('Bank'):,.2f}, statement ₹{bk['closing']:,.2f}", "key": True})
    if not by["bank statement"] and not re.match(r"there is no bank", str(answers.get("missing:bank", "")), re.I):
        B.ask("missing:bank", "I found no bank statement in the folder: payments and receipts through the bank are missing. Attach it, or tell me there is no bank account.",
              [ATTACH, "There is no bank account"])

    # ---- 5. cash book(s)
    cash_rows, cb_closing = [], None
    contra_bank = [r for r in bank_rows if r.get("account") == "Cash in hand"]
    for d in by["cash book"]:
        rs = read_cash_book(d["path"])
        n_used = 0
        for r in rs:
            if "opening" in r:
                if B.opening.get("Cash in hand") is not None:
                    B.checks.append({"check": "Cash book opening = last year's balance sheet", "pass": abs(B.opening["Cash in hand"] - r["opening"]) < 0.011,
                                     "detail": f"cash book ₹{r['opening']:,.2f}, balance sheet ₹{B.opening['Cash in hand']:,.2f}"})
                continue
            if "closing" in r:
                cb_closing = r["closing"]
                continue
            n_used += 1
            text = (r["head"] + " " + r["what"]).strip()
            low = text.lower()
            amount = r["payment"] or r["receipt"]
            acc, split = None, None
            if re.search(r"contra|\bbank\b.*deposit|deposit(ed)?\b.*\bbank|cash (deposited|withdrawn|from bank)|from bank|to bank", low):
                twin = next((b for b in contra_bank if abs((b["deposit"] if r["payment"] else b["withdrawal"]) - amount) < 0.011
                             and abs((b["date"] - r["date"]).days) <= 5 and not b.get("twin")), None)
                if twin:
                    twin["twin"] = True
                    cash_rows.append(dict(r, account="(bank line - posted from the statement)"))
                    continue
                if not by["bank statement"]:
                    acc = "Bank"
                else:
                    acc = "Suspense"
                    B.questions.append(f"Cash book {r['date']:%d-%m-%Y}: '{r['what']}' ₹{amount:,.2f} - I cannot find it in the bank statement. Which bank line is it?")
            per = person_in(people, text) if acc is None and people else None
            if per:
                acc = per["drawings"] if r["payment"] else per["capital"]
            if acc is None and r["payment"]:
                byno = [p for p in B.parties if any(len(norm_no(b)) >= 5 and re.search(r"\d", b) and norm_no(b) in norm_no(text) for b in B.parties[p]["bills"])]
                hit = party_in(list(B.parties), r["what"])
                acc = (byno[0] if byno else hit) or settle_liab(text, r["payment"])
            if acc is None and r["receipt"] and re.search(r"\bsales?\b|\bsold\b|counter|b2c", low):
                m2 = re.search(r"taxable\s*(?:value)?\s*:?\s*(?:rs\.?|₹)?\s*([\d,]+(?:\.\d+)?)\s*\+\s*(?:gst|tax)\s*:?\s*(?:rs\.?|₹)?\s*([\d,]+(?:\.\d+)?)", low)
                if m2 and abs(num(m2.group(1)) + num(m2.group(2)) - r["receipt"]) < 0.02:
                    split = (num(m2.group(1)), num(m2.group(2)))
                acc = "Sales"
            if acc is None:
                if r["receipt"]:
                    acc = head_of(r["what"]) if head_of(r["what"]) not in ("Drawings", None) else ("Capital" if btype == "Sole proprietor" else "Cash receipts (other)")
                else:
                    generic = not r["head"] or re.fullmatch(r"(misc\w*|general|expenses?|exp|others?|sundry|petty)", r["head"].strip().lower())
                    acc = (head_of(r["what"]) if generic else None) or (tidy_head(r["head"]) if r["head"] else None) or head_of(r["what"]) or r["what"][:40]
            if r["payment"]:
                B.post(r["date"], "Cash", [(acc, r["payment"], 0.0), ("Cash in hand", 0.0, r["payment"])], r["what"], d["file"], "cash")
            if r["receipt"]:
                if split:
                    B.post(r["date"], "Cash", [("Cash in hand", r["receipt"], 0.0), ("Sales", 0.0, split[0]), ("GST", 0.0, split[1])],
                           r["what"] + " (cash sales; GST as written in the cash book)", d["file"], "cash")
                else:
                    B.post(r["date"], "Cash", [("Cash in hand", r["receipt"], 0.0), (acc, 0.0, r["receipt"])], r["what"], d["file"], "cash")
            cash_rows.append(dict(r, account=acc if not split else "Sales + GST"))
        twins = sum(1 for b in contra_bank if b.get("twin"))
        # only a two-sided cash book (receipts AND payments) can show cash drawn from the bank; a payments-only petty cash list
        # cannot, so the check would be a false alarm (18 Dec: Godavari petty cash book)
        if contra_bank and any("head" in r for r in rs) and any(r.get("receipt") for r in rs) and any(r.get("payment") for r in rs):
            B.checks.append({"check": "Cash paid into / taken from the bank: cash book = bank statement", "pass": twins == len(contra_bank),
                             "detail": f"{twins} of {len(contra_bank)} bank cash lines found in the cash book"})
        d.update(used_for=f"{n_used} cash entries", status="used" if n_used else "NOT USED - no entries found")
    if cb_closing is not None:
        B.checks.append({"check": "Cash in the books = the cash book's own closing balance", "pass": abs(B.bal("Cash in hand") - cb_closing) < 0.011,
                         "detail": f"books ₹{B.bal('Cash in hand'):,.2f}, cash book ₹{cb_closing:,.2f}"})

    # the same party under two names: an unnamed / misread bill whose balance is exactly the opposite of a named party's (the bank paid
    # the named party for it) -> one party (18 Dec, Vaigai: a photo of our sales bill lost the customer's name)
    for p in [x for x in B.parties if abs(B.bal(x)) > 0.5]:
        if p not in B.parties or abs(B.bal(p)) <= 0.5:
            continue
        twins = [q for q in B.parties if q != p and abs(B.bal(q) + B.bal(p)) < 0.011]
        named = [q for q in twins if not q.startswith("Party of ")]
        if p.startswith("Party of ") and len(named) == 1:
            B.merge(p, named[0], f"The bill in {p[9:]} had no readable customer name; {named[0]} paid exactly its amount ₹{abs(B.bal(p)):,.2f}, "
                                 f"so it is {named[0]}'s bill.", ye)

    # walk-in (unregistered) customers not paid through the bank: cash sales, as the bills are the cash sale record
    for p, info in B.parties.items():
        if info.get("b2c") and B.bal(p) > 0.009:
            for l in [x for x in B.lines if x["account"] == p and x["dr"] > 0 and x["kind"] == "bill"]:
                B.post(l["date"], l["ref"], [("Cash in hand", l["dr"], 0.0), (p, 0.0, l["dr"])], f"Cash sale {l['ref']} - {p} (unregistered customer)", l["source"], "cash")
            B.notes.append(f"Bills to unregistered customers with no bank receipt are taken as cash sales ({p}).")

    # ---- 6. the owner's / partners' note
    adjs, cash_counted, gst_note, loan_stated = note_adjustments(B, by, note_txt, people, sender, ye, loan_accs, btype, prepaid_bills, answers)
    if not by["cash book"] and (cash_counted or B.opening.get("Cash in hand")) and not re.match(r"there were no cash", str(answers.get("missing:cashbook", "")), re.I):
        B.ask("missing:cashbook", "I found no cash book, but the business keeps cash. Cash sales and cash expenses are missing. Attach the cash book, "
              "or tell me there were no cash transactions.", [ATTACH, "There were no cash transactions"])

    # ---- 7. proofs
    if cash_counted is not None:
        cb = B.bal("Cash in hand")
        ok = abs(cb - cash_counted) < 1
        B.checks.append({"check": "Cash in the books = cash counted on the last day", "pass": ok,
                         "detail": f"books ₹{cb:,.2f}, counted ₹{cash_counted:,.2f}", "key": True})
        if not ok and re.match(r"write", str(answers.get("cashdiff", "")), re.I):
            diff = round(cb - cash_counted, 2)                   # the user chose to write the difference off
            B.post(ye, "Adjustment", [("Cash shortage / (excess)", diff, 0.0), ("Cash in hand", 0.0, diff)] if diff > 0 else
                   [("Cash in hand", -diff, 0.0), ("Cash shortage / (excess)", 0.0, -diff)], "cash difference written off (your answer)", "your answers", "cash")
            B.notes.append(f"Cash difference of ₹{diff:,.2f} written off as you said.")
            B.checks[-1].update({"pass": True, "detail": B.checks[-1]["detail"] + f"; difference ₹{diff:,.2f} written off as you said"})
        elif not ok:
            B.ask("cashdiff", f"The cash in the books is ₹{cb:,.2f} but ₹{cash_counted:,.2f} was counted - a difference of ₹{cb - cash_counted:,.2f}. "
                  "Is a cash sale, a cash payment or a deposit missing? (I have not written off the difference.)",
                  ["Something is missing - I'll attach the papers", "Write the difference off as cash shortage / excess"])
    if loan_stated:
        la, stated, intr = loan_stated
        mine = round(-B.bal(la) + intr, 2)
        B.checks.append({"check": "Loan balance = the bank's certificate", "pass": abs(mine - stated) < 1,
                         "detail": f"books ₹{mine:,.2f} (after interest ₹{intr:,.2f}), certificate ₹{stated:,.2f}", "key": True})
    gst = B.bal("GST") - sum(x["amount"] for x in adjs if x.get("other_account") == "GST")
    if gst_note:
        ok = (gst > 0) == (gst_note == "credit")
        B.checks.append({"check": "GST position agrees with the note", "pass": ok,
                         "detail": f"books: {'input credit carried forward' if gst > 0 else 'payable'} ₹{abs(gst):,.2f}; note says {gst_note}"})
    if btype == "Partnership firm":
        ps = [p["partner"] for p in people if p.get("partner")]
        missing = [p["name"] for p in ps if not p.get("share")]
        B.checks.append({"check": "Partners, profit-sharing ratio and capitals known", "pass": bool(ps) and not missing,
                         "detail": "; ".join(f"{p['name']}: share {p.get('share', '?')}, capital ₹{p.get('capital', 0):,.2f}, interest on capital "
                                             f"{p.get('interest_on_capital_pct', 0):g}%, salary ₹{p.get('salary', 0):,.2f}" for p in ps) or "no partners found", "key": True})
        if not ps:
            B.ask("partners", "This is a partnership firm, but I found no partners' details. Type each partner as: name, share, capital "
                  "(for example: 'K. Senthilnathan 3 1050000; P. Revathi 2 700000').", [], "text")
        elif missing:
            B.questions.append("What is the profit-sharing ratio of " + ", ".join(missing) + "?")
    for d in docs:
        if not d["status"]:
            d["status"] = "NOT USED - " + ("I could not tell what this document is" if d["kind"] in ("unknown", "other spreadsheet") else d["kind"])
            if d["kind"] in ("unknown", "other spreadsheet", "unreadable spreadsheet"):
                B.questions.append(f"What is {d['file']}? I could not tell (not a bill, bank statement, balance sheet, cash book or note).")
    B.checks.insert(0, {"check": "Every file in the folder accounted for (used, or listed with the reason)", "pass": True,
                        "detail": f"{len(docs)} files: " + ", ".join(f"{n} {k}" for k, n in Counter(d['kind'] for d in docs).most_common())})
    not_used = [d["file"] for d in docs if str(d["status"]).startswith("NOT")]
    if not_used:
        B.checks.append({"check": "Every document used", "pass": False, "detail": f"{len(not_used)} not used: " + ", ".join(not_used[:6]), "key": True})
    if B.bal("Suspense"):
        B.checks.append({"check": "Every bank line explained", "pass": False, "detail": f"₹{B.bal('Suspense'):,.2f} in Suspense", "key": True})
    if unknown:
        B.checks.append({"check": "Every bill: sale or purchase known", "pass": False, "detail": ", ".join(u["file"] for u in unknown[:5]), "key": True})

    # ---- 8. trial balance for the engine
    tb, partylines = [], {}
    deb = round(sum(max(B.bal(p), 0) for p in B.parties), 2)
    cre = round(sum(max(-B.bal(p), 0) for p in B.parties), 2)
    gst_name = None
    for a in B.accounts():
        if a in B.parties:
            partylines[a] = "Sundry debtors" if B.bal(a) > 0 else "Sundry creditors"
            continue
        v = B.bal(a)
        if abs(v) < 0.005:
            continue
        name, group = a, ""
        if a == "GST":
            name, group = ("GST input credit carried forward", "Other current assets") if v > 0 else ("GST payable", "Other current liabilities")
            gst_name = name
        elif a == "Round off":
            group = "Other expenses"
        elif a == "Suspense":
            group = "Other current liabilities" if v < 0 else "Other current assets"
        elif a in B.fixed:
            group = "Property, plant and equipment"
        elif re.search(r"\bwages\b|salar", a, re.I) and v > 0:
            group = "Employee benefits"          # shop staff of a trader: P&L, not the Trading account (no manufacturing)
        tb.append({"account": name, "debit": round(v, 2) if v > 0 else 0, "credit": round(-v, 2) if v < 0 else 0, "group": group, "ledger": a})
    if deb:
        tb.append({"account": "Sundry debtors", "debit": deb, "credit": 0, "group": "Trade receivables", "ledger": "(debtors)"})
    if cre:
        tb.append({"account": "Sundry creditors", "debit": 0, "credit": cre, "group": "Trade payables", "ledger": "(creditors)"})
    for x in adjs:                                          # the GST account's name is known only now
        for k in ("account", "other_account"):
            if x.get(k) == "GST":
                x[k] = gst_name or "GST payable"
    name = our_name or (folder.name)
    m = re.search(r"\(([^,()]+?),\s*proprietor", note_txt)
    if m:
        name = m.group(1).strip()
    case_partners = [{"name": q["name"], "share": q.get("share", 0), "capital_type": q.get("capital_type", "fixed"),
                      "interest_on_capital_pct": q.get("interest_on_capital_pct", 0), "salary": q.get("salary", 0), "commission": 0}
                     for q in (p["partner"] for p in people if p.get("partner"))]
    case = {"business": {"type": btype, "name": name, "year_end": ye.strftime("%d-%m-%Y")}, "partners": case_partners, "trial_balance": [
        {k: r[k] for k in ("account", "debit", "credit", "group")} for r in tb], "journal": [], "adjustments": adjs,
        "pre_notes": B.notes, "pre_questions": list(dict.fromkeys(B.questions))}
    if own_tmp:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)
    return {"books": B, "case": case, "tb": tb, "partylines": partylines, "docs": docs, "bank": bank_rows, "bank_info": bank_info,
            "cash": cash_rows, "bills": rows, "our_gstin": ours, "our_name": our_name, "owner": owner, "year_end": ye, "bs_items": bs_items,
            "cash_counted": cash_counted, "business_type": btype, "partners": case_partners}


def is_document_folder(src):
    """A client's folder of business documents: bills (PDFs / photos) together with a bank statement, last year's balance sheet, a cash
    book or an owner's note - or at least two of those. Quick look: file names and the text of digital PDFs, no OCR.
    Not a folder of Tally / Excel exports only (those are books files: 18 Dec, the Tally sample folder must keep its own route)."""
    p = Path(str(src).strip().strip('"'))
    if not p.is_dir():
        return False
    import pymupdf
    kinds, pics = set(), 0
    for f in list(p.rglob("*"))[:300]:
        if not f.is_file():
            continue
        n, suf = f.name.lower(), f.suffix.lower()
        if suf in INV.READABLE:
            pics += 1
        if re.search(r"statement|stmt", n):
            kinds.add("bank statement")
        elif re.search(r"balance sheet|\bbs\b|^bs ", n):
            kinds.add("balance sheet")
        elif re.search(r"year end|details from|instructions|note", n):
            kinds.add("note")
        elif suf in SHEETS and not FG.is_template(f) and re.search(r"cash|petty", n):
            kinds.add("cash book")
        elif suf == ".pdf":
            try:
                with pymupdf.open(f) as d:
                    t = d[0].get_text()[:1500].lower()
                for k, rx in (("bank statement", r"statement of account"), ("balance sheet", r"balance sheet as"),
                              ("note", r"to our accountant|year[- ]end details")):
                    if re.search(rx, t):
                        kinds.add(k)
            except Exception:
                pass
    return (len(kinds) >= 1 and pics - len(kinds) >= 3) or len(kinds) >= 2


def facts(src):
    """What the documents state without OCR (for the chat: do not ask what the folder already says). Reads digital PDFs and typed notes /
    e-mails (.txt, .eml, .md, .docx) - 18 Dec, Vaigai blind run: the partners' e-mail was a .txt, so the chat asked the business type."""
    p = Path(str(src).strip().strip('"'))
    out = {}
    try:
        import pymupdf
        txt, name = "", ""
        for f in sorted(p.rglob("*"))[:200]:
            suf = f.suffix.lower()
            if suf == ".pdf":
                with pymupdf.open(f) as d:
                    t = d[0].get_text()[:3000]
                if not name and (m := re.search(r"account\s*name\s*:\s*([^\n|]+)", t, re.I)):
                    name = m.group(1).strip()
                if re.search(r"to our accountant|year[- ]end details|proprietor|partners?hip|balance sheet as", t, re.I):
                    txt += "\n" + t
            elif suf in NOTE_EXT and f.is_file():
                txt += "\n" + note_text(f)[:20000]
        low = txt.lower()
        if re.search(r"partnership deed|partnership firm|\bpartners'? (capital|current)|profit and loss shared|between [a-z]+ and me", low):
            out["business_type"] = "Partnership firm"
        elif re.search(r"\bproprietor|proprietorship", low):
            out["business_type"] = "Sole proprietor"
        elif re.search(r"\bpartnership\b", low):
            out["business_type"] = "Partnership firm"
        m = re.search(r"\(([^,()]+?),\s*proprietor", txt)
        if m:
            out["business_name"] = m.group(1).strip()
        elif name:
            out["business_name"] = name.title() if name.isupper() else name
        out["documents"] = "bills, bank statement, last year's balance sheet, cash book, note / e-mail (read by the workspace when it runs)"
    except Exception:
        pass
    return out


def card_result(res, m, xl):
    """The workspace card's answer: summary, checks, numbers, questions."""
    from automations import inr
    n = m.numbers()
    bs = m.balance_sheet()
    B = res["books"]
    deb = sum(r["debit"] for r in res["tb"] if r["account"] == "Sundry debtors")
    checks = list(B.checks) + [
        {"check": "Trial balance agrees (debits = credits)", "pass": abs(sum(r["debit"] for r in res["tb"]) - sum(r["credit"] for r in res["tb"])) < 0.01,
         "detail": f"₹{sum(r['debit'] for r in res['tb']):,.2f}"},
        {"check": "Balance Sheet agrees (after the year-end adjustments)", "pass": abs(bs["total_assets"] - bs["total_liabilities"]) < 0.01,
         "detail": f"₹{bs['total_assets']:,.2f} = ₹{bs['total_liabilities']:,.2f}"}]
    checks[-2]["key"] = checks[-1]["key"] = True
    kinds = Counter(d["kind"] for d in res["docs"])
    notused = [d for d in res["docs"] if str(d["status"]).startswith("NOT")]
    qs = list(dict.fromkeys(res["case"]["pre_questions"] + list(m.questions)))
    failed = [c for c in checks if c.get("key") and not c["pass"]]
    final = not failed and not qs                         # 18 Dec (Vaigai blind run): failed proofs were shown as if the accounts were final
    sales = -sum(m.net(x) for x in m.accounts_in("Sales", "Sales returns"))
    # 18 Dec (user's Vaigai run 3): for a firm 'profit_for_the_year' is AFTER partners' interest and salary, so the chat called the
    # divisible profit 'Net profit' (1,22,621.66 instead of 3,71,621.66). Show the P&L net profit, the partners' charges and what is shared.
    if res.get("partners"):
        pay = round(n["net_profit_before_partners_and_tax"] - n["profit_before_tax"], 2)
        prof = [("Net profit", n["net_profit_before_partners_and_tax"]), ("Less: partners' interest on capital and salary", -pay)]
        if n.get("tax"):
            prof += [("Profit before tax", n["profit_before_tax"]), ("Less: income tax", -n["tax"])]
        prof += [("Profit shared by the partners (after the above)", n["profit_for_the_year"])]
    elif n.get("tax"):
        prof = [("Profit before tax", n["profit_before_tax"]), ("Less: income tax", -n["tax"]), ("Net profit (after tax)", n["profit_for_the_year"])]
    else:
        prof = [("Net profit", n["profit_for_the_year"])]
    lines = [("Net sales", sales), ("Gross profit", n["gross_profit"])] + prof + [
             ("Closing stock", next((e["amount"] for e in m.entries if e["type"] == "closing_stock"), 0)),
             ("Balance Sheet total", n["balance_sheet_total"])] + ([("Closing capital", n["closing_capital"])] if "closing_capital" in n else [])
    if res.get("partners"):
        rows = {r["name"]: r for r in m.partner_rows()}
        for p in res["partners"]:
            r = rows.get(p["name"], {})
            lines.append((f"{p['name']}: current account (closing)", r.get("closing_current", 0)))
    head = (f"**{res['case']['business']['name']}: final accounts for the year ended {res['year_end']:%d-%m-%Y}** "
            if final else
            f"**⚠ PROVISIONAL - NOT FINAL: {res['case']['business']['name']}, year ended {res['year_end']:%d-%m-%Y}.** "
            f"{len(failed)} key proof(s) failed" + (f" and {len(qs)} question(s) are open" if qs else "") +
            ": do not give these figures to anyone until they are fixed. ")
    summary = (head + f"({res['business_type']}{', from the documents' if res['business_type'] != 'not given' else ''}).\n\n"
               + ("".join(f"✖ **{c['check']}** - {c['detail']}\n\n" for c in failed) if failed else "") +
               f"I read **{len(res['docs'])} files**: " + ", ".join(f"{v} {k}" for k, v in kinds.most_common()) + ". "
               f"Bills read by OCR: {sum(1 for r in res['bills'] if r['how'].startswith('OCR'))}.\n\n"
               "What I did, like an accountant: opening balances from last year's balance sheet → every bill posted (sales, purchases, expenses, "
               "asset, GST) → every bank line matched to a party, last year's balance, the owner or a heading → petty cash book → the owner's "
               f"note turned into {len(res['case']['adjustments'])} year-end adjustments → Trading & P&L and Balance Sheet with live formulas.\n\n"
               + ("| Figure | ₹ |\n|---|---|\n" if final else "| Figure (provisional) | ₹ |\n|---|---|\n") + "\n".join(f"| {k} | {inr(v)} |" for k, v in lines) + "\n\n"
               + ("**Proofs:** " + "; ".join(("✔ " if c["pass"] else "✖ ") + c["check"] for c in checks) + "\n\n")
               + (f"**Not used ({len(notused)}):** " + ", ".join(f"{d['file']} ({d['status'][11:]})" for d in notused[:8]) + "\n\n" if notused else "")
               + ("**Questions for you:**\n" + "\n".join(f"{i}. {q}" for i, q in enumerate(qs[:10], 1)) + "\n\n" if qs else
                  "**No open questions:** every bank line, bill and point of the note was used.\n\n")
               + f"Press **📊 Open {xl.name} here**: sheets Documents (every file and what it was used for), Books journal, TB from documents, "
                 "Parties, Bank lines, Cash book, Owner's note, Bills, Opening balances, then the trial balance, adjustments and final accounts.")
    numbers = {"net_sales": round(sales, 2), "gross_profit": n["gross_profit"], "net_profit": n["net_profit_before_partners_and_tax"] if res.get("partners") else n["profit_for_the_year"],
               "profit_shared_by_partners": n["profit_for_the_year"] if res.get("partners") else None,
               "balance_sheet_total": n["balance_sheet_total"], "closing_capital": n.get("closing_capital"),
               "debtors": round(deb - sum(e["amount"] for e in m.entries if e["type"] == "bad_debts"), 2),
               "bank": round(B.bal("Bank"), 2), "cash": round(B.bal("Cash in hand"), 2), "gst_credit_or_payable": round(B.bal("GST"), 2),
               "status": "final" if final else "PROVISIONAL - not final"}
    # 18 Dec: the question card - each question with an id and options; missing documents first, at most 8 at a time
    sq = {q["text"]: q for q in B.qs}
    qcard = [sq.get(q) or {"id": "q:" + qkey(q), "text": q, "options": [], "kind": "text"} for q in qs]
    qcard.sort(key=lambda q: (not q["id"].startswith("missing:"), not q["id"].startswith(("partners", "year:")), 0))
    return {"summary": summary, "files": [xl.name], "checks": checks, "numbers": numbers, "questions": qs, "qcard": qcard[:8],
            "assumptions": B.notes + [str(x) for x in m.notes] + ["Depreciation on assets bought in the year counts the month of purchase as a full month.",
                                                                    "A bill whose GST had to be worked out from the item line is marked 'please check' on the Documents sheet."],
            "relevant_inputs": []}


def card_run(src, outdir, answers=None, name="final_accounts.xlsx"):
    res, m, xl = run_folder(src, outdir, answers, name)
    return card_result(res, m, xl)


# ---- Excel: the engine's final accounts + the working sheets from the documents ----------------------------------------------------
def write(res, path):
    m = FG.model_from(res["case"])
    FG.write_excel(m, path)
    from openpyxl import load_workbook
    from openpyxl.styles import Font, PatternFill
    wb = load_workbook(path)
    bold, head, blue = Font(bold=True), PatternFill("solid", fgColor="E8ECF8"), Font(color="1F4E9E")
    red = PatternFill("solid", fgColor="FBE3E3")

    def sheet(title, cols, widths):
        ws = wb.create_sheet(title)
        ws.append(cols)
        for c in ws[1]:
            c.font, c.fill = bold, head
        for i, w in enumerate(widths):
            ws.column_dimensions[chr(65 + i)].width = w
        ws.freeze_panes = "A2"
        return ws

    B = res["books"]
    ws = sheet("Documents", ["File", "Taken as", "Read by", "Used for", "Status"], (42, 16, 34, 30, 60))
    for d in res["docs"]:
        ws.append([d["file"], d["kind"], d["read_by"], d["used_for"], d["status"]])
        if str(d["status"]).startswith("NOT"):
            for c in ws[ws.max_row]:
                c.fill = red

    # the journal from the documents; the trial balance is SUMIFS on it (live)
    jn = sheet("Books journal", ["Date", "Ref", "Account", "TB line", "Debit", "Credit", "Narration", "From document"], (11, 16, 32, 30, 14, 14, 50, 34))
    tbline = {r["ledger"]: r["account"] for r in res["tb"]}
    tbline.update({p: res["partylines"].get(p, "Sundry debtors") for p in B.parties})
    for l in sorted(B.lines, key=lambda x: (x["date"] or date.min, x["kind"] != "opening")):
        jn.append([l["date"], l["ref"], l["account"], tbline.get(l["account"], l["account"]), l["dr"] or None, l["cr"] or None, l["narration"], l["source"]])
        jn.cell(jn.max_row, 1).number_format = "DD-MM-YYYY"
    last = jn.max_row
    jn.append(["", "", "Total", "", f"=ROUND(SUM(E2:E{last}),2)", f"=ROUND(SUM(F2:F{last}),2)", f'=IF(ABS(E{last + 1}-F{last + 1})<0.01,"OK","CHECK")'])
    for c in jn[jn.max_row]:
        c.font = bold

    tbs = sheet("TB from documents", ["Trial balance line", "Debit", "Credit", "Net (from the journal)", "Figure given to the accounts", "Check"], (34, 15, 15, 18, 18, 10))
    rng = lambda col: f"'Books journal'!${col}$2:${col}${last}"
    for r in res["tb"]:
        i = tbs.max_row + 1
        tbs.append([r["account"], r["debit"] or None, r["credit"] or None,
                    f"=ROUND(SUMIFS({rng('E')},{rng('D')},A{i})-SUMIFS({rng('F')},{rng('D')},A{i}),2)", round(r["debit"] - r["credit"], 2),
                    f'=IF(ABS(D{i}-E{i})<0.01,"OK","CHECK")'])
        tbs.cell(i, 5).font = blue
    e = tbs.max_row
    tbs.append(["Total", f"=ROUND(SUM(B2:B{e}),2)", f"=ROUND(SUM(C2:C{e}),2)", f"=ROUND(SUM(D2:D{e}),2)", "", f'=IF(ABS(B{e + 1}-C{e + 1})<0.01,"OK","CHECK")'])
    for c in tbs[tbs.max_row]:
        c.font = bold

    ps = sheet("Parties", ["Party", "GSTIN", "Opening", "Debits", "Credits", "Closing (+ owes us / - we owe)", "Bills"], (34, 18, 14, 14, 14, 22, 50))
    prng = lambda col: f"'Books journal'!${col}$2:${col}${last}"
    for p, info in sorted(B.parties.items()):
        i = ps.max_row + 1
        ps.append([p, info["gstin"], round(B.opening.get(p, 0), 2) or None,
                   f'=ROUND(SUMIFS({prng("E")},{prng("C")},A{i},{prng("B")},"<>Opening"),2)',
                   f'=ROUND(SUMIFS({prng("F")},{prng("C")},A{i},{prng("B")},"<>Opening"),2)', f"=ROUND(C{i}+D{i}-E{i},2)", ", ".join(b for b in info["bills"] if b)])

    if res["bank"]:
        bs = sheet("Bank lines", ["Date", "Narration", "Withdrawal", "Deposit", "Balance (statement)", "Posted to", "Why"], (11, 48, 14, 14, 16, 30, 40))
        bi = res["bank_info"]
        bs.append(["", "OPENING BALANCE", None, None, bi["opening"], "", ""])
        for r in res["bank"]:
            bs.append([r["date"], r["narration"], r["withdrawal"] or None, r["deposit"] or None, r["balance"], r["account"], r["why"]])
            bs.cell(bs.max_row, 1).number_format = "DD-MM-YYYY"
            if r["account"] == "Suspense":
                for c in bs[bs.max_row]:
                    c.fill = red
        n = bs.max_row
        bs.append([])
        bs.append(["", "Opening + deposits - withdrawals", None, None, f"=ROUND(E2+SUM(D3:D{n})-SUM(C3:C{n}),2)"])
        bs.append(["", "Closing balance printed on the statement", None, None, bi["closing"]])
        bs.append(["", "Check", None, None, f'=IF(ABS(E{n + 2}-E{n + 3})<0.01,"OK","CHECK")'])

    if res["cash"]:
        cs = sheet("Cash book", ["Date", "Paid for / received", "Payment", "Receipt", "Posted to"], (11, 44, 14, 14, 30))
        for r in res["cash"]:
            cs.append([r["date"], r["what"], r["payment"] or None, r["receipt"] or None, r["account"]])
            cs.cell(cs.max_row, 1).number_format = "DD-MM-YYYY"
        cr = lambda col: f"'Books journal'!${col}$2:${col}${last}"
        cs.append([])
        cs.append(["", "Cash in hand in the books (all cash entries)", f'=ROUND(SUMIFS({cr("E")},{cr("C")},"Cash in hand")-SUMIFS({cr("F")},{cr("C")},"Cash in hand"),2)'])
        k = cs.max_row
        if res["cash_counted"] is not None:
            cs.append(["", "Cash counted on the last day (owner's note)", res["cash_counted"]])
            cs.append(["", "Check", f'=IF(ABS(C{k}-C{k + 1})<1,"OK","CHECK")'])

    nd = next((d for d in res["docs"] if d.get("points")), None)
    if nd:
        ns = sheet("Owner's note", ["Point in the note", "What I did with it"], (110, 60))
        for p in nd["points"]:
            ns.append([p["point"], p["did"]])
            if p["did"].startswith("NOT"):
                for c in ns[ns.max_row]:
                    c.fill = red

    bl = sheet("Bills", ["File", "Read by", "Type", "Bill no.", "Date", "Party", "Party GSTIN", "Account", "Taxable", "CGST", "SGST", "IGST", "Round off",
                         "Total", "Check"], (34, 30, 22, 18, 11, 30, 18, 22, 13, 11, 11, 11, 9, 13, 8))
    for r in res["bills"]:
        i = bl.max_row + 1
        bl.append([r["file"], r["how"], r["kind"], r["invoice_no"], r["date"], r["party"], r["party_gstin"], r["account"], r["taxable"], r["cgst"], r["sgst"],
                   r["igst"], r["round_off"], r["total"], f'=IF(ABS(I{i}+J{i}+K{i}+L{i}+M{i}-N{i})<0.01,"OK","CHECK")'])
    if res["bs_items"]:
        ob = sheet("Opening balances", ["Line in last year's balance sheet", "Side", "Amount", "Account in the books"], (48, 12, 16, 34))
        for it in res["bs_items"]:
            ob.append([it["name"], "Liabilities" if it["side"] == "L" else "Assets", it["amount"], it.get("account", "")])
        n = ob.max_row
        ob.append(["Total liabilities", "", f'=ROUND(SUMIFS(C2:C{n},B2:B{n},"Liabilities"),2)'])
        ob.append(["Total assets", "", f'=ROUND(SUMIFS(C2:C{n},B2:B{n},"Assets"),2)'])
        ob.append(["Check", "", f'=IF(ABS(C{n + 1}-C{n + 2})<0.01,"OK","CHECK")'])
    for s_ in wb.worksheets[-12:]:
        for row in s_.iter_rows(min_row=2):
            for c in row:
                if isinstance(c.value, float):
                    c.number_format = "#,##,##0.00"
    wb.save(path)
    return m


def run_folder(folder, outdir, answers=None, name="final_accounts.xlsx"):
    res = build(folder, answers)
    out = Path(outdir) / name
    m = write(res, out)
    return res, m, out
