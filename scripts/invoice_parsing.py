"""
invoice_parsing.py - THE invoice parsing benchmark (Step S1), all in one script.

Run it:
    .venv/Scripts/python scripts/invoice_parsing.py                     # everything, then opens the dashboard
    .venv/Scripts/python scripts/invoice_parsing.py --dashboard         # only rebuild + open the dashboard
    .venv/Scripts/python scripts/invoice_parsing.py --tools marker docling   # only some tools
    .venv/Scripts/python scripts/invoice_parsing.py --fresh             # redo tools from scratch

What it does, in order:
  1. Makes sure the synthetic invoices exist (if not, runs make_synthetic_business.py once).
  2. Runs every parsing tool, ONE AT A TIME, on the 92 test invoices x 3 versions (digital, scanned, photo).
     Finished documents are skipped, so you can stop and restart any time.
  3. Speed test: each tool alone on 10 invoices x 3 versions, after a warm-up (model loading not counted).
  4. Scores every tool against the answer key (9 invoice fields, tax-type confusion matrix, McNemar test).
  5. Builds reports/parsing_dashboard.html and opens it in the browser.

Heavy tools live in their own Python environments (.venv-marker, .venv-unstructured, .venv-liteparse);
the script finds and uses them automatically. Results: results/parsing/<tool>/
"""

import argparse
import csv
import json
import os
import re
import subprocess
import sys
import time
import webbrowser
from collections import defaultdict
from datetime import datetime
from decimal import Decimal, InvalidOperation
from math import comb
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
DATA = PROJECT / "data" / "synthetic" / "sri_lakshmi_electricals"
RESULTS = PROJECT / "results" / "parsing"
REPORT = PROJECT / "reports" / "parsing_dashboard.html"
QUALITIES = ("digital", "scanned", "photo")
TESSERACT_EXE = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
LOG_COLS = ["doc_id", "quality", "status", "seconds", "chars", "note"]

# =====================================================================================
# 1. THE TOOLS  (facts shown on the dashboard)
# =====================================================================================
FAMILIES = {"A": "Plain PDF text", "B": "Layout-aware parser", "C": "Cloud parser", "D": "OCR engine", "E": "Vision AI"}


def _t(key, name, family, licence, where, by, pros, cons, excluded=None):
    return {"key": key, "name": name, "family": family, "licence": licence, "where": where,
            "suggested_by": by, "pros": pros, "cons": cons, **({"excluded": excluded} if excluded else {})}


CATALOG = [
    _t("pdfplumber", "pdfplumber", "A", "MIT (free)", "Laptop", "Harik",
       ["Very accurate on clean digital PDFs", "Keeps table rows together on one line", "Pure Python, easy to install"],
       ["Reads nothing from scanned PDFs", "Cannot open photos", "Slower than PyMuPDF"]),
    _t("pypdf", "pypdf", "A", "BSD (free)", "Laptop", "Harik",
       ["Tiny, no extra installs", "Good for quick text dumps"],
       ["May split labels and values apart", "No OCR, no table structure", "Cannot open photos"]),
    _t("pdfminer", "pdfminer.six", "A", "MIT (free)", "Laptop", "Harik",
       ["Precise character positions", "Mature and stable"],
       ["Can reorder columns (label far from value)", "No OCR", "Cannot open photos"]),
    _t("pymupdf", "PyMuPDF", "A", "AGPL (free for research)", "Laptop", "Harik",
       ["Fastest PDF reader in the test", "Exact text from digital PDFs"],
       ["No OCR on its own", "AGPL: a closed commercial product needs a paid licence"]),
    _t("pymupdf4llm", "pymupdf4llm", "B", "AGPL (free for research)", "Laptop", "Harik",
       ["Clean Markdown output with tables", "Built for AI / RAG pipelines", "Falls back to Tesseract OCR on image pages"],
       ["Slower than plain PyMuPDF", "AGPL licence like PyMuPDF"]),
    _t("docling", "Docling", "B", "MIT (free)", "Laptop", "Harik",
       ["Understands layout and tables", "Built-in OCR reads scans and photos", "Runs fully offline"],
       ["Large install (PyTorch + models)", "Slower on a laptop without a graphics card"]),
    _t("unstructured", "Unstructured", "B", "Apache-2.0 (free library)", "Laptop", "Harik",
       ["Splits pages into titles, tables, text blocks", "Ready-made for RAG chunking"],
       ["Heavy dependencies", "OCR needs Tesseract installed"]),
    _t("liteparse", "LiteParse", "B", "Apache-2.0 (free)", "Laptop", "Harik",
       ["Fast local parsing with OCR", "No AI model or API key needed"],
       ["New tool (2026), smaller community"]),
    _t("marker", "Marker", "B", "GPL-3.0; model weights free for research", "Laptop", "Claude",
       ["High-quality Markdown, tables and OCR"],
       ["Large install (PyTorch + models)", "Licence limits commercial use"]),
    _t("llamaparse", "LlamaParse", "C", "Proprietary, 10k free credits/month", "Cloud", "Harik",
       ["Strong on complex layouts and scans", "Nothing to install locally"],
       ["Files leave your laptop", "Needs an API key; free credits run out"],
       "Excluded: cloud-only, credits-based; not needed when free local tools cover the task."),
    _t("tesseract", "Tesseract", "D", "Apache-2.0 (free)", "Laptop", "Harik",
       ["Most widely used free OCR", "Reads any image, fast on CPU"],
       ["Hurt by blur, tilt and shadows", "Loses table structure"]),
    _t("easyocr", "EasyOCR", "D", "Apache-2.0 (free)", "Laptop", "Claude",
       ["Deep-learning OCR, robust to noise"], ["Slow on CPU", "Big install (PyTorch)"]),
    _t("paddleocr", "PaddleOCR", "D", "Apache-2.0 (free)", "Laptop", "Claude",
       ["Very accurate modern OCR"], ["Tricky to install on Windows"],
       "Excluded: PaddlePaddle 3.x crashes (oneDNN error) or hangs on this Windows CPU. RapidOCR runs the same PaddleOCR models and is tested instead."),
    _t("rapidocr", "RapidOCR", "D", "Apache-2.0 (free)", "Laptop", "Claude",
       ["PaddleOCR's models in a light, fast package", "Easy install, no PyTorch"],
       ["Returns words with positions; line grouping is up to us"]),
    _t("qwen_vl", "Qwen2.5-VL 7B", "E", "Apache-2.0 (free)", "Laptop (Ollama)", "Claude",
       ["Reads the image like a person and returns fields directly", "Works offline"],
       ["Slow on CPU (about a minute or more per page)", "Can invent numbers (hallucinate)"],
       "Excluded: no graphics card. On this laptop's CPU a 7B vision model needs minutes per page (est. 7-14 h for the test set)."),
    _t("llama_vision", "Llama 3.2 Vision 11B", "E", "Llama community licence (free)", "Laptop (Ollama)", "Claude",
       ["Strong general-purpose vision AI", "Works offline"], ["Large and very slow on CPU", "Licence has conditions"],
       "Excluded: no graphics card. An 11B vision model on CPU is too slow and memory-heavy for 16 GB RAM."),
    _t("gemini", "Gemini Flash", "E", "Proprietary, free daily limit", "Cloud", "Claude",
       ["Strong and fast", "Returns fields directly"], ["Invoices go to Google", "Free tier has daily limits"],
       "Excluded: free-tier requests were rate-limited (no results returned); removed at Harik's request."),
]
BY_KEY = {t["key"]: t for t in CATALOG}
# Order of running: fast tools first, slowest last
RUN_ORDER = ["pymupdf", "pdfplumber", "pypdf", "pdfminer", "pymupdf4llm", "tesseract", "unstructured",
             "liteparse", "rapidocr", "marker", "docling", "easyocr"]

# =====================================================================================
# 2. HOW EACH TOOL READS ONE DOCUMENT   parse(path, quality) -> text
#    (heavy libraries are imported inside, so this file runs in every environment)
# =====================================================================================
_M = {}   # loaded models, one tool per process


def page_image(path, dpi=200):
    """First page of a PDF (or a photo) as a picture - for OCR tools."""
    from PIL import Image
    if path.suffix.lower() in (".jpg", ".jpeg", ".png"):
        return Image.open(path).convert("RGB")
    import pymupdf
    with pymupdf.open(path) as d:
        pix = d[0].get_pixmap(dpi=dpi)
        return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


def boxes_to_text(items):
    """OCR gives words with positions [(x, top, bottom, text)]: group into lines, left to right."""
    items = sorted(items, key=lambda b: ((b[1] + b[2]) / 2, b[0]))
    lines, cur, cy, h = [], [], None, None
    for x, top, bottom, text in items:
        mid, height = (top + bottom) / 2, max(bottom - top, 1)
        if cur and abs(mid - cy) > 0.5 * h:
            lines.append(cur)
            cur = []
        if not cur:
            cy, h = mid, height
        cur.append((x, text))
    if cur:
        lines.append(cur)
    return "\n".join(" ".join(t for _, t in sorted(line)) for line in lines)


def _ocr_boxes(results):
    return boxes_to_text([(min(p[0] for p in box), min(p[1] for p in box), max(p[1] for p in box), text)
                          for box, text, *_ in (results or [])])


def p_pymupdf(path, q):
    import pymupdf
    with pymupdf.open(path) as d:
        return "\n".join(p.get_text("text", sort=True) for p in d)


def p_pypdf(path, q):
    from pypdf import PdfReader
    return "\n".join(p.extract_text() or "" for p in PdfReader(path).pages)


def p_pdfplumber(path, q):
    import pdfplumber
    with pdfplumber.open(path) as pdf:
        return "\n".join(p.extract_text() or "" for p in pdf.pages)


def p_pdfminer(path, q):
    from pdfminer.high_level import extract_text
    return extract_text(str(path))


def p_pymupdf4llm(path, q):
    import pymupdf4llm
    return pymupdf4llm.to_markdown(str(path), show_progress=False)


def s_docling():
    from docling.document_converter import DocumentConverter
    _M["docling"] = DocumentConverter()


def p_docling(path, q):
    return _M["docling"].convert(str(path)).document.export_to_markdown()


def p_unstructured(path, q):
    if q == "digital":
        from unstructured.partition.pdf import partition_pdf
        els = partition_pdf(filename=str(path), strategy="fast")
    else:
        import tempfile
        from unstructured.partition.image import partition_image
        with tempfile.TemporaryDirectory() as tmp:
            png = os.path.join(tmp, "page.png")
            page_image(path).save(png)
            els = partition_image(filename=png, strategy="ocr_only")
    return "\n".join(str(e) for e in els)


def s_liteparse():
    here = Path(sys.executable).parent
    found = [p for p in (here / "lit.exe", here / "liteparse.exe") if p.exists()]
    if not found:
        raise RuntimeError("LiteParse not found. Install into .venv-liteparse: pip install liteparse")
    _M["liteparse"] = str(found[0])


def p_liteparse(path, q):
    done = subprocess.run([_M["liteparse"], "parse", str(path)], capture_output=True, text=True,
                          encoding="utf-8", timeout=900)
    if done.returncode != 0:
        raise RuntimeError(done.stderr.strip()[:300])
    return done.stdout


def s_marker():
    from marker.converters.pdf import PdfConverter
    from marker.models import create_model_dict
    _M["marker"] = PdfConverter(artifact_dict=create_model_dict())


def p_marker(path, q):
    from marker.output import text_from_rendered
    return text_from_rendered(_M["marker"](str(path)))[0]


def s_tesseract():
    import pytesseract
    pytesseract.pytesseract.tesseract_cmd = TESSERACT_EXE


def p_tesseract(path, q):
    import pytesseract
    return pytesseract.image_to_string(page_image(path), config="--psm 6")


def s_easyocr():
    import easyocr
    _M["easyocr"] = easyocr.Reader(["en"], gpu=False, verbose=False)


def p_easyocr(path, q):
    import numpy as np
    return _ocr_boxes(_M["easyocr"].readtext(np.array(page_image(path))))


def s_rapidocr():
    from rapidocr_onnxruntime import RapidOCR
    _M["rapidocr"] = RapidOCR()


def p_rapidocr(path, q):
    import numpy as np
    return _ocr_boxes(_M["rapidocr"](np.array(page_image(path)))[0])


PDF_ONLY = ("digital", "scanned")
PARSERS = {   # key: (document types it can open, one-time setup, read function)
    "pymupdf": (PDF_ONLY, None, p_pymupdf),
    "pypdf": (PDF_ONLY, None, p_pypdf),
    "pdfplumber": (PDF_ONLY, None, p_pdfplumber),
    "pdfminer": (PDF_ONLY, None, p_pdfminer),
    "pymupdf4llm": (QUALITIES, None, p_pymupdf4llm),
    "docling": (QUALITIES, s_docling, p_docling),
    "unstructured": (QUALITIES, None, p_unstructured),
    "liteparse": (QUALITIES, s_liteparse, p_liteparse),
    "marker": (QUALITIES, s_marker, p_marker),
    "tesseract": (QUALITIES, s_tesseract, p_tesseract),
    "easyocr": (QUALITIES, s_easyocr, p_easyocr),
    "rapidocr": (QUALITIES, s_rapidocr, p_rapidocr),
}


def python_for(key):
    """Each heavy tool has its own environment (.venv-<tool>); everything else uses .venv."""
    own = PROJECT / f".venv-{key}" / "Scripts" / "python.exe"
    return str(own) if own.exists() else str(PROJECT / ".venv" / "Scripts" / "python.exe")


def load_tool(key):
    """Called inside the worker process: prepare PATH (OCR fallbacks) and load the tool's model."""
    os.environ["PATH"] = os.path.dirname(TESSERACT_EXE) + os.pathsep + os.environ["PATH"]
    supports, setup, parse = PARSERS[key]
    if setup:
        setup()
    return supports, parse


# =====================================================================================
# 3. RUNNING ONE TOOL OVER THE INVOICES  (worker; one tool per process)
# =====================================================================================
def load_gold(split="test"):
    with open(DATA / "answer_key" / "invoice_headers.csv", encoding="utf-8-sig") as f:
        return [r for r in csv.DictReader(f) if split == "all" or r["split"] == split]


def doc_path(doc_id, quality):
    return DATA / "invoices" / quality / f"{doc_id}.{'jpg' if quality == 'photo' else 'pdf'}"


def read_csv_log(path, key_cols):
    if not path.exists():
        return {}
    with open(path, encoding="utf-8-sig") as f:
        return {tuple(r[c] for c in key_cols): r for r in csv.DictReader(f)}


def write_csv_log(path, log, cols):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for k in sorted(log):
            w.writerow({c: log[k].get(c, "") for c in cols})


def worker(key, limit=None, fresh=False, timing=False):
    supports, parse = load_tool(key)
    docs = load_gold("test")[:limit] if limit else load_gold("test")
    out_dir = RESULTS / key
    log_path = out_dir / ("timing_log.csv" if timing else "run_log.csv")
    log = {} if (fresh or timing) else read_csv_log(log_path, ("doc_id", "quality"))
    if timing:
        try:                                      # warm-up, not counted
            parse(doc_path(docs[0]["doc_id"], supports[0]), supports[0])
        except Exception:
            pass
    total = len(docs) * len(QUALITIES)
    print(f"[{key}] {'speed test on' if timing else 'reading'} {total} documents", flush=True)
    n = 0
    for d in docs:
        for q in QUALITIES:
            n += 1
            k = (d["doc_id"], q)
            if k in log and log[k]["status"] in ("ok", "empty", "unsupported"):
                continue
            if q not in supports:
                log[k] = {"doc_id": d["doc_id"], "quality": q, "status": "unsupported", "seconds": "",
                          "chars": 0, "note": f"{key} cannot open {q} documents"}
                continue
            t0 = time.perf_counter()
            try:
                text = parse(doc_path(d["doc_id"], q), q) or ""
                secs = time.perf_counter() - t0
                if not timing:
                    target = out_dir / q / f"{d['doc_id']}.txt"
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(text, encoding="utf-8")
                log[k] = {"doc_id": d["doc_id"], "quality": q, "status": "ok" if len(text.strip()) >= 20 else "empty",
                          "seconds": f"{secs:.3f}", "chars": len(text), "note": ""}
            except Exception as err:              # one bad document never stops the run
                log[k] = {"doc_id": d["doc_id"], "quality": q, "status": "error",
                          "seconds": f"{time.perf_counter() - t0:.3f}", "chars": 0,
                          "note": f"{type(err).__name__}: {err}"[:300]}
            if n % 30 == 0:
                print(f"  {n}/{total}", flush=True)
                write_csv_log(log_path, log, LOG_COLS)
    write_csv_log(log_path, log, LOG_COLS)
    print(f"[{key}] done", flush=True)


# =====================================================================================
# 4. READING INVOICE FIELDS FROM A TOOL'S TEXT  (the same extractor for every tool = fair)
# =====================================================================================
FIELDS = ["invoice_no", "invoice_date", "seller_gstin", "buyer_gstin", "taxable_value", "cgst", "sgst", "igst", "total"]
FIELD_LABELS = {"invoice_no": "Invoice no.", "invoice_date": "Date", "seller_gstin": "Seller GSTIN",
                "buyer_gstin": "Buyer GSTIN", "taxable_value": "Taxable value", "cgst": "CGST",
                "sgst": "SGST", "igst": "IGST", "total": "Total"}
AMOUNT_FIELDS = {"taxable_value", "cgst", "sgst", "igst", "total"}
AMT = r"-?(?:\d{1,3}(?:,\d{2,3})+|\d+)\.\d{2}(?!\d)"           # 12,34,567.50 / 1,234,567.50 / 1234567.50
GSTIN_RE = re.compile(r"\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]")
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
DATE_PATTERNS = [(re.compile(r"\b(\d{1,2})[-\s/]([A-Za-z]{3})[-\s/,]*(\d{4})\b"), "dmy-text"),
                 (re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b"), "ymd"),
                 (re.compile(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})\b"), "dmy")]


def to_amount(s):
    try:
        return Decimal(str(s).replace(",", "").replace("Rs.", "").replace("₹", "").strip())
    except (InvalidOperation, ValueError):
        return None


def amounts_in(s):
    return [to_amount(m) for m in re.findall(AMT, s)]


def dates_in(s):
    found = []
    for rx, kind in DATE_PATTERNS:
        for m in rx.finditer(s):
            a, b, c = m.groups()
            if kind == "dmy-text":
                if not MONTHS.get(b.lower()):
                    continue
                y, mth, d = int(c), MONTHS[b.lower()], int(a)
            elif kind == "ymd":
                y, mth, d = int(a), int(b), int(c)
            else:
                y, mth, d = int(c), int(b), int(a)
            if 1 <= mth <= 12 and 1 <= d <= 31:
                found.append((m.start(), f"{y:04d}-{mth:02d}-{d:02d}"))
    return [iso for _, iso in sorted(found)]


def _value_near(lines, i, start):
    """Amount written after a label: same line first, otherwise the next one or two lines."""
    vals = amounts_in(lines[i][start:])
    if vals:
        return vals[-1]
    for j in (i + 1, i + 2):
        if j < len(lines) and (vals := amounts_in(lines[j])):
            return vals[0]
    return None


def extract(text):
    """Raw text -> the nine invoice fields (None when not found)."""
    text = (text or "").replace("|", " ").replace("**", "").replace("\xa0", " ")
    lines = [" ".join(l.split()) for l in text.splitlines() if l.strip()]
    full = "\n".join(lines)
    f = {k: None for k in FIELDS}
    num = r"\s*[:#.\-]?\s*([A-Za-z0-9][A-Za-z0-9/\-]*[A-Za-z0-9])"
    # note/voucher labels first (14 Dec 2026 fix: "Credit Note No: SGT/CN/001" was missed; a credit note also quotes
    # "Against Invoice No ...", which must not be taken as its own number)
    m = (re.search(r"(?:credit|debit)\s*note\s*(?:no\.?|number|#)" + num, full, re.I)
         or re.search(r"(?:voucher|document|doc\.?)\s*(?:no\.?|number|#)" + num, full, re.I)
         or re.search(r"(?:invoice\s*(?:no\.?|number|#)|bill\s*no\.?)" + num, full, re.I))
    if m:
        f["invoice_no"] = m.group(1)
    for i, line in enumerate(lines):
        if re.search(r"\bdated?\b", line, re.I):
            hits = dates_in(line) or (dates_in(lines[i + 1]) if i + 1 < len(lines) else [])
            if hits:
                f["invoice_date"] = hits[0]
                break
    if f["invoice_date"] is None and (hits := dates_in(full)):
        f["invoice_date"] = hits[0]
    gstins = list(dict.fromkeys(GSTIN_RE.findall(full.upper())))
    f["seller_gstin"] = gstins[0] if gstins else None
    f["buyer_gstin"] = gstins[1] if len(gstins) > 1 else None
    taxes = {"cgst": [], "sgst": [], "igst": []}
    for i, line in enumerate(lines):
        low = line.lower()
        m = re.match(r"(taxable value|sub\s*total(?:\s*\(taxable\))?)", low)
        if m and f["taxable_value"] is None:
            f["taxable_value"] = _value_near(lines, i, m.end())
            continue
        if f["taxable_value"] is None and re.fullmatch(r"total\s+" + AMT, low):
            f["taxable_value"] = amounts_in(line)[-1]
            continue
        m = re.match(r"(?:add\s*:?\s*)?(cgst|sgst|igst)\b", low)
        if m:
            if (v := _value_near(lines, i, m.end())) is not None:
                taxes[m.group(1)].append(v)
            continue
        m = re.search(r"(grand total|total\s*\((?:rs\.?|inr)\))", low)
        if m and (v := _value_near(lines, i, m.end())) is not None:
            f["total"] = v
    for t, vals in taxes.items():
        f[t] = sum(vals) if vals else None
    return f


# =====================================================================================
# 5. SCORING AGAINST THE ANSWER KEY
# =====================================================================================
REGIMES_ACTUAL = ["CGST+SGST", "IGST"]
REGIMES_PRED = ["CGST+SGST", "IGST", "Both", "Not found"]


def gold_fields(row):
    g = {"invoice_no": row["invoice_no"], "invoice_date": row["invoice_date"],
         "seller_gstin": row["seller_gstin"], "buyer_gstin": row["buyer_gstin"] or None}
    for k in AMOUNT_FIELDS:
        g[k] = Decimal(row[k])
    return g


def applicable(field, g):      # skip fields that do not exist on this invoice
    if field == "buyer_gstin":
        return bool(g["buyer_gstin"])
    return g[field] != 0 if field in ("cgst", "sgst", "igst") else True


def judge(field, gold, pred):
    if pred in (None, ""):
        return "missed"
    if field in AMOUNT_FIELDS:
        return "correct" if pred == gold else "wrong"
    return "correct" if str(pred).strip().upper() == str(gold).strip().upper() else "wrong"


def regime(cgst, igst):
    c, i = bool(cgst), bool(igst)
    return "Both" if c and i else "CGST+SGST" if c else "IGST" if i else "Not found"


def score_tool(key, gold_rows, gold_lines):
    tdir = RESULTS / key
    log = read_csv_log(tdir / "run_log.csv", ("doc_id", "quality"))
    empty = lambda: {"fields": {f: dict(correct=0, wrong=0, missed=0, unsupported=0) for f in FIELDS}, "docs": 0,
                     "full": 0, "recall": 0.0, "secs": [], "status": defaultdict(int), "doc_ok": {},
                     "cm": {a: {p: 0 for p in REGIMES_PRED} for a in REGIMES_ACTUAL}}
    B = {q: empty() for q in QUALITIES + ("all",)}
    examples, per_doc = [], {}
    for row in gold_rows:
        g, doc = gold_fields(row), row["doc_id"]
        for q in QUALITIES:
            e = log.get((doc, q))
            if e is None:
                continue
            txt = tdir / q / f"{doc}.txt"
            text = txt.read_text(encoding="utf-8") if e["status"] in ("ok", "empty") and txt.exists() else ""
            pred = extract(text)
            gold_amts = {g["taxable_value"], g["total"]} | {g[t] for t in ("cgst", "sgst", "igst") if g[t]}
            for line in gold_lines[doc]:
                gold_amts |= {Decimal(line["rate"]), Decimal(line["taxable_value"])}
            recall = len(gold_amts & set(amounts_in(text))) / len(gold_amts)
            ok_all = True
            n_ok = n_app = 0
            for field in FIELDS:
                if not applicable(field, g):
                    continue
                res = "unsupported" if e["status"] == "unsupported" else judge(field, g[field], pred[field])
                n_app += 1
                n_ok += res == "correct"
                if res != "correct":
                    ok_all = False
                    if res == "wrong" and len(examples) < 60:
                        examples.append({"doc": doc, "quality": q, "field": FIELD_LABELS[field],
                                         "gold": str(g[field]), "read": str(pred[field])})
                for b in (B[q], B["all"]):
                    b["fields"][field][res] += 1
            per_doc[f"{doc}|{q}"] = {"correct": n_ok, "fields": n_app, "full": ok_all, "status": e["status"]}
            actual = "CGST+SGST" if g["cgst"] else "IGST"
            seen = "Not found" if e["status"] == "unsupported" else regime(pred["cgst"], pred["igst"])
            for b in (B[q], B["all"]):
                b["docs"] += 1
                b["status"][e["status"]] += 1
                b["recall"] += recall
                b["full"] += ok_all
                b["cm"][actual][seen] += 1
                b["doc_ok"][f"{doc}|{q}"] = ok_all
                if e["seconds"]:
                    b["secs"].append(float(e["seconds"]))
    timing = read_csv_log(tdir / "timing_log.csv", ("doc_id", "quality"))
    if timing:                                     # clean speed test wins over the benchmark run
        for q in QUALITIES:
            B[q]["secs"] = [float(r["seconds"]) for (d, qq), r in timing.items() if qq == q and r["seconds"]]
        B["all"]["secs"] = [s for q in QUALITIES for s in B[q]["secs"]]
    out = {"key": key, "ran": bool(log), "speed_source": "isolated speed test" if timing else "benchmark run",
           "by_quality": {}, "examples": examples, "per_doc": per_doc}
    for q, b in B.items():
        tot = {o: sum(b["fields"][f][o] for f in FIELDS) for o in ("correct", "wrong", "missed", "unsupported")}
        n = sum(tot.values())
        out["by_quality"][q] = {
            "docs": b["docs"], "docs_full_correct": b["full"],
            "full_correct_rate": b["full"] / b["docs"] if b["docs"] else None,
            "field_accuracy": tot["correct"] / n if n else None, "outcomes": tot,
            "fields": {f: {**b["fields"][f], "accuracy": b["fields"][f]["correct"] / s if (s := sum(b["fields"][f].values())) else None} for f in FIELDS},
            "amount_recall": b["recall"] / b["docs"] if b["docs"] else None,
            "avg_seconds": round(sum(b["secs"]) / len(b["secs"]), 3) if b["secs"] else None,
            "status": dict(b["status"]), "confusion": b["cm"], "doc_correct": b["doc_ok"]}
    return out


def mcnemar(a, b):
    """Exact McNemar test on paired right/wrong results -> (right only for a, right only for b, p)."""
    keys = a.keys() & b.keys()
    only_a = sum(1 for k in keys if a[k] and not b[k])
    only_b = sum(1 for k in keys if b[k] and not a[k])
    n = only_a + only_b
    if n == 0:
        return only_a, only_b, 1.0
    return only_a, only_b, min(1.0, 2 * sum(comb(n, k) for k in range(min(only_a, only_b) + 1)) / 2 ** n)


def mcnemar_table(a, b):
    """The full 2x2 table behind the McNemar test, so the dashboard can show the working."""
    keys = a.keys() & b.keys()
    oa, ob, p = mcnemar(a, b)
    return {"docs": len(keys), "both_right": sum(1 for k in keys if a[k] and b[k]), "only_best": oa,
            "only_other": ob, "both_wrong": sum(1 for k in keys if not a[k] and not b[k]), "p_value": p}


def locate(text, field, pred):
    """The line of the tool's output where the extractor found this value (shown as evidence)."""
    if pred in (None, ""):
        return ""
    for line in text.splitlines():
        if field in AMOUNT_FIELDS:
            hit = pred in amounts_in(line)
        elif field == "invoice_date":
            hit = pred in dates_in(line)
        else:
            hit = str(pred).upper() in line.upper()
        if hit:
            return " ".join(line.split())[:200]
    return ""


def doc_image(doc, q, width=760):
    """Small JPEG of the invoice as the tool saw it, base64, for the worked example."""
    import base64
    import io
    from PIL import Image
    path = doc_path(doc, q)
    if q == "photo":
        im = Image.open(path).convert("RGB")
    else:
        import fitz
        with fitz.open(path) as d:
            pix = d[0].get_pixmap(matrix=fitz.Matrix(1.4, 1.4))
            im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    im.thumbnail((width, width * 2))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=70)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


EVIDENCE_DOCS = 8     # worked-example invoices (each shown in all three versions)


def build_evidence(gold, results, complete):
    """Worked examples: the invoices where the tools disagree most, with every field's comparison."""
    def disagreement(doc):
        s = 0
        for q in QUALITIES:
            k = sum(results[t]["per_doc"].get(f"{doc}|{q}", {}).get("full", False) for t in complete)
            s += min(k, len(complete) - k)
        return s
    rows = {r["doc_id"]: r for r in gold}
    picks = sorted(rows, key=disagreement, reverse=True)[:EVIDENCE_DOCS]
    out = []
    for doc in picks:
        g = gold_fields(rows[doc])
        key = [{"field": f, "label": FIELD_LABELS[f], "gold": str(g[f]) if g[f] is not None else "", "applies": applicable(f, g)} for f in FIELDS]
        versions = {}
        for q in QUALITIES:
            tools = {}
            for t in complete:
                e = results[t]["per_doc"].get(f"{doc}|{q}")
                if e is None:
                    continue
                txt = RESULTS / t / q / f"{doc}.txt"
                text = txt.read_text(encoding="utf-8") if e["status"] in ("ok", "empty") and txt.exists() else ""
                pred = extract(text)
                fields = []
                for f in FIELDS:
                    if not applicable(f, g):
                        fields.append({"res": "skip", "read": "", "line": ""})
                        continue
                    res = "unsupported" if e["status"] == "unsupported" else judge(f, g[f], pred[f])
                    fields.append({"res": res, "read": "" if pred[f] is None else str(pred[f]), "line": locate(text, f, pred[f])})
                tools[t] = {"status": e["status"], "text": text[:5000], "cut": len(text) > 5000,
                            "correct": e["correct"], "n": e["fields"], "full": e["full"], "fields": fields}
            versions[q] = {"img": doc_image(doc, q), "tools": tools}
        out.append({"doc": doc, "key": key, "versions": versions,
                    "regime": "CGST+SGST (within state)" if g["cgst"] else "IGST (other state)"})
    return out


def score_all():
    gold = load_gold("test")
    gold_lines = defaultdict(list)
    with open(DATA / "answer_key" / "invoice_lines.csv", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            gold_lines[r["doc_id"]].append(r)
    results = {t["key"]: score_tool(t["key"], gold, gold_lines) for t in CATALOG}
    complete = [k for k, r in results.items() if r["ran"] and r["by_quality"]["all"]["docs"] >= len(gold) * 3]
    comparisons = {}
    for q in QUALITIES + ("all",):
        ranked = sorted(complete, key=lambda k: results[k]["by_quality"][q]["field_accuracy"] or 0, reverse=True)
        if len(ranked) >= 2 and (results[ranked[0]]["by_quality"][q]["field_accuracy"] or 0) > 0:
            a, b = ranked[:2]
            oa, ob, p = mcnemar(results[a]["by_quality"][q]["doc_correct"], results[b]["by_quality"][q]["doc_correct"])
            comparisons[q] = {"best": a, "runner_up": b, "only_best": oa, "only_runner_up": ob, "p_value": p}
    pairwise = {}                                  # best tool vs EVERY other tool, per document type
    for q in QUALITIES + ("all",):
        ranked = sorted(complete, key=lambda k: results[k]["by_quality"][q]["field_accuracy"] or 0, reverse=True)
        if len(ranked) >= 2:
            dc = lambda k: results[k]["by_quality"][q]["doc_correct"]
            pairwise[q] = {"best": ranked[0], "rows": [{"other": o, **mcnemar_table(dc(ranked[0]), dc(o))} for o in ranked[1:]]}
    # every document's result for every tool (CSV for the paper + table on the dashboard)
    rows_doc = [(r["doc_id"], q) for r in gold for q in QUALITIES]
    with open(RESULTS / "per_document.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["doc_id", "version", "tool", "status", "fields_correct", "fields_checked", "fully_correct"])
        for doc, q in rows_doc:
            for k in complete:
                e = results[k]["per_doc"].get(f"{doc}|{q}")
                if e:
                    w.writerow([doc, q, k, e["status"], e["correct"], e["fields"], int(e["full"])])
    doc_scores = {k: [[results[k]["per_doc"][f"{d}|{q}"]["correct"], results[k]["per_doc"][f"{d}|{q}"]["fields"],
                       int(results[k]["per_doc"][f"{d}|{q}"]["full"]), results[k]["per_doc"][f"{d}|{q}"]["status"]]
                      if f"{d}|{q}" in results[k]["per_doc"] else None for d, q in rows_doc] for k in complete}
    evidence = build_evidence(gold, results, complete) if complete else []
    for r in results.values():
        r.pop("per_doc")
        for b in r["by_quality"].values():
            b.pop("doc_correct")
    payload = {"generated": datetime.now().strftime("%d %b %Y, %H:%M"), "business": "Sri Lakshmi Electricals (synthetic)",
               "invoices": len(gold), "qualities": list(QUALITIES), "fields": FIELDS, "field_labels": FIELD_LABELS,
               "regimes_actual": REGIMES_ACTUAL, "regimes_pred": REGIMES_PRED, "tools": results,
               "comparisons": comparisons, "pairwise": pairwise, "catalog": CATALOG, "families": FAMILIES}
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / "scores.json").write_text(json.dumps(payload, indent=1, default=str), encoding="utf-8")
    payload = {**payload, "doc_list": [{"doc": d, "q": q} for d, q in rows_doc], "doc_scores": doc_scores, "evidence": evidence}
    with open(RESULTS / "scores_summary.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["tool", "quality", "field_accuracy", "fully_correct_invoices", "invoices", "amount_reading", "avg_seconds", "errors"])
        for k in complete:
            for q in QUALITIES + ("all",):
                b = results[k]["by_quality"][q]
                w.writerow([k, q, f"{b['field_accuracy'] or 0:.4f}", b["docs_full_correct"], b["docs"],
                            f"{b['amount_recall'] or 0:.4f}", b["avg_seconds"] or "", b["status"].get("error", 0)])
    print(f"\n{'tool':14s}" + "".join(f"{q:>10s}" for q in QUALITIES + ("all",)))
    for k in sorted(complete, key=lambda k: results[k]["by_quality"]["all"]["field_accuracy"] or 0, reverse=True):
        print(f"{k:14s}" + "".join(f"{(results[k]['by_quality'][q]['field_accuracy'] or 0) * 100:9.1f}%" for q in QUALITIES + ("all",)))
    return payload


# =====================================================================================
# 6. DASHBOARD
# =====================================================================================
def build_dashboard(open_it=True):
    payload = score_all()
    html = TEMPLATE.replace("__CSS__", CSS).replace("__DATA__", json.dumps(payload, ensure_ascii=False, default=str).replace("</", "<\\/"))
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(html, encoding="utf-8")
    print(f"\nDashboard: {REPORT}")
    try:                                    # keep the one front page (reports/index.html) current
        import build_hub
        build_hub.build()
    except Exception as err:
        print(f"  (hub not rebuilt: {err})")
    if open_it:
        webbrowser.open(REPORT.as_uri())


CSS = r"""
@import url("https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;500;600;700&family=IBM+Plex+Mono:wght@400;500;600&display=swap");
/* Evaluation working papers: cool ledger neutrals, one deep-teal accent, Plex for text and figures */
:root{
  color-scheme: light;
  --page:#f2f5f7; --surface:#ffffff; --surface-2:#f6f8fa; --ink:#0f1d2b; --ink-2:#4b5967; --ink-3:#7a8694;
  --grid:#e2e7ec; --axis:#b7c1cb; --border:rgba(15,29,43,.11);
  --accent:#0b6e8a; --accent-soft:#e2f0f4; --accent-ink:#ffffff;
  --seq-lo:#eef4f7; --seq-hi:#0b4f66; --cell-ink-hi:#ffffff;
  --good:#0aac23; --good-ink:#006c10; --warn:#fbb315; --crit:#dc3c3d; --na:#c9cdd3;
  --f1:#257de0; --f2:#f47230; --f3:#00b894; --f4:#f2a600; --f5:#ee7fac;
  --shadow:0 1px 2px rgba(15,29,43,.04),0 2px 6px rgba(15,29,43,.05);
  --font:"IBM Plex Sans",system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;
  --mono:"IBM Plex Mono",ui-monospace,Consolas,monospace;
}
@media (prefers-color-scheme: dark){ :root:where(:not([data-theme="light"])){
  color-scheme: dark;
  --page:#0b1117; --surface:#121a22; --surface-2:#17212b; --ink:#e7edf2; --ink-2:#a0adb9; --ink-3:#74818e;
  --grid:#233039; --axis:#3a4855; --border:rgba(255,255,255,.09);
  --accent:#3fb0d0; --accent-soft:#123039; --accent-ink:#0b1117;
  --seq-lo:#16222c; --seq-hi:#5cc3e0; --cell-ink-hi:#0b1117;
  --good:#0aac23; --good-ink:#53c556; --warn:#fbb315; --crit:#dc3c3d; --na:#3a3d41;
  --f1:#338ced; --f2:#e76624; --f3:#00a888; --f4:#d28e05; --f5:#e24d8b;
  --shadow:none;
}}
:root[data-theme="dark"]{
  color-scheme: dark;
  --page:#0b1117; --surface:#121a22; --surface-2:#17212b; --ink:#e7edf2; --ink-2:#a0adb9; --ink-3:#74818e;
  --grid:#233039; --axis:#3a4855; --border:rgba(255,255,255,.09);
  --accent:#3fb0d0; --accent-soft:#123039; --accent-ink:#0b1117;
  --seq-lo:#16222c; --seq-hi:#5cc3e0; --cell-ink-hi:#0b1117;
  --good:#0aac23; --good-ink:#53c556; --warn:#fbb315; --crit:#dc3c3d; --na:#3a3d41;
  --f1:#338ced; --f2:#e76624; --f3:#00a888; --f4:#d28e05; --f5:#e24d8b;
  --shadow:none;
}
*{box-sizing:border-box}
html,body{margin:0}
html{scroll-behavior:smooth}
body{background:var(--page);color:var(--ink);font:14px/1.55 var(--font);-webkit-font-smoothing:antialiased}
.wrap{max-width:1360px;margin:0 auto;padding-left:max(16px,env(safe-area-inset-left,0px));padding-right:max(16px,env(safe-area-inset-right,0px))}
h1,h2,h3{margin:0;text-wrap:balance}
.num{font-variant-numeric:tabular-nums}
.top{background:var(--surface);border-bottom:1px solid var(--border);position:sticky;top:env(safe-area-inset-top,0px);z-index:5}
.embedded .top{position:static}
.top .wrap{display:flex;flex-wrap:wrap;gap:12px 24px;align-items:center;justify-content:space-between;padding-block:18px}
.crumb{font:600 11px/1.4 var(--mono);color:var(--accent);letter-spacing:.08em;text-transform:uppercase}
.top h1{font-size:24px;font-weight:600;letter-spacing:-.015em;margin-top:2px}
.meta{font-size:12.5px;color:var(--ink-2)}
.seg{display:inline-flex;background:var(--surface-2);border:1px solid var(--border);border-radius:9px;padding:3px;gap:2px;flex-wrap:wrap}
.seg button{font:inherit;font-size:13px;border:0;background:transparent;color:var(--ink-2);padding:6px 12px;border-radius:6px;cursor:pointer}
.seg button[aria-pressed="true"]{background:var(--surface);color:var(--ink);font-weight:600;box-shadow:var(--shadow);outline:1px solid var(--border)}
.seg button:focus-visible,select:focus-visible{outline:2px solid var(--accent);outline-offset:1px}
.filterlabel{font-size:12px;color:var(--ink-2);margin-right:8px}
main.wrap{padding-block:20px 48px;display:grid;gap:16px}
.card{background:var(--surface);border:1px solid var(--border);border-radius:10px;box-shadow:var(--shadow);min-width:0}
.card-h{display:flex;flex-wrap:wrap;gap:8px 16px;align-items:baseline;justify-content:space-between;padding:20px 22px 4px}
.card-h h2{font-size:16.5px;font-weight:600;letter-spacing:-.01em}
.card-h p{margin:4px 0 0;font-size:13px;color:var(--ink-2);max-width:78ch}
.card-b{padding:14px 22px 22px}
.grid2{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}
@media (max-width:980px){.grid2{grid-template-columns:minmax(0,1fr)}}
.verdict{display:grid;grid-template-columns:auto minmax(0,1fr);gap:16px;padding:22px 24px;align-items:start;background:linear-gradient(180deg,var(--accent-soft),var(--surface) 70%);border-color:color-mix(in oklab,var(--accent) 28%,var(--border))}
.verdict .badge{width:38px;height:38px;border-radius:50%;background:var(--accent);color:var(--accent-ink);display:grid;place-items:center;font-weight:700;font-size:17px}
.verdict h2{font-size:18px;font-weight:600;line-height:1.35;margin-bottom:6px;letter-spacing:-.01em}
.verdict ul{margin:6px 0 0;padding-left:18px;color:var(--ink-2)}
.verdict li{margin:3px 0}
.verdict b{color:var(--ink)}
.kpis{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:12px}
@media (max-width:1150px){.kpis{grid-template-columns:repeat(3,minmax(0,1fr))}}
@media (max-width:620px){.kpis{grid-template-columns:repeat(2,minmax(0,1fr))}}
.kpi{padding:14px 16px}
.kpi .lab{font-size:12px;color:var(--ink-2);font-weight:500}
.kpi .val{font-size:27px;font-weight:600;letter-spacing:-.02em;margin-top:2px;line-height:1.15;font-variant-numeric:tabular-nums}
.kpi .sub{font-size:12px;color:var(--ink-2);margin-top:2px}
.kpi .tool{font-size:17px;font-weight:700;margin-top:4px;line-height:1.2}
.tw{overflow-x:auto}
table{border-collapse:collapse;width:100%;font-size:13px}
th{font-size:11px;font-weight:600;color:var(--ink-3);text-align:left;padding:8px 10px;border-bottom:1px solid var(--axis);white-space:nowrap;letter-spacing:.04em;text-transform:uppercase}
td{padding:10px;border-bottom:1px solid var(--grid);vertical-align:middle}
tr:last-child td{border-bottom:0}
tbody tr:hover td{background:color-mix(in oklab,var(--accent-soft) 55%,transparent)}
td.r,th.r{text-align:right}
.rank{color:var(--ink-3);font-weight:600;width:28px}
.toolcell{display:flex;align-items:center;gap:8px;white-space:nowrap}
.toolcell b{font-weight:600}
.dot{width:9px;height:9px;border-radius:50%;flex:none}
.fam{font-size:11.5px;color:var(--ink-2)}
.bar{display:flex;align-items:center;gap:8px;min-width:170px}
.bar .track{flex:1;height:8px;background:var(--grid);border-radius:4px;overflow:hidden}
.bar .fill{height:100%;background:var(--accent);border-radius:0 4px 4px 0}
.bar .v{width:52px;text-align:right;font-weight:600}
.opens{display:flex;gap:4px}
.opens span{font-size:11px;padding:1px 6px;border-radius:4px;border:1px solid var(--border);color:var(--ink-2);white-space:nowrap}
.opens span.yes{color:var(--good-ink);border-color:color-mix(in oklab,var(--good) 45%,transparent)}
.opens span.no{text-decoration:line-through;opacity:.65}
.pill{display:inline-flex;align-items:center;gap:5px;font-size:11.5px;font-weight:600;padding:2px 8px;border-radius:999px;border:1px solid var(--border);white-space:nowrap}
.pill.ok::before{content:"✓";color:var(--good-ink)}
.pill.pend::before{content:"○";color:var(--ink-3)}
.pend-row td{color:var(--ink-2)}
code{font-family:var(--mono);font-size:12px;background:var(--surface-2);border:1px solid var(--border);border-radius:4px;padding:1px 5px}
.hm{display:grid;gap:3px;min-width:0}
.hm .h{font-size:11.5px;color:var(--ink-2);font-weight:600;padding:4px 2px;text-align:center;align-self:end}
.hm .rl{font-size:12.5px;display:flex;align-items:center;gap:7px;padding-right:8px;white-space:nowrap}
.cell{height:34px;border-radius:5px;display:grid;place-items:center;font-size:12px;font-weight:600;font-variant-numeric:tabular-nums;color:var(--ink);cursor:default}
.cell.hi{color:var(--cell-ink-hi)}
.cell.na{background:repeating-linear-gradient(135deg,var(--surface-2) 0 5px,var(--grid) 5px 6px);color:var(--ink-3);font-weight:500;font-size:11px}
.scale{display:flex;align-items:center;gap:8px;font-size:11.5px;color:var(--ink-2);margin-top:10px}
.scale .ramp{width:140px;height:8px;border-radius:4px;background:linear-gradient(90deg,var(--seq-lo),var(--seq-hi))}
.stack-row{display:grid;grid-template-columns:150px minmax(0,1fr) 54px;gap:10px;align-items:center;padding:5px 0}
.stack{display:flex;gap:2px;height:16px}
.stack i{display:block;height:100%}
.stack i:first-child{border-radius:4px 0 0 4px}
.stack i:last-child{border-radius:0 4px 4px 0}
.legend{display:flex;flex-wrap:wrap;gap:6px 16px;font-size:12px;color:var(--ink-2);margin-bottom:8px}
.legend span{display:inline-flex;align-items:center;gap:6px}
.sw{width:10px;height:10px;border-radius:3px;display:inline-block}
svg text{fill:var(--ink-2);font-size:11px;font-family:var(--font)}
svg .lbl{fill:var(--ink);font-size:11.5px;font-weight:600}
svg .gl{stroke:var(--grid);stroke-width:1}
svg .ax{stroke:var(--axis);stroke-width:1}
svg circle.pt{fill:var(--accent);stroke:var(--surface);stroke-width:2;cursor:default}
svg circle.pt.best{fill:var(--good)}
.insp-top{display:flex;flex-wrap:wrap;gap:10px 18px;align-items:center}
select{font:inherit;font-size:13px;padding:6px 10px;border-radius:8px;border:1px solid var(--border);background:var(--surface);color:var(--ink)}
.cm{border-collapse:separate;border-spacing:3px;width:auto}
.cm th{border:0;text-align:center;font-weight:600;padding:4px 8px}
.cm th.rowh{text-align:right}
.cm td{border:0;width:92px;height:46px;text-align:center;border-radius:6px;font-weight:700;font-size:14px}
.cm td.diag{outline:2px solid var(--good);outline-offset:-2px}
.cm td small{display:block;font-weight:500;font-size:11px;opacity:.85}
.note{font-size:12.5px;color:var(--ink-2)}
.pc{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;margin-top:10px}
.pc ul{margin:4px 0 0;padding-left:18px;font-size:13px}
.pc h3{font-size:12px;text-transform:uppercase;letter-spacing:.05em;color:var(--ink-2)}
.pc .pro li::marker{content:"+  ";color:var(--good-ink);font-weight:700}
.pc .con li::marker{content:"–  ";color:var(--crit);font-weight:700}
.err td{font-size:12.5px}
.err .gold{color:var(--good-ink);font-weight:600}
.err .read{color:var(--crit);font-weight:600;word-break:break-all}
.profiles{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px}
@media (max-width:1100px){.profiles{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media (max-width:680px){.profiles{grid-template-columns:minmax(0,1fr)}}
.prof{border:1px solid var(--border);border-radius:10px;padding:12px 14px;background:var(--surface);display:flex;flex-direction:column;gap:8px}
.prof.pending{background:var(--surface-2)}
.prof-h{display:flex;justify-content:space-between;gap:8px;align-items:start}
.prof-h b{font-size:14.5px}
.prof .facts{font-size:12px;color:var(--ink-2)}
.mini{display:grid;grid-template-columns:62px minmax(0,1fr) 46px;gap:6px;align-items:center;font-size:11.5px;color:var(--ink-2)}
.mini .track{height:6px;background:var(--grid);border-radius:3px;overflow:hidden}
.mini .fill{height:100%;background:var(--accent)}
.tags{display:flex;flex-wrap:wrap;gap:5px}
.tag{font-size:11px;padding:2px 7px;border-radius:999px;background:var(--accent-soft);color:var(--ink);border:1px solid var(--border)}
.tag.good::before{content:"★ ";color:var(--good-ink)}
.tag.bad::before{content:"! ";color:var(--crit);font-weight:700}
.prof ul{margin:0;padding-left:16px;font-size:12.5px}
.prof .pro li::marker{content:"+ ";color:var(--good-ink);font-weight:700}
.prof .con li::marker{content:"– ";color:var(--crit);font-weight:700}
.method ol{margin:0;padding-left:20px}
.method li{margin:6px 0;color:var(--ink-2)}
.method li b{color:var(--ink)}
footer{color:var(--ink-3);font-size:12px;text-align:center;padding:8px 0 24px}
#tip{position:fixed;z-index:50;pointer-events:none;background:var(--ink);color:var(--surface);font-size:12px;line-height:1.4;padding:7px 9px;border-radius:7px;max-width:300px;box-shadow:0 4px 14px rgba(0,0,0,.18)}
#tip b{font-weight:700}
@media (prefers-reduced-motion:no-preference){.fill{transition:width .35s ease}}
/* ---- evaluation evidence (shared by both dashboards) ---- */
.steps{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:10px;padding:14px 18px 18px;counter-reset:st}
@media (max-width:1050px){.steps{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media (max-width:560px){.steps{grid-template-columns:minmax(0,1fr)}}
.step{border:1px solid var(--border);border-radius:10px;padding:10px 12px;background:var(--surface-2);font-size:12.5px;color:var(--ink-2)}
.step b{display:block;color:var(--ink);font-size:13.5px;margin-bottom:3px}
.step b::before{counter-increment:st;content:counter(st);display:inline-grid;place-items:center;width:20px;height:20px;border-radius:50%;background:var(--accent);color:var(--accent-ink);font-size:11.5px;margin-right:7px}
.step a{color:var(--accent)}
.ev-ctl{display:flex;flex-wrap:wrap;gap:10px 18px;align-items:center;margin-bottom:12px}
.ev-ctl select{max-width:100%}
.ev3{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px}
@media (max-width:1050px){.ev3{grid-template-columns:minmax(0,1fr)}}
.ev3 h3,.evh{font-size:12px;text-transform:uppercase;letter-spacing:.05em;color:var(--ink-2);margin:0 0 6px}
.ev3 img{width:100%;border:1px solid var(--border);border-radius:6px;background:#fff;display:block}
.imgbox{max-height:520px;overflow:auto;border-radius:6px}
pre.box{margin:0;max-height:520px;overflow:auto;white-space:pre-wrap;word-break:break-word;font:12px/1.5 var(--mono);background:var(--surface-2);border:1px solid var(--border);border-radius:6px;padding:10px}
.calc{display:grid;gap:12px}
.calc .blk{border:1px solid var(--border);border-radius:10px;padding:10px 14px}
.calc .blk h4{margin:0 0 6px;font-size:13.5px}
.calc .ln{display:flex;justify-content:space-between;gap:12px;font-size:13px;padding:2px 0;border-bottom:1px dashed var(--grid)}
.calc .ln:last-child{border-bottom:0}
.calc .ln span:first-child{color:var(--ink-2)}
.calc .res{font-weight:700}
.calc .total{background:var(--accent-soft)}
.chips{display:flex;flex-wrap:wrap;gap:4px;margin-top:4px}
.chip{font:11.5px ui-monospace,Consolas,monospace;padding:1px 6px;border-radius:4px;border:1px solid var(--border);background:var(--surface-2)}
.chip.miss{border-color:color-mix(in oklab,var(--crit) 45%,transparent)}
.chip.extra{border-color:color-mix(in oklab,var(--warn) 60%,transparent)}
.mono{font-family:ui-monospace,Consolas,monospace;font-size:12px;word-break:break-word}
.okm{color:var(--good-ink);font-weight:700;white-space:nowrap}
.badm{color:var(--crit);font-weight:700;white-space:nowrap}
tr.sel td{background:var(--accent-soft)}
.work{counter-reset:wk;margin:0;padding:0;list-style:none;display:grid;gap:6px}
.work li{display:grid;grid-template-columns:26px minmax(0,1fr);gap:8px;font-size:13px}
.work li::before{counter-increment:wk;content:counter(wk);width:22px;height:22px;border-radius:50%;background:var(--surface-2);border:1px solid var(--border);display:grid;place-items:center;font-size:11.5px;font-weight:700}
.pager{display:flex;flex-wrap:wrap;gap:8px 14px;align-items:center;margin:0 0 10px}
.pager input{font:inherit;font-size:13px;padding:6px 10px;border-radius:8px;border:1px solid var(--border);background:var(--surface);color:var(--ink);min-width:200px}
.btn{font:inherit;font-size:13px;padding:6px 12px;border-radius:8px;border:1px solid var(--border);background:var(--surface);color:var(--ink);cursor:pointer}
.btn:hover{background:var(--surface-2)}
.pt td{padding:5px 6px;font-size:12px}
.pt td.sc{text-align:center;font-variant-numeric:tabular-nums;font-weight:600;border-radius:4px;min-width:54px}
.pt td.sc.hi{color:var(--cell-ink-hi)}
.pt th{font-size:11px;padding:6px}
.jump{color:var(--accent);cursor:pointer;font-weight:600;white-space:nowrap}
.cm2{border-collapse:separate;border-spacing:3px;width:auto}
.cm2 td,.cm2 th{border:0;text-align:center;padding:8px 12px;border-radius:6px}
.cm2 td{background:var(--surface-2);font-weight:700;font-size:15px;min-width:110px}
.cm2 td small{display:block;font-weight:500;font-size:11px;color:var(--ink-2)}
.cm2 td.key{outline:2px solid var(--accent);outline-offset:-2px}
"""

# Shared JavaScript helpers (tooltip, formatting) - also used by the ICAI dashboard
JS_COMMON = r"""
try { if (window.self !== window.top) document.documentElement.classList.add("embedded"); } catch(e) { document.documentElement.classList.add("embedded"); }
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const pct = (v,d=1) => v==null ? "–" : (v*100).toFixed(d)+"%";
const secs = v => v==null ? "–" : v<1 ? v.toFixed(2)+" s" : v<10 ? v.toFixed(1)+" s" : Math.round(v)+" s";
const FAMC = {A:"var(--f1)",B:"var(--f2)",C:"var(--f3)",D:"var(--f4)",E:"var(--f5)"};
const famDot = t => `<span class="dot" style="background:${FAMC[t.family]}" aria-hidden="true"></span>`;
const cellBg = v => `color-mix(in oklab, var(--seq-hi) ${Math.round(v*100)}%, var(--seq-lo))`;
const tip = document.getElementById("tip");
document.addEventListener("pointermove", e => {
  const el = e.target.closest("[data-tip]");
  if(!el){ tip.hidden = true; return; }
  tip.innerHTML = el.dataset.tip; tip.hidden = false;
  const r = tip.getBoundingClientRect();
  let x = e.clientX + 14, y = e.clientY + 14;
  if(x + r.width > innerWidth - 8) x = e.clientX - r.width - 14;
  if(y + r.height > innerHeight - 8) y = e.clientY - r.height - 14;
  tip.style.left = x + "px"; tip.style.top = y + "px";
});
document.addEventListener("pointerleave", () => tip.hidden = true);
/* Speed (log x) vs score (y) scatter with collision-avoiding labels. pts = [{name, x, y, tip}] */
function scatterSVG(pts, xLabel, yLabel){
  const W=560, H=330, m={l:52,r:18,t:14,b:44};
  if(!pts.length) return "<p class='note'>No timing data yet.</p>";
  const lo = Math.pow(10, Math.floor(Math.log10(Math.min(...pts.map(p=>p.x))))), hi = Math.pow(10, Math.ceil(Math.log10(Math.max(...pts.map(p=>p.x)))));
  const X = v => m.l + (Math.log10(v)-Math.log10(lo))/(Math.log10(hi)-Math.log10(lo)||1)*(W-m.l-m.r);
  const Y = v => H-m.b - v*(H-m.t-m.b);
  let s = `<svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="${esc(yLabel)} versus ${esc(xLabel)}">`;
  [0,.25,.5,.75,1].forEach(v=>{ s+=`<line class="gl" x1="${m.l}" x2="${W-m.r}" y1="${Y(v)}" y2="${Y(v)}"/><text x="${m.l-8}" y="${Y(v)+4}" text-anchor="end">${v*100}%</text>`; });
  for(let d=lo; d<=hi*1.0001; d*=10){ s+=`<line class="gl" x1="${X(d)}" x2="${X(d)}" y1="${m.t}" y2="${H-m.b}"/><text x="${X(d)}" y="${H-m.b+16}" text-anchor="middle">${+d.toPrecision(2)} s</text>`; }
  s += `<line class="ax" x1="${m.l}" x2="${W-m.r}" y1="${H-m.b}" y2="${H-m.b}"/>`;
  s += `<text x="${(W+m.l)/2}" y="${H-6}" text-anchor="middle">${esc(xLabel)}</text>`;
  s += `<text transform="translate(13 ${(H-m.b+m.t)/2}) rotate(-90)" text-anchor="middle">${esc(yLabel)}</text>`;
  const best = [...pts].sort((a,b)=>b.y-a.y || a.x-b.x)[0];
  const dots = pts.map(p=>({x:X(p.x), y:Y(p.y)})), boxes = [];
  const hit = b => boxes.some(o=>b.x1<o.x2 && b.x2>o.x1 && b.y1<o.y2 && b.y2>o.y1) ||
                   dots.some(d=>d.x>b.x1-7 && d.x<b.x2+7 && d.y>b.y1-7 && d.y<b.y2+7) || b.x1<m.l || b.x2>W-2 || b.y1<0 || b.y2>H-m.b;
  let circles = "", labels = "";
  [...pts].sort((a,b)=>b.y-a.y).forEach(p=>{
    const cx=X(p.x), cy=Y(p.y), w=p.name.length*6.6+4;
    circles += `<circle class="pt ${p===best?"best":""}" cx="${cx}" cy="${cy}" r="7" data-tip="${p.tip}"/>`;
    for(const [x1,y1,anchor] of [[cx+11,cy-6,"start"],[cx-11-w,cy-6,"end"],[cx-w/2,cy-24,"middle"],[cx-w/2,cy+12,"middle"],[cx+11,cy-20,"start"],[cx+11,cy+8,"start"],[cx-11-w,cy-20,"end"],[cx-11-w,cy+8,"end"]]){
      const b={x1, y1, x2:x1+w, y2:y1+13};
      if(hit(b)) continue;
      boxes.push(b);
      labels += `<text class="lbl" x="${anchor==="start"?x1:anchor==="end"?x1+w:x1+w/2}" y="${y1+10}" text-anchor="${anchor}">${esc(p.name)}</text>`;
      break;
    }
  });
  return s + circles + labels + `</svg>`;
}
"""

TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>Invoice Parsing Benchmark</title>
<style>__CSS__</style>
</head>
<body>
<header class="top">
  <div class="wrap">
    <div>
      <div class="crumb">S1 Parsing · Agentic Financial Statements</div>
      <h1>Invoice Parsing Benchmark</h1>
      <div class="meta" id="meta"></div>
    </div>
    <div><span class="filterlabel">Document type</span><div class="seg" role="group" aria-label="Document type filter" id="qseg"></div></div>
  </div>
</header>
<main class="wrap">
  <section class="card verdict" aria-label="Verdict"><div class="badge">✓</div><div id="verdict"></div></section>
  <section class="card"><div class="card-h"><div><h2>How we evaluated: five steps</h2><p>No number on this page is a guess. Each step is shown in full further down, so anyone can check it.</p></div></div><div class="steps" id="steps"></div></section>
  <section class="card" id="sec-metrics"><div class="card-h"><div><h2>Evaluation metrics used</h2><p id="metrics-sub"></p></div></div><div class="card-b tw" id="metrics"></div></section>
  <section class="kpis" id="kpis" aria-label="Key figures"></section>
  <section class="card"><div class="card-h"><div><h2>Leaderboard</h2><p id="lb-sub"></p></div></div><div class="card-b tw"><table id="lb"></table></div></section>
  <div class="grid2">
    <section class="card"><div class="card-h"><div><h2>Accuracy by document type</h2><p>Share of invoice fields read correctly. Hatched = the tool cannot open that kind of file.</p></div></div><div class="card-b tw"><div id="qhm"></div></div></section>
    <section class="card"><div class="card-h"><div><h2>Speed vs accuracy</h2><p>Top-left is best: accurate and fast. Speed axis is logarithmic (each step is 10× slower).</p></div></div><div class="card-b"><div id="scatter"></div></div></section>
  </div>
  <section class="card"><div class="card-h"><div><h2>Which fields each tool gets right</h2><p id="fh-sub"></p></div></div><div class="card-b tw"><div id="fhm"></div></div></section>
  <div class="grid2">
    <section class="card"><div class="card-h"><div><h2>What happened to every field</h2><p>Correct, wrong value, not found, or file type not supported.</p></div></div><div class="card-b" id="outcomes"></div></section>
    <section class="card"><div class="card-h"><div><h2>Inspect one tool</h2><p>Tax-type confusion matrix, pros and cons, and real mistakes.</p></div></div><div class="card-b" id="inspector"></div></section>
  </div>
  <section class="card" id="sec-ev"><div class="card-h"><div><h2>Evidence 1 · Worked example: how one invoice was scored</h2><p>Pick an invoice, a version and a tool. You see the invoice as the tool saw it, exactly what the tool returned, and each of the nine fields compared with the answer key. These are the invoices where the tools disagree most.</p></div></div><div class="card-b" id="ev"></div></section>
  <section class="card" id="sec-stat"><div class="card-h"><div><h2>Evidence 2 · Is the winner's lead real? (McNemar test)</h2><p id="stat-sub"></p></div></div><div class="card-b" id="stat"></div></section>
  <section class="card" id="sec-docs"><div class="card-h"><div><h2>Evidence 3 · Every document, every tool</h2><p id="docs-sub"></p></div></div><div class="card-b" id="docs"></div></section>
  <section class="card"><div class="card-h"><div><h2>Mistakes the tool made</h2><p id="err-sub"></p></div></div><div class="card-b tw" id="errors"></div></section>
  <section class="card"><div class="card-h"><div><h2>Tool profiles</h2><p>All tools in the study: what they are, where they run, strengths and weaknesses, and what the data showed.</p></div></div><div class="card-b"><div class="profiles" id="profiles"></div></div></section>
  <section class="card method"><div class="card-h"><div><h2>How this was measured</h2></div></div><div class="card-b" id="method"></div></section>
  <footer id="foot"></footer>
</main>
<div id="tip" hidden></div>
<script>
const D = __DATA__;
__JS__
const Q = ["all","digital","scanned","photo"];
const QL = {all:"All documents", digital:"Digital PDF", scanned:"Scanned PDF", photo:"Phone photo"};
const QS = {all:"All", digital:"Digital", scanned:"Scanned", photo:"Photo"};
const state = {q:"all", tool:null};
const T = k => D.tools[k];
const cat = Object.fromEntries(D.catalog.map(t=>[t.key,t]));
const B = (k,q) => T(k).by_quality[q];
const FULL = D.invoices*3;
const ran = D.catalog.filter(t => T(t.key)?.ran && B(t.key,"all").docs >= FULL);
const partial = D.catalog.filter(t => T(t.key)?.ran && B(t.key,"all").docs < FULL);
const pending = D.catalog.filter(t => !T(t.key)?.ran);
const acc = (k,q) => B(k,q).field_accuracy ?? 0;
const cantOpen = (k,q) => { const b=B(k,q); return b.docs>0 && (b.status.unsupported||0)===b.docs; };
const ranked = q => [...ran].sort((a,b)=>acc(b.key,q)-acc(a.key,q) || ((B(a.key,q).avg_seconds??1e9)-(B(b.key,q).avg_seconds??1e9)));
const runCmd = k => `<code>python scripts/invoice_parsing.py --tools ${esc(k)}</code>`;

function header(){
  document.getElementById("meta").textContent = `${D.business} · test set: ${D.invoices} invoices × 3 versions = ${FULL} documents · updated ${D.generated}`;
  document.getElementById("qseg").innerHTML = Q.map(q=>`<button type="button" data-q="${q}" aria-pressed="${q===state.q}">${QS[q]}</button>`).join("");
  document.getElementById("qseg").onclick = e => { const b=e.target.closest("button"); if(!b) return; state.q=b.dataset.q;
    document.querySelectorAll("#qseg button").forEach(x=>x.setAttribute("aria-pressed", x.dataset.q===state.q)); renderFiltered(); };
}
function verdict(){
  if(!ran.length){ document.getElementById("verdict").innerHTML="<h2>No tool has finished yet</h2><p class='note'>Run python scripts/invoice_parsing.py</p>"; return; }
  const best = ranked("all")[0], bs = ranked("scanned")[0], bp = ranked("photo")[0];
  const topDig = acc(ranked("digital")[0].key,"digital");
  const perfectDig = ran.filter(t=>acc(t.key,"digital")===topDig).sort((a,b)=>(B(a.key,"digital").avg_seconds??1e9)-(B(b.key,"digital").avg_seconds??1e9));
  const pdfOnly = ran.filter(t=>cantOpen(t.key,"photo"));
  const cmp = D.comparisons.all;
  let sig = "";
  if(cmp){ const p=cmp.p_value; sig = `${cat[cmp.best].name} vs runner-up ${cat[cmp.runner_up].name}: ${cat[cmp.best].name} was right on ${cmp.only_best} documents where the other failed, and the reverse happened ${cmp.only_runner_up} times (McNemar p ${p<0.001?"< 0.001":"= "+p.toFixed(3)}, ${p<0.05?"a statistically significant difference":"not a significant difference"}).`; }
  document.getElementById("verdict").innerHTML = `
    <h2>${esc(cat[best.key].name)} is the most accurate parser overall, reading ${pct(acc(best.key,"all"))} of invoice fields correctly across all document types.</h2>
    <ul>
      <li><b>Clean digital PDFs:</b> ${perfectDig.length} tool${perfectDig.length>1?"s":""} reach ${pct(topDig)}. The fastest is <b>${esc(cat[perfectDig[0].key].name)}</b> at ${secs(B(perfectDig[0].key,"digital").avg_seconds)} per document.</li>
      <li><b>Scanned PDFs:</b> best is <b>${esc(cat[bs.key].name)}</b> (${pct(acc(bs.key,"scanned"))}). <b>Phone photos:</b> best is <b>${esc(cat[bp.key].name)}</b> (${pct(acc(bp.key,"photo"))}).</li>
      <li><b>${pdfOnly.length} of ${ran.length}</b> tools tested cannot open phone photos at all, so a real automation needs a parser chosen by document type, or one that handles all three.</li>
      ${sig?`<li>${esc(sig)}</li>`:""}
    </ul>`;
}
function kpis(){
  const r = q => ran.length ? ranked(q)[0] : null;
  const tile = (lab, val, sub, tool) => `<div class="card kpi"><div class="lab">${lab}</div>${tool?`<div class="tool">${esc(tool)}</div>`:""}<div class="val num">${val}</div><div class="sub">${sub}</div></div>`;
  const all=r("all"), sc=r("scanned"), ph=r("photo");
  const fast = ran.filter(t=>acc(t.key,"digital")>=0.95).sort((a,b)=>(B(a.key,"digital").avg_seconds??1e9)-(B(b.key,"digital").avg_seconds??1e9))[0];
  document.getElementById("kpis").innerHTML = [
    tile("Tools benchmarked", `${ran.length}<span style="font-size:15px;color:var(--ink-2)"> / ${D.catalog.length}</span>`, `${partial.length} in progress · ${pending.filter(t=>t.excluded).length} excluded`),
    tile("Documents scored", FULL.toLocaleString(), `${D.invoices} invoices × 3 versions`),
    all ? tile("Best overall", pct(acc(all.key,"all")), "fields correct, all types", cat[all.key].name) : "",
    sc ? tile("Best on scans", pct(acc(sc.key,"scanned")), "fields correct", cat[sc.key].name) : "",
    ph ? tile("Best on photos", pct(acc(ph.key,"photo")), "fields correct", cat[ph.key].name) : "",
    fast ? tile("Fastest accurate", secs(B(fast.key,"digital").avg_seconds), `per digital PDF at ≥95% accuracy`, cat[fast.key].name) : "",
  ].join("");
}
function leaderboard(){
  const q = state.q;
  document.getElementById("lb-sub").textContent = `Ranked by fields read correctly · ${QL[q]}. Click a row to inspect that tool.`;
  const nameCell = t => `<td><div class="toolcell">${famDot(t)}<div><b>${esc(t.name)}</b><div class="fam">${esc(D.families[t.family])}</div></div></div></td>`;
  const rows = ranked(q).map((t,i)=>{ const b=B(t.key,q), o=b.outcomes;
    const opens = ["digital","scanned","photo"].map(x=>`<span class="${cantOpen(t.key,x)?"no":"yes"}" title="${QL[x]}">${QS[x]}</span>`).join("");
    return `<tr data-tool="${t.key}" style="cursor:pointer"><td class="rank num">${i+1}</td>${nameCell(t)}
      <td><div class="bar" data-tip="<b>${esc(t.name)}</b><br>${o.correct} of ${o.correct+o.wrong+o.missed+o.unsupported} fields correct"><div class="track"><div class="fill" style="width:${acc(t.key,q)*100}%"></div></div><span class="v num">${pct(acc(t.key,q))}</span></div></td>
      <td class="r num">${pct(b.full_correct_rate,0)}</td><td class="r num">${pct(b.amount_recall,0)}</td><td class="r num">${secs(b.avg_seconds)}</td>
      <td><div class="opens">${opens}</div></td><td>${esc(t.where)}</td></tr>`; }).join("");
  const part = partial.map(t=>`<tr class="pend-row"><td class="rank">…</td>${nameCell(t)}<td colspan="5"><span class="pill pend">In progress</span> &nbsp;${B(t.key,"all").docs} of ${FULL} documents so far.</td><td>${esc(t.where)}</td></tr>`).join("");
  const pend = pending.map(t=>`<tr class="pend-row"><td class="rank">–</td>${nameCell(t)}<td colspan="5">${t.excluded?`<span class="pill pend">Excluded</span> &nbsp;${esc(t.excluded.replace(/^Excluded: /,""))}`:`<span class="pill pend">Not run yet</span> &nbsp;${runCmd(t.key)}`}</td><td>${esc(t.where)}</td></tr>`).join("");
  document.getElementById("lb").innerHTML = `<thead><tr><th>#</th><th>Tool</th><th>Fields correct</th><th class="r">Fully correct invoices</th><th class="r">Amounts read</th><th class="r">Time / doc</th><th>Opens</th><th>Runs on</th></tr></thead><tbody>${rows}${part}${pend}</tbody>`;
  document.querySelectorAll("#lb tr[data-tool]").forEach(tr=>tr.onclick=()=>{ state.tool=tr.dataset.tool; inspector(); errors(); document.getElementById("inspector").scrollIntoView({behavior:"smooth",block:"center"}); });
}
function qualityHeatmap(){
  const cols = ["digital","scanned","photo","all"];
  let h = `<div class="hm" style="grid-template-columns:minmax(130px,auto) repeat(${cols.length},minmax(72px,1fr))"><div></div>${cols.map(c=>`<div class="h">${QS[c]}</div>`).join("")}`;
  ranked("all").forEach(t=>{
    h += `<div class="rl">${famDot(t)}${esc(t.name)}</div>`;
    cols.forEach(c=>{
      if(c!=="all" && cantOpen(t.key,c)){ h += `<div class="cell na" data-tip="<b>${esc(t.name)}</b> cannot open ${QL[c].toLowerCase()} files">can't open</div>`; return; }
      const v = acc(t.key,c), b = B(t.key,c);
      h += `<div class="cell ${v>0.55?"hi":""}" style="background:${cellBg(v)}" data-tip="<b>${esc(t.name)} · ${QL[c]}</b><br>${pct(v)} of fields correct<br>${b.docs_full_correct}/${b.docs} invoices fully correct<br>${secs(b.avg_seconds)} per document">${pct(v,0)}</div>`;
    });
  });
  document.getElementById("qhm").innerHTML = h + `</div><div class="scale"><span>0%</span><span class="ramp"></span><span>100% fields correct</span></div>`;
}
function fieldHeatmap(){
  const q = state.q, F = D.fields;
  document.getElementById("fh-sub").textContent = `${QL[q]}. Dark cell = this tool reads this field reliably. Read across a row to find a tool's weak spots.`;
  let h = `<div class="hm" style="grid-template-columns:minmax(130px,auto) repeat(${F.length},minmax(64px,1fr))"><div></div>${F.map(f=>`<div class="h">${esc(D.field_labels[f])}</div>`).join("")}`;
  ranked(q).forEach(t=>{
    h += `<div class="rl">${famDot(t)}${esc(t.name)}</div>`;
    F.forEach(f=>{
      const s = B(t.key,q).fields[f], n = s.correct+s.wrong+s.missed+s.unsupported;
      if(q!=="all" && cantOpen(t.key,q)){ h += `<div class="cell na" data-tip="<b>${esc(t.name)}</b> cannot open ${QL[q].toLowerCase()} files">–</div>`; return; }
      const v = n ? s.correct/n : 0;
      h += `<div class="cell ${v>0.55?"hi":""}" style="background:${cellBg(v)}" data-tip="<b>${esc(t.name)} · ${esc(D.field_labels[f])}</b><br>Correct: ${s.correct}<br>Wrong value: ${s.wrong}<br>Not found: ${s.missed}${s.unsupported?`<br>Can't open file: ${s.unsupported}`:""}">${pct(v,0)}</div>`;
    });
  });
  document.getElementById("fhm").innerHTML = h + `</div><div class="scale"><span>0%</span><span class="ramp"></span><span>100% correct</span></div>`;
}
function scatter(){
  const q = state.q;
  const pts = ran.filter(t=>B(t.key,q).avg_seconds!=null && !(q!=="all" && cantOpen(t.key,q)))
    .map(t=>({name:t.name, x:B(t.key,q).avg_seconds, y:acc(t.key,q), tip:`<b>${esc(t.name)}</b><br>${pct(acc(t.key,q))} fields correct<br>${secs(B(t.key,q).avg_seconds)} per document`}));
  document.getElementById("scatter").innerHTML = scatterSVG(pts, "Seconds per document (log scale) → slower", "Fields correct");
}
function outcomes(){
  const q = state.q;
  const keys = [["correct","var(--good)","Correct"],["wrong","var(--crit)","Wrong value"],["missed","var(--warn)","Not found"],["unsupported","var(--na)","Can't open file"]];
  let h = `<div class="legend">${keys.map(k=>`<span><i class="sw" style="background:${k[1]}"></i>${k[2]}</span>`).join("")}</div>`;
  ranked(q).forEach(t=>{
    const o = B(t.key,q).outcomes, n = o.correct+o.wrong+o.missed+o.unsupported || 1;
    h += `<div class="stack-row"><div class="toolcell">${famDot(t)}${esc(t.name)}</div><div class="stack">${
      keys.filter(k=>o[k[0]]>0).map(k=>`<i style="width:${o[k[0]]/n*100}%;background:${k[1]}" data-tip="<b>${esc(t.name)}</b><br>${k[2]}: ${o[k[0]]} fields (${pct(o[k[0]]/n)})"></i>`).join("")
    }</div><div class="num" style="text-align:right;font-weight:600">${pct(o.correct/n,0)}</div></div>`;
  });
  document.getElementById("outcomes").innerHTML = h;
}
function inspector(){
  if(!ran.length){ document.getElementById("inspector").innerHTML="<p class='note'>No results yet.</p>"; return; }
  if(!state.tool || !ran.some(t=>t.key===state.tool)) state.tool = ranked("all")[0].key;
  const t = cat[state.tool], q = state.q, cm = B(t.key,q).confusion;
  const opts = ran.map(x=>`<option value="${x.key}" ${x.key===t.key?"selected":""}>${esc(x.name)}</option>`).join("");
  let rows = "";
  D.regimes_actual.forEach(a=>{
    const tot = D.regimes_pred.reduce((s,p)=>s+cm[a][p],0) || 1;
    rows += `<tr><th class="rowh">${a}</th>` + D.regimes_pred.map(p=>{ const v=cm[a][p], sh=v/tot;
      return `<td class="${a===p?"diag":""}" style="background:${cellBg(sh)};color:${sh>0.55?"var(--cell-ink-hi)":"var(--ink)"}" data-tip="Truth: <b>${a}</b><br>Tool saw: <b>${p}</b><br>${v} documents (${pct(sh)} of this row)">${v}<small>${pct(sh,0)}</small></td>`; }).join("") + `</tr>`;
  });
  const right = D.regimes_actual.reduce((s,a)=>s+cm[a][a],0), all = D.regimes_actual.reduce((s,a)=>s+D.regimes_pred.reduce((x,p)=>x+cm[a][p],0),0);
  document.getElementById("inspector").innerHTML = `
    <div class="insp-top"><label class="note" for="toolsel">Tool</label><select id="toolsel">${opts}</select>
      <span class="note">${esc(D.families[t.family])} · ${esc(t.licence)} · ${esc(t.where)}</span></div>
    <h3 style="font-size:13px;margin:14px 0 2px">Tax-type confusion matrix · ${QL[q]}</h3>
    <p class="note" style="margin:0 0 6px">Rows are the truth from the answer key; columns are what the tool's text showed. Green-outlined cells are correct: ${right} of ${all} (${pct(right/(all||1))}).</p>
    <div class="tw"><table class="cm"><thead><tr><th></th>${D.regimes_pred.map(p=>`<th>${p}</th>`).join("")}</tr></thead><tbody>${rows}</tbody></table></div>
    <div class="pc"><div class="pro"><h3>Pros</h3><ul>${t.pros.map(p=>`<li>${esc(p)}</li>`).join("")}</ul></div>
    <div class="con"><h3>Cons</h3><ul>${t.cons.map(p=>`<li>${esc(p)}</li>`).join("")}</ul></div></div>`;
  document.getElementById("toolsel").onchange = e => { state.tool = e.target.value; inspector(); errors(); };
}
function errors(){
  if(!state.tool) return;
  const t = cat[state.tool], q = state.q;
  const ex = T(t.key).examples.filter(e=>q==="all"||e.quality===q).slice(0,14);
  document.getElementById("err-sub").textContent = `${t.name} · ${QL[q]} · fields where the tool found a value but it was wrong (first ${ex.length} shown).`;
  document.getElementById("errors").innerHTML = ex.length ? `<table class="err"><thead><tr><th>Invoice</th><th>Version</th><th>Field</th><th>Correct value</th><th>Tool read</th></tr></thead><tbody>${
    ex.map(e=>`<tr><td class="num">${esc(e.doc)}</td><td>${QS[e.quality]}</td><td>${esc(e.field)}</td><td class="gold num">${esc(e.gold)}</td><td class="read num">${esc(e.read)}</td></tr>`).join("")}</tbody></table>`
    : `<p class="note">No wrong values recorded for ${esc(t.name)} here. Its misses (if any) are fields it did not find at all.</p>`;
}
function profiles(){
  const bestOf = {}; ["digital","scanned","photo","all"].forEach(q=>{ if(ran.length && acc(ranked(q)[0].key,q)>0) bestOf[q]=ranked(q)[0].key; });
  const fastest = [...ran].filter(t=>B(t.key,"all").avg_seconds!=null).sort((a,b)=>B(a.key,"all").avg_seconds-B(b.key,"all").avg_seconds)[0]?.key;
  document.getElementById("profiles").innerHTML = D.catalog.map(t=>{
    const done = ran.includes(t), running = partial.includes(t), tags = [];
    if(done){
      Object.entries(bestOf).forEach(([q,k])=>{ if(k===t.key) tags.push(`<span class="tag good">Best: ${QL[q]}</span>`); });
      if(t.key===fastest) tags.push(`<span class="tag good">Fastest</span>`);
      if(acc(t.key,"digital")===1) tags.push(`<span class="tag good">Perfect on digital</span>`);
      ["scanned","photo"].forEach(q=>{ if(cantOpen(t.key,q)) tags.push(`<span class="tag bad">Can't open ${QS[q].toLowerCase()}s</span>`); else if(acc(t.key,q)<0.05) tags.push(`<span class="tag bad">Reads ~nothing from ${QS[q].toLowerCase()}s</span>`); });
    }
    const minis = done ? ["digital","scanned","photo"].map(q=>`<div class="mini"><span>${QS[q]}</span><div class="track"><div class="fill" style="width:${cantOpen(t.key,q)?0:acc(t.key,q)*100}%"></div></div><span class="num" style="text-align:right">${cantOpen(t.key,q)?"n/a":pct(acc(t.key,q),0)}</span></div>`).join("") : "";
    return `<article class="prof ${done?"":"pending"}">
      <div class="prof-h"><div class="toolcell">${famDot(t)}<b>${esc(t.name)}</b></div><span class="pill ${done?"ok":"pend"}">${done?"Tested":running?`In progress ${B(t.key,"all").docs}/${FULL}`:t.excluded?"Excluded":"Not run yet"}</span></div>
      <div class="facts">${esc(D.families[t.family])} · ${esc(t.licence)} · ${esc(t.where)} · suggested by ${esc(t.suggested_by)}</div>
      ${minis}${tags.length?`<div class="tags">${tags.join("")}</div>`:""}
      <ul class="pro">${t.pros.map(p=>`<li>${esc(p)}</li>`).join("")}</ul>
      <ul class="con">${t.cons.map(p=>`<li>${esc(p)}</li>`).join("")}</ul>
      ${t.excluded?`<div class="note">${esc(t.excluded)}</div>`:!done&&!running?`<div class="note">Run: ${runCmd(t.key)}</div>`:""}
    </article>`; }).join("");
}
function method(){
  const cmpLine = q => { const c = D.comparisons[q]; if(!c) return "";
    const p = c.p_value; return `<li><b>${QL[q]}:</b> ${esc(cat[c.best].name)} vs ${esc(cat[c.runner_up].name)}. ${c.only_best} documents right only for the leader, ${c.only_runner_up} right only for the runner-up; McNemar p ${p<0.001?"< 0.001":"= "+p.toFixed(3)} (${p<0.05?"significant":"not significant"} at 5%).</li>`; };
  document.getElementById("method").innerHTML = `<ol>
    <li><b>Same documents for every tool.</b> ${D.invoices} test-set invoices from a synthetic business, each in three versions: a clean digital PDF, a scanned copy (tilted, grainy) and a phone photo (shadow, blur, background).</li>
    <li><b>Answer key.</b> The invoices were generated from known transactions, so the correct value of every field is known exactly.</li>
    <li><b>Nine fields scored:</b> ${D.fields.map(f=>esc(D.field_labels[f])).join(", ")}. Fields that do not exist on an invoice are skipped (e.g. IGST on a within-state sale).</li>
    <li><b>Fair extraction.</b> Every tool's text passes through the same field extractor, so score differences come from reading quality.</li>
    <li><b>Strict matching.</b> Amounts must match to the paisa; GSTINs and invoice numbers character for character.</li>
    <li><b>"Amounts read"</b> is the share of all amounts printed on the invoice that appear anywhere in the tool's output. It measures raw reading, independent of the extractor.</li>
    <li><b>Significance (best vs runner-up, paired McNemar test on fully-correct documents):</b><ul style="margin-top:4px">${["all","digital","scanned","photo"].map(cmpLine).join("")}</ul></li>
    <li><b>Speed</b> is wall-clock time on this laptop (Intel Core 5, 16 GB RAM, no graphics card), measured in a separate speed test: each tool alone, nothing else running, 10 invoices × 3 versions, after a warm-up document so model loading is not counted.</li>
    <li><b>Evidence files</b> (to check or re-use in the paper): answer key <code>data/synthetic/sri_lakshmi_electricals/answer_key/</code>, each tool's output <code>results/parsing/&lt;tool&gt;/&lt;version&gt;/</code>, every document's result <code>results/parsing/per_document.csv</code>, all totals <code>results/parsing/scores.json</code>. Re-run everything with <code>python scripts/invoice_parsing.py</code>.</li>
  </ol>`;
  document.getElementById("foot").textContent = `Generated by scripts/invoice_parsing.py · ${D.generated}`;
}
// ---------------- evaluation evidence ----------------
const EV = D.evidence || [], DL = D.doc_list || [], DS = D.doc_scores || {};
const nc = t => `<td><div class="toolcell">${famDot(t)}<div><b>${esc(t.name)}</b><div class="fam">${esc(D.families[t.family])}</div></div></div></td>`;
const RES = {correct:["okm","✓ correct"], wrong:["badm","✗ wrong value"], missed:["badm","✗ not found"], unsupported:["note","can't open file"], skip:["note","not on this invoice"]};
const pv = p => p==null ? "–" : p<0.001 ? `< 0.001 <span class="note">(${p.toExponential(1)})</span>` : p.toFixed(3);
const ev = {doc:0, q:"scanned", tool:null};

function steps(){
  const c = D.comparisons.all, best = c ? esc(cat[c.best].name) : "the best tool";
  const S5 = [
    ["Invoices with known answers", `${D.invoices} test invoices generated from known transactions, so every correct value is known exactly (the answer key).`, "sec-ev"],
    ["Three versions of each", `Clean digital PDF, scanned copy (tilted, grainy) and phone photo (shadow, blur): ${FULL} documents.`, "sec-docs"],
    ["Run each tool", `${ran.length} tools, one at a time, on the same documents. Every output is saved as a text file.`, "sec-ev"],
    ["Same reader, exact match", `One field reader for every tool picks out the nine fields; each must match the answer key exactly (amounts to the paisa).`, "sec-ev"],
    ["Test the lead", `McNemar test: is ${best} right on more invoices than the others by more than luck?`, "sec-stat"]];
  document.getElementById("steps").innerHTML = S5.map(([h,t,a])=>`<div class="step"><b>${h}</b>${t} <a href="#${a}">See evidence ↓</a></div>`).join("");
}

function metricsCard(){
  const q = state.q;
  document.getElementById("metrics-sub").textContent = `Every tool was judged on the same metrics, on the same ${q==="all"?FULL:D.invoices} documents (${QL[q]}). Primary metrics decide the ranking; supporting metrics explain it; the statistical test checks the ranking is not luck. Higher is better for every score except time.`;
  if(!ran.length){ document.getElementById("metrics").innerHTML = ""; return; }
  const b = ranked(q)[0].key, s = B(b,q), bn = esc(cat[b].name), cm = s.confusion, c = (D.pairwise||{})[q];
  const right = D.regimes_actual.reduce((x,a)=>x+cm[a][a],0), all = D.regimes_actual.reduce((x,a)=>x+D.regimes_pred.reduce((y,p)=>y+cm[a][p],0),0);
  const o = s.outcomes, n = o.correct+o.wrong+o.missed+o.unsupported || 1;
  const maxP = c ? Math.max(...c.rows.map(r=>r.p_value)) : null;
  const M = [
    ["Primary", "<b>Field accuracy</b> <span class='note'>(exact match)</span>", "Share of invoice fields read exactly right. Ranks the tools.",
      `Fields read exactly right ÷ fields checked<br><span class='note'>9 fields: ${D.fields.map(f=>esc(D.field_labels[f])).join(", ")}; fields not on an invoice are skipped</span>`,
      "An accountant needs every value exactly right; \"almost right\" amounts are wrong entries.", `<b>${pct(s.field_accuracy)}</b>`],
    ["Primary", "Fully correct invoices <span class='note'>(document accuracy)</span>", "Share of invoices where ALL fields are right, so it could be posted with no human fix.",
      "Invoices with every field correct ÷ invoices", "This is what saves work in practice; the McNemar test uses it.", `${pct(s.full_correct_rate)} <span class='note'>(${s.docs_full_correct}/${s.docs})</span>`],
    ["Supporting", "Field-by-field accuracy", "Which fields each tool gets right (e.g. GSTIN vs totals).",
      "Correct ÷ checked, for each of the 9 fields separately", "Shows a tool's weak spots.", "see field heatmap"],
    ["Supporting", "Outcome breakdown", "What went wrong when a field was not right.",
      "Each field is one of: correct · wrong value · not found · file type not supported", "A wrong value is worse than a missing one: it slips through unnoticed.", `${pct(o.wrong/n)} wrong · ${pct(o.missed/n)} not found`],
    ["Supporting", "Amounts read <span class='note'>(amount recall)</span>", "Raw reading quality, separate from the field reader.",
      "Amounts printed on the invoice that appear anywhere in the tool's output ÷ all amounts printed", "Tells whether a mistake came from reading the page or from finding the field.", pct(s.amount_recall)],
    ["Supporting", "Tax-type confusion matrix", "Did the tool see the right GST type: CGST + SGST (same state) or IGST (other state)?",
      "Table of true tax type vs the tax type in the tool's output; accuracy = diagonal ÷ total", "Getting the tax type wrong posts tax to the wrong ledger.", `${pct(right/(all||1))} <span class='note'>(${right}/${all})</span>`],
    ["Supporting", "Speed", "How long the tool takes per document on this laptop.",
      "Seconds per document, separate speed test: tool alone, 10 invoices × 3 versions, after a warm-up", "A real business has thousands of invoices.", secs(s.avg_seconds)+" / doc"],
    ["Statistical test", "McNemar exact test", "Is the winner right on more invoices than each other tool by more than luck?",
      "Paired test on fully-correct (yes/no) per document; uses only documents where the two tools disagree; p < 0.05 = real difference",
      "The standard test for paired right/wrong results on the same items.", c ? `largest p ${maxP<0.001?"< 0.001":"= "+maxP.toFixed(3)} (vs ${c.rows.length} tools)` : "–"]];
  document.getElementById("metrics").innerHTML = `<table><thead><tr><th>Role</th><th>Metric</th><th>What it measures</th><th>How it is calculated</th><th>Why we use it</th><th class="r">${bn}'s result · ${QS[q]}</th></tr></thead><tbody>${
    M.map(m=>`<tr><td><span class="pill ${m[0]==="Primary"?"ok":"pend"}">${m[0]}</span></td><td><b>${m[1]}</b></td><td>${m[2]}</td><td class="note">${m[3]}</td><td class="note">${m[4]}</td><td class="r num">${m[5]}</td></tr>`).join("")}</tbody></table>`;
}

function evaluation(){
  const el = document.getElementById("ev");
  if(!EV.length){ el.innerHTML = `<p class="note">Appears when the tools have finished.</p>`; return; }
  const e = EV[ev.doc], V = e.versions[ev.q], keys = ranked(ev.q).map(t=>t.key).filter(k=>V.tools[k]);
  if(!ev.tool || !V.tools[ev.tool]) ev.tool = keys[0];
  const r = V.tools[ev.tool], tn = esc(cat[ev.tool].name);
  const docOpts = EV.map((x,i)=>`<option value="${i}" ${i===ev.doc?"selected":""}>${esc(x.doc)} · ${esc(x.regime)}</option>`).join("");
  const qOpts = ["digital","scanned","photo"].map(q=>`<option value="${q}" ${q===ev.q?"selected":""}>${QL[q]}</option>`).join("");
  const toolOpts = keys.map(k=>`<option value="${k}" ${k===ev.tool?"selected":""}>${esc(cat[k].name)} · ${V.tools[k].status==="unsupported"?"can't open":`${V.tools[k].correct}/${V.tools[k].n}`}</option>`).join("");
  const frows = e.key.map((k,i)=>{ const f = r.fields[i], [cls,lab] = RES[f.res];
    return `<tr><td><b>${esc(k.label)}</b></td><td class="mono">${k.applies?esc(k.gold):"<span class='note'>–</span>"}</td><td class="mono">${esc(f.read)||"<span class='note'>–</span>"}</td><td class="mono">${esc(f.line)||"<span class='note'>–</span>"}</td><td class="${cls}">${lab}</td></tr>`; }).join("");
  const cmp = keys.map(k=>{ const s = V.tools[k];
    return `<tr data-k="${k}" class="${k===ev.tool?"sel":""}" style="cursor:pointer">${nc(cat[k])}<td class="r num">${s.status==="unsupported"?"<span class='note'>can't open</span>":`${s.correct} / ${s.n}`}</td><td>${s.full?`<span class="okm">✓ yes</span>`:`<span class="badm">✗ no</span>`}</td></tr>`; }).join("");
  el.innerHTML = `
    <div class="ev-ctl"><label class="note">Invoice <select id="evd">${docOpts}</select></label><label class="note">Version <select id="evq">${qOpts}</select></label><label class="note">Tool <select id="evt">${toolOpts}</select></label></div>
    <div class="grid2">
      <div><h3 class="evh">Step 1 · The ${QL[ev.q].toLowerCase()} the tool was given</h3><div class="imgbox"><img src="${V.img}" alt="Invoice ${esc(e.doc)}, ${QL[ev.q]}" style="width:100%;border:1px solid var(--border);border-radius:6px;display:block"></div></div>
      <div><h3 class="evh">Step 2 · What ${tn} returned</h3><pre class="box">${r.status==="unsupported"?`(${tn} cannot open ${QL[ev.q].toLowerCase()} files)`:esc(r.text)||"(nothing)"}${r.cut?"\n… (cut here for display)":""}</pre></div>
    </div>
    <h3 class="evh" style="margin-top:18px">Step 3 · Each field compared with the answer key</h3>
    <div class="tw"><table><thead><tr><th>Field</th><th>Answer key (correct value)</th><th>${tn} read</th><th>Line in ${tn}'s output where it was found</th><th>Result</th></tr></thead><tbody>${frows}</tbody></table></div>
    <div class="grid2" style="margin-top:14px">
      <div class="calc"><div class="blk total"><h4>Step 4 · Score for ${tn} on this document</h4>
        <div class="ln"><span>Fields that exist on this invoice</span><span class="num">${r.n}</span></div>
        <div class="ln"><span>Fields read exactly right</span><span class="num">${r.correct}</span></div>
        <div class="ln"><span>Fields correct = ${r.correct} ÷ ${r.n}</span><span class="num res">${pct(r.n?r.correct/r.n:0)}</span></div>
        <div class="ln"><span>Fully correct invoice? <span class="note">(all fields right; this is what the McNemar test uses)</span></span><span class="res">${r.full?"Yes":"No"}</span></div></div>
        <p class="note">Fields that do not exist on an invoice are skipped: an invoice within the state has CGST + SGST but no IGST, and the reverse for an invoice to another state.</p></div>
      <div><h3 class="evh">All tools on this same document <span class="note" style="text-transform:none;letter-spacing:0">(click to switch)</span></h3>
        <div class="tw"><table id="evcmp"><thead><tr><th>Tool</th><th class="r">Fields correct</th><th>Fully correct</th></tr></thead><tbody>${cmp}</tbody></table></div></div>
    </div>`;
  document.getElementById("evd").onchange = x => { ev.doc = +x.target.value; evaluation(); };
  document.getElementById("evq").onchange = x => { ev.q = x.target.value; evaluation(); };
  document.getElementById("evt").onchange = x => { ev.tool = x.target.value; evaluation(); };
  document.querySelectorAll("#evcmp tr[data-k]").forEach(tr=>tr.onclick=()=>{ ev.tool = tr.dataset.k; evaluation(); });
}

function stats(){
  const el = document.getElementById("stat"), P = (D.pairwise||{})[state.q];
  document.getElementById("stat-sub").textContent = `${QL[state.q]}. The winner is compared with every other tool on the same documents. The test asks: could a gap this big happen by luck?`;
  if(!P){ el.innerHTML = `<p class="note">Needs at least two finished tools.</p>`; return; }
  const B0 = esc(cat[P.best].name), c = P.rows[0], R = esc(cat[c.other].name), n = c.only_best + c.only_other;
  const rows = P.rows.map(p=>`<tr>${nc(cat[p.other])}<td class="r num">${p.docs}</td><td class="r num">${p.both_right}</td><td class="r num">${p.only_best}</td><td class="r num">${p.only_other}</td><td class="r num">${p.both_wrong}</td><td class="r num">${pv(p.p_value)}</td>
    <td>${p.only_best+p.only_other===0?`<span class="note">never disagree</span>`:p.p_value<0.05?(p.only_best>p.only_other?`<span class="okm">✓ ${B0} really better</span>`:`<span class="badm">${esc(cat[p.other].name)} better</span>`):`<span class="note">no real difference</span>`}</td></tr>`).join("");
  el.innerHTML = `<div class="grid2">
    <div><h3 class="evh">The working, step by step: ${B0} vs runner-up ${R}</h3><ol class="work">
      <li><span>Each of the <b>${c.docs}</b> documents is marked <b>right</b> (all fields correct) or <b>wrong</b> for both tools.</span></li>
      <li><span>Count the four combinations (table on the right).</span></li>
      <li><span>Documents where both are right (<b>${c.both_right}</b>) or both are wrong (<b>${c.both_wrong}</b>) say nothing about which tool is better, so they are set aside.</span></li>
      <li><span>That leaves the <b>${n}</b> documents where they disagree: ${B0} right only on <b>${c.only_best}</b>, ${R} right only on <b>${c.only_other}</b>.</span></li>
      <li><span>If the tools were equally good, each disagreement would be a coin toss, about <b>${(n/2).toFixed(1)}</b> each.</span></li>
      <li><span>p = the chance of a split at least as uneven as ${c.only_best} vs ${c.only_other} from fair coin tosses = <b>${pv(c.p_value)}</b>. ${n===0?"They never disagree, so there is nothing to test.":c.p_value<0.05?"Below 0.05, so the difference is real, not luck.":"Not below 0.05, so the difference could be luck."}</span></li>
    </ol></div>
    <div><h3 class="evh">The four combinations</h3>
      <div class="tw"><table class="cm2"><thead><tr><th></th><th>${R} right</th><th>${R} wrong</th></tr></thead><tbody>
        <tr><th style="text-align:right">${B0} right</th><td>${c.both_right}<small>both right</small></td><td class="key">${c.only_best}<small>only ${B0}</small></td></tr>
        <tr><th style="text-align:right">${B0} wrong</th><td class="key">${c.only_other}<small>only ${R}</small></td><td>${c.both_wrong}<small>both wrong</small></td></tr></tbody></table></div>
      <p class="note">Only the two outlined cells are used by the test. Why McNemar: the result is right/wrong per document, and the same documents are used for both tools, which is what McNemar's test is designed for.</p></div></div>
    <h3 class="evh" style="margin-top:16px">${B0} against every other tool · ${QL[state.q]}</h3>
    <div class="tw"><table><thead><tr><th>Compared with</th><th class="r">Documents</th><th class="r">Both right</th><th class="r">Only ${B0}</th><th class="r">Only other</th><th class="r">Both wrong</th><th class="r">p</th><th>Verdict</th></tr></thead><tbody>${rows}</tbody></table></div>`;
}

const dg = {q:"", sort:"doc", at:0, size:40};
function docsTable(){
  const el = document.getElementById("docs");
  document.getElementById("docs-sub").textContent = `${QL[state.q]}. Fields correct out of fields on the invoice, for every document and every tool: the raw results behind every average. Search, sort, or download as CSV.`;
  if(!DL.length || !ran.length){ el.innerHTML = `<p class="note">Appears when the tools have finished.</p>`; return; }
  const tl = ranked("all"), best = ranked(state.q)[0].key;
  let idx = DL.map((d,i)=>i).filter(i => (state.q==="all" || DL[i].q===state.q) && (!dg.q || `${DL[i].doc} ${DL[i].q}`.toLowerCase().includes(dg.q.toLowerCase())));
  const share = (k,i) => { const s = DS[k]?.[i]; return !s || s[3]==="unsupported" ? null : s[0]/s[1]; };
  const spr = i => { const v = tl.map(t=>share(t.key,i)).filter(x=>x!=null); return v.length ? Math.max(...v)-Math.min(...v) : 0; };
  if(dg.sort==="spread") idx.sort((a,b)=>spr(b)-spr(a));
  if(dg.sort==="best") idx.sort((a,b)=>(share(best,a)??1)-(share(best,b)??1));
  const pages = Math.max(1, Math.ceil(idx.length/dg.size)); dg.at = Math.min(dg.at, pages-1);
  const evIdx = Object.fromEntries(EV.map((e,i)=>[e.doc,i]));
  const body = idx.slice(dg.at*dg.size, (dg.at+1)*dg.size).map(i=>{ const d = DL[i];
    return `<tr><td class="num">${esc(d.doc)}${evIdx[d.doc]!=null?` <span class="jump" data-ev="${evIdx[d.doc]}" data-q="${d.q}" title="Open the worked example">▶ working</span>`:""}</td><td>${QS[d.q]}</td>${
      tl.map(t=>{ const s = DS[t.key]?.[i]; if(!s) return `<td class="sc">–</td>`;
        if(s[3]==="unsupported") return `<td class="sc" style="background:repeating-linear-gradient(135deg,var(--surface-2) 0 5px,var(--grid) 5px 6px);color:var(--ink-3)" data-tip="<b>${esc(t.name)}</b> cannot open ${QL[d.q].toLowerCase()} files">n/a</td>`;
        const v = s[0]/s[1];
        return `<td class="sc ${v>0.55?"hi":""}" style="background:${cellBg(v)}" data-tip="<b>${esc(t.name)} · ${esc(d.doc)} · ${QS[d.q]}</b><br>${s[0]} of ${s[1]} fields correct<br>${s[2]?"Fully correct ✓":"Not fully correct"}">${s[0]}/${s[1]}${s[2]?" ✓":""}</td>`; }).join("")}</tr>`; }).join("");
  el.innerHTML = `<div class="pager"><input id="dgq" type="search" placeholder="Search invoice number" value="${esc(dg.q)}" aria-label="Search documents">
      <label class="note">Sort <select id="dgs"><option value="doc">Invoice order</option><option value="spread">Tools disagree most</option><option value="best">${esc(cat[best].name)}'s worst first</option></select></label>
      <button class="btn" id="dgprev" ${dg.at?"":"disabled"}>‹ Prev</button><span class="note num">${idx.length?dg.at+1:0} of ${pages} · ${idx.length} documents</span><button class="btn" id="dgnext" ${dg.at<pages-1?"":"disabled"}>Next ›</button>
      <button class="btn" id="dgcsv">⬇ Download all results (CSV)</button></div>
    <div class="tw"><table class="pt"><thead><tr><th>Invoice</th><th>Version</th>${tl.map(t=>`<th style="text-align:center">${esc(t.name)}</th>`).join("")}</tr></thead><tbody>${body}</tbody></table></div>
    <div class="scale"><span>0%</span><span class="ramp"></span><span>100% fields correct</span><span class="note">· ✓ = fully correct invoice · n/a = tool cannot open this file type</span></div>`;
  const q = document.getElementById("dgq");
  q.oninput = () => { dg.q = q.value; dg.at = 0; docsTable(); const n = document.getElementById("dgq"); n.focus(); n.setSelectionRange(n.value.length, n.value.length); };
  document.getElementById("dgs").value = dg.sort;
  document.getElementById("dgs").onchange = x => { dg.sort = x.target.value; dg.at = 0; docsTable(); };
  document.getElementById("dgprev").onclick = () => { dg.at--; docsTable(); };
  document.getElementById("dgnext").onclick = () => { dg.at++; docsTable(); };
  document.getElementById("dgcsv").onclick = () => {
    const out = [["doc_id","version","tool","status","fields_correct","fields_checked","fully_correct"]];
    DL.forEach((d,i)=>tl.forEach(t=>{ const s = DS[t.key]?.[i]; if(s) out.push([d.doc,d.q,t.key,s[3],s[0],s[1],s[2]]); }));
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob(["﻿"+out.map(r=>r.join(",")).join("\n")], {type:"text/csv"})); a.download = "invoice_per_document.csv"; a.click();
    setTimeout(()=>URL.revokeObjectURL(a.href), 2000); };
  el.querySelectorAll(".jump").forEach(j=>j.onclick=()=>{ ev.doc = +j.dataset.ev; ev.q = j.dataset.q; evaluation(); document.getElementById("sec-ev").scrollIntoView({behavior:"smooth"}); });
}

function renderFiltered(){ metricsCard(); leaderboard(); fieldHeatmap(); scatter(); outcomes(); inspector(); errors(); stats(); docsTable(); }
header(); verdict(); steps(); kpis(); qualityHeatmap(); profiles(); method(); renderFiltered(); evaluation();
</script>
</body>
</html>
""".replace("__JS__", JS_COMMON)


# =====================================================================================
# 7. MAIN
# =====================================================================================
def run_in_own_env(key, *extra):
    """Run one tool in its own process (and its own environment if it has one)."""
    return subprocess.run([python_for(key), "-u", __file__, "--worker", key, *extra], cwd=PROJECT).returncode


def main():
    ap = argparse.ArgumentParser(description="Invoice parsing benchmark: run tools, score, dashboard.")
    ap.add_argument("--tools", nargs="+", choices=list(PARSERS), help="only these tools (default: all)")
    ap.add_argument("--dashboard", action="store_true", help="only rebuild and open the dashboard")
    ap.add_argument("--fresh", action="store_true", help="re-read documents that were already done")
    ap.add_argument("--retime", action="store_true", help="repeat the speed test even if it exists")
    ap.add_argument("--limit", type=int, help="only the first N invoices (quick try)")
    ap.add_argument("--no-open", action="store_true", help="do not open the browser")
    ap.add_argument("--worker", help=argparse.SUPPRESS)
    ap.add_argument("--timing", action="store_true", help=argparse.SUPPRESS)
    a = ap.parse_args()

    if a.worker:                                   # internal: one tool, one process
        worker(a.worker, limit=a.limit, fresh=a.fresh, timing=a.timing)
        return
    if not a.dashboard:
        if not (DATA / "answer_key" / "invoice_headers.csv").exists():
            print("Invoices not found - creating the synthetic business first...")
            subprocess.run([sys.executable, str(PROJECT / "scripts" / "make_synthetic_business.py")], check=True)
        keys = [k for k in RUN_ORDER if not a.tools or k in a.tools]
        for k in keys:                             # one tool at a time
            extra = [*(["--fresh"] if a.fresh else []), *(["--limit", str(a.limit)] if a.limit else [])]
            run_in_own_env(k, *extra)
        if not a.limit:
            for k in keys:                         # clean speed test, one tool at a time
                if a.retime or not (RESULTS / k / "timing_log.csv").exists():
                    run_in_own_env(k, "--timing", "--limit", "10")
    build_dashboard(open_it=not a.no_open)


if __name__ == "__main__":
    main()
