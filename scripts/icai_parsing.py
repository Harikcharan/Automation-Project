"""
icai_parsing.py - THE ICAI study-material parsing benchmark (Step S3, part 1), all in one script.

Run it:
    .venv/Scripts/python scripts/icai_parsing.py                 # everything, then opens the dashboard
    .venv/Scripts/python scripts/icai_parsing.py --dashboard     # only rebuild + open the dashboard
    .venv/Scripts/python scripts/icai_parsing.py --tools marker docling
    .venv/Scripts/python scripts/icai_parsing.py --skip-full     # skip the whole-library speed run

What it does, in order:
  1. Makes sure the ICAI library is downloaded (else runs download_icai.py once).
  2. Copies the text of every ICAI page with PyMuPDF (2 minutes) - used to pick the test pages.
  3. Picks 999 test pages like an audit sample (all courses, all papers; table pages, text pages, image pages)
     and builds the answer key from the PDF itself: every word, every line, every table row (label + amounts).
  4. Runs every parsing tool on the test pages, ONE AT A TIME (finished pages are skipped on a restart).
  5. Runs the fast text tools on the WHOLE library (about 26,000 pages) to check speed and reliability.
  6. Scores each tool (Words, Order, Table rows), Wilcoxon test best vs runner-up,
     builds reports/icai_parsing_dashboard.html and opens it.

The tools themselves (how each one reads a page) are shared with invoice_parsing.py.
Results: results/rulebook/parsing/<tool>/ and results/rulebook/parsing_full/<tool>/
"""

import argparse
import csv
import json
import math
import random
import re
import subprocess
import sys
import time
import webbrowser
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from invoice_parsing import BY_KEY, CSS, FAMILIES, JS_COMMON, PARSERS, load_tool, python_for

PROJECT = Path(__file__).resolve().parents[1]
LIBRARY = PROJECT / "data" / "icai_study_material"
SAMPLE = PROJECT / "data" / "icai_sample"
RES = PROJECT / "results" / "rulebook"
QUICK = RES / "quick_text.jsonl"
REPORT = PROJECT / "reports" / "icai_parsing_dashboard.html"
TOOLS = ["pymupdf", "pypdf", "pdfplumber", "pdfminer", "pymupdf4llm", "liteparse", "unstructured",
         "tesseract", "rapidocr", "marker", "docling", "easyocr"]
FULL_TOOLS = ["pymupdf", "pypdf", "pdfplumber", "pdfminer", "liteparse", "pymupdf4llm"]   # fast enough for 26k pages
LOG_COLS = ["item", "status", "seconds", "pages", "chars", "note"]
SAMPLE_SIZE, IMAGE_PAGES, TABLE_SHARE, SEED = 1000, 50, 0.5, 42

# =====================================================================================
# 1-3. LIBRARY TEXT, TEST PAGES AND ANSWER KEY
# =====================================================================================
AMOUNT = re.compile(r"(?<![\w.])\(?-?(?:\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+\.\d+|\d{3,})\)?%?(?![\w])")
STRONG = re.compile(r"\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+\.\d+")               # 18,00,000 or 0.18 (not years)
CURRENCY_WORDS = {"`", "₹", "rs.", "rs", "inr", "-", "–", "—", "nil", "dr.", "cr.", "dr", "cr"}   # ICAI prints ₹ as `


def library_text():
    """Text of every ICAI page (PyMuPDF), one line per page -> quick_text.jsonl."""
    import pymupdf
    RES.mkdir(parents=True, exist_ok=True)
    pdfs = sorted(LIBRARY.rglob("*.pdf"))
    with open(QUICK, "w", encoding="utf-8") as out:
        for i, pdf in enumerate(pdfs, 1):
            rel = pdf.relative_to(LIBRARY)
            try:
                with pymupdf.open(pdf) as doc:
                    for n, page in enumerate(doc, 1):
                        out.write(json.dumps({"course": rel.parts[0], "paper": rel.parts[1] if len(rel.parts) > 2 else "",
                                              "file": str(rel), "page": n, "text": page.get_text()}, ensure_ascii=False) + "\n")
            except Exception as err:
                print(f"  skipped {rel}: {err}")
            if i % 100 == 0:
                print(f"  {i}/{len(pdfs)} files")


def page_kind(text):
    t = text.strip()
    if len(t) < 50:
        return "image"                      # a picture of a page, no text inside
    if len(t) < 300:
        return "skip"                       # cover, blank or nearly empty page
    return "table" if len(STRONG.findall(t)) >= 8 else "text"


def pick_pages():
    """Audit-style sample: every course and paper in proportion, half table pages, plus image pages."""
    strata, images = defaultdict(lambda: {"table": [], "text": []}), []
    with open(QUICK, encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            if "Initial Pages" in r["file"] or "orrigendum" in r["file"]:
                continue
            kind = page_kind(r["text"])
            ref = (r["course"], r["paper"] or "(general)", r["file"], r["page"])
            if kind == "image":
                images.append(ref)
            elif kind != "skip":
                strata[ref[:2]][kind].append(ref)
    rng = random.Random(SEED)
    total = sum(len(v["table"]) + len(v["text"]) for v in strata.values())
    target = SAMPLE_SIZE - min(IMAGE_PAGES, len(images))
    chosen = []
    for key in sorted(strata):
        pool = strata[key]
        quota = max(5, round(target * (len(pool["table"]) + len(pool["text"])) / total))
        n_text = min(len(pool["text"]), quota - min(len(pool["table"]), round(quota * TABLE_SHARE)))
        n_table = min(len(pool["table"]), quota - n_text)
        chosen += [(*r, "table") for r in rng.sample(pool["table"], n_table)]
        chosen += [(*r, "text") for r in rng.sample(pool["text"], n_text)]
    rng.shuffle(chosen)
    return chosen[:target] + [(*r, "image") for r in rng.sample(images, min(IMAGE_PAGES, len(images)))]


def rows_from_words(words):
    """Group words into printed lines by their height on the page, then left to right."""
    words = sorted(words, key=lambda w: ((w[1] + w[3]) / 2, w[0]))
    rows, cur, cy, h = [], [], None, None
    for w in words:
        mid, height = (w[1] + w[3]) / 2, max(w[3] - w[1], 1)
        if cur and abs(mid - cy) > 0.5 * h:
            rows.append(sorted(cur))
            cur = []
        if not cur:
            cy, h = mid, height
        cur.append(w)
    return rows + ([sorted(cur)] if cur else [])


def table_units(row):
    """One printed line -> cells (split at big gaps) -> each label with its amounts.
    e.g.  'Goodwill      ` 1,56,000     ` 1,20,000'  ->  label 'Goodwill', amounts ['1,56,000', '1,20,000']"""
    cells, cur = [], [row[0]]
    for prev, w in zip(row, row[1:]):
        if w[0] - prev[2] > 12:                 # gap of about 3 spaces
            cells.append(cur)
            cur = []
        cur.append(w)
    cells.append(cur)
    units, label, amounts = [], None, []
    for c in cells:
        core = [w[4] for w in c if w[4].lower() not in CURRENCY_WORDS]
        if core and all(AMOUNT.fullmatch(t) for t in core):
            if label is not None:
                amounts += core
        else:
            if label is not None and amounts:
                units.append({"label": label, "amounts": amounts})
            label, amounts = " ".join(w[4] for w in c), []
    if label is not None and amounts:
        units.append({"label": label, "amounts": amounts})
    return units


def make_sample(rebuild_key=False):
    """Pick the pages (or, with rebuild_key, keep the same pages) and build the answer key."""
    import pymupdf
    (SAMPLE / "pages").mkdir(parents=True, exist_ok=True)
    (SAMPLE / "gold").mkdir(parents=True, exist_ok=True)
    picks = ([(r["course"], r["paper"], r["file"], int(r["page"]), r["kind"]) for r in sample_rows()]
             if rebuild_key else pick_pages())
    rows = []
    for i, (course, paper, file, page_no, kind) in enumerate(picks, 1):
        pid = f"P{i:04d}"
        with pymupdf.open(LIBRARY / file) as src:
            if not rebuild_key:
                one = pymupdf.open()
                one.insert_pdf(src, from_page=page_no - 1, to_page=page_no - 1)
                one.save(SAMPLE / "pages" / f"{pid}.pdf")
                one.close()
            page = src[page_no - 1]
            words = [w for w in page.get_text("words") if w[4].strip()]
            top, bottom = page.rect.height * 0.07, page.rect.height * 0.93   # header / footer strip
        lines = rows_from_words(words) if words else []
        body = [r for r in lines[2:-2] if top < (r[0][1] + r[0][3]) / 2 < bottom]  # page headers/footers are not tables
        units = [u for r in body for u in table_units(r)] if kind != "image" else []
        gold = {"page_id": pid, "kind": kind, "course": course, "paper": paper, "file": file, "page": page_no,
                "lines": [" ".join(w[4] for w in r) for r in lines], "table_rows": units}
        (SAMPLE / "gold" / f"{pid}.json").write_text(json.dumps(gold, ensure_ascii=False, indent=1), encoding="utf-8")
        rows.append({"page_id": pid, "kind": kind, "course": course, "paper": paper, "file": file,
                     "page": page_no, "words": len(words), "table_rows": len(units)})
    with open(SAMPLE / "sample.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"  {len(rows)} test pages, {sum(r['table_rows'] for r in rows):,} table rows in the answer key")


# =====================================================================================
# 4-5. RUNNING ONE TOOL  (worker; one tool per process, in its own environment)
# =====================================================================================
def read_log(path):
    if not path.exists():
        return {}
    with open(path, encoding="utf-8-sig") as f:
        return {r["item"]: r for r in csv.DictReader(f)}


def write_log(path, log):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=LOG_COLS)
        w.writeheader()
        for k in sorted(log):
            w.writerow({c: log[k].get(c, "") for c in LOG_COLS})


def sample_rows():
    with open(SAMPLE / "sample.csv", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def worker(key, full=False, limit=None):
    _, parse = load_tool(key)
    if full:            # whole library: one item = one PDF file
        items = [(str(p.relative_to(LIBRARY)), p, "digital") for p in sorted(LIBRARY.rglob("*.pdf"))]
        out_dir = RES / "parsing_full" / key
    else:               # test pages; image pages are given to the tool as a scan
        items = [(r["page_id"], SAMPLE / "pages" / f"{r['page_id']}.pdf", "scanned" if r["kind"] == "image" else "digital")
                 for r in sample_rows()]
        out_dir = RES / "parsing" / key
    items = items[:limit] if limit else items
    log = read_log(out_dir / "run_log.csv")
    todo = [it for it in items if log.get(it[0], {}).get("status") != "ok"]
    print(f"[{key}] {len(items) - len(todo)} done, {len(todo)} to go ({'whole library' if full else 'test pages'})", flush=True)
    if todo and not full:
        try:                                    # warm-up (model loading), not timed
            parse(todo[0][1], todo[0][2])
        except Exception:
            pass
    for i, (item, path, quality) in enumerate(todo, 1):
        t0 = time.perf_counter()
        try:
            text = parse(path, quality) or ""
            secs = time.perf_counter() - t0
            target = out_dir / ("text" if full else "pages") / f"{item}.txt"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
            pages = 1
            if full:
                import pymupdf
                with pymupdf.open(path) as d:
                    pages = len(d)
            log[item] = {"item": item, "status": "ok", "seconds": f"{secs:.3f}", "pages": pages, "chars": len(text), "note": ""}
        except Exception as err:               # one bad page never stops the run
            log[item] = {"item": item, "status": "error", "seconds": f"{time.perf_counter() - t0:.3f}", "pages": "",
                         "chars": 0, "note": f"{type(err).__name__}: {err}"[:300]}
        if i % 25 == 0 or i == len(todo):
            write_log(out_dir / "run_log.csv", log)
            print(f"  {i}/{len(todo)}", flush=True)
    write_log(out_dir / "run_log.csv", log)
    print(f"[{key}] finished, {sum(r['status'] == 'error' for r in log.values())} errors", flush=True)


# =====================================================================================
# 6. SCORING
#    Words      every word and number read, nothing extra  (F1)
#    Order      neighbouring word pairs kept in reading order
#    Table rows each label still on the same line as its amounts ("Goodwill 1,56,000")
#    Overall    average of the three (Table rows only where a page has table rows)
# =====================================================================================
MAX_ROW_TOKENS = 60      # a "line" longer than this is a whole block, not a table row


def tokens(text):
    # strip only real HTML tags (<td>, </tr>, <br/>); a maths "<" as in "P(2.3 < x < 3.68)" must stay text
    text = re.sub(r"</?[a-zA-Z][^<>\n]{0,200}>", " ", text).lower().replace("₹", " ").replace("`", " ")
    text = re.sub(r"(?<=\d),(?=\d)", "", text)                  # 1,56,000 -> 156000
    return [t for t in re.findall(r"[a-z0-9]+(?:\.\d+)?", text) if t not in ("rs", "inr")]


def score_page(gold, text, detail=False):
    """Score one page. With detail=True also return the full working (shown on the dashboard as evidence)."""
    g_lines = [tokens(l) for l in gold["lines"]]
    g_tok, t_list = Counter(t for l in g_lines for t in l), tokens(text)
    t_tok = Counter(t_list)
    hit = sum((g_tok & t_tok).values())
    rec = hit / sum(g_tok.values()) if g_tok else 0
    prec = hit / sum(t_tok.values()) if t_tok else 0
    words = 2 * rec * prec / (rec + prec) if rec + prec else 0.0
    g_bi = Counter(p for l in g_lines for p in zip(l, l[1:]))
    kept = sum((g_bi & Counter(zip(t_list, t_list[1:]))).values())
    order = kept / sum(g_bi.values()) if g_bi else words
    raw = [(l.strip(), set(ts)) for l in text.splitlines() for ts in [tokens(l)] if 0 < len(ts) <= MAX_ROW_TOKENS]
    ok = n = 0
    missed, checks = [], []
    for u in gold["table_rows"]:
        label = [t for t in tokens(u["label"]) if not t.replace(".", "").isdigit()][:3]
        amounts = [a for x in u["amounts"] for a in tokens(x)]
        if not label or not amounts:
            continue
        n += 1
        need = set(label) | set(amounts)
        found = next((l for l, s in raw if need <= s), None)
        row = f"{u['label']}   {'   '.join(u['amounts'])}"
        if found is not None:
            ok += 1
        elif len(missed) < 2:
            missed.append(row)
        if detail:
            near = found if found is not None else max(raw, key=lambda r: len(need & r[1]), default=("(nothing)", set()))[0]
            checks.append({"row": row, "need": sorted(need), "ok": found is not None, "line": near[:220]})
    table = ok / n if n else None
    parts = [words, order] + ([table] if table is not None else [])
    out = {"words": words, "order": order, "table": table, "rows_ok": ok, "rows_n": n,
           "overall": sum(parts) / len(parts), "missed": missed}
    if detail:
        out["calc"] = {"gold_words": sum(g_tok.values()), "tool_words": sum(t_tok.values()), "matched": hit,
                       "recall": rec, "precision": prec, "gold_pairs": sum(g_bi.values()), "kept_pairs": kept,
                       "missing": (g_tok - t_tok).most_common(30), "extra": (t_tok - g_tok).most_common(30), "rows": checks}
    return out


def wilcoxon(x, y):
    """Paired Wilcoxon signed-rank test (normal approximation, tied ranks averaged).
    Returns every intermediate number so the dashboard can show the working."""
    d = [a - b for a, b in zip(x, y) if abs(a - b) > 1e-12]
    n = len(d)
    if n < 10:
        return {"n": n, "w_plus": None, "w_minus": None, "mean": None, "sd": None, "z": None, "p": 1.0}
    order = sorted(range(n), key=lambda i: abs(d[i]))
    ranks, i = [0.0] * n, 0
    while i < n:
        j = i
        while j + 1 < n and abs(abs(d[order[j + 1]]) - abs(d[order[i]])) < 1e-12:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2 + 1
        i = j + 1
    w_plus = sum(r for r, v in zip(ranks, d) if v > 0)
    mean, sd = n * (n + 1) / 4, math.sqrt(n * (n + 1) * (2 * n + 1) / 24)
    z = (w_plus - mean) / sd
    return {"n": n, "w_plus": w_plus, "w_minus": n * (n + 1) / 2 - w_plus, "mean": mean, "sd": sd, "z": z,
            "p": math.erfc(abs(z) / math.sqrt(2))}


def pair_test(a_pages, b_pages):
    """Best tool vs another tool on the same pages: who wins how often, and the Wilcoxon test."""
    ids = [i for i in a_pages if a_pages[i]["kind"] != "image" and i in b_pages]
    x, y = [a_pages[i]["overall"] for i in ids], [b_pages[i]["overall"] for i in ids]
    w = wilcoxon(x, y)
    return {**w, "pages": len(ids), "pages_differ": w["n"], "p_value": w["p"],
            "best_better": sum(p > q + 1e-9 for p, q in zip(x, y)), "runner_up_better": sum(q > p + 1e-9 for p, q in zip(x, y)),
            "ties": sum(abs(p - q) <= 1e-9 for p, q in zip(x, y)), "mean_best": avg(x), "mean_other": avg(y)}


def page_image(pid):
    """Small JPEG of a sample page, base64, so the dashboard can show the original next to the answer key."""
    import base64
    import fitz
    with fitz.open(SAMPLE / "pages" / f"{pid}.pdf") as doc:
        pix = doc[0].get_pixmap(matrix=fitz.Matrix(1.25, 1.25))
        try:
            data, mime = pix.tobytes("jpeg", jpg_quality=70), "jpeg"
        except TypeError:
            data, mime = pix.tobytes("png"), "png"
    return f"data:image/{mime};base64," + base64.b64encode(data).decode()


EVIDENCE_PER_COURSE = (6, 2)     # worked examples per course: table pages, text pages


def pick_evidence(sample, per_page, tools):
    """Worked-example pages: the pages where the tools disagree most, spread over all courses."""
    picks = []
    for course in ("Foundation Course", "Intermediate Course", "Final Course"):
        for kind, k in zip(("table", "text"), EVIDENCE_PER_COURSE):
            ids = [r["page_id"] for r in sample if r["course"] == course and r["kind"] == kind
                   and all(r["page_id"] in per_page[t] for t in tools)]
            spread = lambda i: max(per_page[t][i]["overall"] for t in tools) - min(per_page[t][i]["overall"] for t in tools)
            picks += sorted(ids, key=spread, reverse=True)[:k]
    return picks


def avg(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def summary(ps):
    rn = sum(p["rows_n"] for p in ps)
    return {"pages": len(ps), "words": avg(p["words"] for p in ps), "order": avg(p["order"] for p in ps),
            "table": sum(p["rows_ok"] for p in ps) / rn if rn else None, "overall": avg(p["overall"] for p in ps),
            "sec_per_page": avg(p["seconds"] for p in ps)}


def score_all():
    sample = sample_rows()
    gold = {r["page_id"]: json.loads((SAMPLE / "gold" / f"{r['page_id']}.json").read_text(encoding="utf-8")) for r in sample}
    results, per_page = {}, {}
    for tool in TOOLS:
        tdir = RES / "parsing" / tool
        log = read_log(tdir / "run_log.csv")
        if not log:
            continue
        pages = {}
        for r in sample:
            pid, e = r["page_id"], log.get(r["page_id"])
            if e is None:
                continue
            f = tdir / "pages" / f"{pid}.txt"
            text = f.read_text(encoding="utf-8") if e["status"] == "ok" and f.exists() else ""
            base = {"kind": r["kind"], "course": r["course"], "seconds": float(e["seconds"] or 0), "status": e["status"]}
            pages[pid] = {**base, "read": len(text.strip()) >= 200} if r["kind"] == "image" else {**base, **score_page(gold[pid], text)}
        per_page[tool] = pages
        scored = [p for p in pages.values() if p["kind"] != "image"]
        img = [p for p in pages.values() if p["kind"] == "image"]
        flog = read_log(RES / "parsing_full" / tool / "run_log.csv")
        full = None
        if flog:
            ok = [r for r in flog.values() if r["status"] == "ok"]
            pg, secs = sum(int(r["pages"] or 0) for r in ok), sum(float(r["seconds"] or 0) for r in ok)
            n_lib = len(list(LIBRARY.rglob("*.pdf")))
            full = {"files": len(flog), "errors": len(flog) - len(ok), "pages": pg, "hours": secs / 3600,
                    "library_files": n_lib, "partial": len(flog) < n_lib}
        results[tool] = {
            "done": len(pages), "complete": len(pages) >= len(sample),
            "errors": sum(p["status"] == "error" for p in pages.values()),
            "all": summary(scored),
            "table_pages": summary([p for p in scored if p["kind"] == "table"]),
            "text_pages": summary([p for p in scored if p["kind"] == "text"]),
            "by_course": {c: summary([p for p in scored if p["course"] == c]) for c in ("Foundation Course", "Intermediate Course", "Final Course")},
            "image_pages_read": sum(p["read"] for p in img) / len(img) if img else None,
            "sec_per_page": avg(p["seconds"] for p in pages.values()),
            "full_library": full,
            "examples": [{"page": pid, "source": f"{gold[pid]['course'].split()[0]} · {gold[pid]['paper']} · page {gold[pid]['page']}", "row": m}
                         for pid, p in sorted(pages.items()) if p["kind"] != "image" for m in p["missed"]][:14],
        }
    ranked = sorted([t for t in results if results[t]["complete"]], key=lambda t: results[t]["all"]["overall"] or 0, reverse=True)
    comparison, pairwise = None, []
    if len(ranked) >= 2:
        a = ranked[0]
        pairwise = [{"other": b, **pair_test(per_page[a], per_page[b])} for b in ranked[1:]]
        comparison = {"best": a, "runner_up": ranked[1], **pairwise[0]}

    # ---- evidence: every page's marks for every tool, plus worked examples with the full calculation
    scored_ids = [r["page_id"] for r in sample if r["kind"] != "image"]
    r3 = lambda v: None if v is None else round(v, 4)
    page_list = [{"id": r["page_id"], "kind": r["kind"], "course": r["course"].split()[0], "paper": r["paper"], "page": int(r["page"])}
                 for r in sample if r["kind"] != "image"]
    page_scores = {t: [[r3(per_page[t][i][m]) for m in ("overall", "words", "order", "table")] if i in per_page[t] else None
                       for i in scored_ids] for t in results}
    with open(RES / "icai_parse_per_page.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["page_id", "kind", "course", "paper", "pdf_page", "tool", "overall", "words", "order", "table_rows", "rows_kept", "rows_checked"])
        for r in sample:
            if r["kind"] == "image":
                continue
            for t in results:
                p = per_page[t].get(r["page_id"])
                if p:
                    w.writerow([r["page_id"], r["kind"], r["course"], r["paper"], r["page"], t, r3(p["overall"]), r3(p["words"]),
                                r3(p["order"]), r3(p["table"]), p["rows_ok"], p["rows_n"]])
    evidence = []
    for pid in pick_evidence(sample, per_page, ranked) if ranked else []:
        g = gold[pid]
        tools_ev = {}
        for t in ranked:
            f = RES / "parsing" / t / "pages" / f"{pid}.txt"
            text = f.read_text(encoding="utf-8") if per_page[t][pid]["status"] == "ok" and f.exists() else ""
            s = score_page(g, text, detail=True)
            tools_ev[t] = {"text": text[:6000], "cut": len(text) > 6000,
                           **{k: s[k] for k in ("words", "order", "table", "overall", "rows_ok", "rows_n", "calc")}}
        evidence.append({"id": pid, "kind": per_page[ranked[0]][pid]["kind"],
                         "source": f"{g['course']} · {g['paper']} · PDF page {g['page']}",
                         "img": page_image(pid), "gold_lines": g["lines"], "tools": tools_ev})

    payload = {"generated": datetime.now().strftime("%d %b %Y, %H:%M"), "pages": len(sample),
               "kinds": dict(Counter(r["kind"] for r in sample)), "courses": dict(Counter(r["course"] for r in sample)),
               "table_rows": sum(len(g["table_rows"]) for g in gold.values()),
               "tools": results, "comparison": comparison, "pairwise": pairwise, "families": FAMILIES,
               "catalog": [{**BY_KEY[k], "key": k} for k in TOOLS]}
    RES.mkdir(parents=True, exist_ok=True)
    (RES / "icai_parse_scores.json").write_text(json.dumps(payload, indent=1), encoding="utf-8")
    payload = {**payload, "page_list": page_list, "page_scores": page_scores, "evidence": evidence}
    with open(RES / "icai_parse_summary.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["tool", "pages_done", "overall", "words", "order", "table_rows", "image_pages_read", "sec_per_page", "errors"])
        fmt = lambda v: "" if v is None else f"{v:.4f}"
        for t, r in results.items():
            w.writerow([t, r["done"], fmt(r["all"]["overall"]), fmt(r["all"]["words"]), fmt(r["all"]["order"]),
                        fmt(r["all"]["table"]), fmt(r["image_pages_read"]), fmt(r["sec_per_page"]), r["errors"]])
    pct = lambda v: "    -  " if v is None else f"{v * 100:6.1f}%"
    print(f"\n{'tool':13s} {'pages':>5s} {'overall':>7s} {'words':>7s} {'order':>7s} {'tables':>7s} {'s/page':>7s}")
    for t in sorted(results, key=lambda t: results[t]["all"]["overall"] or 0, reverse=True):
        r = results[t]
        print(f"{t:13s} {r['done']:5d} {pct(r['all']['overall'])} {pct(r['all']['words'])} {pct(r['all']['order'])} {pct(r['all']['table'])} {r['sec_per_page'] or 0:7.2f}")
    return payload


# =====================================================================================
# DASHBOARD
# =====================================================================================
def build_dashboard(open_it=True):
    payload = score_all()
    html = TEMPLATE.replace("__CSS__", CSS).replace("__JS__", JS_COMMON).replace(
        "__DATA__", json.dumps(payload, ensure_ascii=False).replace("</", "<\\/"))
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


TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>ICAI Parsing Benchmark</title>
<style>__CSS__
.ex td{font-size:12.5px}.ex .row{font-family:ui-monospace,Consolas,monospace;color:var(--crit)}
.caution{border-left:3px solid var(--warn);padding:8px 12px;background:var(--surface-2);border-radius:6px;font-size:12.5px;color:var(--ink-2);margin-top:10px}
</style>
</head>
<body>
<header class="top">
  <div class="wrap">
    <div>
      <div class="crumb">S3 Rule book · Parsing · Agentic Financial Statements</div>
      <h1>ICAI Study Material Parsing Benchmark</h1>
      <div class="meta" id="meta"></div>
    </div>
    <div><span class="filterlabel">Pages</span><div class="seg" role="group" aria-label="Page type filter" id="seg"></div></div>
  </div>
</header>
<main class="wrap">
  <section class="card verdict" aria-label="Verdict"><div class="badge">✓</div><div id="verdict"></div></section>
  <section class="card"><div class="card-h"><div><h2>How we evaluated: five steps</h2><p>No number on this page is a guess. Each step below is shown in full further down, so anyone can check it.</p></div></div><div class="steps" id="steps"></div></section>
  <section class="card" id="sec-metrics"><div class="card-h"><div><h2>Evaluation metrics used</h2><p>Every tool was judged on the same metrics, on the same pages. Primary metrics decide the ranking; supporting metrics explain it; the statistical test checks the ranking is not luck. Higher is better for every score.</p></div></div><div class="card-b tw" id="metrics"></div></section>
  <section class="kpis" id="kpis" aria-label="Key figures"></section>
  <section class="card"><div class="card-h"><div><h2>Leaderboard</h2><p id="lb-sub"></p></div></div><div class="card-b tw"><table id="lb"></table></div></section>
  <div class="grid2">
    <section class="card"><div class="card-h"><div><h2>The three marks</h2><p id="hm-sub"></p></div></div><div class="card-b tw"><div id="hm"></div></div></section>
    <section class="card"><div class="card-h"><div><h2>Speed vs overall score</h2><p>Top-left is best: accurate and fast. Speed axis is logarithmic (each step is 10× slower).</p></div></div><div class="card-b"><div id="scatter"></div></div></section>
  </div>
  <div class="grid2">
    <section class="card"><div class="card-h"><div><h2>Overall score by course</h2><p>Does a tool cope equally well with Foundation, Intermediate and Final material?</p></div></div><div class="card-b tw"><div id="course"></div></div></section>
    <section class="card"><div class="card-h"><div><h2>Whole library run</h2><p>Fast text tools on all ICAI PDFs: how long it takes and whether any file fails.</p></div></div><div class="card-b tw" id="full"></div></section>
  </div>
  <section class="card" id="sec-ev"><div class="card-h"><div><h2>Evidence 1 · Worked example: how one page was scored</h2><p>Pick a page and a tool. You see the original page, the answer key, exactly what the tool returned, and every step of the score calculation. These are the pages where the tools disagree most.</p></div></div><div class="card-b" id="ev"></div></section>
  <section class="card" id="sec-stat"><div class="card-h"><div><h2>Evidence 2 · Is the winner's lead real? (Wilcoxon signed-rank test)</h2><p>The winner is compared with every other tool on the same pages. The test asks: could a gap this big happen by luck?</p></div></div><div class="card-b" id="stat"></div></section>
  <section class="card" id="sec-spread"><div class="card-h"><div><h2>Evidence 3 · How the scores are spread across pages</h2><p id="spread-sub">An average can hide bad pages. This shows how many pages each tool got perfect, nearly right, or badly wrong.</p></div></div><div class="card-b" id="spread"></div></section>
  <section class="card" id="sec-pages"><div class="card-h"><div><h2>Evidence 4 · Every page, every tool</h2><p>The raw scores behind every average on this dashboard. Search, sort, or download them as a CSV file.</p></div></div><div class="card-b" id="pages"></div></section>
  <section class="card"><div class="card-h"><div><h2>Table rows the tool broke</h2><p id="ex-sub"></p></div></div><div class="card-b tw" id="examples"></div></section>
  <section class="card"><div class="card-h"><div><h2>Tool profiles</h2><p>Strengths and weaknesses, and what the ICAI data showed.</p></div></div><div class="card-b"><div class="profiles" id="profiles"></div></div></section>
  <section class="card method"><div class="card-h"><div><h2>How this was measured</h2></div></div><div class="card-b" id="method"></div></section>
  <footer id="foot"></footer>
</main>
<div id="tip" hidden></div>
<script>
const D = __DATA__;
__JS__
const F = ["all","table_pages","text_pages"];
const FL = {all:"All pages", table_pages:"Table pages", text_pages:"Text pages"};
const M = [["overall","Overall"],["words","Words"],["order","Order"],["table","Table rows"]];
const state = {f:"all", tool:null};
const cat = Object.fromEntries(D.catalog.map(t=>[t.key,t]));
const T = k => D.tools[k];
const done = D.catalog.filter(t=>T(t.key)?.complete), running = D.catalog.filter(t=>T(t.key) && !T(t.key).complete), waiting = D.catalog.filter(t=>!T(t.key));
const S = (k,f) => T(k)[f||state.f];
const ranked = f => [...done].sort((a,b)=>(S(b.key,f).overall??0)-(S(a.key,f).overall??0));
const fastOK = () => [...done].filter(t=>S(t.key,"all").overall>=0.95).sort((a,b)=>T(a.key).sec_per_page-T(b.key).sec_per_page)[0];
const nameCell = t => `<td><div class="toolcell">${famDot(t)}<div><b>${esc(t.name)}</b><div class="fam">${esc(D.families[t.family])}</div></div></div></td>`;

function header(){
  document.getElementById("meta").textContent = `${D.pages} test pages (${D.kinds.table||0} table + ${D.kinds.text||0} text pages scored, ${D.kinds.image||0} near-blank pages left out) · ${D.table_rows.toLocaleString()} table rows in the answer key · updated ${D.generated}`;
  const seg = document.getElementById("seg");
  seg.innerHTML = F.map(f=>`<button type="button" data-f="${f}" aria-pressed="${f===state.f}">${FL[f]}</button>`).join("");
  seg.onclick = e => { const b=e.target.closest("button"); if(!b) return; state.f=b.dataset.f;
    seg.querySelectorAll("button").forEach(x=>x.setAttribute("aria-pressed", x.dataset.f===state.f)); renderFiltered(); };
}
function verdict(){
  const el = document.getElementById("verdict");
  if(!done.length){ el.innerHTML = `<h2>No tool has finished yet</h2><p class="note">${running.length} running. Run: <code>python scripts/icai_parsing.py</code></p>`; return; }
  const best = ranked("all")[0], bt = ranked("table_pages")[0], fast = fastOK(), c = D.comparison;
  let sig = "";
  if(c){ const p=c.p_value; sig = `${cat[c.best].name} scored higher than runner-up ${cat[c.runner_up].name} on ${c.best_better} pages and lower on ${c.runner_up_better} (Wilcoxon signed-rank p ${p<0.001?"< 0.001":"= "+p.toFixed(3)}: ${p<0.05?"a real difference, not luck":"not a significant difference"}).`; }
  el.innerHTML = `<h2>${esc(cat[best.key].name)} parses ICAI material best: ${pct(S(best.key,"all").overall)} overall across ${S(best.key,"all").pages} scored pages.</h2>
    <ul>
      <li><b>Accounting tables</b> (solutions, balance sheets, ledgers): best is <b>${esc(cat[bt.key].name)}</b>, keeping ${pct(S(bt.key,"table_pages").table)} of table rows intact (label on the same line as its amounts).</li>
      ${fast?`<li><b>Fastest tool at 95%+ overall:</b> ${esc(cat[fast.key].name)}, ${secs(T(fast.key).sec_per_page)} per page.</li>`:""}
      ${sig?`<li>${esc(sig)}</li>`:""}
      ${running.length?`<li>${running.length} tool${running.length>1?"s are":" is"} still running and will join the ranking when finished.</li>`:""}
    </ul>`;
}
function kpis(){
  const tile = (lab, val, sub, tool) => `<div class="card kpi"><div class="lab">${lab}</div>${tool?`<div class="tool">${esc(tool)}</div>`:""}<div class="val num">${val}</div><div class="sub">${sub}</div></div>`;
  const best = done.length ? ranked("all")[0] : null, bt = done.length ? ranked("table_pages")[0] : null, fast = fastOK();
  document.getElementById("kpis").innerHTML = [
    tile("Tools tested", `${done.length}<span style="font-size:15px;color:var(--ink-2)"> / ${D.catalog.length}</span>`, `${running.length} running · ${waiting.length} waiting`),
    tile("Test pages", D.pages.toLocaleString(), "Foundation, Intermediate, Final"),
    tile("Table rows checked", D.table_rows.toLocaleString(), "label + amounts each"),
    best ? tile("Best overall", pct(S(best.key,"all").overall), "words, order, tables", cat[best.key].name) : tile("Best overall","–","waiting for results"),
    bt ? tile("Best on tables", pct(S(bt.key,"table_pages").table), "table rows intact", cat[bt.key].name) : tile("Best on tables","–",""),
    fast ? tile("Fastest at 95%+", secs(T(fast.key).sec_per_page), "per page", cat[fast.key].name) : tile("Fastest at 95%+","–",""),
  ].join("");
}
function leaderboard(){
  const f = state.f;
  document.getElementById("lb-sub").textContent = `Ranked by overall score · ${FL[f]}. Click a row to see the table rows that tool broke.`;
  const rows = ranked(f).map((t,i)=>{ const s=S(t.key), r=T(t.key), fl=r.full_library;
    return `<tr data-tool="${t.key}" style="cursor:pointer"><td class="rank num">${i+1}</td>${nameCell(t)}
      <td><div class="bar" data-tip="<b>${esc(t.name)}</b><br>Overall ${pct(s.overall)} on ${s.pages} pages"><div class="track"><div class="fill" style="width:${(s.overall||0)*100}%"></div></div><span class="v num">${pct(s.overall)}</span></div></td>
      <td class="r num">${pct(s.words)}</td><td class="r num">${pct(s.order)}</td><td class="r num">${pct(s.table)}</td>
      <td class="r num">${secs(r.sec_per_page)}</td>
      <td class="r num">${fl?`${fl.hours<1?Math.round(fl.hours*60)+" min":fl.hours.toFixed(1)+" h"}${fl.partial?` <span class="note">(partial, ${fl.files}/${fl.library_files} files)</span>`:""}${fl.errors?` · ${fl.errors} failed`:""}`:"–"}</td></tr>`; }).join("");
  const run = running.map(t=>`<tr class="pend-row"><td class="rank">…</td>${nameCell(t)}<td colspan="6"><span class="pill pend">Running</span> &nbsp;${T(t.key).done} of ${D.pages} pages so far.</td></tr>`).join("");
  const wait = waiting.map(t=>`<tr class="pend-row"><td class="rank">–</td>${nameCell(t)}<td colspan="6"><span class="pill pend">Waiting</span> &nbsp;in the queue</td></tr>`).join("");
  document.getElementById("lb").innerHTML = `<thead><tr><th>#</th><th>Tool</th><th>Overall</th><th class="r">Words</th><th class="r">Order</th><th class="r">Table rows</th><th class="r">Time / page</th><th class="r">Whole library</th></tr></thead><tbody>${rows}${run}${wait}</tbody>`;
  document.querySelectorAll("#lb tr[data-tool]").forEach(tr=>tr.onclick=()=>{ state.tool=tr.dataset.tool; examples(); document.getElementById("examples").scrollIntoView({behavior:"smooth",block:"center"}); });
}
function heat(cols, val, tipf, id){
  let h = `<div class="hm" style="grid-template-columns:minmax(130px,auto) repeat(${cols.length},minmax(72px,1fr))"><div></div>${cols.map(c=>`<div class="h">${esc(c[1])}</div>`).join("")}`;
  ranked(state.f).forEach(t=>{
    h += `<div class="rl">${famDot(t)}${esc(t.name)}</div>`;
    cols.forEach(c=>{ const v = val(t,c[0]);
      h += v==null ? `<div class="cell na">n/a</div>` : `<div class="cell ${v>0.55?"hi":""}" style="background:${cellBg(v)}" data-tip="${tipf(t,c,v)}">${pct(v,0)}</div>`; });
  });
  document.getElementById(id).innerHTML = h + `</div><div class="scale"><span>0%</span><span class="ramp"></span><span>100%</span></div>`;
}
function metrics(){
  document.getElementById("hm-sub").textContent = `${FL[state.f]}. Words = nothing missed or added. Order = reading order kept. Table rows = label stays with its amounts.`;
  heat(M, (t,m)=>S(t.key)[m], (t,c,v)=>`<b>${esc(t.name)} · ${c[1]}</b><br>${pct(v)}`, "hm");
  const C = [["Foundation Course","Foundation"],["Intermediate Course","Intermediate"],["Final Course","Final"]];
  heat(C, (t,c)=>T(t.key).by_course[c].overall, (t,c,v)=>`<b>${esc(t.name)} · ${c[1]}</b><br>Overall ${pct(v)} on ${T(t.key).by_course[c[0]].pages} pages`, "course");
}
function scatter(){
  const pts = done.filter(t=>T(t.key).sec_per_page).map(t=>({name:t.name, x:T(t.key).sec_per_page, y:S(t.key).overall||0,
    tip:`<b>${esc(t.name)}</b><br>Overall ${pct(S(t.key).overall)}<br>${secs(T(t.key).sec_per_page)} per page`}));
  document.getElementById("scatter").innerHTML = scatterSVG(pts, "Seconds per page (log scale) → slower", "Overall score");
}
function full(){
  const rows = D.catalog.filter(t=>T(t.key)?.full_library).map(t=>{ const f=T(t.key).full_library;
    return `<tr>${nameCell(t)}<td class="r num">${f.files}${f.partial?` <span class="note">of ${f.library_files}</span>`:""}</td><td class="r num">${f.pages.toLocaleString()}</td><td class="r num">${f.hours<1?Math.round(f.hours*60)+" min":f.hours.toFixed(1)+" h"}</td><td class="r num">${f.errors}</td><td>${f.partial?`<span class="pill pend">Partial: stopped early</span>`:`<span class="pill ok">Complete</span>`}</td></tr>`; }).join("");
  const anyPartial = D.catalog.some(t=>T(t.key)?.full_library?.partial);
  document.getElementById("full").innerHTML = rows ? `<table><thead><tr><th>Tool</th><th class="r">Files</th><th class="r">Pages</th><th class="r">Time</th><th class="r">Failed files</th><th>Run</th></tr></thead><tbody>${rows}</tbody></table>${anyPartial?`<p class="note" style="margin-top:8px">A partial run was stopped to save time (it does not affect the ranking, which comes from the ${D.pages} test pages). Its time is for the files it finished; run <code>python scripts/icai_parsing.py</code> again to complete it — finished files are skipped.</p>`:""}`
    : `<p class="note">Runs after all tools finish the test pages.</p>`;
}
function examples(){
  if(!done.length && !running.length) return;
  const pool = [...done, ...running];
  if(!state.tool || !pool.some(t=>t.key===state.tool)) state.tool = (done.length ? ranked("all")[0] : running[0]).key;
  const t = cat[state.tool], ex = T(t.key).examples;
  const opts = pool.map(x=>`<option value="${x.key}" ${x.key===t.key?"selected":""}>${esc(x.name)}</option>`).join("");
  document.getElementById("ex-sub").innerHTML = `<label class="note" for="exsel">Tool </label><select id="exsel">${opts}</select> &nbsp;Rows from the answer key that this tool did not keep together on one line.`;
  document.getElementById("examples").innerHTML = ex.length ? `<table class="ex"><thead><tr><th>Page</th><th>Where in ICAI</th><th>Table row as printed (label and amounts)</th></tr></thead><tbody>${
    ex.map(e=>`<tr><td class="num">${esc(e.page)}</td><td>${esc(e.source)}</td><td class="row">${esc(e.row)}</td></tr>`).join("")}</tbody></table>`
    : `<p class="note">${esc(t.name)} kept every checked table row together.</p>`;
  document.getElementById("exsel").onchange = e => { state.tool = e.target.value; examples(); };
}
function profiles(){
  const best = done.length ? ranked("all")[0].key : null, bt = done.length ? ranked("table_pages")[0].key : null, fast = fastOK()?.key;
  document.getElementById("profiles").innerHTML = D.catalog.map(t=>{ const r = T(t.key), ok = r?.complete, tags = [];
    if(ok){ if(t.key===best) tags.push(`<span class="tag good">Best overall</span>`); if(t.key===bt) tags.push(`<span class="tag good">Best on tables</span>`);
      if(t.key===fast) tags.push(`<span class="tag good">Fastest at 95%+</span>`);
      if(r.all.table!=null && r.all.table<0.5) tags.push(`<span class="tag bad">Breaks most table rows</span>`); }
    const minis = ok ? M.slice(1).map(([m,l])=>`<div class="mini"><span>${l}</span><div class="track"><div class="fill" style="width:${(r.all[m]||0)*100}%"></div></div><span class="num" style="text-align:right">${pct(r.all[m],0)}</span></div>`).join("") : "";
    return `<article class="prof ${ok?"":"pending"}"><div class="prof-h"><div class="toolcell">${famDot(t)}<b>${esc(t.name)}</b></div><span class="pill ${ok?"ok":"pend"}">${ok?"Tested":r?`Running ${r.done}/${D.pages}`:"Waiting"}</span></div>
      <div class="facts">${esc(D.families[t.family])} · ${esc(t.licence)}</div>${minis}${tags.length?`<div class="tags">${tags.join("")}</div>`:""}
      <ul class="pro">${t.pros.map(p=>`<li>${esc(p)}</li>`).join("")}</ul><ul class="con">${t.cons.map(p=>`<li>${esc(p)}</li>`).join("")}</ul></article>`; }).join("");
}
function method(){
  document.getElementById("method").innerHTML = `<ol>
    <li><b>Audit-style sample.</b> ${D.pages} pages drawn at random (fixed seed 42, so anyone can repeat it) from all ${Object.keys(D.courses).length} courses and every paper in proportion to their size: about half are table pages (solutions, financial statements, ledgers), the rest explanation pages.</li>
    <li><b>Answer key from the PDF itself.</b> Every word on the page and its exact position. Words at the same height form a printed line; big gaps split a line into cells, so each table row becomes a label with its amounts (${D.table_rows.toLocaleString()} rows).</li>
    <li><b>Words</b>: share of the page's words and numbers the tool returned, with nothing extra (F1 score). <b>Order</b>: share of neighbouring word pairs kept in the right order. <b>Table rows</b>: the label and all its amounts appear together on one line of the tool's output. <b>Overall</b> = average of the three.</li>
    <li><b>Near-blank pages left out.</b> ${D.kinds.image||0} sampled pages carry only the line "© The Institute of Chartered Accountants of India" (separator pages). Every tool read that line correctly, and there is nothing else to score. The ICAI library has no scanned pages: all its PDFs are digital.</li>
    <li><b>Evidence files</b> (to check or re-use in the paper): answer key <code>data/icai_sample/gold/</code>, each tool's output <code>results/rulebook/parsing/&lt;tool&gt;/pages/</code>, every page's score <code>results/rulebook/icai_parse_per_page.csv</code>, all totals <code>results/rulebook/icai_parse_scores.json</code>. Re-run everything with <code>python scripts/icai_parsing.py</code>.</li>
    <li><b>Significance:</b> Wilcoxon signed-rank test on the per-page overall scores of the best and runner-up tool (same pages, paired).</li>
    <li><b>Speed</b>: seconds per page on this laptop (Intel Core 5, 16 GB RAM, no graphics card), one tool at a time, after a warm-up page.</li>
    </ol>
    <div class="caution"><b>Fairness note.</b> The answer key comes from the PDF's text layer, which the plain text tools (PyMuPDF, pypdf, pdfplumber, pdfminer) read directly, so they start with an edge on <b>Words</b>. <b>Table rows</b> is the fairer judge of layout quality. The final check comes at the search stage, when real questions are asked of the stored library.</div>`;
  document.getElementById("foot").textContent = `Generated by scripts/icai_parsing.py · ${D.generated}`;
}
// ---------------- evaluation evidence ----------------
const EV = D.evidence || [], PL = D.page_list || [], PS = D.page_scores || {};
const ev = {page:0, tool:null};
const n0 = v => v==null ? "–" : Math.round(v).toLocaleString();
const pval = p => p==null ? "–" : p<0.001 ? `< 0.001 <span class="note">(${p.toExponential(1)})</span>` : p.toFixed(3);
const scoreBg = v => cellBg(Math.max(0, Math.min(1, (v-0.5)/0.5)));     // colour scale 50% → 100%

function steps(){
  const c = D.comparison, best = c ? cat[c.best].name : "the best tool";
  const S5 = [
    ["Pick test pages", `${D.pages} pages at random from all ICAI courses and papers, about half of them accounting tables.`, "sec-pages"],
    ["Make the answer key", `Read every word and its exact position from the PDF itself; rebuild each printed line and ${D.table_rows.toLocaleString()} table rows (label + amounts).`, "sec-ev"],
    ["Run each tool", `${done.length} tools, one at a time, on the same pages. Every output is saved as a text file.`, "sec-ev"],
    ["Compare and score", `Each output is compared with the answer key: Words, Order, Table rows, Overall, for every page.`, "sec-ev"],
    ["Test the lead", `Wilcoxon test: is ${esc(best)} better than the others by more than luck?`, "sec-stat"]];
  document.getElementById("steps").innerHTML = S5.map(([h,t,a])=>`<div class="step"><b>${h}</b>${t} <a href="#${a}">See evidence ↓</a></div>`).join("");
}

function metricsCard(){
  const c = D.comparison, b = c ? c.best : null, s = b ? T(b).all : null, bn = b ? esc(cat[b].name) : "";
  const fl = b ? T(b).full_library : null;
  const M5 = [
    ["Primary", "Words <span class='note'>(token F1 score)</span>", "Did the tool read the right words and numbers, with nothing missing and nothing extra?",
      "Found (recall) = matched words ÷ words in answer key<br>Correct (precision) = matched words ÷ words returned<br>F1 = 2 × Found × Correct ÷ (Found + Correct)",
      "Standard text-extraction measure; punishes both missing text and junk text.", s ? pct(s.words) : "–"],
    ["Primary", "Order <span class='note'>(bigram recall)</span>", "Are the words in the right reading order?",
      "Neighbouring word pairs kept side by side ÷ neighbouring word pairs in the answer key",
      "Words in the wrong order (e.g. two columns mixed) give wrong meaning even if every word is there.", s ? pct(s.order) : "–"],
    ["Primary", "Table rows <span class='note'>(row integrity)</span>", "Does each accounting row keep its label and its amounts together on one line?",
      "Rows whose label + all amounts appear on one output line ÷ table rows in the answer key",
      "ICAI solutions are full of statements and ledgers; \"Goodwill 1,56,000\" split apart is useless to the AI.", s ? pct(s.table) : "–"],
    ["Primary", "<b>Overall</b>", "One score per page that combines the three above.",
      "(Words + Order + Table rows) ÷ 3<br><span class='note'>pages without tables: (Words + Order) ÷ 2</span>",
      "Ranks the tools; each part counts equally.", s ? `<b>${pct(s.overall)}</b>` : "–"],
    ["Supporting", "Score spread", "How many pages each tool got perfect, nearly right, or badly wrong.",
      "Count of pages at 100%, 95–99.9%, 80–95%, below 80%", "An average can hide a few very bad pages.", "see Evidence 3"],
    ["Supporting", "Speed", "How long the tool takes on this laptop.",
      "Seconds per page (after a warm-up page, one tool at a time)", "The full library has 25,984 pages; a slow tool may be impractical.", b ? secs(T(b).sec_per_page)+" / page" : "–"],
    ["Supporting", "Robustness", "Can the tool read the whole library without crashing?",
      "Files that failed ÷ all 472 PDFs, plus total time", "A tool that fails on some files leaves gaps in the rule book.", fl ? `${fl.errors} failed · ${fl.hours<1?Math.round(fl.hours*60)+" min":fl.hours.toFixed(1)+" h"}` : "–"],
    ["Statistical test", "Wilcoxon signed-rank test", "Is the winner better than each other tool by more than luck?",
      "Paired test on the per-page Overall scores (same pages for both tools); p < 0.05 = real difference",
      "Scores are paired and not bell-shaped (most near 100%), so a t-test is not suitable.", c ? `p ${c.p_value<0.001?"< 0.001":"= "+c.p_value.toFixed(3)} vs every tool` : "–"]];
  document.getElementById("metrics").innerHTML = `<table><thead><tr><th>Role</th><th>Metric</th><th>What it measures</th><th>How it is calculated</th><th>Why we use it</th><th class="r">${bn||"Winner"}'s result</th></tr></thead><tbody>${
    M5.map(m=>`<tr><td><span class="pill ${m[0]==="Primary"?"ok":"pend"}">${m[0]}</span></td><td><b>${m[1]}</b></td><td>${m[2]}</td><td class="note">${m[3]}</td><td class="note">${m[4]}</td><td class="r num">${m[5]}</td></tr>`).join("")}</tbody></table>`;
}

function evaluation(){
  const el = document.getElementById("ev");
  if(!EV.length){ el.innerHTML = `<p class="note">Appears when the tools have finished.</p>`; return; }
  const e = EV[ev.page], keys = Object.keys(e.tools);
  if(!ev.tool || !e.tools[ev.tool]) ev.tool = keys[0];
  const r = e.tools[ev.tool], c = r.calc, tn = esc(cat[ev.tool].name);
  const pageOpts = EV.map((x,i)=>`<option value="${i}" ${i===ev.page?"selected":""}>${x.id} · ${x.kind} page · ${esc(x.source)}</option>`).join("");
  const toolOpts = keys.map(k=>`<option value="${k}" ${k===ev.tool?"selected":""}>${esc(cat[k].name)} · ${pct(e.tools[k].overall)}</option>`).join("");
  const parts = [["Words",r.words],["Order",r.order]].concat(r.table==null?[]:[["Table rows",r.table]]);
  const chips = (arr,cls) => arr.length ? arr.map(([w,n])=>`<span class="chip ${cls}">${esc(w)}${n>1?` ×${n}`:""}</span>`).join("") : `<span class="note">none</span>`;
  const rowsT = c.rows.length ? `<table><thead><tr><th>Result</th><th>Row in the answer key</th><th>Line in ${tn}'s output (where found, or the closest line)</th></tr></thead><tbody>${
      c.rows.map(x=>`<tr><td class="${x.ok?"okm":"badm"}">${x.ok?"✓ kept":"✗ broken"}</td><td class="mono">${esc(x.row)}</td><td class="mono">${esc(x.line)}</td></tr>`).join("")}</tbody></table>`
    : `<p class="note">This page has no table rows, so Overall is the average of Words and Order only.</p>`;
  const cmp = keys.map(k=>{ const s=e.tools[k]; return `<tr data-k="${k}" class="${k===ev.tool?"sel":""}" style="cursor:pointer">${nameCell(cat[k])}<td class="r num">${pct(s.words)}</td><td class="r num">${pct(s.order)}</td><td class="r num">${s.table==null?"–":`${pct(s.table)} <span class="note">${s.rows_ok}/${s.rows_n}</span>`}</td><td class="r num"><b>${pct(s.overall)}</b></td></tr>`; }).join("");
  el.innerHTML = `
    <div class="ev-ctl"><label class="note">Page <select id="evp">${pageOpts}</select></label><label class="note">Tool <select id="evt">${toolOpts}</select></label></div>
    <div class="ev3">
      <div><h3>Step 1 · The original ICAI page</h3><div class="imgbox"><img src="${e.img}" alt="Original page ${e.id}"></div><p class="note">${esc(e.source)}</p></div>
      <div><h3>Step 2 · Answer key (read from the PDF)</h3><pre class="box">${esc(e.gold_lines.join("\n"))}</pre></div>
      <div><h3>Step 3 · What ${tn} returned</h3><pre class="box">${esc(r.text) || "(nothing: the tool failed on this page)"}${r.cut?"\n… (cut here for display)":""}</pre></div>
    </div>
    <h3 class="evh" style="margin-top:18px">Step 4 · The score calculation for ${tn} on this page</h3>
    <div class="grid2">
      <div class="calc">
        <div class="blk"><h4>Words: did it read the right words?</h4>
          <div class="ln"><span>Words in the answer key</span><span class="num">${n0(c.gold_words)}</span></div>
          <div class="ln"><span>Words ${tn} returned</span><span class="num">${n0(c.tool_words)}</span></div>
          <div class="ln"><span>Words that match</span><span class="num">${n0(c.matched)}</span></div>
          <div class="ln"><span>Found = ${n0(c.matched)} ÷ ${n0(c.gold_words)} <span class="note">(how much of the page it read)</span></span><span class="num">${pct(c.recall)}</span></div>
          <div class="ln"><span>Correct = ${n0(c.matched)} ÷ ${n0(c.tool_words)} <span class="note">(how much of its output is real page text)</span></span><span class="num">${pct(c.precision)}</span></div>
          <div class="ln"><span>Words = 2 × Found × Correct ÷ (Found + Correct)</span><span class="num res">${pct(r.words)}</span></div></div>
        <div class="blk"><h4>Order: are the words in reading order?</h4>
          <div class="ln"><span>Neighbouring word pairs in the answer key</span><span class="num">${n0(c.gold_pairs)}</span></div>
          <div class="ln"><span>Pairs ${tn} kept side by side</span><span class="num">${n0(c.kept_pairs)}</span></div>
          <div class="ln"><span>Order = ${n0(c.kept_pairs)} ÷ ${n0(c.gold_pairs)}</span><span class="num res">${pct(r.order)}</span></div></div>
        <div class="blk"><h4>Table rows: does each label stay with its amounts?</h4>
          <div class="ln"><span>Table rows checked on this page</span><span class="num">${r.rows_n}</span></div>
          <div class="ln"><span>Rows kept together on one line</span><span class="num">${r.rows_ok}</span></div>
          <div class="ln"><span>Table rows = ${r.rows_ok} ÷ ${r.rows_n}</span><span class="num res">${r.table==null?"n/a":pct(r.table)}</span></div></div>
        <div class="blk total"><h4>Overall for this page</h4>
          <div class="ln"><span>(${parts.map(p=>pct(p[1])).join(" + ")}) ÷ ${parts.length}</span><span class="num res">${pct(r.overall)}</span></div></div>
      </div>
      <div>
        <h3 class="evh">All tools on this same page <span class="note" style="text-transform:none;letter-spacing:0">(click to switch)</span></h3>
        <div class="tw"><table id="evcmp"><thead><tr><th>Tool</th><th class="r">Words</th><th class="r">Order</th><th class="r">Table rows</th><th class="r">Overall</th></tr></thead><tbody>${cmp}</tbody></table></div>
        <h3 class="evh" style="margin-top:14px">Words in the answer key that ${tn} missed</h3><div class="chips">${chips(c.missing,"miss")}</div>
        <h3 class="evh" style="margin-top:12px">Extra words ${tn} added (not on the page)</h3><div class="chips">${chips(c.extra,"extra")}</div>
      </div>
    </div>
    <h3 class="evh" style="margin-top:18px">Step 5 · Every table row checked on this page</h3><div class="tw">${rowsT}</div>`;
  document.getElementById("evp").onchange = x => { ev.page = +x.target.value; evaluation(); };
  document.getElementById("evt").onchange = x => { ev.tool = x.target.value; evaluation(); };
  document.querySelectorAll("#evcmp tr[data-k]").forEach(tr=>tr.onclick=()=>{ ev.tool = tr.dataset.k; evaluation(); });
}

function stats(){
  const el = document.getElementById("stat"), c = D.comparison, P = D.pairwise || [];
  if(!c){ el.innerHTML = `<p class="note">Needs at least two finished tools.</p>`; return; }
  const B = esc(cat[c.best].name), R = esc(cat[c.runner_up].name);
  const rows = P.map(p=>`<tr>${nameCell(cat[p.other])}<td class="r num">${p.pages}</td><td class="r num">${p.best_better}</td><td class="r num">${p.runner_up_better}</td><td class="r num">${p.ties}</td>
    <td class="r num">${pct(p.mean_best)}</td><td class="r num">${pct(p.mean_other)}</td><td class="r num">${p.z==null?"–":p.z.toFixed(2)}</td><td class="r num">${pval(p.p)}</td>
    <td>${p.p<0.05 ? (p.best_better>=p.runner_up_better?`<span class="okm">✓ ${B} really better</span>`:`<span class="badm">${esc(cat[p.other].name)} better</span>`) : `<span class="note">no real difference</span>`}</td></tr>`).join("");
  el.innerHTML = `<div class="grid2">
    <div><h3 class="evh">The working, step by step: ${B} vs runner-up ${R}</h3><ol class="work">
      <li><span>On each of the <b>${c.pages}</b> scored pages, take ${B}'s overall score minus ${R}'s.</span></li>
      <li><span>Leave out the <b>${c.ties}</b> pages where both scored exactly the same. <b>${c.n}</b> pages are left.</span></li>
      <li><span>Rank those differences by size, ignoring plus or minus: the smallest gap gets rank 1, the biggest gets rank ${c.n}.</span></li>
      <li><span>Add up the ranks of pages where ${B} was higher: <b>W+ = ${n0(c.w_plus)}</b>. Where ${R} was higher: <b>W− = ${n0(c.w_minus)}</b>.</span></li>
      <li><span>If the two tools were equally good, W+ would be about n(n+1)÷4 = <b>${n0(c.mean)}</b>, give or take <b>${n0(c.sd)}</b>.</span></li>
      <li><span>z = (W+ − ${n0(c.mean)}) ÷ ${n0(c.sd)} = <b>${c.z.toFixed(2)}</b>: the result is ${Math.abs(c.z).toFixed(1)} "give-or-takes" away from a tie.</span></li>
      <li><span>p = the chance of a gap this big if the tools were really equal = <b>${pval(c.p)}</b>. ${c.p<0.05?`Below 0.05, so the difference is real, not luck.`:`Not below 0.05, so the difference could be luck.`}</span></li>
    </ol></div>
    <div><h3 class="evh">In plain words</h3><p class="note" style="font-size:13.5px;color:var(--ink)">${B} beat ${R} on <b>${c.best_better}</b> pages, lost on <b>${c.runner_up_better}</b>, and tied on <b>${c.ties}</b>. The test compares <i>every</i> page in pairs, so the result does not rest on a single average.</p>
      <p class="note">Why Wilcoxon: the scores are not bell-shaped (most pages are near 100%), and the same pages are used for both tools. Wilcoxon signed-rank is the standard test for paired scores like these.</p></div></div>
    <h3 class="evh" style="margin-top:16px">${B} against every other tool</h3>
    <div class="tw"><table><thead><tr><th>Compared with</th><th class="r">Pages</th><th class="r">${B} higher</th><th class="r">Other higher</th><th class="r">Tied</th><th class="r">${B} avg</th><th class="r">Other avg</th><th class="r">z</th><th class="r">p</th><th>Verdict</th></tr></thead><tbody>${rows}</tbody></table></div>`;
}

const BANDS = [["100% (perfect)", v=>v>=0.9995, 1], ["95 – 99.9%", v=>v>=0.95 && v<0.9995, 0.7], ["80 – 95%", v=>v>=0.8 && v<0.95, 0.4], ["Below 80%", v=>v<0.8, 0.12]];
function spread(){
  const el = document.getElementById("spread");
  if(!PL.length){ el.innerHTML = `<p class="note">Appears when the tools have finished.</p>`; return; }
  const keep = PL.map(p => state.f==="all" || (state.f==="table_pages" ? p.kind==="table" : p.kind==="text"));
  document.getElementById("spread-sub").textContent = `${FL[state.f]}. An average can hide bad pages, so this shows how many pages each tool got perfect, nearly right, or badly wrong.`;
  const legend = `<div class="legend">${BANDS.map(b=>`<span><i class="sw" style="background:${cellBg(b[2])}"></i>${b[0]}</span>`).join("")}</div>`;
  const rows = ranked(state.f).map(t=>{ const v = (PS[t.key]||[]).filter((s,i)=>s && keep[i]).map(s=>s[0]), n = v.length || 1;
    const cnt = BANDS.map(b=>v.filter(b[1]).length);
    return `<div class="stack-row"><div class="toolcell">${famDot(t)}${esc(t.name)}</div><div class="stack">${BANDS.map((b,i)=>cnt[i]?`<i style="width:${cnt[i]/n*100}%;background:${cellBg(b[2])}" data-tip="<b>${esc(t.name)}</b><br>${b[0]}: ${cnt[i]} of ${v.length} pages (${pct(cnt[i]/n)})"></i>`:"").join("")}</div><div class="num note" style="text-align:right">${cnt[0]} perfect</div></div>`; }).join("");
  el.innerHTML = legend + rows;
}

const pg = {q:"", sort:"page", at:0, size:40};
function pagesTable(){
  const el = document.getElementById("pages");
  if(!PL.length){ el.innerHTML = `<p class="note">Appears when the tools have finished.</p>`; return; }
  const tl = ranked("all"), best = tl[0].key;
  let idx = PL.map((p,i)=>i).filter(i => !pg.q || `${PL[i].id} ${PL[i].paper} ${PL[i].course} ${PL[i].kind}`.toLowerCase().includes(pg.q.toLowerCase()));
  const spr = i => { const v = tl.map(t=>PS[t.key][i]?.[0]).filter(x=>x!=null); return Math.max(...v)-Math.min(...v); };
  if(pg.sort==="spread") idx.sort((a,b)=>spr(b)-spr(a));
  if(pg.sort==="best") idx.sort((a,b)=>(PS[best][a]?.[0]??1)-(PS[best][b]?.[0]??1));
  const pages = Math.max(1, Math.ceil(idx.length/pg.size)); pg.at = Math.min(pg.at, pages-1);
  const evIdx = Object.fromEntries(EV.map((e,i)=>[e.id,i]));
  const body = idx.slice(pg.at*pg.size, (pg.at+1)*pg.size).map(i=>{ const p = PL[i];
    return `<tr><td class="num">${p.id}${evIdx[p.id]!=null?` <span class="jump" data-ev="${evIdx[p.id]}" title="Open the worked example">▶ working</span>`:""}</td><td>${p.kind}</td><td>${esc(p.course)}</td><td>${esc(p.paper)} · p.${p.page}</td>${
      tl.map(t=>{ const s = PS[t.key][i]; if(!s) return `<td class="sc">–</td>`; const k = (s[0]-0.5)/0.5;
        return `<td class="sc ${k>0.55?"hi":""}" style="background:${scoreBg(s[0])}" data-tip="<b>${esc(t.name)} · ${p.id}</b><br>Overall ${pct(s[0])}<br>Words ${pct(s[1])} · Order ${pct(s[2])}<br>Table rows ${s[3]==null?"n/a":pct(s[3])}">${(s[0]*100).toFixed(1)}</td>`; }).join("")}</tr>`; }).join("");
  el.innerHTML = `<div class="pager"><input id="pgq" type="search" placeholder="Search page, paper or course" value="${esc(pg.q)}" aria-label="Search pages">
      <label class="note">Sort <select id="pgs"><option value="page">Page order</option><option value="spread">Tools disagree most</option><option value="best">${esc(cat[best].name)}'s worst pages first</option></select></label>
      <button class="btn" id="pgprev" ${pg.at?"":"disabled"}>‹ Prev</button><span class="note num">${idx.length?pg.at+1:0} of ${pages} · ${idx.length} pages</span><button class="btn" id="pgnext" ${pg.at<pages-1?"":"disabled"}>Next ›</button>
      <button class="btn" id="pgcsv">⬇ Download all scores (CSV)</button></div>
    <div class="tw"><table class="pt"><thead><tr><th>Page</th><th>Kind</th><th>Course</th><th>Paper · PDF page</th>${tl.map(t=>`<th style="text-align:center">${esc(t.name)}</th>`).join("")}</tr></thead><tbody>${body}</tbody></table></div>
    <div class="scale"><span>Overall score: 50%</span><span class="ramp"></span><span>100%</span><span class="note">· tools ordered best to worst · hover a cell for its Words, Order and Table rows</span></div>`;
  const q = document.getElementById("pgq");
  q.oninput = () => { pg.q = q.value; pg.at = 0; pagesTable(); const n = document.getElementById("pgq"); n.focus(); n.setSelectionRange(n.value.length, n.value.length); };
  document.getElementById("pgs").value = pg.sort;
  document.getElementById("pgs").onchange = x => { pg.sort = x.target.value; pg.at = 0; pagesTable(); };
  document.getElementById("pgprev").onclick = () => { pg.at--; pagesTable(); };
  document.getElementById("pgnext").onclick = () => { pg.at++; pagesTable(); };
  document.getElementById("pgcsv").onclick = downloadCSV;
  el.querySelectorAll(".jump").forEach(j=>j.onclick=()=>{ ev.page = +j.dataset.ev; evaluation(); document.getElementById("sec-ev").scrollIntoView({behavior:"smooth"}); });
}
function downloadCSV(){
  const tl = ranked("all"), out = [["page_id","kind","course","paper","pdf_page","tool","overall","words","order","table_rows"]];
  PL.forEach((p,i)=>tl.forEach(t=>{ const s = PS[t.key][i]; if(s) out.push([p.id,p.kind,p.course,p.paper,p.page,t.key,...s.map(v=>v==null?"":v)]); }));
  const csv = out.map(r=>r.map(v=>{ v = String(v); return /[",\n]/.test(v) ? `"${v.replace(/"/g,'""')}"` : v; }).join(",")).join("\n");
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob(["﻿"+csv], {type:"text/csv"})); a.download = "icai_parse_per_page.csv"; a.click();
  setTimeout(()=>URL.revokeObjectURL(a.href), 2000);
}

function renderFiltered(){ leaderboard(); metrics(); scatter(); spread(); }
header(); verdict(); steps(); metricsCard(); kpis(); full(); examples(); profiles(); method(); renderFiltered(); evaluation(); stats(); pagesTable();
</script>
</body>
</html>
"""


# =====================================================================================
# MAIN
# =====================================================================================
def run_in_own_env(key, *extra):
    return subprocess.run([python_for(key), "-u", __file__, "--worker", key, *extra], cwd=PROJECT).returncode


def main():
    ap = argparse.ArgumentParser(description="ICAI parsing benchmark: sample, run tools, score, dashboard.")
    ap.add_argument("--tools", nargs="+", choices=TOOLS, help="only these tools (default: all)")
    ap.add_argument("--dashboard", action="store_true", help="only rebuild and open the dashboard")
    ap.add_argument("--skip-full", action="store_true", help="skip the whole-library run")
    ap.add_argument("--limit", type=int, help="only the first N pages (quick try)")
    ap.add_argument("--no-open", action="store_true", help="do not open the browser")
    ap.add_argument("--worker", help=argparse.SUPPRESS)
    ap.add_argument("--full", action="store_true", help=argparse.SUPPRESS)
    a = ap.parse_args()

    if a.worker:
        worker(a.worker, full=a.full, limit=a.limit)
        return
    if not a.dashboard:
        if not LIBRARY.exists():
            print("ICAI library not found - downloading it first...")
            subprocess.run([sys.executable, str(PROJECT / "scripts" / "download_icai.py")], check=True)
        if not QUICK.exists():
            print("Copying the text of every ICAI page...")
            library_text()
        if not (SAMPLE / "sample.csv").exists():
            print("Picking the test pages and building the answer key...")
            make_sample()
        keys = [k for k in TOOLS if not a.tools or k in a.tools]
        limit = ["--limit", str(a.limit)] if a.limit else []
        for k in keys:                                       # one tool at a time
            run_in_own_env(k, *limit)
        if not a.skip_full and not a.limit:
            for k in [k for k in FULL_TOOLS if k in keys]:   # whole library, one tool at a time
                run_in_own_env(k, "--full")
    build_dashboard(open_it=not a.no_open)


if __name__ == "__main__":
    main()
