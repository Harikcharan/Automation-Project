"""Invoices -> purchase & sales registers, GST summary and journal entries (Excel with live formulas).

Reads a folder (or one file, or a .zip) of invoice PDFs / photos:
  * digital PDFs: the text inside the PDF (PyMuPDF);  scanned PDFs and photos: Tesseract OCR
  * fields: the research step S1's own reader (invoice_parsing.extract): invoice no., date, GSTINs, taxable value, CGST/SGST/IGST, total
  * sales or purchase: by OUR GSTIN (the GSTIN found on almost every document, or the one you give)
  * ledger account: code rules on the item words (rent, broadband, laptop, ...; goods for resale -> Purchases)
  * GST rule: ITC on food and beverages / staff welfare is blocked (Section 17(5)) -> the GST is added to the expense
Every invoice is proved: taxable + taxes + round-off must equal the printed total, or it is marked CHECK for a person.
"""

import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from collections import Counter
from pathlib import Path

try:
    from automations import inr
except ImportError:                     # running on its own
    from __init__ import inr

SCRIPTS = Path(__file__).resolve().parents[1]
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
PROJECT = SCRIPTS.parent
TESSERACT = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")
READABLE = {".pdf", ".jpg", ".jpeg", ".png"}

META = {
    "id": "invoice_register", "title": "Invoices to books (journal to balance sheet)", "category": "Accounting",
    "summary": "Attach a folder of invoices (PDF, scanned or photo). Reads every invoice and takes it all the way: sales and purchase "
               "registers, month-wise GST summary, journal, ledgers, trial balance, Trading & P&L and balance sheet. Excel with live "
               "formulas; yellow cells for what invoices cannot show (stock, owner's drawings, capital).",
    "inputs": [
        {"name": "source", "label": "Invoices: a folder, a .zip or one PDF", "type": "file", "default": ""},
        {"name": "our_gstin", "label": "Our GSTIN (optional - found automatically)", "type": "text", "default": ""},
        {"name": "opening_stock", "label": "Opening stock (₹) - not on invoices", "type": "number", "default": 0},
        {"name": "closing_stock", "label": "Closing stock (₹) - not on invoices", "type": "number", "default": 0},
        {"name": "drawings", "label": "Goods taken by the owner at cost (₹)", "type": "number", "default": 0},
        {"name": "opening_capital", "label": "Owner's opening capital (₹) - sole proprietor", "type": "number", "default": 0},
        {"name": "business_type", "label": "Type of business", "type": "choice", "default": "not given",
         "choices": ["not given", "Sole proprietor", "Partnership firm", "LLP", "Company"],
         "help": "The final accounts and Schedule III change with the type of business."},
        {"name": "business_name", "label": "Business name (optional)", "type": "text", "default": ""},
        {"name": "partners", "label": "Partners: name, share %, opening capital (e.g. Ravi 60 500000; Sita 40 300000)", "type": "text", "default": ""},
        {"name": "interest_on_capital", "label": "Interest on partners' capital (% a year, as per deed)", "type": "percent", "default": 0},
        {"name": "share_capital", "label": "Company: paid-up share capital (₹)", "type": "number", "default": 0},
        {"name": "opening_reserves", "label": "Company: opening reserves and surplus (₹)", "type": "number", "default": 0},
        {"name": "tax_rate", "label": "Income-tax rate % (0 = standard rate for the business type)", "type": "percent", "default": 0},
    ],
    "example": "Make the purchase and sales register from this folder of invoices",
}

# item words -> ledger account (purchases of goods for resale are the default)
ACCOUNTS = [
    (r"\brent\b|lease rent", "Rent"),
    (r"broadband|internet|telephone|mobile bill|phone", "Telephone & Internet"),
    (r"audit|accounting|tax filing|professional|legal|consult", "Professional Fees"),
    (r"repair|maintenance|servicing", "Repairs & Maintenance"),
    (r"printing|pamphlet|advert|hoarding|banner", "Advertisement"),
    (r"\btea\b|snack|refreshment|staff welfare|lunch|canteen", "Staff Welfare"),
    (r"\bink\b|toner|cartridge|stationery|stapler|ball ?pens?|cello ?tape|\bpaper\b|register book", "Printing & Stationery"),
    (r"laptop|computer|desktop|printer|server", "Computers"),
    (r"table|chair|furniture|almirah|cupboard|rack|sofa", "Furniture & Fixtures"),
    (r"electricity|power bill|bescom", "Electricity"),
    (r"courier|freight outward|carriage outward|delivery to customer", "Courier & Freight Outward"),
    (r"freight|transport|cartage", "Freight Inward"),
    (r"insurance|policy|premium", "Insurance"),
]
# GST classification codes on the invoice (HSN for goods, SAC for services; first 4 digits) -> ledger account. Facts, not guesses.
HSN_ACCOUNTS = {"8471": "Computers", "8443": "Computers", "9401": "Furniture & Fixtures", "9403": "Furniture & Fixtures",
                "9972": "Rent", "9984": "Telephone & Internet", "9982": "Professional Fees", "9983": "Professional Fees",
                "9987": "Repairs & Maintenance", "9989": "Advertisement", "9963": "Staff Welfare", "9965": "Freight Inward",
                "9968": "Courier & Freight Outward", "9969": "Electricity", "9971": "Insurance"}
BLOCKED_ITC = {"Staff Welfare"}          # Section 17(5): food & beverages


def _party(lines, gstin, kind=""):
    """The party's name: the nearest line above its GSTIN that is not an address or a heading.
    A walk-in customer has no GSTIN: then the line after 'Bill To' (17 Dec: 10 sales had no name)."""
    idx = next((i for i, l in enumerate(lines) if gstin and gstin in l.upper().replace(" ", "")), None)
    if idx is None:
        if kind.startswith("Sales"):
            for i, l in enumerate(lines):
                m = re.match(r"(?:bill(?:ed)?\s*to|buyer|customer|m/s)\b\s*:?\s*(.*)", l, re.I)
                if m:
                    rest = m.group(1).split(",")[0].strip()
                    return rest or (lines[i + 1].split(",")[0].strip() if i + 1 < len(lines) else "")
        return ""
    skip = re.compile(r"\d|gstin|bill(ed)?\s*to|invoice|state|^to\b|^m/s|original|recipient|tax", re.I)
    for j in range(idx - 1, max(-1, idx - 5), -1):
        s = lines[j].strip(" :")
        if s and not skip.search(s):
            return s
    return ""


def _account(text, kind):
    """1) the HSN/SAC codes printed on the invoice, 2) item words, 3) goods for resale -> Purchases."""
    if kind != "Purchase":
        return "Sales"
    body = re.sub(r"computer[- ]generated", "", text, flags=re.I)          # 17 Dec: every invoice's footer said 'computer-generated'
    codes = [m.group(1) for m in re.finditer(r"(?<![\d,.\-])(\d{4}(?:\d{2}){0,2})(?![\d,.])", body)
             if not re.search(r"(?:-|pin)\s*$", body[max(0, m.start() - 6):m.start()], re.I)]   # not a PIN code
    found = Counter(HSN_ACCOUNTS[c[:4]] for c in codes if c[:4] in HSN_ACCOUNTS)
    if found:
        return found.most_common(1)[0][0]
    for rx, acc in ACCOUNTS:
        if re.search(rx, body.lower()):
            return acc
    return "Purchases"


def collect(source, tmp):
    p = Path(str(source).strip().strip('"'))
    if p.is_file() and p.suffix.lower() == ".zip":
        out = Path(tmp) / "zip"
        with zipfile.ZipFile(p) as z:
            z.extractall(out)
        p = out
    if p.is_dir():
        return sorted(f for f in p.rglob("*") if f.suffix.lower() in READABLE)
    return [p] if p.exists() else []


def skipped(source):
    """Files in the folder that are not invoices by their type (Excel, Word, ...): listed, never dropped silently (18 Dec, Godavari run 1:
    the petty cash Excel appeared nowhere)."""
    p = Path(str(source).strip().strip('"'))
    return sorted(f for f in p.rglob("*") if f.is_file() and f.suffix.lower() not in READABLE and not f.name.startswith((".", "~$"))) if p.is_dir() else []


# ---- reading one bill: the text, then the nine fields; a photo is tried in several versions until the bill PROVES itself ----------
def _clean(txt):
    """OCR puts stray marks before labels ('‘Sub Total') and reads 'R/O' as 'RIO': the field reader then misses the line."""
    out = []
    for l in (txt or "").splitlines():
        l = re.sub(r"^[\s‘’'`“”\"_~|.,:;]+", "", l)
        l = re.sub(r"\bR\s*[I1l/|]\s*O\b", "R/O", l)
        out.append(l)
    return "\n".join(out)


def _fields(txt):
    import invoice_parsing as IP
    t = _clean(txt)
    x = IP.extract(t)
    lines = [" ".join(l.split()) for l in t.splitlines() if l.strip()]
    if x["taxable_value"] is None:   # "GST BILL" layout: "Total" on one line, the amount on the next (17 Dec: 2 of 10 missed)
        for i, l in enumerate(lines[:-1]):
            if re.fullmatch(r"(sub\s*)?total(\s*\(rs\.?\))?\s*:?", l, re.I) and (v := IP.amounts_in(lines[i + 1])):
                x["taxable_value"] = v[0]
                break
    if x["total"] is None:           # credit notes and other layouts name the total differently
        for l in lines:
            m = re.match(r"(credit amount|debit amount|amount payable|net amount|invoice total|total amount|amount due|net payable)\b\s*:?(.*)", l, re.I)
            if m and (v := IP.amounts_in(m.group(2))):
                x["total"] = v[-1]
                break
    if not proves(x):                # other layouts' labels ('Value of goods', 'Add CGST', 'INVOICE VALUE', 'NET AMT', a no-GST notice)
        y = _labels(lines)
        z = dict(x)
        for k, v in y.items():
            if k == "invoice_no":
                z[k] = z.get(k) or v
            elif v is not None:
                z[k] = v
        if not any(z.get(k) for k in ("cgst", "sgst", "igst")) and z.get("total") is not None and z.get("taxable_value") is None and \
                re.search(r"not a gst invoice|exempt(ed)? from gst|bill of supply|non[- ]?gst|demand notice|gst not applicable", t, re.I):
            z["taxable_value"] = z["total"]          # electricity / exempt supply: no GST, the whole amount is the expense
            z["no_gst"] = True
        tax = sum(float(z.get(k) or 0) for k in ("cgst", "sgst", "igst"))
        if z.get("taxable_value") is None and z.get("total") is not None and tax:
            want = float(z["total"]) - tax              # the label was lost, but the value of goods is printed: total - tax, within Rs 1
            near = [a for a in IP.amounts_in(t.replace("|", " ")) if abs(float(a) - want) <= 1.0]
            if near:
                z["taxable_value"] = near[0]
        if proves(z):
            x.update(z)
        elif z.get("invoice_no") and not x.get("invoice_no"):
            x["invoice_no"] = z["invoice_no"]
    return x


_AM = r"(-?(?:\d{1,3}(?:,\d{2,3})+|\d+)\.\d{2})"
_LABELS = [   # (field, label pattern) - the amount follows on the same line or alone on the next line
    ("taxable_value", r"(?:value of goods|taxable(?:\s*(?:value|amt|amount))?|assessable value)"),
    ("cgst", r"(?:add\s*:?\s*)?cgst(?:\s*@?\s*\d+(?:\.\d+)?\s*%)?"),
    ("sgst", r"(?:add\s*:?\s*)?(?:sgst|utgst)(?:\s*@?\s*\d+(?:\.\d+)?\s*%)?"),
    ("igst", r"(?:add\s*:?\s*)?igst(?:\s*@?\s*\d+(?:\.\d+)?\s*%)?"),
    ("total", r"(?:invoice value|credit note value|debit note value|grand total|net amount payable|net amt|net amount|amount payable|"
              r"total amount payable|bill amount)"),
]


def _labels(lines):
    """Fields by their printed labels, for layouts the benchmark extractor does not know (18 Dec, Vaigai blind run: 'Value of goods',
    'Add CGST', 'INVOICE VALUE' on our own sales bills; 'NET AMT' on a till receipt; 'NET AMOUNT PAYABLE' on an electricity notice).
    'Add CGST' / 'INVOICE VALUE' may sit in the middle of an OCR line (a two-column bill), the other labels start the line."""
    from decimal import Decimal
    out = {}
    for k, lab in _LABELS:
        start = r"(?:^|\|\s*|\s)" if k == "total" or lab.startswith("(?:add") or "value of goods" in lab else r"^"
        for i, l in enumerate(lines):
            m = re.search(start + lab + r"\b\s*(?:\(rs\.?\)|rs\.?|₹)?\s*[:=]?\s*\|?\s*(?:" + _AM + r")?", l, re.I)
            if not m:
                continue
            if k != "total" and re.search(r"cgst.*sgst|taxable value.*cgst", l, re.I) and not re.search(r"add\s*:?\s*(c|s|i)gst", l, re.I):
                continue                                     # the tax table's header row, not the tax line
            if k in ("cgst", "sgst", "igst") and not m.group(0).strip(" |").lower().startswith(("add", k[0] + "gst", "utgst")):
                continue
            v = m.group(1)
            if v is None and i + 1 < len(lines) and re.fullmatch(_AM, lines[i + 1].strip()):
                v = lines[i + 1].strip()
            if v is not None:
                out[k] = Decimal(v.replace(",", ""))
                if k != "total":
                    break                                    # the first one (the summary block); the total: keep the last
    for i, l in enumerate(lines[:-1]):
        if re.fullmatch(r"(inv(oice)?\.?\s*(ref|no\.?|number)|cr\.?\s*note\s*no\.?|bill\s*no\.?)\s*:?", l.strip(), re.I) or \
                re.match(r"(cr\.?\s*note\s*no\.?|inv\.?\s*ref)\b", l.strip(), re.I):
            m = re.match(r"([A-Z]{2,}[A-Z0-9]*[/\-][A-Z0-9/\-]+)", lines[i + 1].strip())
            if m:
                out["invoice_no"] = m.group(1)
                break
    return out


def proves(x):
    """taxable + CGST + SGST + IGST = printed total (a round-off of up to Rs 1 allowed)."""
    if x.get("taxable_value") is None or x.get("total") is None or float(x["total"]) <= 0:
        return False
    if x.get("cgst") is not None and x.get("sgst") is not None and abs(float(x["cgst"]) - float(x["sgst"])) > 0.01:
        return False                     # CGST and SGST are always equal: a one-digit OCR slip hides inside the Rs 1 round-off (18 Dec, Vaigai)
    tax = sum(float(x.get(k) or 0) for k in ("cgst", "sgst", "igst"))
    return abs(float(x["total"]) - float(x["taxable_value"]) - tax) <= 1.0


def _ocr(img, psm, tmp, dpi=None):
    """dpi: the resolution the page was rendered at. Without it Tesseract assumes 70 dpi, and a 300-dpi scan in column mode (psm 4)
    comes out as noise (18 Dec, Godavari: last year's balance sheet)."""
    p = Path(tmp) / f"_ocr_{psm}_{id(img)}.png"
    img.save(p, dpi=(dpi, dpi)) if dpi else img.save(p)
    r = subprocess.run([str(TESSERACT), str(p), "stdout", "--psm", str(psm)], capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.stdout


def _versions(path):
    """Versions of a page picture, best first. 18 Dec (Godavari run 1: 0 of 14 phone photos right): a photo must be turned the right
    way (camera EXIF), made grey, and if that fails enlarged with stronger contrast; the page-layout mode also changes what OCR sees."""
    from PIL import Image, ImageOps, ImageFilter
    if path.suffix.lower() == ".pdf":
        import pymupdf
        with pymupdf.open(path) as d:
            pix = d[0].get_pixmap(dpi=300)
            im = Image.open(__import__("io").BytesIO(pix.tobytes("png"))).convert("RGB")   # not frombytes: row padding skews some pages
        scale = 1.0
    else:
        im = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
        scale = 1.6 if im.width < 1800 else 1.0
    g = ImageOps.grayscale(im)
    big = ImageOps.autocontrast(g.resize((int(g.width * scale), int(g.height * scale)), Image.LANCZOS) if scale != 1 else g, cutoff=2)
    sharp = big.filter(ImageFilter.SHARPEN)
    return [("OCR", g, 6), ("OCR (enlarged)", big, 6), ("OCR (page mode 3)", g, 3), ("OCR (enlarged, mode 3)", big, 3),
            ("OCR (sharpened)", sharp, 6), ("OCR (sharpened, mode 3)", sharp, 3), ("OCR (columns)", g, 4)]


_ONES = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
                                      "seventeen eighteen nineteen".split())}
_TENS = {w: 10 * i for i, w in enumerate("_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()) if w != "_"}
_SCALE = {"thousand": 10 ** 3, "lakh": 10 ** 5, "lakhs": 10 ** 5, "lac": 10 ** 5, "lacs": 10 ** 5, "crore": 10 ** 7, "crores": 10 ** 7}


def words_amount(text):
    """'Rupees Two Lakh Eighty Thousand Three Hundred Fifty Nine Only' -> 280359. Every Indian bill prints the total in words: a second,
    independent reading of the total when OCR smudges a digit. None if any word is not a number word (a garbled word is never guessed)."""
    m = re.search(r"rupees\s+([A-Za-z\s\-]+?)\s+only", text or "", re.I)
    if not m:
        return None
    total = cur = 0
    for w in re.findall(r"[a-z]+", m.group(1).lower()):
        if w in _ONES:
            cur += _ONES[w]
        elif w in _TENS:
            cur += _TENS[w]
        elif w == "hundred":
            cur *= 100
        elif w in _SCALE:
            total, cur = total + cur * _SCALE[w], 0
        elif w != "and":
            return None
    v = total + cur
    return v or None


def _combine(readings):
    """None of the picture versions proved on its own: try the figures they found, together with the total in words, and keep a set
    that adds up (taxable + GST = total within Rs 1). Figures more versions agree on win. Returns the fields or None."""
    from decimal import Decimal
    from itertools import product
    keys = ("taxable_value", "cgst", "sgst", "igst", "total")
    votes = {k: Counter(x[k] for _, x in readings if x[k] is not None) for k in keys}
    for txt, _ in readings:
        if (w := words_amount(txt)):
            votes["total"][Decimal(w)] += 2
    if not votes["taxable_value"] or not votes["total"]:
        return None
    opts = {k: list(votes[k]) + ([None] if k in ("cgst", "sgst", "igst") else []) for k in keys}
    best = None
    for combo in product(*(opts[k] for k in keys)):
        x = dict(zip(keys, combo))
        if x["cgst"] is not None and x["sgst"] is not None and abs(x["cgst"] - x["sgst"]) > 0.01:
            continue                                              # CGST and SGST are always equal
        if not proves(x):
            continue
        score = sum(votes[k][x[k]] for k in keys if x[k] is not None)
        if best is None or score > best[0]:
            best = (score, x)
    return best[1] if best else None


def _from_item_line(txt, total):
    """A credit note or small bill whose tax lines are unreadable: an amount t on the item line with t x (1 + GST rate) = total
    (rates 5/12/18/28 %), so taxable = t and the tax is worked out. Same state -> CGST + SGST halves; otherwise IGST."""
    from decimal import Decimal
    import invoice_parsing as IP
    if total is None:
        return None
    for l in _clean(txt).splitlines():
        for t in IP.amounts_in(l.replace("|", " ")):
            for rate in (18, 12, 5, 28):
                if t and abs(t * Decimal(100 + rate) / 100 - total) <= 1:
                    from decimal import ROUND_HALF_UP
                    r2 = lambda v: v.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                    codes = set(re.findall(r"code\s*(\d{2})|\((\d{2})\)", txt, re.I))
                    inter = len({a or b for a, b in codes}) > 1
                    half = r2(t * rate / 200)          # CGST and SGST are each worked out and rounded (9% + 9%), not 18% halved
                    return {"taxable_value": t, "cgst": None if inter else half, "sgst": None if inter else half,
                            "igst": r2(t * rate / 100) if inter else None, "total": total, "rate": rate}
    return None


def read_one(path, tmp):
    """(text, how, fields). The PDF's own text when it has one; otherwise OCR versions until the bill proves itself; then the versions
    together (+ the total in words); then the item line at a GST rate. A bill that still does not prove keeps the version that found
    the most fields (it is then marked CHECK or goes to 'Could not read')."""
    path = Path(path)
    if path.suffix.lower() == ".pdf":
        import pymupdf
        with pymupdf.open(path) as d:
            txt = "\n".join(p.get_text() for p in d)
        if len(txt.strip()) > 80:
            x = _fields(txt)
            if not proves(x) and (y := _from_item_line(txt, x["total"] or (words_amount(txt) and __import__("decimal").Decimal(words_amount(txt))))):
                x.update({k: y[k] for k in ("taxable_value", "cgst", "sgst", "igst", "total")})
                return txt, f"text (tax worked out at {y['rate']}%)", x
            return txt, "text", x
    if not TESSERACT.exists():
        return "", "no OCR installed", _fields("")
    best, readings = None, []
    for how, img, psm in _versions(path):
        txt = _ocr(img, psm, tmp)
        x = _fields(txt)
        readings.append((txt, x))
        score = (proves(x), sum(x[k] is not None for k in ("taxable_value", "total", "cgst", "sgst", "igst", "invoice_no")))
        if best is None or score > best[0]:
            best = (score, txt, how, x)
        if score[0] and x.get("invoice_no"):
            return txt, how, x
    if best[0][0]:                   # it proved but without a bill number: the version with the most fields (18 Dec, Vaigai photo)
        return best[1], best[2], best[3]
    txt, how, x = best[1], best[2], dict(best[3])
    if (y := _combine(readings)):
        x.update(y)
        return txt, "OCR (versions agreed, total checked with the amount in words)", x
    from decimal import Decimal
    w = next((Decimal(w) for t, _ in readings if (w := words_amount(t))), None)
    for t, xx in readings:
        if (y := _from_item_line(t, xx["total"] or w)):
            x.update({k: y[k] for k in ("taxable_value", "cgst", "sgst", "igst", "total")})
            return txt, f"OCR (tax worked out at {y['rate']}% from the item line - please check)", x
    return txt, how, x


def _text(path, tmp):
    """(text, how) - kept for older callers."""
    txt, how, _ = read_one(path, tmp)
    return txt, how


# ---- whose bill is it? ------------------------------------------------------------------------------------------------------------
_LOOK = str.maketrans({"O": "0", "Q": "0", "D": "0", "I": "1", "L": "1", "Z": "2", "S": "5", "B": "8", "G": "6", "T": "7"})


def _gkey(s):
    return re.sub(r"[^0-9A-Z]", "", str(s).upper()).translate(_LOOK)


def has_gstin(line, gstin, slack=3):
    """Our GSTIN on this line even when OCR misread a few characters ('W1ZI' as 'W1Z1', '36' as 'S6'): at most 3 of 15 differ.
    Two different businesses' GSTINs differ in about 10 places (their PAN), so this does not confuse them."""
    k, t = _gkey(gstin), _gkey(line)
    if len(k) != 15 or len(t) < 13:
        return False
    for i in range(0, max(1, len(t) - 12)):
        w = t[i:i + 15]
        if len(w) >= 13 and sum(a != b for a, b in zip(w, k)) + (15 - len(w)) <= slack:
            return True
    return False


def _nkey(s):
    return re.sub(r"[^a-z]", "", str(s).lower().replace("&", "and"))


def has_name(line, name, need=0.85):
    import difflib
    n, t = _nkey(name), _nkey(line)
    if len(n) < 6 or len(t) < len(n) * 0.7:
        return False
    if n in t:
        return True
    return any(difflib.SequenceMatcher(None, n, t[i:i + len(n)]).ratio() >= need for i in range(0, max(1, len(t) - len(n) + 1)))


TITLE = re.compile(r"^\W*((tax\s*)?invoice|credit\s*note|debit\s*note|gst\s*bill|bill\s*of\s*supply|retail\s*invoice|cash\s*memo|receipt|"
                   r"original.*|duplicate.*|triplicate.*)\W*$", re.I)
BUYER = re.compile(r"bill(ed)?\s*to|\bm\s*[/il1|]?\s*s\b\.?|^\W*to\b|buyer(?!'?s\s*copy)|customer|\bcust\b|consumer|^\W*name\b|recipient|receiver|party\s*gstin|ship(ped)?\s*to|consignee|"
                   r"sold\s*to|details of receiver", re.I)
SELLER = re.compile(r"\bsupplier\b|\bseller\b|sold\s*by|consignor|details of supplier|^\W*from\s*:", re.I)
# copy labels and state lines are not role headings: 'Tax Invoice (Original for Recipient)' on our letterhead GSTIN line and
# 'Supplier State Telangana' in the customer block made 7 Godavari sales look like purchases (18 Dec regression check)
NOT_ROLE = re.compile(r"\(?\s*(original|duplicate|triplicate)\s+(copy\s+)?for\s+(the\s+)?(recipient|receiver|buyer|supplier|seller|transporter)\s*\)?|"
                      r"(supplier|seller|recipient|buyer)'?s?\s+(state|copy|signature)", re.I)


def _roles(line):
    t = NOT_ROLE.sub(" ", line)
    return BUYER.search(t), SELLER.search(t)


def _pos(line, gstin, name):
    """Where on the line our name / GSTIN starts, 0 (left edge) to 1 (right edge)."""
    import difflib
    for key, fn in ((name, _nkey), (gstin, _gkey)):
        k, t = fn(key or ""), fn(line)
        if len(k) < 6 or not t:
            continue
        i = t.find(k)
        if i < 0:
            best = max(((difflib.SequenceMatcher(None, k, t[j:j + len(k)]).ratio(), j) for j in range(0, max(1, len(t) - len(k) + 1))), default=(0, 0))
            i = best[1] if best[0] >= 0.8 else -1
        if i >= 0:
            return i / max(1, len(t))
    return None


def our_side(lines, gstin, name):
    """'seller' when we issued the bill, 'buyer' when we received it, None when the page does not say (then the bill is NOT guessed to
    be a sale - 18 Dec run 1). In order:
      1. a two-column heading above our name ('RECEIVER (BILLED & SHIPPED TO) | SUPPLIER', OCR puts both on one line): our name on
         the left or the right of the line below says which (18 Dec, Vaigai blind run: 6 of our sales were taken as purchases);
      2. the nearest heading above (or on) our line: 'Billed to', 'M/s', 'Party GSTIN' -> buyer; 'Supplier', 'Seller' -> seller;
      3. our name at the top of the page (the letterhead) -> seller."""
    marks = [i for i, l in enumerate(lines) if (gstin and has_gstin(l, gstin)) or (name and has_name(l, name))]
    if not marks:
        return None
    for i in marks[:3]:
        for j in range(i - 1, max(-1, i - 4), -1):
            b, s_ = _roles(lines[j])
            if b and s_:
                pos = _pos(lines[i], gstin, name)
                if pos is None:
                    break
                first, second = ("buyer", "seller") if b.start() < s_.start() else ("seller", "buyer")
                return first if pos < 0.3 else second
    tail = lines[len(lines) * 3 // 5:]
    if name and any(re.match(r"^\W*for\s+(.*)$", l, re.I) and has_name(re.match(r"^\W*for\s+(.*)$", l, re.I).group(1), name) for l in tail):
        return "seller"                  # the signature block 'for VAIGAI ELECTRIC MART / Partner' is the issuer's (18 Dec, Vaigai photo)
    for i in marks[:3]:
        for j in range(i, max(-1, i - 3), -1):
            b, s_ = _roles(lines[j])
            if b and not s_:
                return "buyer"
            if s_ and not b:
                return "seller"
    i = marks[0]
    head = next((k for k, l in enumerate(lines) if not TITLE.match(l)), 0)
    if i <= head + 2:
        return "seller"
    return None


def _cut(s):
    s = re.sub(r"^\W*(bill(ed)?\s*to|buyer|customer|sold\s*to|[mw]\s*[/il1|]?\s*s\b|to\b)\.?\s*:?\s*", "", s, flags=re.I)   # M/s. (OCR: Ws. / Mis)
    s = re.split(r"\s+(?:invoice|date|gstin|place of supply|bill\s*no|#)\b|,|\s{2,}", s, maxsplit=1, flags=re.I)[0]
    return s.strip(" :-|")


def party_of(lines, side, gstin, name):
    """The other party's name: the letterhead of a bill we received; the line after 'Billed to' / 'To' of a bill we issued."""
    skip = re.compile(r"\d{3}|gstin|invoice|state\b|original|tax|copy\b|^\W*(supplier|seller|receiver|buyer|credit note|debit note)\b|^\W*$", re.I)
    if side == "buyer":
        for l in lines[:6]:
            c = _cut(l)
            if c and not TITLE.match(l) and not skip.search(c) and not has_name(c, name):
                return c
    if side == "seller":
        for i, l in enumerate(lines):
            if BUYER.search(l) and not re.search(r"party\s*gstin", l, re.I):
                for cand in (l, *lines[i + 1:i + 3]):
                    c = _cut(cand)
                    if c and name and has_name(c, name):        # two columns on one OCR line: 'M/s. Ezhil Constructions VAIGAI ELECTRIC MART'
                        c = re.sub(re.escape(name), "", c, flags=re.I).strip(" |,-")
                    if c and not skip.search(c) and not has_name(c, name) and not BUYER.fullmatch(c):
                        return c
    return ""


def gstins_in(text):
    import invoice_parsing as IP
    return list(dict.fromkeys(IP.GSTIN_RE.findall(_clean(text).upper().replace(" ", ""))))


def our_identity(docs, our_gstin="", our_name=""):
    """Our GSTIN = the one on (almost) every bill; our name = the line next to it, most often."""
    if not our_gstin:
        c = Counter(g for d in docs for g in set(gstins_in(d["text"])))
        our_gstin = c.most_common(1)[0][0] if c and (len(docs) == 1 or c.most_common(1)[0][1] >= 0.6 * len(docs)) else ""
    if not our_name and our_gstin:
        names = Counter()
        for d in docs:
            ls = d["lines"]
            for i, l in enumerate(ls):
                if our_gstin in l.upper().replace(" ", ""):
                    for j in range(i - 1, max(-1, i - 4), -1):
                        c = _cut(ls[j])
                        if c and not re.search(r"\d|gstin|invoice|bill|tax|state", c, re.I) and len(c) > 5:
                            names[c] += 1
                            break
                    break
        our_name = names.most_common(1)[0][0] if names else ""
    return our_gstin, our_name


def read_doc(f, tmp):
    try:
        txt, how, x = read_one(f, tmp)
    except Exception as e:               # one damaged file must not stop the other invoices (17 Dec)
        txt, how, x = "", f"could not open ({type(e).__name__})", _fields("")
    lines = [" ".join(l.split()) for l in _clean(txt).splitlines() if l.strip()]
    return {"file": Path(f).name, "path": str(f), "how": how, "text": txt, "lines": lines, **x}


def read_all(files, our_gstin="", tmp=None, our_name=""):
    return rows_from([read_doc(f, tmp) for f in files], our_gstin, our_name)


def rows_from(docs, our_gstin="", our_name="", sides=None):
    """Readings -> bills (sales / purchase / credit note, party, account) and the ones that could not be read."""
    our_gstin, our_name = our_identity(docs, our_gstin, our_name)
    rows, bad = [], []
    for d in docs:
        if d["total"] is None or d["taxable_value"] is None:
            bad.append({"file": d["file"], "how": d["how"], "why": d["how"] if d["how"].startswith("could not") else "total or taxable value not found"})
            continue
        cn = bool(re.search(r"credit\s*note", d["text"], re.I))
        side = (sides or {}).get(d["file"]) or our_side(d["lines"], our_gstin, our_name)   # the user's answer first (18 Dec)
        if side is None and our_gstin and d["seller_gstin"] == our_gstin:
            side = "seller"
        elif side is None and our_gstin and d["buyer_gstin"] == our_gstin:
            side = "buyer"
        if side is None and re.search(r"electricity|power distribution|demand notice|water (tax|charges)|property tax|consumer no|"
                                      r"premium receipt|policy (no|period)", d["text"], re.I):
            side = "buyer"                # a utility / tax / insurance notice is always a bill TO us (18 Dec, Vaigai: power bills)
        others = [g for g in gstins_in(d["text"]) if not (our_gstin and has_gstin(g, our_gstin))]
        party_g = others[0] if others else ""
        if side == "seller":
            kind = "Sales return (credit note)" if cn else "Sales"
        elif side == "buyer":
            kind = "Purchase return (credit note)" if cn else "Purchase"
        else:
            kind = "Unknown - give our GSTIN"
        f2 = lambda v: float(v or 0)
        tax = f2(d["cgst"]) + f2(d["sgst"]) + f2(d["igst"])
        diff = round(f2(d["total"]) - f2(d["taxable_value"]) - tax, 2)
        acc = _account(d["text"], "Purchase" if kind.startswith("Purchase") else "Sales")
        party = party_of(d["lines"], side, our_gstin, our_name) or _party(d["lines"], party_g, kind) or party_g
        rows.append({"file": d["file"], "how": d["how"], "kind": kind, "invoice_no": d["invoice_no"] or "", "date": d["invoice_date"] or "",
                     "party": party, "party_gstin": party_g, "account": acc,
                     "taxable": f2(d["taxable_value"]), "cgst": f2(d["cgst"]), "sgst": f2(d["sgst"]), "igst": f2(d["igst"]),
                     "round_off": diff if abs(diff) <= 1 else 0.0, "total": f2(d["total"]),
                     "itc": "No" if acc in BLOCKED_ITC else ("Yes" if kind.startswith("Purchase") else ""),
                     "b2c": not party_g and bool(re.search(r"unregistered|\bb2c\b|walk[- ]?in|cash (sale|memo|bill)", d["text"], re.I))})
    rows.sort(key=lambda r: (r["date"], r["file"]))
    return rows, bad, our_gstin


GROUPS = {"Sales": "Sales", "Sales Returns": "Sales returns", "Purchases": "Purchases", "Purchase Returns": "Purchase returns",
          "Freight Inward": "Direct expenses", "Computers": "Fixed assets", "Furniture & Fixtures": "Fixed assets", "Round Off": "Round off"}
for _a in ("Rent", "Telephone & Internet", "Professional Fees", "Repairs & Maintenance", "Advertisement", "Staff Welfare", "Electricity", "Insurance"):
    GROUPS[_a] = "Indirect expenses"


def group_of(acc):
    if acc.startswith("Output "):
        return "GST output"
    if acc.startswith("Input "):
        return "GST input"
    return GROUPS.get(acc, "Party")


def journal_lines(r, i, party):
    """One invoice -> its journal lines: (account, debit formula, credit formula, debit value, credit value)."""
    tax = [(t, c, r[t.lower()]) for t, c in (("CGST", "K"), ("SGST", "L"), ("IGST", "M")) if r[t.lower()]]
    J, T = f"=Invoices!J{i}", r["taxable"]
    out = []
    if r["kind"] == "Sales":
        out = [(party, f"=Invoices!O{i}", None, r["total"], 0), ("Sales", None, J, 0, T)] + [(f"Output {t}", None, f"=Invoices!{c}{i}", 0, x) for t, c, x in tax]
    elif r["kind"] == "Sales return (credit note)":
        out = [("Sales Returns", J, None, T, 0)] + [(f"Output {t}", f"=Invoices!{c}{i}", None, x, 0) for t, c, x in tax] + [(party, None, f"=Invoices!O{i}", 0, r["total"])]
    elif r["kind"] == "Purchase" and r["itc"] == "No":          # blocked ITC (Section 17(5)): the GST is part of the expense
        out = [(r["account"], f"=Invoices!J{i}+Invoices!K{i}+Invoices!L{i}+Invoices!M{i}", None, round(T + sum(x for *_, x in tax), 2), 0),
               (party, None, f"=Invoices!O{i}", 0, r["total"])]
    elif r["kind"] == "Purchase":
        out = [(r["account"], J, None, T, 0)] + [(f"Input {t}", f"=Invoices!{c}{i}", None, x, 0) for t, c, x in tax] + [(party, None, f"=Invoices!O{i}", 0, r["total"])]
    elif r["kind"] == "Purchase return (credit note)":
        out = [(party, f"=Invoices!O{i}", None, r["total"], 0), ("Purchase Returns", None, J, 0, T)] + [(f"Input {t}", None, f"=Invoices!{c}{i}", 0, x) for t, c, x in tax]
    if out and r["round_off"]:                   # round-off balances the entry
        party_debited = r["kind"] in ("Sales", "Purchase return (credit note)")
        dr = (r["round_off"] < 0) if party_debited else (r["round_off"] > 0)
        x = abs(r["round_off"])
        out.append(("Round Off", f"=ABS(Invoices!N{i})", None, x, 0) if dr else ("Round Off", None, f"=ABS(Invoices!N{i})", 0, x))
    return out


def books_from_invoices(rows, extra=None):
    """Python twin of the Excel: trial balance and the profit from invoices only (used for the summary and the Excel check)."""
    tb = {}
    for i, r in enumerate(rows, start=4):
        for acc, _, _, d, c in journal_lines(r, i, r["party"] or "Party"):
            a = tb.setdefault(acc, [0.0, 0.0])
            a[0] += d
            a[1] += c
    g = lambda grp: sum(d - c for a, (d, c) in tb.items() if group_of(a) == grp)
    sales = -g("Sales") - g("Sales returns")
    cogs = g("Purchases") + g("Purchase returns") + g("Direct expenses")
    x = extra or {}
    cogs += x.get("opening_stock", 0) - x.get("drawings", 0) - x.get("closing_stock", 0)
    gp = round(sales - cogs, 2)
    np_ = round(gp - g("Indirect expenses") - g("Round off"), 2)
    return tb, {"net_sales": round(sales, 2), "gross_profit": gp, "net_profit": np_,
                "tb_debit": round(sum(d for d, c in tb.values()), 2), "tb_credit": round(sum(c for d, c in tb.values()), 2)}


def write_books(wb, posted, jl, bold, head, blue, extra=None):
    """Ledgers -> Trial balance -> Trading & P&L -> Balance sheet, every figure a formula back to the Journal sheet."""
    from openpyxl.styles import Font, PatternFill
    yellow, note = PatternFill("solid", fgColor="FFF4C2"), Font(italic=True, color="7A5B00")
    X = {k: (v if k in ("business_type_name", "business_name", "partners_list") else float(v or 0)) for k, v in (extra or {}).items()}
    accounts = sorted({a for _, a, *_ in posted}, key=lambda a: (["Sales", "Sales returns", "Purchases", "Purchase returns", "Direct expenses",
                       "Indirect expenses", "Round off", "Fixed assets", "GST output", "GST input", "Party"].index(group_of(a)), a))
    # Ledgers: one block per account, entries point at the Journal rows
    lg = wb.create_sheet("Ledgers")
    lg.append(["Each account's entries, taken from the Journal sheet. Balance: positive = debit, negative = credit."])
    for a in accounts:
        lg.append([])
        lg.append([a, "", "", "", "", group_of(a)])
        lg[lg.max_row][0].font = bold
        lg.append(["Date", "Voucher", "Debit", "Credit", "Running balance"])
        for c in lg[lg.max_row]:
            c.font, c.fill = bold, head
        first = lg.max_row + 1
        for jr, acc, *_ in posted:
            if acc == a:
                n = lg.max_row + 1
                lg.append([f"=Journal!A{jr}", f"=Journal!B{jr}", f"=Journal!D{jr}+0", f"=Journal!E{jr}+0",
                           f"=ROUND(C{n}-D{n}" + (f"+E{n - 1}" if n > first else "") + ",2)"])
        n = lg.max_row
        lg.append(["Closing balance", "", f"=ROUND(SUM(C{first}:C{n}),2)", f"=ROUND(SUM(D{first}:D{n}),2)", f"=E{n}"])
        for c in lg[lg.max_row]:
            c.font = bold
    for col, w in zip("ABCDEF", (16, 16, 14, 14, 16, 16)):
        lg.column_dimensions[col].width = w

    # Trial balance: SUMIFS on the Journal for every account
    tb = wb.create_sheet("Trial balance")
    tb.append(["Account", "Group", "Total debits", "Total credits", "Debit balance", "Credit balance"])
    for c in tb[1]:
        c.font, c.fill = bold, head
    for k, a in enumerate(accounts, start=2):
        tb.append([a, group_of(a), f'=ROUND(SUMIFS(Journal!$D$2:$D${jl},Journal!$C$2:$C${jl},A{k}),2)',
                   f'=ROUND(SUMIFS(Journal!$E$2:$E${jl},Journal!$C$2:$C${jl},A{k}),2)', f"=MAX(C{k}-D{k},0)", f"=MAX(D{k}-C{k},0)"])
    e = tb.max_row
    tb.append(["Total", "", f"=ROUND(SUM(C2:C{e}),2)", f"=ROUND(SUM(D2:D{e}),2)", f"=ROUND(SUM(E2:E{e}),2)", f"=ROUND(SUM(F2:F{e}),2)"])
    t = tb.max_row
    for c in tb[t]:
        c.font = bold
    tb.append(["Trial balance agrees (debit balances = credit balances)", "", "", "", f'=IF(ABS(E{t}-F{t})<0.01,"OK","CHECK")'])
    for col, w in zip("ABCDEF", (30, 18, 15, 15, 15, 15)):
        tb.column_dimensions[col].width = w
    D = lambda grp: f'SUMIFS(\'Trial balance\'!$E$2:$E${e},\'Trial balance\'!$B$2:$B${e},"{grp}")'
    C = lambda grp: f'SUMIFS(\'Trial balance\'!$F$2:$F${e},\'Trial balance\'!$B$2:$B${e},"{grp}")'
    NET = lambda grp: f"({D(grp)}-{C(grp)})"            # debit minus credit

    # Trading and Profit & Loss account
    pl = wb.create_sheet("P&L")
    pl.append(["Trading and Profit & Loss account - from the invoices"])
    pl["A1"].font = Font(bold=True, size=12)
    pl.append(["Yellow cells are NOT on invoices: they come from the boxes in the Finance Workspace (you can also change them here). "
               "Salaries, bank charges and depreciation are not on invoices either, so the profit here is before them."])
    pl["A2"].font = note
    pl.append([])
    rows_pl = [
        ("Sales", f"=ROUND(-{NET('Sales')},2)"),
        ("Less: Sales returns", f"=ROUND({NET('Sales returns')},2)"),
        ("Net sales", "=ROUND(B4-B5,2)"),
        ("Opening stock (from the workspace box)", X.get("opening_stock", 0)),
        ("Add: Purchases", f"=ROUND({NET('Purchases')},2)"),
        ("Less: Purchase returns", f"=ROUND(-{NET('Purchase returns')},2)"),
        ("Less: Goods taken by the owner at cost - drawings", X.get("drawings", 0)),
        ("Add: Direct expenses (freight inward)", f"=ROUND({NET('Direct expenses')},2)"),
        ("Less: Closing stock (from the workspace box)", X.get("closing_stock", 0)),
        ("Cost of goods sold", "=ROUND(B7+B8-B9-B10+B11-B12,2)"),
        ("Gross profit", "=ROUND(B6-B13,2)"),
    ]
    for lab, f in rows_pl:
        pl.append([lab, f])
    for r_ in (7, 10, 12):                            # the three figures invoices cannot give
        pl[f"B{r_}"].font, pl[f"B{r_}"].fill = blue, yellow
    pl.append([])
    pl.append(["Indirect expenses"])
    pl[pl.max_row][0].font = bold
    first = pl.max_row + 1
    pl_rows = {}
    for a in accounts:
        if group_of(a) == "Indirect expenses":
            pl_rows[a] = pl.max_row + 1
            pl.append([f"  {a}", f"=ROUND(SUMIFS('Trial balance'!$E$2:$E${e},'Trial balance'!$A$2:$A${e},\"{a}\")-SUMIFS('Trial balance'!$F$2:$F${e},'Trial balance'!$A$2:$A${e},\"{a}\"),2)"])
    pl.append(["  Round off (net)", f"=ROUND({NET('Round off')},2)"])
    last = pl.max_row
    pl.append(["Total indirect expenses", f"=ROUND(SUM(B{first}:B{last}),2)"])
    tie = pl.max_row
    pl.append(["Net profit (before salaries, bank charges and depreciation)", f"=ROUND(B14-B{tie},2)"])
    npr = pl.max_row
    for r_ in (6, 13, 14, tie, npr):
        pl[f"A{r_}"].font = pl[f"B{r_}"].font = bold
    pl.column_dimensions["A"].width, pl.column_dimensions["B"].width = 58, 18

    # Balance sheet
    bs = wb.create_sheet("Balance sheet")
    bs.append(["Balance sheet - from the invoices"])
    bs["A1"].font = Font(bold=True, size=12)
    bs.append(["Invoices do not show bank, cash, loans or the owner's capital, nor money received from customers or paid to suppliers "
               "(that is in the bank book), so debtors and creditors are the full invoice amounts. The yellow line is the balancing figure, "
               "NOT a checked amount."])
    bs["A2"].font = note
    gst = f"({NET('GST output')}+{NET('GST input')})"   # negative = payable
    lines_bs = [
        ("EQUITY AND LIABILITIES", None),
        ({"Partnership firm": "Partners' opening capital (Partners sheet)", "LLP": "Partners' opening contribution (Partners sheet)",
          "Company": "Share capital + opening reserves"}.get(X.get("business_type_name"), "Owner's opening capital"), X.get("opening_capital", 0)),
        ("Add: Net profit (P&L)", f"='P&L'!B{npr}"),
        ("Less: Drawings - goods taken by the owner (P&L)", "=-'P&L'!B10"),
        ("Sundry creditors (suppliers)", f"=ROUND({C('Party')},2)"),
        ("GST payable", f"=ROUND(MAX(-{gst},0),2)"),
        ("Total", "=ROUND(SUM(B4:B8),2)"),
        ("", None),
        ("ASSETS", None),
        ("Fixed assets at cost (computers, furniture; depreciation not charged)", f"=ROUND({NET('Fixed assets')},2)"),
        ("Closing stock (from P&L)", "='P&L'!B12"),
        ("Sundry debtors (customers)", f"=ROUND({D('Party')},2)"),
        ("GST input credit carried forward", f"=ROUND(MAX({gst},0),2)"),
        ("Bank, cash and other items NOT on invoices (balancing figure)", "=ROUND(B9-SUM(B12:B15),2)"),
        ("Total", "=ROUND(SUM(B12:B16),2)"),
        ("", None),
        ("Balance sheet agrees", '=IF(ABS(B9-B17)<0.01,"OK","CHECK")'),
    ]
    for lab, f in lines_bs:
        bs.append([lab] + ([f] if f is not None else []))
    bs["B4"].font, bs["B4"].fill = blue, yellow
    bs["A16"].fill = bs["B16"].fill = yellow
    for r_ in (3, 9, 11, 17, 19):
        bs[f"A{r_}"].font = bold
    bs.column_dimensions["A"].width, bs.column_dimensions["B"].width = 62, 18
    T = TYPES.get(X.get("business_type_name", ""))
    if T:
        write_schedule3(wb, X, T, npr, tie, pl_rows, bold, head, blue, yellow, note)


# ---- the type of business decides the owners' part of the accounts (ICAI; Schedule III Division I) --------------------------
TYPES = {
    "Sole proprietor": {"equity": "(1) Owner's funds", "tax": 0.0, "tax_note": "a proprietor is taxed in the owner's personal return"},
    "Partnership firm": {"equity": "(1) Partners' funds", "tax": 31.2, "tax_note": "firm: 30% + 4% cess (surcharge 12% above ₹1 crore not applied)"},
    "LLP": {"equity": "(1) Partners' funds", "tax": 31.2, "tax_note": "LLP: 30% + 4% cess (surcharge 12% above ₹1 crore not applied)"},
    "Company": {"equity": "(1) Shareholders' funds", "tax": 25.17, "tax_note": "domestic company under section 115BAA: 22% + 10% surcharge + 4% cess"},
}


def parse_partners(text):
    """'Ravi 60 500000; Sita 40 300000' -> [(name, share %, opening capital)]. Lakh / crore and % signs are understood."""
    out = []
    for part in re.split(r"[;\n]+", text or ""):
        part = part.strip()
        if not part:
            continue
        nums = [m for m in re.finditer(r"(\d[\d,]*(?:\.\d+)?)\s*(%|lakh|lac|crore|cr)?", part, re.I)]
        name = re.split(r"\d", part, 1)[0].strip(" ,:-") or f"Partner {len(out) + 1}"
        vals = []
        for m in nums:
            v = float(m.group(1).replace(",", ""))
            u = (m.group(2) or "").lower()
            v *= 1e5 if u in ("lakh", "lac") else 1e7 if u in ("crore", "cr") else 1
            vals.append(v)
        share = vals[0] if vals else 0.0
        cap = vals[1] if len(vals) > 1 else 0.0
        out.append((name, share, cap))
    return out


def schedule3_numbers(pbt, X):
    """Python twin of the Schedule III sheet (the tests compare it with the recalculated Excel)."""
    T = TYPES[X["business_type_name"]]
    rate = (X.get("tax_rate") or T["tax"]) / 100
    ioc = round(sum(round(c * X.get("interest_on_capital", 0) / 100, 2) for _, _, c in X.get("partners_list") or []), 2) \
        if X["business_type_name"] in ("Partnership firm", "LLP") else 0.0
    tax = round(max(pbt - ioc, 0) * rate, 2)
    return {"profit_before_tax": round(pbt, 2), "interest_on_capital": ioc, "tax": tax, "profit_after_tax": round(pbt - tax, 2)}


def write_schedule3(wb, X, T, npr, tie, pl_rows, bold, head, blue, yellow, note):
    """Schedule III Division I: Statement of Profit and Loss + Balance Sheet (vertical), the owners' part by type of business.
    Every figure is a formula pointing at the P&L / Balance sheet working sheets (and the Partners sheet for a firm or LLP)."""
    from openpyxl.styles import Font
    kind = X["business_type_name"]
    rate = (X.get("tax_rate") or T["tax"]) / 100
    partners = X.get("partners_list") or []
    sh = wb.create_sheet("Schedule III")
    sh.append([f"{X.get('business_name') or 'The business'} ({kind}) - Schedule III, Division I", "Note", "₹"])
    sh["A1"].font = Font(bold=True, size=12)
    sh.append([f"Built from the invoices. Tax: {T['tax_note']}. Depreciation, salaries, bank charges and finance costs are not on invoices."])
    sh["A2"].font = note
    sh.append([])
    staff = f"'P&L'!B{pl_rows['Staff Welfare']}" if "Staff Welfare" in pl_rows else "0"
    ioc = "Partners!$D$" + str(6 + len(partners)) if kind in ("Partnership firm", "LLP") and partners else "0"
    rows = [
        ("PART II - STATEMENT OF PROFIT AND LOSS FOR THE YEAR", None, None),                       # 4
        ("I. Revenue from operations", 1, "='P&L'!B6"),                                              # 5
        ("II. Other income", None, 0),                                                               # 6
        ("III. Total income (I + II)", None, "=C5+C6"),                                              # 7
        ("IV. Expenses:", None, None),                                                               # 8
        ("    Purchases of stock-in-trade", 2, "='P&L'!B8-'P&L'!B9-'P&L'!B10"),                    # 9
        ("    Changes in inventories of stock-in-trade", 3, "='P&L'!B7-'P&L'!B12"),                 # 10
        ("    Employee benefits expense (staff welfare)", 4, f"={staff}"),                           # 11
        ("    Finance costs", None, 0),                                                              # 12
        ("    Depreciation and amortisation expense (not charged: asset register needed)", None, 0),  # 13
        ("    Other expenses", 5, f"=ROUND('P&L'!B{tie}-C11+'P&L'!B11,2)"),                          # 14
        ("    Total expenses", None, "=ROUND(SUM(C9:C14),2)"),                                       # 15
        ("V. Profit before tax (III - IV)", None, "=ROUND(C7-C15,2)"),                               # 16
        (f"VI. Tax expense - current tax @ {rate * 100:.2f}%", None,
         f"=ROUND(MAX(C16-{ioc},0)*{rate},2)" if rate else 0),                                     # 17
        ("VII. Profit for the year (V - VI)", None, "=ROUND(C16-C17,2)"),                            # 18
        ("", None, None),                                                                            # 19
        ("PART I - BALANCE SHEET AS AT THE END OF THE YEAR", None, None),                           # 20
        ("I. EQUITY AND LIABILITIES", None, None),                                                   # 21
        (T["equity"], None, None),                                                                   # 22
    ]
    n_p = len(partners)
    tot_p = 6 + n_p                                   # totals row of the Partners sheet
    if kind == "Sole proprietor":
        eq = [("    Owner's capital account", 6, f"=ROUND({X.get('opening_capital', 0)}+C18-'P&L'!B10,2)"), ("", None, None)]
    elif kind == "Partnership firm":
        eq = [("    Partners' capital accounts", 6, f"=Partners!$H${tot_p}" if n_p else 0), ("", None, None)]
    elif kind == "LLP":
        eq = [("    Partners' contribution", 6, f"=Partners!$C${tot_p}" if n_p else 0),
              ("    Partners' current accounts", 6, f"=ROUND(Partners!$H${tot_p}-Partners!$C${tot_p},2)" if n_p else 0)]
    else:
        eq = [("    Share capital", 6, X.get("share_capital", 0)), ("    Reserves and surplus", 7, f"=ROUND({X.get('opening_reserves', 0)}+C18,2)")]
    rows += eq                                                                                       # 23, 24
    rows += [
        ("(2) Non-current liabilities", None, None),                                                 # 25
        ("    Long-term borrowings", None, 0),                                                       # 26
        ("(3) Current liabilities", None, None),                                                     # 27
        ("    Trade payables - micro and small enterprises (MSME status of suppliers needed)", 8, 0),  # 28
        ("    Trade payables - others", 8, "='Balance sheet'!B7"),                                   # 29
        ("    Other current liabilities (GST payable)", None, "='Balance sheet'!B8"),               # 30
        ("    Short-term provisions (provision for tax)", None, "=C17"),                             # 31
        ("TOTAL", None, "=ROUND(SUM(C23:C24)+C26+SUM(C28:C31),2)"),                                 # 32
        ("II. ASSETS", None, None),                                                                  # 33
        ("(1) Non-current assets", None, None),                                                      # 34
        ("    Property, plant and equipment (at cost)", 9, "='Balance sheet'!B12"),                  # 35
        ("(2) Current assets", None, None),                                                          # 36
        ("    Inventories", None, "='Balance sheet'!B13"),                                           # 37
        ("    Trade receivables", None, "='Balance sheet'!B14"),                                     # 38
        ("    Cash and cash equivalents - BALANCING FIGURE, not on invoices", None, "=ROUND(C32-(C35+C37+C38+C40),2)"),  # 39
        ("    Other current assets (GST input credit)", None, "='Balance sheet'!B15"),               # 40
        ("TOTAL", None, "=ROUND(C35+SUM(C37:C40),2)"),                                              # 41
        ("", None, None),                                                                            # 42
        ("Check: profit before tax agrees with the Trading & P&L account", None, f"=IF(ABS(C16-'P&L'!B{npr})<0.01,\"OK\",\"CHECK\")"),  # 43
        ("Check: Balance Sheet agrees (Equity and liabilities = Assets)", None, '=IF(ABS(C32-C41)<0.01,"OK","CHECK")'),  # 44
    ]
    for lab, no, val in rows:
        sh.append([lab, no, val])
    for r_ in (4, 7, 15, 16, 18, 20, 21, 22, 32, 41, 43, 44):
        sh[f"A{r_}"].font = bold
    sh["A39"].fill = sh["C39"].fill = yellow
    if kind == "Company" and X.get("drawings"):
        sh["A2"].value += " NOTE: goods taken by the owner were entered, which a company cannot have - please confirm."
    sh.append([])
    sh.append(["Notes"])
    sh[f"A{sh.max_row}"].font = bold
    notes = [("1 Revenue from operations: sale of goods, net of returns", "='P&L'!B6"),
             ("2 Purchases of stock-in-trade, net of returns and goods taken by the owner", "=C9"),
             ("3 Changes in inventories: opening stock less closing stock", "=C10"),
             ("4 Employee benefits expense: staff welfare (salaries are not on invoices)", "=C11"),
             ("5 Other expenses: rent, professional fees, repairs, advertisement, telephone, round off", "=C14"),
             ("8 Trade payables: the MSME split needs each supplier's Udyam status", "=C28+C29"),
             ("9 Property, plant and equipment at cost; depreciation needs the asset register and rates", "=C35")]
    if kind == "Sole proprietor":
        notes.insert(5, ("6 Owner's capital: opening capital + profit for the year - drawings", "=C23"))
    elif kind in ("Partnership firm", "LLP"):
        notes.insert(5, ("6 Partners: see the Partners sheet (appropriation of profit, capital and current accounts)", "=C23+C24"))
    else:
        notes.insert(5, ("6 Share capital: paid-up capital as given", "=C23"))
        notes.insert(6, ("7 Reserves and surplus: opening balance + profit for the year (no dividend declared)", "=C24"))
    for lab, f in notes:
        sh.append([lab, None, f])
    sh.column_dimensions["A"].width, sh.column_dimensions["B"].width, sh.column_dimensions["C"].width = 78, 7, 18

    if kind in ("Partnership firm", "LLP") and partners:
        pa = wb.create_sheet("Partners")
        pa.append([f"Profit and loss appropriation account and partners' accounts ({kind})"])
        pa["A1"].font = Font(bold=True, size=12)
        pa.append(["Profit for the year (Schedule III)", "='Schedule III'!C18", "", "Interest on capital rate", X.get("interest_on_capital", 0) / 100])
        pa.append(["Less: interest on capital (as per the deed)", f"=D{tot_p}", "", "Divisible profit", "=ROUND(B2-B3,2)"])
        pa.append([])
        pa.append(["Partner", "Share %", "Opening capital", "Interest on capital", "Share of divisible profit", "Drawings (goods, in ratio)", "", "Closing balance"])
        for c in pa[5]:
            c.font, c.fill = bold, head
        for k, (nm, sh_, cap) in enumerate(partners, start=6):
            last = k == tot_p - 1 and k > 6               # the last partner takes the rounding paise
            pa.append([nm, sh_ / 100, cap, f"=ROUND(C{k}*$E$2,2)",
                       f"=ROUND($E$3-SUM(E6:E{k - 1}),2)" if last else f"=ROUND($E$3*B{k},2)",
                       f"=ROUND('P&L'!$B$10-SUM(F6:F{k - 1}),2)" if last else f"=ROUND('P&L'!$B$10*B{k},2)", "", f"=ROUND(C{k}+D{k}+E{k}-F{k},2)"])
            pa[f"B{k}"].number_format = "0.00%"
            for col in "ABC":
                pa[f"{col}{k}"].font = blue
        pa.append(["Total", f"=SUM(B6:B{tot_p - 1})", f"=SUM(C6:C{tot_p - 1})", f"=SUM(D6:D{tot_p - 1})", f"=SUM(E6:E{tot_p - 1})",
                   f"=SUM(F6:F{tot_p - 1})", "", f"=SUM(H6:H{tot_p - 1})"])
        pa[f"B{tot_p}"].number_format = "0.00%"
        for c in pa[tot_p]:
            c.font = bold
        pa.append(["Check: shares add up to 100%", f'=IF(ABS(B{tot_p}-1)<0.0001,"OK","CHECK")'])
        pa.append(["Check: interest + shares = profit for the year", f'=IF(ABS(D{tot_p}+E{tot_p}-B2)<0.01,"OK","CHECK")'])
        for col, w in zip("ABCDEFGH", (40, 12, 16, 18, 22, 22, 3, 16)):
            pa.column_dimensions[col].width = w


# 18 Dec: the question card sends several answers at once ("1. ... → Yes, go ahead as it is"): a yes may follow an arrow on any line
AFFIRM = re.compile(r"(?:^|→)\s*(yes|yeah|yep|sure|correct|confirm(ed)?|ok(ay)?|right|go ahead|proceed|haan|ha)\b", re.I | re.M)


def _doc_folder(src):
    try:
        import books_from_documents as BD
        return bool(src) and Path(src).is_dir() and BD.is_document_folder(src)
    except Exception:
        return False


def known(inputs):
    """Facts the attached folder states (18 Dec, Godavari run 1: the owner's note says 'proprietor' but the chat asked the type)."""
    src = str(inputs.get("source") or "").strip().strip('"')
    if _doc_folder(src):
        import books_from_documents as BD
        return BD.facts(src)
    return {}


def ask(inputs, history=None, message=""):
    """Questions the CODE asks before the statements are made (the AI may add its own). Returns [(question, kind)]:
    kind 'need' = information missing; 'sure' = something looks odd ('Are you sure?'), skipped once the user has confirmed."""
    q = []
    src = str(inputs.get("source") or "").strip().strip('"')
    if _doc_folder(src):
        return []                        # a folder of client documents: they answer; what they cannot answer comes with the result
    kind = next((t for t in TYPES if t.lower() == str(inputs.get("business_type") or "").strip().lower()), "not given")
    if kind not in TYPES:
        q.append(("What type of business is this? A) Sole proprietor  B) Partnership firm  C) LLP  D) Company. "
                  "The journal-to-balance-sheet accounts and Schedule III change with the type. "
                  "(A merger or acquisition is an event, not a type: tell me the type of the business itself.)", "need"))
    partners = parse_partners(inputs.get("partners") or "")
    if kind in ("Partnership firm", "LLP"):
        if not partners:
            q.append(("Who are the partners, their profit-sharing ratio and opening capital? For example: "
                      "'Ravi 60 500000; Sita 40 300000'. Does the deed allow interest on capital (what %)?", "need"))
        elif abs(sum(x[1] for x in partners) - 100) > 0.01:
            q.append((f"The partners' shares add up to {sum(x[1] for x in partners):g}%, not 100%. Are you sure?", "sure"))
    if kind == "Company":
        if not float(inputs.get("share_capital") or 0):
            q.append(("What is the company's paid-up share capital, and its opening reserves and surplus (if any)?", "need"))
        if float(inputs.get("drawings") or 0):
            q.append(("A company has no owner's drawings (goods taken by a director are remuneration or a receivable). "
                      "Are you sure this is a company?", "sure"))
    if kind == "Sole proprietor" and float(inputs.get("opening_stock") or 0) and not float(inputs.get("opening_capital") or 0):
        q.append(("You gave opening stock but no owner's opening capital. What was the opening capital?", "need"))
    tr = float(inputs.get("tax_rate") or 0)
    if tr and not 5 <= tr <= 45:
        q.append((f"A tax rate of {tr:g}% looks unusual for an Indian business. Are you sure?", "sure"))
    if float(inputs.get("closing_stock") or 0) and float(inputs.get("opening_stock") or 0) == 0 and kind != "not given":
        q.append(("You gave closing stock but no opening stock. Was this the business's first year (opening stock nil)?", "sure"))
    confirmed = False
    hist = list(history or [])
    for i, h in enumerate(hist):
        if h.get("role") == "assistant" and "are you sure" in h.get("text", "").lower():
            later = [x for x in hist[i + 1:] if x.get("role") == "user"] + ([{"text": message}] if message else [])
            confirmed = confirmed or any(AFFIRM.search(x.get("text", "")) for x in later)
    return [x for x in q if not (confirmed and x[1] == "sure")]


def write_excel(rows, bad, our_gstin, path, extra=None):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    wb = Workbook()
    blue, bold, head = Font(color="1F4E9E"), Font(bold=True), PatternFill("solid", fgColor="E8ECF8")
    ws = wb.active
    ws.title = "Invoices"
    ws["A1"] = f"Invoices read: {len(rows)}   Our GSTIN: {our_gstin or 'not found'}   Blue = read from the invoice; black = formulas."
    cols = ["File", "Read by", "Type", "Invoice no.", "Date", "Month", "Party", "Party GSTIN", "Account", "Taxable", "CGST", "SGST", "IGST",
            "Round off", "Total (printed)", "Total (worked out)", "Gap", "Status", "ITC eligible"]
    ws.append([])
    ws.append(cols)
    for c in ws[3]:
        c.font, c.fill = bold, head
    for i, r in enumerate(rows, start=4):
        ws.append([r["file"], r["how"], r["kind"], r["invoice_no"], r["date"], r["date"][:7], r["party"], r["party_gstin"], r["account"],
                   r["taxable"], r["cgst"], r["sgst"], r["igst"], r["round_off"], r["total"],
                   f"=ROUND(J{i}+K{i}+L{i}+M{i}+N{i},2)", f"=ROUND(O{i}-P{i},2)", f'=IF(ABS(Q{i})<0.01,"OK","CHECK")', r["itc"]])
        for col in "ABCDEGHIJKLMNOS":
            ws[f"{col}{i}"].font = blue
    last = 3 + len(rows)
    tot = last + 1
    ws[f"I{tot}"] = "Total"
    for col in "JKLMNOPQ":
        ws[f"{col}{tot}"] = f"=ROUND(SUM({col}4:{col}{last}),2)" if rows else 0
        ws[f"{col}{tot}"].font = bold
    ws[f"R{tot}"] = f'=COUNTIF(R4:R{last},"CHECK")' if rows else 0
    for col, w in zip("ABCDEFGHIJKLMNOPQRS", (12, 8, 14, 16, 11, 8, 28, 17, 20, 13, 11, 11, 11, 9, 13, 13, 10, 8, 8)):
        ws.column_dimensions[col].width = w
    if rows:                             # nothing read -> no formula sheets (17 Dec: empty ranges gave #NULL!)
        rng = lambda col: f"Invoices!${col}$4:${col}${last}"

        # registers
        for title, kinds in (("Sales register", ("Sales", "Sales return (credit note)")), ("Purchase register", ("Purchase", "Purchase return (credit note)"))):
            s = wb.create_sheet(title)
            s.append(["Date", "Invoice no.", "Party", "GSTIN", "Account", "Taxable", "CGST", "SGST", "IGST", "Total", "Type"])
            for c in s[1]:
                c.font, c.fill = bold, head
            n = 1
            for i, r in enumerate(rows, start=4):
                if r["kind"] in kinds:
                    n += 1
                    s.append([f"=Invoices!E{i}", f"=Invoices!D{i}", f"=Invoices!G{i}", f"=Invoices!H{i}", f"=Invoices!I{i}",
                              f"=Invoices!J{i}", f"=Invoices!K{i}", f"=Invoices!L{i}", f"=Invoices!M{i}", f"=Invoices!O{i}", f"=Invoices!C{i}"])
            s.append(["Total"] + [""] * 4 + [f"=ROUND(SUM({c}2:{c}{n}),2)" if n >= 2 else 0 for c in "FGHIJ"])   # empty register: 0, not #NULL!
            for col, w in zip("ABCDEFGHIJK", (11, 16, 28, 17, 20, 13, 11, 11, 11, 13, 22)):
                s.column_dimensions[col].width = w

        # GST summary by month (what goes into GSTR-3B)
        g = wb.create_sheet("GST summary")
        g.append(["Month", "Output CGST", "Output SGST", "Output IGST", "Less: credit notes issued (tax)", "ITC CGST", "ITC SGST", "ITC IGST",
                  "Less: credit notes received (tax)", "Net GST payable"])
        for c in g[1]:
            c.font, c.fill = bold, head
        months = sorted({r["date"][:7] for r in rows if r["date"]})
        for j, m in enumerate(months, start=2):
            sf = lambda col, kind, extra="": f'SUMIFS({rng(col)},{rng("F")},$A{j},{rng("C")},"{kind}"{extra})'
            itc = f',{rng("S")},"Yes"'
            g.append([m, "=" + sf("K", "Sales"), "=" + sf("L", "Sales"), "=" + sf("M", "Sales"),
                      f'={sf("K", "Sales return (credit note)")}+{sf("L", "Sales return (credit note)")}+{sf("M", "Sales return (credit note)")}',
                      "=" + sf("K", "Purchase", itc), "=" + sf("L", "Purchase", itc), "=" + sf("M", "Purchase", itc),
                      f'={sf("K", "Purchase return (credit note)")}+{sf("L", "Purchase return (credit note)")}+{sf("M", "Purchase return (credit note)")}',
                      f"=ROUND(B{j}+C{j}+D{j}-E{j}-(F{j}+G{j}+H{j}-I{j}),2)"])
        e = len(months) + 1
        g.append(["Total"] + [f"=ROUND(SUM({c}2:{c}{e}),2)" for c in "BCDEFGHIJ"])
        g.append([])
        tr = e + 1
        g.append(["Headline figures"])
        g.append(["Sales (taxable)", f'=ROUND(SUMIFS({rng("J")},{rng("C")},"Sales"),2)'])
        g.append(["Purchases (taxable)", f'=ROUND(SUMIFS({rng("J")},{rng("C")},"Purchase"),2)'])
        g.append(["Output GST (net of credit notes)", f"=ROUND(B{tr}+C{tr}+D{tr}-E{tr},2)"])
        g.append(["Eligible ITC (net of credit notes)", f"=ROUND(F{tr}+G{tr}+H{tr}-I{tr},2)"])
        g.append(["Net GST payable", f"=ROUND(J{tr},2)"])
        g.append([])
        g.append(["A negative net figure means ITC is carried forward. ITC on staff welfare (food & beverages) is blocked under Section 17(5) "
                  "and is not counted above."])
        for col in "ABCDEFGHIJ":
            g.column_dimensions[col].width = 15

        # journal entries (amounts are formulas pointing at the Invoices sheet)
        jn = wb.create_sheet("Journal")
        jn.append(["Date", "Voucher", "Account", "Debit", "Credit", "Narration"])
        for c in jn[1]:
            c.font, c.fill = bold, head
        posted = []                                  # (journal row, account, debit value, credit value) for ledgers / TB
        for i, r in enumerate(rows, start=4):
            v, nar, party = f"=Invoices!D{i}", f'="{r["kind"]} - "&Invoices!G{i}', r["party"] or "Party"
            for acc, dr_, cr_, drv, crv in journal_lines(r, i, party):
                jn.append([f"=Invoices!E{i}", v, acc, dr_, cr_, nar])
                posted.append((jn.max_row, acc, drv, crv, r["date"], r["invoice_no"]))
        jl = jn.max_row
        jn.append(["", "", "Total", f"=ROUND(SUM(D2:D{jl}),2)" if jl >= 2 else 0, f"=ROUND(SUM(E2:E{jl}),2)" if jl >= 2 else 0, f'=IF(ABS(D{jl + 1}-E{jl + 1})<0.01,"OK","CHECK")'])
        for col, w in zip("ABCDEF", (11, 16, 30, 14, 14, 44)):
            jn.column_dimensions[col].width = w
        write_books(wb, posted, jl, bold, head, blue, extra)


    if bad:
        b = wb.create_sheet("Could not read")
        b.append(["File", "Read by", "Why"])
        for x in bad:
            b.append([x["file"], x["how"], x["why"]])
    for s in wb.worksheets:
        s.freeze_panes = "A2" if s.title != "Invoices" else "A4"
        for row in s.iter_rows():
            for c in row:
                if isinstance(c.value, float):
                    c.number_format = "#,##,##0.00"
    wb.save(path)


def run(inputs, outdir):
    outdir = Path(outdir)
    src = (inputs.get("source") or "").strip()
    if not src:
        src = str(PROJECT / "data" / "synthetic" / "sri_lakshmi_electricals" / "invoices" / "digital")   # sample: the project's 126 invoices
    if _doc_folder(src.strip('"')):      # 18 Dec (Godavari run 1): not only bills - use the bank statement, last year's BS, cash book, note
        import books_from_documents as BD
        bt = next((t for t in TYPES if t.lower() == str(inputs.get("business_type") or "").strip().lower()), None)
        return BD.card_run(src.strip('"'), outdir, {"business_type": bt} if bt else None)
    with tempfile.TemporaryDirectory() as tmp:
        files = collect(src, tmp)
        rows, bad, ours = read_all(files, (inputs.get("our_gstin") or "").strip().upper(), tmp)
    bad += [{"file": f.name, "how": "-", "why": "not a bill (Excel / Word / other file): not used - attach it with the bank statement and "
                                                "last year's balance sheet to make full accounts"} for f in skipped(src)]
    if not files:
        return {"summary": f"No invoices found at {src}. Attach a folder, a .zip or a PDF.", "files": [], "checks": [
            {"check": "Invoices found", "pass": False, "detail": src}], "numbers": {}, "assumptions": []}
    xl = outdir / "invoice_register.xlsx"
    extra = {k: float(inputs.get(k) or 0) for k in ("opening_stock", "closing_stock", "drawings", "opening_capital", "interest_on_capital",
                                                      "share_capital", "opening_reserves", "tax_rate")}
    bt = str(inputs.get("business_type") or "not given").strip().lower()
    extra["business_type_name"] = next((t for t in TYPES if t.lower() == bt), "not given")
    extra["business_name"] = (inputs.get("business_name") or "").strip()
    extra["partners_list"] = parse_partners(inputs.get("partners") or "")
    if not extra["opening_capital"]:                       # the owners' opening money by type of business
        if extra["business_type_name"] in ("Partnership firm", "LLP"):
            extra["opening_capital"] = round(sum(c for _, _, c in extra["partners_list"]), 2)
        elif extra["business_type_name"] == "Company":
            extra["opening_capital"] = extra["share_capital"] + extra["opening_reserves"]
    write_excel(rows, bad, ours, xl, extra)
    s = lambda kind, k: round(sum(r[k] for r in rows if r["kind"] == kind), 2)
    out_tax = round(sum(s("Sales", k) for k in ("cgst", "sgst", "igst")) - sum(s("Sales return (credit note)", k) for k in ("cgst", "sgst", "igst")), 2)
    itc = round(sum(r[k] for r in rows if r["kind"] == "Purchase" and r["itc"] == "Yes" for k in ("cgst", "sgst", "igst"))
                - sum(s("Purchase return (credit note)", k) for k in ("cgst", "sgst", "igst")), 2)
    mismatch = [r for r in rows if abs(r["total"] - r["taxable"] - r["cgst"] - r["sgst"] - r["igst"] - r["round_off"]) >= 0.01]
    dup = [k for k, n in Counter((r["party_gstin"], r["invoice_no"]) for r in rows).items() if n > 1]
    unknown = [r for r in rows if r["kind"].startswith("Unknown")]
    ocr = sum(1 for r in rows if r["how"] == "OCR")
    tbv, bk = books_from_invoices(rows, extra)
    checks = [
        {"check": "Every file was read", "pass": not bad, "detail": f"{len(rows)} of {len(rows) + len(bad)} files read" + (f"; not read: {', '.join(b['file'] for b in bad[:5])}" if bad else "")},
        {"check": "Every invoice adds up (taxable + GST + round-off = total)", "pass": not mismatch,
         "detail": "all agree" if not mismatch else f"{len(mismatch)} to check: " + ", ".join(r["file"] for r in mismatch[:5])},
        {"check": "Sales or purchase known for every invoice (our GSTIN found)", "pass": bool(ours) and not unknown, "detail": ours or "our GSTIN not found - type it in"},
        {"check": "No duplicate invoice numbers from the same party", "pass": not dup, "detail": "none" if not dup else str(dup[:3])},
        {"check": "Trial balance agrees (total debits = total credits)", "pass": abs(bk["tb_debit"] - bk["tb_credit"]) < 0.01,
         "detail": f"₹{inr(bk['tb_debit'])} = ₹{inr(bk['tb_credit'])}"},
    ]
    kind = extra["business_type_name"]
    T = TYPES.get(kind)
    s3 = schedule3_numbers(bk["net_profit"], extra) if T else {}
    checks.append({"check": "Type of business known (decides the final accounts and Schedule III)", "pass": bool(T),
                   "detail": kind if T else "not given - choose A) Sole proprietor B) Partnership firm C) LLP D) Company"})
    if kind in ("Partnership firm", "LLP") and extra["partners_list"]:
        tot = sum(x[1] for x in extra["partners_list"])
        checks.append({"check": "Partners' profit shares add up to 100%", "pass": abs(tot - 100) < 0.01, "detail": f"{tot:g}%"})
    numbers = {"gross_profit": bk["gross_profit"], "net_profit": bk["net_profit"], "sales_taxable": s("Sales", "taxable"), "purchase_taxable": s("Purchase", "taxable"), "output_tax": out_tax, "itc": itc,
               "net_gst": round(out_tax - itc, 2), **s3}
    by_acc = Counter()
    for r in rows:
        if r["kind"] == "Purchase":
            by_acc[r["account"]] += r["taxable"]
    acc_lines = "\n".join(f"  - {a}: ₹{inr(v)}" for a, v in by_acc.most_common())
    summary = (f"Read {len(rows)} of {len(files)} invoices ({ocr} by OCR). Our GSTIN: {ours or 'not found'}.\n\n"
               f"- Sales: {sum(1 for r in rows if r['kind'] == 'Sales')} invoices, taxable ₹{inr(numbers['sales_taxable'])}\n"
               f"- Purchases: {sum(1 for r in rows if r['kind'] == 'Purchase')} invoices, taxable ₹{inr(numbers['purchase_taxable'])}\n{acc_lines}\n"
               f"- Output GST ₹{inr(out_tax)}, eligible ITC ₹{inr(itc)}, net GST payable ₹{inr(numbers['net_gst'])}\n"
               + f"- Trial balance: debits ₹{inr(bk['tb_debit'])} = credits ₹{inr(bk['tb_credit'])}\n"
               f"- Gross profit ₹{inr(bk['gross_profit'])}, net profit ₹{inr(bk['net_profit'])}"
               + ("" if any(extra[k] for k in ("opening_stock", "closing_stock", "drawings")) else " - **before stock**: enter opening stock, closing stock and goods taken by the owner in the boxes on the right and run again")
               + " (salaries, bank charges and depreciation are not on invoices)\n"
               + ("" if extra.get("opening_capital") or not extra.get("opening_stock") or extra["business_type_name"] in ("Partnership firm", "LLP", "Company") else
                  "- The balance sheet's balancing line (bank, cash and items not on invoices) is low because the **owner's opening capital** "
                  "is not entered yet: the opening stock was paid for with it. Enter it in the box on the right.\n")
               + (f"- **Schedule III ({kind})**: profit before tax ₹{inr(s3['profit_before_tax'])}, tax ₹{inr(s3['tax'])}, "
                  f"profit for the year ₹{inr(s3['profit_after_tax'])}" + (" - see the Partners sheet for each partner's share" if kind in ("Partnership firm", "LLP") and extra["partners_list"] else "") + "\n"
                  if T else "- **Schedule III not made yet: what type of business is this?** A) Sole proprietor  B) Partnership firm  C) LLP  D) Company. "
                  "Choose it in the 'Type of business' box (or just reply A, B, C or D) and run again.\n")
               + "\nPress **📊 Open invoice_register.xlsx here** to see every sheet (journal, ledgers, trial balance, P&L, balance sheet"
               + (", Schedule III" if T else "") + ") "
               "inside the workspace, with the formula behind each figure.\n"
               + (f"\n⚠ {len(mismatch)} invoice(s) do not add up and are marked CHECK in the Excel." if mismatch else "")
               + (f"\n⚠ {len(bad)} file(s) could not be read (see the 'Could not read' sheet)." if bad else ""))
    return {"summary": summary, "files": [xl.name], "checks": checks, "numbers": numbers,
            "assumptions": ["Ledger accounts are chosen by item words (goods for resale -> Purchases); please review the Account column.",
                            "ITC on staff welfare (food & beverages) is blocked under Section 17(5).",
                            "Invoices give sales and purchases only: bank, cash, salary and other entries come from the books."]}


def tests():
    """Six real project invoices against the answer key (3 sales, 3 purchases)."""
    import csv
    base = PROJECT / "data" / "synthetic" / "sri_lakshmi_electricals"
    key = {r["doc_id"]: r for r in csv.DictReader(open(base / "answer_key" / "invoice_headers.csv", encoding="utf-8-sig"))}
    ids = ["S-0001", "S-0002", "S-0003", "P-0001", "P-0002", "P-0003"]
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp) / "inv"
        d.mkdir()
        for i in ids:
            shutil.copy(base / "invoices" / "digital" / f"{i}.pdf", d)
        rows, bad, ours = read_all(collect(d, tmp), "", tmp)
    out = [("our GSTIN found", ours == "29FTRPR1424S2ZH", ours), ("all 6 read", len(rows) == 6 and not bad, len(rows))]
    for r in rows:
        k = key[Path(r["file"]).stem]
        out.append((f"{r['file']}: type, number, total", r["kind"].lower().startswith(k["doc_type"][:4]) and r["invoice_no"] == k["invoice_no"]
                    and abs(r["total"] - float(k["total"])) < 0.01, (r["kind"], r["invoice_no"], r["total"])))
    return out
