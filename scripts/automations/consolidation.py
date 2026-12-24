"""Consolidated balance sheet of a holding company and one subsidiary (AS 21).

How the problem is given (one fact per line; "|" separates the parts; ";" may also separate lines):
    holding: H Ltd                              subsidiary: S Ltd
    balance sheet date: 31-3-20X2               acquisition date: 1-7-20X1   (or: since incorporation / start of year)
    h capital: 1,50,000 | 10                    s capital: 1,00,000 | 10     (amount | face value of one share)
    s pref capital: 6% Preference share capital | 10,00,000                  (held by outsiders)
    h reserve: Profit and loss | 50,000
    s reserve: Profit and loss | 40,000 | opening 30,000                     (or "at acquisition 32,500")
    h liability: Trade payables | 1,00,000      s liability: Trade payables | 60,000
    h asset: PPE | 1,00,000                     s asset: PPE | 1,30,000
    investment in s: 1,26,000 | 8,000 shares    (cost | shares held, or 80%)
    s revalue: Machinery | 1,00,000 | 1,50,000 | 10%      (book at acquisition | fair value | depreciation rate)
    mutual owing: 20,000 | Trade receivables | Trade payables
    unrealised profit: 5,000 | sold by s | Inventories    (sold by h = downstream, by s = upstream)
    pre-acquisition dividend: 8,000 | credited to h profit and loss

Code does all the arithmetic: pre- and post-acquisition split (time basis for a mid-year purchase), cost of control
(goodwill / capital reserve), minority interest, revaluation and its extra depreciation, mutual owings and unrealised
profit. Anything missing or not adding up comes back as a question. AS 21 applies to companies not under Ind AS
(Ind AS 110 otherwise).
"""

import json
import re
import sys
from datetime import date, timedelta
from pathlib import Path

try:
    from automations import inr
except ImportError:                     # running on its own
    from __init__ import inr

SCRIPTS = Path(__file__).resolve().parents[1]
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import books_from_documents as BD       # noqa: E402

META = {
    "id": "consolidation", "title": "Consolidated balance sheet (AS 21)", "category": "Accounting",
    "summary": "Consolidate a holding company and its subsidiary: pre- and post-acquisition profits, goodwill or capital reserve, "
               "minority interest, revaluation, mutual owings and unrealised profit. Type both balance sheets one fact per line "
               "(or upload a sheet in the same format). Asks when a fact is missing. Excel with formulas.",
    "inputs": [
        {"name": "question", "label": "The problem, one fact per line", "type": "text", "default": "",
         "help": "e.g. holding: H Ltd / subsidiary: S Ltd / acquisition date: 1-7-20X1 / balance sheet date: 31-3-20X2 / "
                 "h capital: 1,50,000 | 10 / s reserve: Profit and loss | 40,000 | opening 30,000 / investment in s: 1,26,000 | 8,000 shares"},
        {"name": "source", "label": "Sheet or text file with the same lines (optional)", "type": "file", "default": ""},
        {"name": "answers", "label": "Your answers to my questions", "type": "text", "default": "", "hidden": True},
    ],
    "example": "holding: H Ltd\nsubsidiary: S Ltd\nbalance sheet date: 31-3-20X2\nacquisition date: 1-7-20X1\n"
               "h capital: 1,50,000 | 10\nh reserve: Profit and loss | 50,000\nh liability: Trade payables | 1,00,000\n"
               "h asset: PPE | 1,00,000\nh asset: Current assets | 74,000\ninvestment in s: 1,26,000 | 8,000 shares\n"
               "s capital: 1,00,000 | 10\ns reserve: Profit and loss | 40,000 | opening 30,000\ns liability: Trade payables | 60,000\n"
               "s asset: PPE | 1,30,000\ns asset: Current assets | 70,000",
    "relevant_inputs": ["question", "source"],
}
SAMPLE = META["example"]

CO = r"(h|holding|parent|s|subsidiary|sub)"
LABELS = [
    (r"holding(?: company)?|parent(?: company)?", "hname"), (r"subsidiary(?: company)?", "sname"),
    (r"(?:balance sheet|consolidation|reporting) date|as at", "bsdate"), (r"(?:acquisition date|date of acquisition|acquired(?: on)?)", "acqdate"),
    (CO + r" pref(?:erence)?(?: share)? capital", "pref"), (CO + r"(?: equity)?(?: share)? capital", "cap"),
    (CO + r" reserves?(?: and surplus)?", "res"), (CO + r" liabilit(?:y|ies)", "liab"), (CO + r" assets?", "asset"),
    (r"(?:cost of )?investment in (?:s|subsidiary|sub)(?: shares)?|cost of investment", "inv"),
    (r"(?:s |subsidiary )?revalu(?:e|ation)", "reval"), (r"mutual (?:owings?|debts?|balances?)|inter-?company balance", "mutual"),
    (r"unreali[sz]ed profit", "unreal"), (r"pre-?acquisition dividends?", "pdiv"),
    (r"(?:s|subsidiary) reserves? at acquisition", "spre"), (r"read from your words", "words"),
    (r"words fact", "wfact"), (r"check note", "wq"), (r"control note", "board"),
]
LINE_RE = re.compile(r"^\s*([A-Za-z][A-Za-z &'\-]{1,48}?)\s*:\s*(.*)$")
AMT = r"([\d,]+(?:\.\d+)?)"
PL = r"profit\s*(?:and|&)\s*loss|\bp\s*&\s*l\b|surplus|retained earning"
YR = r"\d{2}[\dXx]{0,2}"                 # 2024, 24 or the ICAI style 20X1
DATE_RX = r"\d{1,2}\s*[-./]\s*\d{1,2}\s*[-./]\s*" + YR + r"|\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]{3,9}\.?,?\s+" + YR
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


# ---------------------------------------------------------------- reading
def _kind(label):
    lab = re.sub(r"\s+", " ", str(label).strip().lower())
    for rx, k in LABELS:
        m = re.fullmatch(rx, lab)
        if m:
            who = None
            if m.groups() and m.group(1):
                who = "h" if m.group(1) in ("h", "holding", "parent") else "s"
            return k, who
    return None, None


def _amt(s):
    t = str(s if s is not None else "").strip().lower()
    t = re.sub(r"₹|\brs\.?|\binr\b|/-", " ", t).strip()
    neg = t.startswith("(") and t.endswith(")")
    t = t.strip("() ").replace(",", "").replace(" ", "")
    m = re.fullmatch(r"(-?\d+(?:\.\d+)?)(lakhs?|lacs?|crores?|cr)?", t)
    if not m:
        return None
    v = float(m.group(1)) * {"l": 1e5, "c": 1e7}.get((m.group(2) or " ")[0], 1)
    return -v if neg else v


def _norm(s):
    return re.sub(r"[^a-z0-9]", "", str(s).lower().replace("&", "and"))


def _m(x):
    x = round(float(x), 2)
    return inr(x, 0) if abs(x - round(x)) < 0.005 else inr(x)


def _date(s):
    """'31-3-20X2' / '1.7.2024' / '31st March, 20X1' / '1 April 2024' -> date (20X1 is read as 2001)."""
    t = str(s or "").strip().lower().replace("x", "0")
    m = re.search(r"(\d{1,2})\s*[-./]\s*(\d{1,2})\s*[-./]\s*(\d{2,4})", t)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
    else:
        m = re.search(r"(\d{1,2})(?:st|nd|rd|th)?\s+([a-z]{3})[a-z]*\.?,?\s+(\d{2,4})", t)
        if not m or m.group(2) not in MONTHS:
            return None
        d, mo, y = int(m.group(1)), MONTHS[m.group(2)], int(m.group(3))
    y = y + 2000 if y < 100 else y
    try:
        return date(y, mo, d)
    except ValueError:
        return None


def _months(d1, d2):
    return (d2.year - d1.year) * 12 + (d2.month - d1.month) + (d2.day - d1.day) / 30.0


def _split_lines(text):
    out = []
    for ln in re.split(r"[\n;]", str(text or "")):
        ln = re.sub(r"^\s*(?:[-*•]|\d+[.)]|\([a-z]\))\s+", "", ln).strip()
        if ln:
            out.append(ln)
    return out


def _labelled(line):
    m = LINE_RE.match(line)
    return bool(m and _kind(m.group(1))[0])


def _parse(text):
    F = {"hname": "", "sname": "", "bs": None, "acq": None, "acq_raw": "", "cap": {"h": None, "s": None}, "face": {"h": None, "s": None},
         "pref": [], "res": {"h": [], "s": []}, "liab": {"h": [], "s": []}, "asset": {"h": [], "s": []}, "cost": None, "held": None,
         "held_pct": None, "reval": [], "mutual": [], "unreal": [], "pdiv": 0.0, "pdiv_in_pl": False, "spre": {}, "notes": [], "n": 0,
         "facts": [], "wq": [], "board": False}

    def put(lst, item):
        k = _norm(item["name"])
        for i, x in enumerate(lst):
            if _norm(x["name"]) == k:
                lst[i] = item
                return
        lst.append(item)

    for line in _split_lines(text):
        m = LINE_RE.match(line)
        if not m:
            continue
        (k, who), raw = _kind(m.group(1)), m.group(2).strip()
        if not k:
            F["notes"].append(f"Line not used (label not known): “{line[:80]}”.")
            continue
        F["n"] += 1
        P = [p.strip() for p in raw.split("|")]
        bad = lambda: F["notes"].append(f"Line not used (amount not readable): “{line[:80]}”.")   # noqa: E731
        if k == "words":
            F["words"] = True
            F["n"] -= 1
        elif k in ("wfact", "wq", "board"):                        # notes from the plain-words reader
            F["n"] -= 1
            if k == "board":
                F["board"] = True
            else:
                F["facts" if k == "wfact" else "wq"].append(raw)
        elif k in ("hname", "sname"):
            F[k] = P[0]
        elif k == "bsdate":
            F["bs"] = _date(raw)
            if F["bs"] is None:
                F["notes"].append(f"Date not readable: “{raw}” (write it like 31-3-2024).")
        elif k == "acqdate":
            lo = raw.lower()
            F["acq_raw"] = lo
            if re.search(r"incorporat|inception|formation", lo):
                F["acq"] = "incorporation"
            elif re.search(r"(?:start|beginning|commencement) of (?:the )?(?:year|period)", lo):
                F["acq"] = "start"
            else:
                F["acq"] = _date(raw)
                if F["acq"] is None:
                    F["notes"].append(f"Date not readable: “{raw}” (write it like 1-7-2024).")
        elif k == "cap":
            nums = [p for p in P if _amt(p) is not None]
            if not nums:
                bad()
                continue
            F["cap"][who] = _amt(nums[0])
            if len(nums) > 1:
                F["face"][who] = _amt(nums[1])
        elif k == "pref":
            if who != "s":
                F["notes"].append("Preference capital of the holding company is shown as it is (only the subsidiary's matters here).")
            name, a = ("Preference share capital", _amt(P[0])) if _amt(P[0]) is not None else (P[0], _amt(P[1]) if len(P) > 1 else None)
            if a is None:
                bad()
                continue
            put(F["pref"], {"name": name, "amt": a, "who": who})
        elif k in ("res", "liab", "asset"):
            if len(P) < 2 or _amt(P[1]) is None:
                if len(P) == 1 and _amt(P[0]) is not None:
                    P = [{"res": "Reserves", "liab": "Liabilities", "asset": "Assets"}[k], P[0]]
                else:
                    bad()
                    continue
            it = {"name": P[0], "amt": _amt(P[1]), "pre": None, "opening": None}
            for x in P[2:]:
                mm = re.fullmatch(r"(at acquisition|pre(?:-?acquisition)?|on acquisition|opening|b/?f|brought forward)\s*(?:rs\.?|₹)?\s*(-?\(?[\d,]+(?:\.\d+)?\)?)", x.strip(), re.I)
                if mm and k == "res":
                    if mm.group(1).lower().startswith(("open", "b", "brought")):
                        it["opening"] = _amt(mm.group(2))
                    else:
                        it["pre"] = _amt(mm.group(2))
                elif x:
                    F["notes"].append(f"Part “{x}” of “{P[0]}” not understood - ignored.")
            put(F[k][who], it)
        elif k == "inv":
            if _amt(P[0]) is None:
                bad()
                continue
            F["cost"] = _amt(P[0])
            for x in P[1:]:
                mp = re.fullmatch(r"\s*([\d.]+)\s*%\s*", x)
                ms = re.fullmatch(r"\s*" + AMT + r"\s*(?:equity\s+)?(?:shares?)?\s*", x, re.I)
                if mp:
                    F["held_pct"] = float(mp.group(1)) / 100
                elif ms:
                    F["held"] = _amt(ms.group(1))
        elif k == "reval":
            if len(P) < 3 or _amt(P[1]) is None or _amt(P[2]) is None:
                bad()
                continue
            rate = 0.0
            for x in P[3:]:
                mr = re.search(r"([\d.]+)\s*%", x)
                if mr:
                    rate = float(mr.group(1)) / 100
            put(F["reval"], {"name": P[0], "book": _amt(P[1]), "fair": _amt(P[2]), "rate": rate})
        elif k == "mutual":
            if _amt(P[0]) is None:
                bad()
                continue
            F["mutual"].append({"amt": _amt(P[0]), "asset": P[1] if len(P) > 1 and P[1] else None, "liab": P[2] if len(P) > 2 and P[2] else None})
        elif k == "unreal":
            if _amt(P[0]) is None:
                bad()
                continue
            by, where = None, None
            for x in P[1:]:
                mb = re.search(r"(?:sold by|seller|by)\s+(\w+)|\b(upstream|downstream)\b", x, re.I)
                if mb:
                    w = (mb.group(1) or mb.group(2)).lower()
                    by = "s" if w in ("s", "subsidiary", "sub", "upstream") or _norm(w) == _norm(F["sname"].split()[0] if F["sname"] else "~") else \
                         "h" if w in ("h", "holding", "parent", "downstream") or _norm(w) == _norm(F["hname"].split()[0] if F["hname"] else "~") else None
                elif x:
                    where = x
            F["unreal"].append({"amt": _amt(P[0]), "by": by, "where": where})
        elif k == "pdiv":
            if _amt(P[0]) is None:
                bad()
                continue
            F["pdiv"] = _amt(P[0])
            F["pdiv_in_pl"] = any(re.search(r"profit|p\s*&\s*l|income", x, re.I) for x in P[1:])
        elif k == "spre":
            if len(P) < 2 or _amt(P[1]) is None:
                bad()
                continue
            F["spre"][_norm(P[0])] = _amt(P[1])
    if F.get("words"):                                        # the plain-words lines were turned into card lines: no noise about them
        F["notes"] = [n for n in F["notes"] if "label not known" not in n]
    for r in F["res"]["s"]:                                   # answers given as "s reserve at acquisition: X | N"
        if _norm(r["name"]) in F["spre"]:
            r["pre"] = F["spre"][_norm(r["name"])]
    return F


# ---------------------------------------------------------------- a problem written in plain words
WORDS_MARK = "read from your words: yes"
SENT = r"(?:[^.\n]|(?<=Ltd)\.|(?<=Co)\.|(?<=Rs)\.|(?<=\d)\.(?=\d))*?"   # within one sentence; "Q Ltd." and "Rs." do not end it
ITEM_RE = re.compile(r"^\s*(?:[-*•]|\d+[.)]|\([a-z]\))?\s*\**\s*(.+?)\s*\**\s*(?::|\s[-–—]\s|=)\s*\**\s*(?:₹|rs\.?|inr)?\s*(\(?[\d,]+(?:\.\d+)?\)?)\s*(?:/-)?\s*\**\s*\.?\s*$", re.I)


QUAL_RX = r"\b(opening|closing|b/?f|brought forward|at (?:the )?(?:date of )?acquisition|on acquisition|pre-?acquisition)\b"
DR_RX = r"\(\s*dr\.?\s*\)|\bdebit balance\b|\(\s*debit\s*\)|\bdr\.?\s*$"
MONEY = r"(?:₹|rs\.?|inr)\s*(\(?[\d,]+(?:\.\d+)?\)?)"


def _g(v):
    """2,00,000 -> '200000', 10.8 -> '10.8' (never '1e+06')."""
    return f"{float(v):.2f}".rstrip("0").rstrip(".")


def _sentences(t):
    """Sentences of a note; 'Shiv Ltd.' 'Rs.' and '1.4.20X1' do not end one."""
    return [s.strip(" -*•\t") for s in re.split(r"\n+|(?<!Ltd)(?<!Rs)(?<!Co)(?<!No)(?<!\bp\.a)\.(?=\s)", t) if s.strip(" -*•\t")]


def _money(s):
    """Amounts in a sentence: those written with ₹/Rs first, else numbers like 25,000 (never a date or a %)."""
    a = [_amt(x) for x in re.findall(MONEY, s, re.I)]
    if not a:
        a = [_amt(x) for x in re.findall(r"(?<![\d./\-])(\d{1,3}(?:,\d{2,3})+|\d{4,})(?![\d./\-%]|\s*%)", s)]
    return [x for x in a if x is not None]


def _split_label(label):
    """'Profit and Loss Account (Opening, 1st April 20X1)' -> ('Profit and Loss Account', 'opening');
    'P&L a/c (Dr.)' -> ('P&L a/c', None) with the debit sign handled by the caller."""
    lab = re.sub(DR_RX, " ", label, flags=re.I)
    m = re.search(QUAL_RX, lab, re.I)
    qual = m.group(1).lower() if m else None
    if m:
        before = lab[:m.start()]
        base = before if before.strip(" -–(,:") else lab[m.end():]
    else:
        base = lab
    base = re.sub(r"\([^)]*\)", " ", base)                                  # '(1-4-20X1)', '(Rs 10 each)'
    base = re.sub(r"\s+", " ", re.sub(r"[(),]", " ", base)).strip(" -–:")
    return base or label.strip(), qual


def _markdown_tables(t):
    """'| Particulars | A Ltd (₹) | B Ltd (₹) |' tables -> 'particulars: A Ltd | B Ltd' and 'label: 6,00,000 | 4,00,000' lines."""
    out, in_table = [], False
    for raw in t.splitlines():
        s = raw.strip()
        if s.startswith("|") and s.endswith("|") and s.count("|") >= 3:
            cells = [c.strip().strip("*").strip() for c in s.strip("|").split("|")]
            if all(re.fullmatch(r":?-{2,}:?|", c) for c in cells):
                continue
            if not in_table:
                in_table = True
                out.append("particulars: " + " | ".join(re.sub(r"\(\s*(?:₹|rs\.?|inr)\s*\)", "", c).strip() for c in cells[1:3]))
                continue
            vals = [(re.sub(r"(?:₹|rs\.?|inr)", "", c, flags=re.I).strip() or "-") for c in (cells[1:3] + ["", ""])[:2]]
            out.append(cells[0] + ": " + " | ".join(vals))
            continue
        if in_table:
            out.append("end table")
            in_table = False
        out.append(raw)
    return "\n".join(out)


def _from_words(text):
    """24 Dec (user typed Illus 11 in plain English and the card asked for figures that were right there):
    '**1. Balance Sheet of H Ltd.** / - Equity Share Capital: ₹1,50,000 / ...' -> the card's own lines.
    Later the same day (test sets): side-by-side tables (Excel or markdown), notes written as sentences (mutual owing,
    goods in stock bought from the other company, revaluation, reserves unchanged or at acquisition), '(Dr.)' balances,
    face value inside a label. Only figures written in the text are used; whatever is not found is still asked by the card."""
    t = _markdown_tables(str(text or ""))
    low = t.lower()
    facts = []
    name = r"((?:[A-Z][\w&\-]*\.?\s+){1,3}?(?:Ltd|Limited|LLP|Inc|Corp)\b\.?)"     # only capitalised words right before Ltd
    hm = re.search(name + r"\s*\(\s*(?i:the\s+)?(?i:holding|parent)", t) or re.search(r"(?i:holding|parent) (?i:company|co\.?)[,:]?\s+" + name, t)
    sm = re.search(name + r"\s*\(\s*(?i:the\s+)?(?i:subsidiary)", t) or re.search(r"(?i:subsidiary)(?: (?i:company|co\.?))?[,:]?\s+" + name, t)
    pair = re.search(name + r"\s*(?i:holds|has acquired|acquired|bought|purchased|owns)\s+[\d,]+\s+(?:(?i:fully paid)\s+)?(?:(?i:equity)\s+)?(?i:shares)\s+(?i:of|in)\s+" + name, t)
    clean = lambda n: re.sub(r"^(?:(?:Consolidated|Consolidation|Balance|Sheet|Prepare|Of|The|And|Notes?)\s+)+", "", n.strip().rstrip("."))   # noqa: E731
    hname = clean(hm.group(1)) if hm else (clean(pair.group(1)) if pair else "")
    sname = clean(sm.group(1)) if sm else (clean(pair.group(2)) if pair else "")
    stem = lambda n: re.sub(r"[^a-z0-9]", "", n.lower().replace("limited", "ltd").rstrip("."))   # noqa: E731
    squash = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())   # noqa: E731
    RESET = r"additional information|other information|\btasks?\b|instructions|notes?\b|calculate|working|solution|required|invoice|closing stock|stock statement|adjustments?"
    who, seen, cols = None, set(), None
    items = {"h": [], "s": []}
    for raw in t.splitlines():
        line = raw.strip()
        if not line:
            continue
        l2 = line.lower()
        mh = re.match(r"particulars\s*:\s*([^|]*)\|\s*([^|]*)$", line, re.I)
        if mh:                                                   # two balance sheets side by side
            heads = [mh.group(1).strip(), mh.group(2).strip()]
            cols = []
            for i, hd in enumerate(heads):
                k = squash(hd)
                cols.append("s" if (sname and stem(sname) in k) or "subsidiar" in k else "h" if (hname and stem(hname) in k) or "holding" in k
                            else None)
            if cols[0] is None and cols[1] is None:
                cols = ["h", "s"]
            elif None in cols:
                cols[cols.index(None)] = "s" if "h" in cols else "h"
            if not hname and re.search(r"ltd|limited", heads[cols.index("h")], re.I):
                hname = heads[cols.index("h")]
            if not sname and re.search(r"ltd|limited", heads[cols.index("s")], re.I):
                sname = heads[cols.index("s")]
            who = None
            continue
        if cols is not None:
            if l2 == "end table":
                cols = None
                continue
            mr = re.match(r"(.+?)\s*:\s*([^|]*)\|\s*([^|]*)$", line)
            if mr:
                label = mr.group(1).strip(" *-")
                if not re.fullmatch(r"(?:grand )?total.*", label, re.I):
                    for i in (0, 1):
                        v = _amt(mr.group(i + 2))
                        if v is not None:
                            items[cols[i]].append((label, v))
                continue
            if ":" in line:                                      # a line that is not a table row ends the table
                cols = None
            else:
                continue                                         # a heading inside the table ("Assets")
        if l2 == "end table":
            continue
        m = ITEM_RE.match(line)
        if not m or re.search(r"balance sheet of|^\W*(?:\d+[.)]\s*)?\W*(?:additional|other) information|^\W*(?:\d+[.)]\s*)?\W*tasks?\b", line, re.I):
            if m is None or "balance sheet of" in l2:
                if re.search(RESET, l2) and "balance sheet" not in l2:
                    who = None
                    continue
                hit = None
                heading = "balance sheet" in l2 or len(l2.split()) <= 6
                if heading and ("subsidiar" in l2 or (sname and stem(sname) in squash(l2))):
                    hit = "s"
                elif heading and ("holding" in l2 or "parent" in l2 or (hname and stem(hname) in squash(l2))):
                    hit = "h"
                elif "balance sheet" in l2:
                    hit = "h" if "h" not in seen else "s"
                if hit:
                    who = hit
                    seen.add(hit)
                elif len(l2.split()) >= 8:                       # a sentence ends the list of items
                    who = None
                continue
        if who is None or not m:
            continue
        label, v = m.group(1).strip(" *-"), _amt(m.group(2))
        if v is None or re.fullmatch(r"(?:grand )?total.*", label, re.I):
            continue
        items[who].append((label, v))

    out = []
    if hname:
        out.append(f"holding: {hname}")
    if sname:
        out.append(f"subsidiary: {sname}")
    res_of = {"h": {}, "s": {}}
    names = {"h": {"asset": [], "liab": []}, "s": {"asset": [], "liab": []}}
    for w in ("h", "s"):
        res = res_of[w]
        for label, v in items[w]:
            lo = label.lower()
            base, qual = _split_label(label)
            if re.search(DR_RX, label, re.I) and v > 0:            # 'P&L a/c (Dr.) 5' is a debit balance
                v = -v
            if re.search(r"investment in|shares in", lo) and (w == "h") and (re.search(r"subsidiar|\bs\b", lo) or (sname and stem(sname)[:3] in squash(lo)) or "ltd" in lo):
                out.append(f"investment in s: {_g(v)}")
            elif re.search(r"preference", lo) and re.search(r"capital|shares", lo):
                out.append(f"{w} pref capital: {base} | {_g(v)}")
            elif re.search(r"share capital|equity capital|capital", lo) and not re.search(r"reserve|work", lo):
                out.append(f"{w} capital: {_g(v)}")
            elif re.search(r"reserve|profit|p\s*&\s*l|surplus|retained", lo):
                k = _norm(base)
                r = res.setdefault(k, {"name": base, "amt": None, "opening": None, "pre": None})
                if qual and qual.startswith(("open", "b")):
                    r["opening"] = v
                elif qual and qual != "closing":
                    r["pre"] = v
                else:
                    r["amt"] = v
            elif re.search(r"payable|creditor|borrow|loan|debenture|provision|liabilit|overdraft|outstanding|bills? payable|due to", lo):
                out.append(f"{w} liability: {label} | {_g(v)}")
                names[w]["liab"].append(label)
            else:
                out.append(f"{w} asset: {label} | {_g(v)}")
                names[w]["asset"].append(label)

    sents = _sentences(t)

    def co_of(s, after=None):
        """Which company a phrase names: 'h', 's' or None."""
        k = squash(s)
        if sname and stem(sname) in k or re.search(r"\bsubsidiar", s, re.I):
            return "s"
        if hname and stem(hname) in k or re.search(r"\bholding\b|\bparent\b", s, re.I):
            return "h"
        return None

    # a reserve of S that did not change in the year, or its balance on the acquisition date
    for r in res_of["s"].values():
        key = PL if re.search(PL, r["name"], re.I) else re.escape(re.sub(r"\s*(?:account|a/c)\s*$", "", r["name"], flags=re.I).lower())
        for s in sents:
            sl = s.lower()
            km = re.search(key, sl)
            if not km:
                continue
            if r["opening"] is None and re.search(r"not changed|no change|unchanged|remained (?:the )?same|same throughout|did not change", sl):
                r["opening"] = r["amt"]
                facts.append(f"{r['name']} did not change during the year")
            elif r["pre"] is None and r["opening"] is None and re.search(r"acqui|bought|purchased", sl) and \
                    re.search(r"\bwhen\b|on that date|at that time|on the date|at the date|at acquisition|on acquisition|on which", sl):
                rest = s[km.end():km.end() + 80]
                mm = re.search(r"(?:₹|rs\.?|inr)?\s*(\(?\d[\d,]*(?:\.\d+)?\)?)(?![\d./\-%])", rest, re.I)
                if mm and not re.search(DATE_RX, rest[:mm.end() + 6]):
                    v = _amt(mm.group(1))
                    if v is not None:
                        if re.search(r"debit|\bdr\b|loss", rest[:mm.start()], re.I) and v > 0:
                            v = -v
                        r["pre"] = v
                        facts.append(f"{r['name']} on the acquisition date: {_m(v)}")
    for w in ("h", "s"):
        for r in res_of[w].values():
            if r["amt"] is None:
                continue
            extra = f" | opening {_g(r['opening'])}" if r["opening"] is not None else f" | at acquisition {_g(r['pre'])}" if r["pre"] is not None else ""
            out.append(f"{w} reserve: {r['name']} | {_g(r['amt'])}{extra}")

    # revaluation of an asset of S on the acquisition date
    def s_asset(phrase):
        words = set(re.findall(r"[a-z]{3,}", phrase.lower())) - {"the", "and", "date", "acquisition", "value", "book", "was", "were", "revalued", "ltd"}
        best = max(names["s"]["asset"], key=lambda a: len(words & set(re.findall(r"[a-z]{3,}", a.lower()))), default=None)
        return best if best and words & set(re.findall(r"[a-z]{3,}", best.lower())) else None
    for s in sents:
        if not re.search(r"revalu|fair value|market value|valued at|taken at", s, re.I):
            continue
        A_ = r"(?:₹|rs\.?|inr)?\s*(\d[\d,]*(?:\.\d+)?)"
        m1 = re.search(r"(.+?)\(?\s*(?:book value|carrying (?:amount|value)|w\.?d\.?v\.?)\s*(?:of|:)?\s*" + A_ + r"\s*\)?\s*(?:was|were|is|are|has been|had been)?\s*(?:re-?valued|valued|taken|considered)\s*(?:at|to|as)\s*" + A_, s, re.I)
        m2 = re.search(r"(.+?)\s*(?:was|were|is|are|has been)\s*re-?valued\s*from\s*" + A_ + r"\s*to\s*" + A_, s, re.I)
        m3 = re.search(r"(?:fair|market) value of\s*(.+?)\s*(?:was|is|were)\s*" + A_ + r"\s*(?:as )?against\s*(?:its|a|the)?\s*book value\s*(?:of)?\s*" + A_, s, re.I)
        hit = m1 or m2
        if hit:
            phrase, book, fair = hit.group(1), _amt(hit.group(2)), _amt(hit.group(3))
        elif m3:
            phrase, fair, book = m3.group(1), _amt(m3.group(2)), _amt(m3.group(3))
        else:
            continue
        a = s_asset(phrase)
        if a is None or book is None or fair is None:
            continue
        word = re.findall(r"[a-z]{3,}", a.lower())[0]
        rate = next((mr.group(1) for x in sents if re.search(r"depreciat", x, re.I) and word in x.lower()
                     for mr in [re.search(r"([\d.]+)\s*%", x)] if mr), None)
        out.append(f"revalue: {a} | {_g(book)} | {_g(fair)}" + (f" | {rate}%" if rate else ""))
        facts.append(f"{a} revalued from {_m(book)} to {_m(fair)}" + (f", depreciation {rate}% a year" if rate else ""))

    # goods still in stock that one company bought from the other: the profit in them is unrealised
    STOCK = r"inventor|stock|unsold|remain(?:ed|ing)? (?:in hand|unsold)"
    MARGIN = [(r"cost\s*plus\s*([\d.]+)\s*%|([\d.]+)\s*%\s*(?:above|over|on|of)\s*cost|mark-?up of\s*([\d.]+)\s*%", "cost"),
              (r"([\d.]+)\s*%\s*(?:gross\s+)?(?:profit|margin)?\s*on\s*(?:the\s+)?(?:sales?|selling price|sale price|invoice price|turnover)|"
               r"(?:profit|margin) of\s*([\d.]+)\s*%\s*on\s*(?:sales?|selling price)", "sales")]

    def margin(s):
        for rx, basis in MARGIN:
            mm = re.search(rx, s, re.I)
            if mm:
                p = float(next(g for g in mm.groups() if g)) / 100
                return (p / (1 + p) if basis == "cost" else p), mm.group(0)
        return None
    stock_seen = set()
    for i, s in enumerate(sents):
        if not re.search(STOCK, s, re.I) or not re.search(r"bought|purchased|from|supplied|sold by", s, re.I):
            continue
        ms = re.search(r"(?:bought|purchased|supplied|received|acquired)\s+from\s+(.+?)(?:\s+(?:for|at|of|under|worth|which|costing)\b|[,:(]|$)", s, re.I) or \
            re.search(r"sold by\s+(.+?)(?:\s+(?:for|at|of)\b|[,:(]|$)", s, re.I)
        seller = co_of(ms.group(1)) if ms else None
        amts = _money(s)
        if seller is None or not amts:
            continue
        buyer = "h" if seller == "s" else "s"
        mg = margin(s) or next((margin(x) for x in sents[i + 1:i + 3] if margin(x)), None) or next((margin(x) for x in sents if margin(x)), None)
        if (amts[0], seller) in stock_seen:
            continue
        stock_seen.add((amts[0], seller))
        if mg is None:
            out.append(f"check note: I saw goods of {_g(amts[0])} in stock bought from the {'subsidiary' if seller == 's' else 'holding company'}, "
                       "but not the profit rate. How much of it is unrealised profit? Reply like: unrealised profit: 4,000 | sold by "
                       + seller)
            continue
        up = round(amts[0] * mg[0], 2)
        where = next((a for a in names[buyer]["asset"] if re.search(r"inventor|stock", a, re.I)), "")
        out.append(f"unrealised profit: {_g(up)} | sold by {seller}" + (f" | {where}" if where else ""))
        facts.append(f"goods of {_m(amts[0])} in stock bought from the {'subsidiary' if seller == 's' else 'holding company'} at {mg[1]}: "
                     f"unrealised profit {_m(up)}")

    # amounts one company owes the other
    owe_seen = set()
    for s in sents:
        sl = s.lower()
        if re.search(STOCK, sl) and not re.search(r"\bowe", sl):
            continue
        if not re.search(r"\bowes?\b|\bowing\b|due (?:from|to|by)|accepted by|payable to|receivable from|inter-?company|mutual", sl):
            continue
        amts = _money(s)
        if not amts:
            continue
        bills = bool(re.search(r"\bbills?\b", sl))
        arx = r"bills? receiv" if bills else r"receiv|debtor"
        lrx = r"bills? pay" if bills else r"payable|creditor"
        a = next((x for w in ("h", "s") for x in names[w]["asset"] if re.search(arx, x, re.I) and (bills or not re.search(r"bill", x, re.I))), None)
        lb = next((x for w in ("h", "s") for x in names[w]["liab"] if re.search(lrx, x, re.I) and (bills or not re.search(r"bill", x, re.I))), None)
        key = (amts[0], bills)
        if key in owe_seen:
            continue
        owe_seen.add(key)
        out.append(f"mutual owing: {_g(amts[0])} | {a or ''} | {lb or ''}")
        facts.append(f"{'bills' if bills else 'amount'} of {_m(amts[0])} owed between the two companies")

    D = r"(\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]{3,9}\.?,?\s+" + YR + r"|\d{1,2}\s*[-./]\s*\d{1,2}\s*[-./]\s*" + YR + r")"
    acq_txt = None
    m = re.search(r"since (?:its )?incorporation", low)
    if m:
        out.append("acquisition date: since incorporation")
    else:
        m = re.search(r"acquisition date\s*[:\-]?\s*" + D, t, re.I) or re.search(r"(?:acquired|purchased|bought)" + SENT + r"\bon\s+" + D, t, re.I)
        if m:
            acq_txt = m.group(1)
            out.append(f"acquisition date: {acq_txt}")
    m = re.search(r"(?:consolidation|balance sheet|reporting) date\s*[:\-]?\s*" + D, t, re.I) or re.search(r"\bas (?:at|on)\s+" + D, t, re.I) \
        or re.search(r"(?:year|period) end(?:ed|ing)?\s*(?:on)?\s*" + D, t, re.I)
    bs_txt = m.group(1) if m else None
    if not bs_txt:                                               # a date in the heading ('... Lata Ltd (subsidiary), 31.03.20X3')
        for ln in [x for x in t.splitlines() if x.strip()][:3]:
            dm = re.search(D, ln)
            if dm and dm.group(1) != acq_txt and not re.search(r"acqui|bought|purchased", ln, re.I):
                bs_txt = dm.group(1)
                break
    if bs_txt:
        out.append(f"balance sheet date: {bs_txt}")
    held = re.search(r"([\d,]+)\s+out of\s+([\d,]+)\s+(?:equity\s+)?shares", t, re.I) or \
        re.search(r"(?:acquired|purchased|bought|holds?|holding|owns)\s*:?\s+([\d,]+)\s+(?:fully paid\s+)?(?:equity\s+)?shares", t, re.I) or \
        re.search(r"investment in[^\n:=]*?\(\s*([\d,]+)\s*(?:fully paid\s+)?(?:equity\s+)?shares", t, re.I)
    pct = re.search(r"(?:acquired|purchased|bought|holds?)\s+([\d.]+)\s*%", t, re.I)
    face = re.search(r"face value\s*(?:of\s*)?(?:₹|rs\.?)?\s*(\d+(?:\.\d+)?)|(?:₹|rs\.?)\s*(\d+(?:\.\d+)?)\s*each|shares of\s*(?:₹|rs\.?)\s*(\d+(?:\.\d+)?)", t, re.I)
    cost = re.search(r"(?:total )?(?:investment|cost of (?:the )?(?:investment|shares)|at a cost|paid|consideration)" + SENT + r"(?:₹|rs\.?)\s*([\d,]+(?:\.\d+)?)", t, re.I) or \
        re.search(r"\bshares\b" + SENT + r"\bfor\s*(?:₹|rs\.?)\s*([\d,]+(?:\.\d+)?)", t, re.I)
    fv = next((g for g in face.groups() if g), None) if face else None
    if fv:
        out = [l + f" | {fv}" if re.match(r"[hs] capital: [\d.]+$", l) else l for l in out]
    inv = next((l for l in out if l.startswith("investment in s:")), None)
    if inv is None and cost:
        inv = f"investment in s: {cost.group(1)}"
        out.append(inv)
    # the subsidiary's number of shares written in its capital line ('Equity share capital (4,00,000 shares of Rs 10)'):
    # with figures in lakhs, capital / face value would not give the number of shares, so the % is worked out here
    s_sh = next((_amt(mm.group(1)) for lab, _ in items["s"] if re.search(r"capital", lab, re.I) and not re.search(r"preference", lab, re.I)
                 for mm in [re.search(r"([\d,]{3,})\s*(?:fully paid\s+)?(?:equity\s+)?shares", lab, re.I)] if mm), None)
    if inv and held and s_sh and _amt(held.group(1)):
        p = _amt(held.group(1)) / s_sh * 100
        out[out.index(inv)] = inv + f" | {_g(p)}%"
        facts.append(f"{held.group(1)} of the subsidiary's {_m(s_sh)} shares are held: {_m(p)}%")
    elif inv and (held or pct):
        out[out.index(inv)] = inv + (f" | {held.group(1)} shares" if held else f" | {pct.group(1)}%")
    if re.search(r"control\w*\s+(?:over\s+)?(?:the\s+)?(?:composition of\s+)?(?:its\s+|the\s+)?board", low):
        out.append("control note: board")
        facts.append("the holding company controls the board of directors")
    if len(out) < 4:
        return ""
    return "\n".join([WORDS_MARK] + out + [f"words fact: {f}" for f in facts])


# ---------------------------------------------------------------- analysis
def _find(items, rx, name=None):
    if name:
        for it in items:
            if _norm(it["name"]) == _norm(name):
                return it
    return next((it for it in items if re.search(rx, it["name"], re.I)), None) if rx else None


def _analyse(text):
    F = _parse(text)
    A, Q = list(F["notes"]), []
    if not F["n"]:
        return {"F": F, "A": A, "R": None, "Q": [("format", "Please give both balance sheets one fact per line, for example:\nholding: H Ltd\nsubsidiary: S Ltd\n"
                                                  "acquisition date: 1-7-2024\nbalance sheet date: 31-3-2025\nh capital: 1,50,000 | 10\n"
                                                  "h asset: PPE | 1,00,000\ninvestment in s: 1,26,000 | 8,000 shares\ns capital: 1,00,000 | 10\n"
                                                  "s reserve: Profit and loss | 40,000 | opening 30,000\ns asset: PPE | 1,30,000")]}
    if F["cap"]["h"] is None:
        Q.append(("h_capital", "What is the holding company's share capital? Reply like: h capital: 1,50,000 | 10"))
    if F["cap"]["s"] is None:
        Q.append(("s_capital", "What is the subsidiary's equity share capital and the face value of one share? Reply like: s capital: 1,00,000 | 10"))
    if F["cost"] is None:
        Q.append(("investment", "What did the holding company pay for the subsidiary's shares, and how many shares (or what %) does it hold? "
                                "Reply like: investment in s: 1,26,000 | 8,000 shares"))
    elif F["held"] is None and F["held_pct"] is None:
        Q.append(("holding", "How many of the subsidiary's shares (or what %) does the holding company hold? e.g. 8,000 shares or 80%"))
    if F["held"] is not None and F["held_pct"] is None and F["cap"]["s"] is not None and not F["face"]["s"]:
        Q.append(("s_face", "What is the face value of one share of the subsidiary? (needed to turn the number of shares into a %)"))
    if not F["asset"]["h"] or not F["asset"]["s"]:
        Q.append(("assets", "Please give the assets of both companies, one per line, like: h asset: PPE | 1,00,000 and s asset: PPE | 1,30,000"))
    # each company's balance sheet must tally (the holding's investment in S is one of its assets)
    for w, nm in (("h", "holding company"), ("s", "subsidiary")):
        if F["cap"][w] is None or not F["asset"][w]:
            continue
        a = sum(x["amt"] for x in F["asset"][w]) + (F["cost"] or 0 if w == "h" else 0)
        l = F["cap"][w] + sum(x["amt"] for x in F["res"][w]) + sum(x["amt"] for x in F["liab"][w]) + sum(p["amt"] for p in F["pref"] if p["who"] == w)
        if abs(a - l) > 0.5:
            Q.append((f"tally_{w}", f"The {nm}'s balance sheet does not tally: assets {_m(a)}" + (" (including the investment in the subsidiary)" if w == "h" else "")
                                    + f" but capital + reserves + liabilities {_m(l)} (difference {_m(abs(a - l))}). Please correct the wrong line."))
    # pre-acquisition split
    bs, acq = F["bs"], F["acq"]
    end = bs + timedelta(days=1) if bs else None
    start = None
    if end:
        try:
            start = date(end.year - 1, end.month, end.day)
        except ValueError:
            start = date(end.year - 1, end.month, end.day - 1)
    if acq == "start" and start:
        acq = start
    need_date = False
    for r in F["res"]["s"]:
        if r["pre"] is not None:
            continue
        if acq == "incorporation":
            r["pre"], r["how"] = 0.0, "held since incorporation: all post-acquisition"
        elif isinstance(acq, date) and bs and acq >= bs:
            r["pre"], r["how"] = r["amt"], "acquired on the balance sheet date: all pre-acquisition"
        elif isinstance(acq, date) and start and acq >= start and r["opening"] is not None:
            mo = _months(start, acq)
            r["pre"] = round(r["opening"] + (r["amt"] - r["opening"]) * mo / 12, 2)
            r["how"] = f"opening {_m(r['opening'])} + {round(mo, 2):g}/12 of this year's change {_m(r['amt'] - r['opening'])}" if mo else f"opening balance {_m(r['opening'])}"
        elif not (isinstance(acq, date) or acq == "incorporation") or not bs:
            need_date = True
        else:
            Q.append((f"pre_{_norm(r['name'])}", f"How much was the subsidiary's {r['name']} on the acquisition date? Reply like: "
                                                 f"s reserve at acquisition: {r['name']} | 25,000"))
    if need_date or (F["reval"] and not (isinstance(acq, date) and bs)) or (F["acq"] is None and not F["res"]["s"]):
        if bs and F["acq"] is None:                            # only the acquisition date is missing: ask just that
            Q.append(("dates", f"On what date did {F['hname'] or 'the holding company'} buy the shares of {F['sname'] or 'the subsidiary'}? "
                               "(needed to split its profits into before and after acquisition) Reply like: acquisition date: 1-7-2024 "
                               "(or 'acquisition date: since incorporation')"))
        else:
            Q.append(("dates", "When were the shares bought, and what is the balance sheet date? Reply like:\nacquisition date: 1-7-2024\n"
                               "balance sheet date: 31-3-2025\n(or 'acquisition date: since incorporation')"))
    if F["wq"] and not F["unreal"]:
        Q.append((f"unreal_rate_{F['wq'][0][-1]}", F["wq"][0]))        # the note ends with the seller: 'sold by s'

    for u in F["unreal"]:
        if u["by"] is None:
            Q.append(("unreal_by", f"Who sold the goods with the unrealised profit of {_m(u['amt'])}: the holding company (h) or the subsidiary (s)? "
                                   "Reply like: unrealised profit: 5,000 | sold by s"))
            break
    if Q:
        return {"F": F, "A": A, "R": None, "Q": _dedupe(Q)}
    # holding %
    s_shares = F["cap"]["s"] / F["face"]["s"] if F["face"]["s"] else None
    hp = F["held_pct"] if F["held_pct"] is not None else F["held"] / s_shares
    if not 0 < hp <= 1:
        return {"F": F, "A": A, "R": None, "Q": [("holding", f"The holding comes to {hp * 100:.2f}% of the subsidiary's shares, which is not possible. "
                                                             "Please check the shares held and the subsidiary's capital.")]}
    if hp <= 0.5 and F["board"]:
        A.append(f"The holding is only {hp * 100:.2f}%, but the problem says the holding company controls the board of directors. "
                 "Under AS 21 control of the board makes it a subsidiary, so it is consolidated.")
    elif hp <= 0.5:
        A.append(f"Warning: the holding is {hp * 100:.2f}% (not more than half). AS 21 consolidates only when there is control "
                 "(for example, control of the board). Consolidated as asked.")
    return _compute(F, A, hp, acq, end)


def _dedupe(Q):
    seen, out = set(), []
    for q in Q:
        if q[0] not in seen:
            seen.add(q[0])
            out.append(q)
    return out


def _compute(F, A, hp, acq, end):
    mp = round(1 - hp, 10)
    hname, sname = F["hname"] or "Holding Ltd", F["sname"] or "Subsidiary Ltd"
    Q = []
    years = _months(acq, end) / 12 if isinstance(acq, date) and end else 0.0
    # revaluation at acquisition and the extra depreciation since then
    rv = []
    for r in F["reval"]:
        gain = round(r["fair"] - r["book"], 2)
        dep = round(gain * r["rate"] * years, 2)
        tgt = _find(F["asset"]["s"], None, r["name"])
        if tgt is None:
            Q.append((f"reval_{_norm(r['name'])}", f"The revalued asset “{r['name']}” is not among the subsidiary's assets. Please give it as "
                                                   f"'s asset: {r['name']} | amount', or use the same name in both lines."))
        rv.append({**r, "gain": gain, "dep": dep, "years": years})
    gain_t, dep_t = round(sum(x["gain"] for x in rv), 2), round(sum(x["dep"] for x in rv), 2)
    s_pl = _find(F["res"]["s"], PL)
    h_pl = _find(F["res"]["h"], PL)
    up = round(sum(u["amt"] for u in F["unreal"] if u["by"] == "s"), 2)
    down = round(sum(u["amt"] for u in F["unreal"] if u["by"] == "h"), 2)
    # eliminations need a home
    for i, mu in enumerate(F["mutual"]):
        a = _find(F["asset"]["h"] + F["asset"]["s"], r"receiv|debtor|bills? receiv", mu["asset"])
        lb = _find(F["liab"]["h"] + F["liab"]["s"], r"payable|creditor|bills? pay", mu["liab"])
        if a is None or lb is None:
            Q.append((f"mutual_{i}", f"Which asset and which liability hold the mutual owing of {_m(mu['amt'])}? Reply like: "
                                     f"mutual owing: {_m(mu['amt'])} | Trade receivables | Trade payables"))
        mu["a_name"], mu["l_name"] = (a or {}).get("name"), (lb or {}).get("name")
    for i, u in enumerate(F["unreal"]):
        inv = _find(F["asset"]["h"] + F["asset"]["s"], r"inventor|stock", u["where"])
        if inv is None:
            Q.append((f"unreal_{i}", f"Which asset holds the goods with the unrealised profit of {_m(u['amt'])}? Reply like: "
                                     f"unrealised profit: {_m(u['amt'])} | sold by {u['by']} | Inventories"))
        u["a_name"] = (inv or {}).get("name")
    if Q:
        return {"F": F, "A": A, "R": None, "Q": Q}
    # analysis of the subsidiary's reserves
    rows = []
    for r in F["res"]["s"]:
        post = round(r["amt"] - r["pre"], 2)
        adj = 0.0
        if r is s_pl or (s_pl is None and r is F["res"]["s"][0]):
            adj = round(-dep_t - up, 2)
        rows.append({"name": r["name"], "closing": r["amt"], "pre": r["pre"], "post": post, "adj": adj, "how": r.get("how", "given")})
    if not F["res"]["s"] and (dep_t or up):
        rows.append({"name": "Profit and loss", "closing": 0.0, "pre": 0.0, "post": 0.0, "adj": round(-dep_t - up, 2), "how": "adjustments only"})
    pre_t = round(sum(x["pre"] for x in rows), 2)
    post_t = round(sum(x["post"] + x["adj"] for x in rows), 2)
    s_cap = F["cap"]["s"]
    pref_out = round(sum(p["amt"] for p in F["pref"] if p["who"] == "s"), 2)
    # cost of control
    cost_net = round(F["cost"] - F["pdiv"], 2)
    na_acq = round(s_cap + pre_t + gain_t, 2)
    coc = round(cost_net - hp * na_acq, 2)
    # minority interest
    mi = round(mp * (s_cap + pre_t + gain_t + post_t) + pref_out, 2)
    # consolidated lines: class, name, H, S, adjustment
    lines = {}

    def add(cls, name, h=0.0, s=0.0, adj=0.0):
        k = (cls, _norm(name))
        if k not in lines:
            lines[k] = {"cls": cls, "name": name, "h": 0.0, "s": 0.0, "adj": 0.0}
        L = lines[k]
        L["h"] += h
        L["s"] += s
        L["adj"] += adj

    add("cap", "Share capital", h=F["cap"]["h"])
    for p in F["pref"]:
        if p["who"] == "h":
            add("cap", p["name"], h=p["amt"])
    for r in F["res"]["h"]:
        a = r["amt"]
        if r is h_pl or (h_pl is None and r is F["res"]["h"][0] and re.search(PL, r["name"], re.I)):
            add("res", r["name"], h=a, adj=round(-down - (F["pdiv"] if F["pdiv_in_pl"] else 0), 2))
        else:
            add("res", r["name"], h=a)
    pl_name = h_pl["name"] if h_pl else "Profit and loss"
    if not h_pl and (down or (F["pdiv"] and F["pdiv_in_pl"])):
        add("res", pl_name, adj=round(-down - (F["pdiv"] if F["pdiv_in_pl"] else 0), 2))
    for x in rows:
        nm = pl_name if (re.search(PL, x["name"], re.I) and h_pl) else x["name"]
        add("res", nm, s=round(hp * x["post"], 2), adj=round(hp * x["adj"], 2))
    if coc < -0.005:
        add("res", "Capital reserve (on consolidation)", adj=-coc)
    add("mi", "Minority interest", adj=mi)
    for w in ("h", "s"):
        for x in F["liab"][w]:
            add("liab", x["name"], **{w: x["amt"]})
        for x in F["asset"][w]:
            add("asset", x["name"], **{w: x["amt"]})
    if coc > 0.005:
        add("asset", "Goodwill (on consolidation)", adj=coc)
    for x in rv:
        add("asset", x["name"], adj=round(x["gain"] - x["dep"], 2))
    for mu in F["mutual"]:
        add("asset", mu["a_name"], adj=-mu["amt"])
        add("liab", mu["l_name"], adj=-mu["amt"])
    for u in F["unreal"]:
        add("asset", u["a_name"], adj=-u["amt"])
    CB = []
    for L in lines.values():
        L["total"] = round(L["h"] + L["s"] + L["adj"], 2)
        L["h"], L["s"], L["adj"] = round(L["h"], 2), round(L["s"], 2), round(L["adj"], 2)
        CB.append(L)
    order = ["cap", "res", "mi", "liab", "asset"]
    CB.sort(key=lambda L: order.index(L["cls"]))
    tot = lambda cls: round(sum(L["total"] for L in CB if L["cls"] in cls), 2)   # noqa: E731
    assets, eql = tot(("asset",)), tot(("cap", "res", "mi", "liab"))
    neg = [L["name"] for L in CB if L["cls"] == "asset" and L["total"] < -0.5]
    if neg:
        A.append("Warning: these consolidated assets are negative after the eliminations: " + ", ".join(neg) + ".")
    # checks
    h_a = sum(x["amt"] for x in F["asset"]["h"]) + F["cost"]
    h_l = F["cap"]["h"] + sum(x["amt"] for x in F["res"]["h"]) + sum(x["amt"] for x in F["liab"]["h"]) + sum(p["amt"] for p in F["pref"] if p["who"] == "h")
    s_a = sum(x["amt"] for x in F["asset"]["s"])
    s_l = s_cap + sum(x["amt"] for x in F["res"]["s"]) + sum(x["amt"] for x in F["liab"]["s"]) + pref_out
    group_share_post = round(hp * post_t, 2)
    checks = [
        {"check": f"{hname}'s balance sheet tallies", "pass": abs(h_a - h_l) <= 0.5, "detail": f"{_m(h_a)} = {_m(h_l)}"},
        {"check": f"{sname}'s balance sheet tallies", "pass": abs(s_a - s_l) <= 0.5, "detail": f"{_m(s_a)} = {_m(s_l)}"},
        {"check": "Every reserve of the subsidiary = pre-acquisition + post-acquisition", "pass": all(abs(x["closing"] - x["pre"] - x["post"]) < 0.5 for x in rows), "detail": ""},
        {"check": "Holding's share + minority's share = subsidiary's net worth (after adjustments)",
         "pass": abs(hp * na_acq + group_share_post + mi - (s_cap + pre_t + gain_t + post_t + pref_out)) < 0.5,
         "detail": f"{_m(hp * na_acq)} + {_m(group_share_post)} + {_m(mi)}"},
        {"check": "Cost of control = cost - holding's share of net worth at acquisition", "pass": abs(coc - (cost_net - hp * na_acq)) < 0.5,
         "detail": f"{_m(cost_net)} - {_m(hp * na_acq)} = {_m(coc)}"},
        {"check": "Consolidated balance sheet tallies", "pass": abs(assets - eql) < 0.5, "detail": f"{_m(assets)} = {_m(eql)}"},
        {"check": "Investment in the subsidiary is removed (not in the consolidated balance sheet)", "pass": not any(re.search(r"investment in (?:s\b|subsidiary|" + re.escape(sname.split()[0].lower()) + ")", L["name"], re.I) for L in CB), "detail": ""},
    ]
    return {"F": F, "A": A, "Q": [], "R": {"hname": hname, "sname": sname, "hp": hp, "mp": mp, "rows": rows, "pre_t": pre_t, "post_t": post_t,
                                          "rv": rv, "gain_t": gain_t, "dep_t": dep_t, "up": up, "down": down, "cost": F["cost"], "pdiv": F["pdiv"],
                                          "cost_net": cost_net, "na_acq": na_acq, "coc": coc, "mi": mi, "pref_out": pref_out, "s_cap": s_cap,
                                          "CB": CB, "assets": assets, "eql": eql, "checks": checks, "acq": acq, "years": years}}


# ---------------------------------------------------------------- inputs
def _source_text(inputs):
    p = str(inputs.get("source") or "").strip().strip('"')
    if not p:
        return ""
    path = Path(p)
    if not path.is_file():
        return ""
    suf = path.suffix.lower()
    if suf in (".txt", ".md"):
        return path.read_text(encoding="utf-8", errors="replace")
    if suf in (".xlsx", ".xlsm", ".csv"):
        if suf == ".csv":                 # rows have different lengths here; pandas refuses that, the csv module does not
            import csv
            with open(path, newline="", encoding="utf-8-sig", errors="replace") as fh:
                rows = list(csv.reader(fh))
        else:
            rows = BD.sheet_rows(path)
        out, table = [], 0

        def cell(v):
            if isinstance(v, float) and v.is_integer():
                v = int(v)
            s = str(v).strip()
            return "" if s.lower() in ("nan", "none") else s
        for r in rows:
            full = [cell(v) for v in r]
            cells = [c for c in full if c]
            first = full[0].lower() if full else ""
            if cells and first in ("particulars", "particular", "items", "item", "details") and len(cells) >= 3 \
                    and not any(_amt(c) is not None for c in cells[1:]):
                # 24 Dec: two balance sheets side by side ("Particulars | Mehta Ltd | Nair Ltd"): keep the columns
                table = len(full[1:])
                out.append("particulars: " + " | ".join(full[1:3]))
                continue
            if cells and first in ("line", "label", "particulars", "item", "items"):
                if table:
                    out.append("end table")
                table = 0
                continue
            if table and full and full[0]:
                vals = (full[1:3] + ["", ""])[:2]
                out.append(full[0].rstrip(":") + ": " + " | ".join(v or "-" for v in vals) if any(vals) else full[0])
                continue
            if not cells:
                continue
            out.append(cells[0].rstrip(":") + ": " + " | ".join(cells[1:]) if len(cells) > 1 else cells[0])
        return "\n".join(out)
    return ""


def _answer_lines(qid, txt):
    txt = str(txt or "").strip()
    if "→" in txt:
        txt = txt.split("→")[-1].strip()
    lines = _split_lines(txt)
    if lines and all(_labelled(l) for l in lines):
        return lines
    one = " ".join(lines)
    if qid.startswith("pre_") and _amt(one) is not None:
        return [f"s reserve at acquisition: {qid[4:]} | {one}"]
    if qid == "s_face" and _amt(re.sub(r"(?i)each|per share", "", one)) is not None:
        return [f"s capital: | {_amt(re.sub(r'(?i)each|per share', '', one))}"]
    if qid == "holding":
        return [f"investment in s: {{cost}} | {one}"]
    if qid.startswith("unreal_rate") and _amt(one) is not None:  # a plain amount for the unrealised profit in stock
        return [f"unrealised profit: {one} | sold by {qid[-1]}"]
    if qid == "unreal_by":
        who = "s" if re.search(r"\bs\b|subsidiary|upstream", one.lower()) else "h"
        return ["unrealised profit by: " + who]
    if qid == "dates":
        ds = re.findall(DATE_RX, one)
        out = []
        if re.search(r"incorporat", one, re.I):
            out.append("acquisition date: since incorporation")
        if ds:
            out.append(f"acquisition date: {ds[0]}" if not out else f"balance sheet date: {ds[0]}")
        if len(ds) > 1:
            out.append(f"balance sheet date: {ds[1]}")
        return out
    return [l for l in lines if _labelled(l)]


def _answers(inputs):
    raw = inputs.get("answers") or ""
    if isinstance(raw, dict):
        return {str(k): str(v) for k, v in raw.items()}
    try:
        d = json.loads(raw) if str(raw).strip().startswith("{") else None
    except (ValueError, TypeError):
        d = None
    return {str(k): str(v) for k, v in d.items()} if isinstance(d, dict) else ({"_text": str(raw)} if str(raw).strip() else {})


def _full_text(inputs):
    base = "\n".join(p for p in (_source_text(inputs), str(inputs.get("question") or "")) if p and p.strip())
    if base.strip() and not re.search(r"(?im)^\s*(?:h|s|holding|subsidiary|parent|sub)\s+(?:assets?|liabilit\w*|capital|reserves?)\s*:", base):
        words = _from_words(base)
        if words:
            base = words + "\n" + base                    # the user's own labelled lines and answers come later and win
    extra = []
    for qid, a in _answers(inputs).items():
        extra += _split_lines(a) if qid == "_text" else _answer_lines(qid, a)
    if extra:
        F0 = _parse(base)
        fixed = []
        for l in extra:
            if "{cost}" in l:                           # "8,000 shares" answering the holding question keeps the given cost
                l = l.replace("{cost}", str(F0["cost"] or 0))
            m = re.match(r"s capital: \| (.+)$", l)
            if m:                                       # a face value answer keeps the given capital
                l = f"s capital: {F0['cap']['s'] or 0} | {m.group(1)}"
            m = re.match(r"unrealised profit by: (\w)$", l)
            if m:                                       # who sold: rewrite the unrealised profit lines with the seller
                for ln in _split_lines(base):
                    mm = LINE_RE.match(ln)
                    if mm and _kind(mm.group(1))[0] == "unreal" and not re.search(r"sold by|upstream|downstream", ln, re.I):
                        fixed.append(ln + f" | sold by {m.group(1)}")
                continue
            fixed.append(l)
        extra = fixed
        if any(_kind(LINE_RE.match(l).group(1))[0] == "unreal" for l in extra if LINE_RE.match(l)):
            base = "\n".join(l for l in _split_lines(base) if not (LINE_RE.match(l) and _kind(LINE_RE.match(l).group(1))[0] == "unreal"))
    return "\n".join([base] + extra) if extra else base


def ask(inputs, history=None, message=""):
    try:
        t = _full_text(inputs)
        return [(q, "need") for _, q in _analyse(t)["Q"]] if t.strip() else []
    except Exception:
        return []


def ready(inputs):
    try:
        t = _full_text(inputs)
        return bool(t.strip()) and not _analyse(t)["Q"]
    except Exception:
        return False


def known(inputs):
    try:
        F = _parse(_full_text(inputs))
    except Exception:
        return {}
    return {k: v for k, v in (("holding company", F["hname"]), ("subsidiary", F["sname"])) if v}


def typed_answers(inputs, message):
    """Answers typed in the chat ('25,000', '1-7-2024 and 31-3-2025', 'sold by s') -> the open questions. New answers JSON, or None."""
    msg = str(message or "").strip()
    if not msg:
        return None
    try:
        t = _full_text(inputs)
        if not t.strip():
            return None
        free = [q for q, _ in _analyse(t)["Q"]]
    except Exception:
        return None
    if not free or msg == str(inputs.get("question") or "").strip():
        return None
    if re.search(r"(?im)^\s*h(?:olding)?\s+assets?\s*:", msg) and re.search(r"(?im)^\s*s(?:ubsidiary)?\s+assets?\s*:", msg):
        return None                                   # a new problem, not answers
    msg = re.sub(r"(?im)^\s*my answers:?\s*$", "", msg).strip()
    parts = [p.strip() for p in re.split(r"(?m)^\s*(?:\d+[.)]|\(?[a-z]\)|[-*•])\s+", msg) if p.strip()]
    if len(parts) <= 1:
        parts = [msg]
    ans, changed = _answers(inputs), False
    for p in parts:
        if "→" in p:
            p = p.split("→")[-1].strip()
        lines = _split_lines(p)
        if lines and all(_labelled(l) for l in lines):
            pick = f"extra_{len(ans) + 1}"
        elif "dates" in free and re.search(DATE_RX + r"|incorporat", p):
            pick = "dates"
        elif "unreal_by" in free and re.search(r"\b(?:h|s|holding|subsidiary|parent|upstream|downstream)\b", p, re.I):
            pick = "unreal_by"
        elif "s_face" in free and re.fullmatch(r"(?:₹|rs\.?\s*)?[\d,]+(?:\.\d+)?\s*(?:/-)?\s*(?:each|per share)?", p.strip(), re.I):
            pick = "s_face"
        else:
            pick = next((q for q in free if q.startswith("pre_") or q == "holding"), None) or (free[0] if free else None)
        if pick is None:
            continue
        ans[pick] = p[:1000]
        changed = True
        if pick in free:
            free.remove(pick)
    return json.dumps(ans, ensure_ascii=False) if changed else None


# ---------------------------------------------------------------- Excel
def write_excel(R, path):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    MONEY = "#,##,##0.00;(#,##,##0.00)"
    B, BLUE, FILL = Font(bold=True), Font(color="0000FF"), PatternFill("solid", fgColor="DDEBF7")
    wb = Workbook()

    def head(ws, r, vals):
        for j, v in enumerate(vals, 1):
            c = ws.cell(r, j, v)
            c.font, c.fill = B, FILL

    def money(c):
        c.number_format = MONEY
        return c

    def widths(ws, w):
        for col, x in zip("ABCDEFGH", w):
            ws.column_dimensions[col].width = x

    ws = wb.active
    ws.title = "Summary"
    head(ws, 1, ["Figure", "Amount"])
    for i, (lab, v) in enumerate(R["summary_rows"], 2):
        ws.cell(i, 1, lab)
        money(ws.cell(i, 2, v))
    widths(ws, [52, 18])

    ws = wb.create_sheet("Consolidated BS")
    lab = {"cap": "Share capital", "res": "Reserves and surplus", "mi": "Minority interest", "liab": "Liabilities", "asset": "Assets"}
    head(ws, 1, ["Class", "Item", R["hname"], f"Group share of {R['sname']}" if False else R["sname"], "Adjustments", "Consolidated"])
    for i, L in enumerate(R["CB"], 2):
        ws.cell(i, 1, lab[L["cls"]])
        ws.cell(i, 2, L["name"])
        for j, k in ((3, "h"), (4, "s"), (5, "adj")):
            if L[k]:
                c = money(ws.cell(i, j, L[k]))
                if k in ("h", "s") and L["cls"] in ("liab", "asset", "cap"):
                    c.font = BLUE
        money(ws.cell(i, 6, f"=C{i}+D{i}+E{i}"))
    n = len(R["CB"]) + 1
    ws.cell(n + 2, 2, "Total equity & liabilities").font = B
    money(ws.cell(n + 2, 6, "=" + "+".join(f'SUMIF(A2:A{n},"{lab[c]}",F2:F{n})' for c in ("cap", "res", "mi", "liab")))).font = B
    ws.cell(n + 3, 2, "Total assets").font = B
    money(ws.cell(n + 3, 6, f'=SUMIF(A2:A{n},"Assets",F2:F{n})')).font = B
    ws.cell(n + 5, 2, "Reserves column D = holding's share of the subsidiary's post-acquisition balance; E = eliminations and adjustments.")
    widths(ws, [22, 40, 16, 18, 16, 18])

    ws = wb.create_sheet("Analysis of profits")
    head(ws, 1, ["Subsidiary reserve", "Closing", "Pre-acquisition", "Post-acquisition", "Adjustments", "How the split was made"])
    for i, x in enumerate(R["rows"], 2):
        ws.cell(i, 1, x["name"])
        money(ws.cell(i, 2, x["closing"])).font = BLUE
        money(ws.cell(i, 3, x["pre"]))
        money(ws.cell(i, 4, f"=B{i}-C{i}"))
        money(ws.cell(i, 5, x["adj"]))
        ws.cell(i, 6, x["how"])
    n = len(R["rows"]) + 1
    ws.cell(n + 1, 1, "Total").font = B
    for col in "BCDE":
        money(ws.cell(n + 1, " BCDE".index(col) + 1, f"=SUM({col}2:{col}{n})")).font = B
    r = n + 3
    for x in R["rv"]:
        ws.cell(r, 1, f"Revaluation of {x['name']}: gain {_m(x['gain'])}, extra depreciation {_m(x['gain'])} x {x['rate'] * 100:g}% x {x['years']:.2f} years = {_m(x['dep'])}")
        r += 1
    if R["up"]:
        ws.cell(r, 1, f"Unrealised profit on goods sold by the subsidiary (shared with the minority): {_m(R['up'])}")
    widths(ws, [34, 16, 16, 16, 16, 60])

    ws = wb.create_sheet("Cost of control")
    rows = [("Cost of investment", R["cost"]), ("Less: dividend out of pre-acquisition profit", -R["pdiv"]),
            ("Net cost", "=B2+B3"), (f"Share capital x {R['hp'] * 100:g}%", -R["hp"] * R["s_cap"]),
            (f"Pre-acquisition reserves x {R['hp'] * 100:g}%", -R["hp"] * R["pre_t"]), (f"Revaluation gain x {R['hp'] * 100:g}%", -R["hp"] * R["gain_t"]),
            ("Goodwill (capital reserve if negative)", "=B4+B5+B6+B7")]
    head(ws, 1, ["Item", "Amount"])
    for i, (a, v) in enumerate(rows, 2):
        ws.cell(i, 1, a).font = B if a.startswith(("Net", "Goodwill")) else Font()
        money(ws.cell(i, 2, round(v, 2) if isinstance(v, float) else v))
    ws.cell(10, 1, "Minority interest").font = B
    mrows = [(f"Share capital x {R['mp'] * 100:g}%", R["mp"] * R["s_cap"]), (f"Pre-acquisition reserves x {R['mp'] * 100:g}%", R["mp"] * R["pre_t"]),
             (f"Revaluation gain x {R['mp'] * 100:g}%", R["mp"] * R["gain_t"]), (f"Post-acquisition (after adjustments) x {R['mp'] * 100:g}%", R["mp"] * R["post_t"]),
             ("Preference capital held by outsiders", R["pref_out"])]
    for i, (a, v) in enumerate(mrows, 11):
        ws.cell(i, 1, a)
        money(ws.cell(i, 2, round(v, 2)))
    ws.cell(16, 1, "Minority interest").font = B
    money(ws.cell(16, 2, "=SUM(B11:B15)")).font = B
    widths(ws, [52, 18])

    ws = wb.create_sheet("Checks")
    head(ws, 1, ["Check", "Pass", "Detail"])
    for i, c in enumerate(R["checks"], 2):
        ws.cell(i, 1, c["check"])
        ws.cell(i, 2, "PASS" if c["pass"] else "FAIL")
        ws.cell(i, 3, c["detail"])
    i = len(R["checks"]) + 3
    ws.cell(i, 1, "Assumptions and notes").font = B
    for j, a in enumerate(R.get("assumptions", []), i + 1):
        ws.cell(j, 1, a)
    widths(ws, [80, 8, 50])
    wb.save(path)


# ---------------------------------------------------------------- run
def run(inputs, outdir):
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    text, sample = _full_text(inputs), False
    if not text.strip():
        text, sample = SAMPLE, True
    X = _analyse(text)
    A = list(X["A"])
    if sample:
        A.insert(0, "No problem was given, so this is a worked sample (ICAI style: H Ltd and S Ltd). Type your own problem in the same format.")
    if WORDS_MARK in text:                                  # show what was read from the user's words, so a misreading is easy to spot
        got = [l for l in text.split(WORDS_MARK, 1)[1].strip().splitlines() if LINE_RE.match(l)]
        got = got[:next((i for i, l in enumerate(got) if not _labelled(l) or l.lstrip().startswith(("-", "*", "#"))), len(got))]
        facts = [l.split(":", 1)[1].strip() for l in got if l.startswith("words fact:")]
        got = [l for l in got if not l.startswith(("words fact:", "check note:", "control note:"))]
        if facts:
            A.insert(0, "From the notes in your text I used: " + "; ".join(facts) + ".")
        A.insert(0, "I read these facts from your text (tell me if any is wrong): " + "; ".join(got))
    A.append("AS 21 applies to companies that do not follow Ind AS; under Ind AS, consolidation follows Ind AS 110.")
    if X["Q"]:
        qtext = [q for _, q in X["Q"]]
        return {"summary": f"I need {len(qtext)} answer(s) before I can prepare the consolidated balance sheet.", "files": [], "checks": [], "numbers": {},
                "assumptions": A, "questions": qtext, "qcard": [{"id": i, "kind": "text", "options": [], "text": q} for i, q in X["Q"]],
                "relevant_inputs": ["question", "source"]}
    R = X["R"]
    R["assumptions"] = A
    coc = R["coc"]
    res_total = round(sum(L["total"] for L in R["CB"] if L["cls"] == "res"), 2)
    numbers = {"holding_pct": round(R["hp"] * 100, 4), "goodwill": round(max(coc, 0), 2), "capital_reserve": round(max(-coc, 0), 2),
               "minority_interest": R["mi"], "pre_acquisition": R["pre_t"], "post_acquisition": R["post_t"], "reserves_and_surplus": res_total,
               "consolidated_total": R["assets"]}
    labels = {"holding_pct": "Holding company's share (%)", "goodwill": "Goodwill on consolidation", "capital_reserve": "Capital reserve on consolidation",
              "minority_interest": "Minority interest", "pre_acquisition": "Subsidiary's pre-acquisition reserves",
              "post_acquisition": "Subsidiary's post-acquisition reserves (after adjustments)", "reserves_and_surplus": "Consolidated reserves and surplus",
              "consolidated_total": "Consolidated balance sheet total"}
    R["summary_rows"] = [(labels[k], v) for k, v in numbers.items()]
    xl = outdir / "consolidation.xlsx"
    write_excel(R, xl)
    lines = [f"Consolidated balance sheet of {R['hname']} and its subsidiary {R['sname']} (AS 21). Holding {R['hp'] * 100:g}%, minority {R['mp'] * 100:g}%.",
             (f"Goodwill on consolidation: ₹{_m(coc)}." if coc > 0.005 else f"Capital reserve on consolidation: ₹{_m(-coc)}." if coc < -0.005 else "No goodwill or capital reserve."),
             f"Minority interest: ₹{_m(R['mi'])}.",
             f"Subsidiary's reserves: pre-acquisition ₹{_m(R['pre_t'])}, post-acquisition ₹{_m(R['post_t'])} (after adjustments).",
             f"Consolidated reserves and surplus: ₹{_m(res_total)}.", f"Consolidated balance sheet total: ₹{_m(R['assets'])}."]
    ok = sum(c["pass"] for c in R["checks"])
    lines.append(f"Checks: {ok} of {len(R['checks'])} pass." + ("" if ok == len(R["checks"]) else " Please look at the failed checks."))
    return {"summary": "\n".join(lines), "files": [str(xl)], "checks": R["checks"], "numbers": numbers, "assumptions": A}


# ---------------------------------------------------------------- gold tests (ICAI AS 21 illustrations, verified by hand)
I10 = """holding: H Ltd
subsidiary: S Ltd
balance sheet date: 31-3-20X1
acquisition date: 31-3-20X1
h capital: 5,00,000 | 10
h reserve: Profit and loss | 2,00,000
h liability: Trade payables | 1,75,000
h asset: PPE | 5,00,000
h asset: Current assets | 1,55,000
investment in s: 2,20,000 | 20,000 shares
s capital: 2,50,000 | 10
s reserve: Profit and loss | 1,00,000
s liability: Trade payables | 50,000
s asset: PPE | 3,00,000
s asset: Current assets | 1,00,000"""

I12 = """holding: Virat Ltd
subsidiary: Anushka Ltd
balance sheet date: 31-3-20X1
acquisition date: since incorporation
h capital: 6,00,000 | 10
h reserve: General reserve | 1,00,000
h liability: Long term borrowings | 2,00,000
h liability: Trade payables | 1,00,000
h asset: Property, plant and equipment | 4,00,000
h asset: Inventories | 1,60,000
h asset: Trade receivables | 80,000
h asset: Cash and cash equivalents | 40,000
investment in s: 3,20,000 | 32,000 shares
s capital: 4,00,000 | 10
s reserve: General reserve | 1,00,000
s liability: Long term borrowings | 1,00,000
s liability: Trade payables | 1,00,000
s asset: Property, plant and equipment | 3,00,000
s asset: Inventories | 2,00,000
s asset: Trade receivables | 1,40,000
s asset: Cash and cash equivalents | 60,000"""

I13 = """holding: H Ltd
subsidiary: S Ltd
balance sheet date: 31st March, 20X1
acquisition date: 1st April, 20X0
h capital: 6,00,000 | 100
h reserve: General reserve | 2,00,000
h reserve: Profit and loss | 1,00,000
h liability: Trade payables | 1,50,000
h asset: Machinery | 3,00,000
h asset: Furniture | 1,50,000
h asset: Non-current investments | 4,40,000
investment in s: 1,60,000 | 800 shares
s capital: 1,00,000 | 100
s reserve: General reserve | 75,000 | at acquisition 25,000
s reserve: Profit and loss | 25,000 | at acquisition 15,000
s liability: Trade payables | 57,000
s asset: Machinery | 90,000
s asset: Furniture | 17,000
s asset: Non-current investments | 1,50,000
s revalue: Machinery | 1,00,000 | 1,50,000 | 10%
s revalue: Furniture | 20,000 | 15,000 | 15%"""

I8 = """holding: A Ltd
subsidiary: B Ltd
balance sheet date: 31-3-20X2
acquisition date: start of year
h capital: 6,000 | 10
h reserve: General reserve | 1,200
h reserve: Profit and loss | 1,020
h liability: Trade payables | 3,850
h liability: Dividend payable | 600
h asset: Goodwill | 100
h asset: Property, plant and equipment | 3,850
h asset: Other investments | 932.5
h asset: Inventory | 1,900
h asset: Trade receivables | 600
h asset: Cash and bank | 600
investment in s: 4,687.5 | 75%
pre-acquisition dividend: 375 | credited to h profit and loss
s capital: 5,000 | 10
s pref capital: 6% Preference share capital | 1,000
s reserve: General reserve | 800 | opening 800
s reserve: Profit and loss | 1,790 | opening 1,000
s liability: Trade payables | 3,410
s liability: Dividend payable | 500
s asset: Goodwill | 20
s asset: Property, plant and equipment | 2,750
s asset: Investment | 1,100
s asset: Inventory | 4,150
s asset: Trade receivables | 4,080
s asset: Cash and bank | 400"""


# 24 Dec: the user's own chat (Illus 11 typed in plain English) - the card asked for figures that were in the text
USER_I11 = "I want to prepare a Consolidated Balance Sheet of H Ltd. (Holding Company) and S Ltd. (Subsidiary Company) as at 31 March 20X2, following Accounting Standard AS 21.\n\nH Ltd. acquired 8,000 equity shares of S Ltd. on 1 July 20X1. Each share has a face value of ₹10. The total investment recorded by H Ltd. is ₹1,26,000.\n\n**1. Balance Sheet of H Ltd.**\n\n- Equity Share Capital: ₹1,50,000\n- General Reserve / Profit and Loss Balance: ₹50,000\n- Trade Payables: ₹1,00,000\n- Property, Plant and Equipment: ₹1,00,000\n- Current Assets: ₹74,000\n- Investment in S Ltd.: ₹1,26,000\n\n**2. Balance Sheet of S Ltd.**\n\n- Equity Share Capital: ₹1,00,000\n- Profit and Loss Balance (Closing): ₹40,000\n- Profit and Loss Balance (Opening): ₹30,000\n- Trade Payables: ₹60,000\n- Property, Plant and Equipment: ₹1,30,000\n- Current Assets: ₹70,000\n\n**3. Additional Information**\n\n- Acquisition date: 1 July 20X1.\n- Consolidation date: 31 March 20X2.\n- H Ltd. acquired 8,000 out of 10,000 equity shares of S Ltd.\n- Assume the subsidiary's profits accrued evenly throughout the year, unless further information is required.\n- No information has been provided about asset revaluation, intercompany balances, unrealised profits, dividends or contingent liabilities.\n\n**4. Tasks**\n\nPrepare the Consolidated Balance Sheet as per AS 21.\n\nCalculate:\n1. Holding company's percentage of ownership.\n2. Pre-acquisition and post-acquisition profits.\n3. Goodwill or Capital Reserve on consolidation.\n4. Minority Interest (Non-controlling Int\n"

I10_WORDS = """Prepare the consolidated balance sheet of P Ltd. (holding company) and Q Ltd. (subsidiary) as at 31st March, 20X1.
P Ltd. acquired 20,000 equity shares of Q Ltd. on 31st March, 20X1 at a cost of Rs 2,20,000. Shares of Rs 10 each.
Balance Sheet of P Ltd.
Share capital - 5,00,000
Profit and loss account - 2,00,000
Trade payables - 1,75,000
PPE - 5,00,000
Investment in Q Ltd. - 2,20,000
Current assets - 1,55,000
Balance Sheet of Q Ltd.
Share capital - 2,50,000
Profit and loss account - 1,00,000
Trade payables - 50,000
PPE - 3,00,000
Current assets - 1,00,000"""


def tests():
    import csv
    import tempfile
    out = []
    tmp = Path(tempfile.mkdtemp())

    def chk(name, cond, detail=""):
        out.append((name, bool(cond), detail))

    def near(a, b):
        return a is not None and abs(a - b) < 0.5

    def line(R, name, cls=None):
        return next((L["total"] for L in R["CB"] if _norm(L["name"]) == _norm(name) and (cls is None or L["cls"] == cls)), None)

    def allok(r):
        return r["checks"] and all(c["pass"] for c in r["checks"])

    # Illus 10 - acquired on the balance sheet date: capital reserve
    r = run({"question": I10}, tmp)
    N = r["numbers"]
    R = _analyse(I10)["R"]
    chk("I10 capital reserve 60,000; MI 70,000", near(N.get("capital_reserve"), 60000) and near(N["minority_interest"], 70000), r["summary"][:200])
    chk("I10 R&S 2,60,000; payables 2,25,000; PPE 8,00,000; total 10,55,000", near(N["reserves_and_surplus"], 260000) and near(line(R, "Trade payables"), 225000)
        and near(line(R, "PPE"), 800000) and near(N["consolidated_total"], 1055000), str(N))
    chk("I10 all checks pass; Excel written", allok(r) and Path(r["files"][0]).is_file(), str([c for c in r["checks"] if not c["pass"]]))
    # Illus 11 (the sample) - bought mid-year: time basis
    r = run({"question": SAMPLE}, tmp)
    N = r["numbers"]
    R = _analyse(SAMPLE)["R"]
    chk("I11 pre-acquisition 30,000 + 3/12 x 10,000 = 32,500", near(N.get("pre_acquisition"), 32500), str(N))
    chk("I11 goodwill 20,000; MI 28,000; P&L 56,000; total 3,94,000", near(N["goodwill"], 20000) and near(N["minority_interest"], 28000)
        and near(line(R, "Profit and loss"), 56000) and near(N["consolidated_total"], 394000) and allok(r), str(N))
    chk("empty input -> sample", "worked sample" in " ".join(run({}, tmp)["assumptions"]))
    # Illus 11 + mutual owing + unrealised profit (upstream / downstream)
    up = SAMPLE + "\nmutual owing: 20,000 | Current assets | Trade payables\nunrealised profit: 5,000 | sold by s | Current assets"
    r = run({"question": up}, tmp)
    R = _analyse(up)["R"]
    chk("upstream: P&L 52,000; MI 27,000; CA 1,19,000; payables 1,40,000; total 3,69,000", near(line(R, "Profit and loss"), 52000) and near(r["numbers"]["minority_interest"], 27000)
        and near(line(R, "Current assets"), 119000) and near(line(R, "Trade payables"), 140000) and near(r["numbers"]["consolidated_total"], 369000) and allok(r), str(r["numbers"]))
    dn = up.replace("sold by s", "sold by h")
    r = run({"question": dn}, tmp)
    R = _analyse(dn)["R"]
    chk("downstream: P&L 51,000; MI 28,000; total 3,69,000", near(line(R, "Profit and loss"), 51000) and near(r["numbers"]["minority_interest"], 28000)
        and near(r["numbers"]["consolidated_total"], 369000) and allok(r), str(r["numbers"]))
    # Illus 12 - since incorporation
    r = run({"question": I12}, tmp)
    N = r["numbers"]
    R = _analyse(I12)["R"]
    chk("I12 no goodwill; MI 1,00,000; GR 1,80,000; total 13,80,000", N["goodwill"] == 0 and N["capital_reserve"] == 0 and near(N["minority_interest"], 100000)
        and near(line(R, "General reserve"), 180000) and near(N["consolidated_total"], 1380000) and allok(r), str(N))
    chk("I12 line items: inventories 3,60,000; receivables 2,20,000; cash 1,00,000; borrowings 3,00,000", near(line(R, "Inventories"), 360000) and near(line(R, "Trade receivables"), 220000)
        and near(line(R, "Cash and cash equivalents"), 100000) and near(line(R, "Long term borrowings"), 300000))
    # Illus 13 - revaluation with extra depreciation
    r = run({"question": I13}, tmp)
    N = r["numbers"]
    R = _analyse(I13)["R"]
    chk("I13 goodwill 12,000; MI 48,150", near(N.get("goodwill"), 12000) and near(N["minority_interest"], 48150), str(N))
    chk("I13 GR 2,40,000; P&L 1,04,600; R&S 3,44,600", near(line(R, "General reserve"), 240000) and near(line(R, "Profit and loss"), 104600) and near(N["reserves_and_surplus"], 344600), str(R["CB"])[:300])
    chk("I13 machinery 4,35,000 + furniture 1,62,750 = PPE 5,97,750; investments 5,90,000", near(line(R, "Machinery"), 435000) and near(line(R, "Furniture"), 162750)
        and near(line(R, "Non-current investments"), 590000))
    chk("I13 payables 2,07,000; total 11,99,750; all checks pass", near(line(R, "Trade payables"), 207000) and near(N["consolidated_total"], 1199750) and allok(r), str(N))
    # Illus 8 - preference shares with outsiders, pre-acquisition dividend (Rs 000)
    r = run({"question": I8}, tmp)
    N = r["numbers"]
    chk("I8 pre 1,800; post 790; MI 2,897.5; capital reserve 787.5", near(N.get("pre_acquisition"), 1800) and near(N["post_acquisition"], 790)
        and near(N["minority_interest"], 2897.5) and near(N["capital_reserve"], 787.5) and allok(r), str(N))
    # a problem written in plain words (24 Dec: user's chat)
    r = run({"question": USER_I11}, tmp)
    N = r["numbers"]
    chk("user's plain-English Illus 11: no questions; goodwill 20,000; MI 28,000; reserves 56,000; total 3,94,000",
        not r.get("questions") and near(N.get("goodwill"), 20000) and near(N.get("minority_interest"), 28000) and near(N.get("reserves_and_surplus"), 56000)
        and near(N.get("consolidated_total"), 394000) and allok(r), (r.get("questions"), N))
    chk("plain words: names H Ltd / S Ltd read; what was read is listed for the user", r["summary"].startswith("Consolidated balance sheet of H Ltd and its subsidiary S Ltd")
        and r["assumptions"][0].startswith("I read these facts from your text"), r["summary"][:90])
    r = run({"question": I10_WORDS}, tmp)
    chk("Illus 10 written another way (Rs, ' - ' separators, 'at a cost of'): capital reserve 60,000; total 10,55,000",
        near(r["numbers"].get("capital_reserve"), 60000) and near(r["numbers"].get("consolidated_total"), 1055000), (r.get("questions"), r["numbers"]))
    miss = USER_I11.replace("- Profit and Loss Balance (Opening): ₹30,000\n", "")
    r = run({"question": miss}, tmp)
    chk("plain words with the opening balance missing: asks only for that (not for capital or investment)",
        len(r.get("questions") or []) == 1 and "acquisition date" in r["questions"][0], r.get("questions"))

    # questions, answers and guards
    nodate = "\n".join(l for l in SAMPLE.splitlines() if not l.startswith("acquisition date"))
    r = run({"question": nodate}, tmp)
    chk("acquisition date missing -> dates question, no files", any(q["id"] == "dates" for q in r.get("qcard", [])) and not r["files"], r["summary"])
    ta = typed_answers({"question": nodate}, "bought on 1-7-20X1")
    chk("typed date answers the dates question", ta and "dates" in json.loads(ta), str(ta))
    r = run({"question": nodate, "answers": ta or ""}, tmp)
    chk("answers flow: date -> goodwill 20,000", near(r["numbers"].get("goodwill"), 20000), r["summary"][:150])
    early = I13.replace(" | at acquisition 25,000", "")
    r = run({"question": early}, tmp)
    q = next((q for q in r.get("qcard", []) if q["id"].startswith("pre_")), None)
    chk("reserve at acquisition unknown (bought in an earlier year) -> question", q is not None and "General reserve" in q["text"], str(r.get("questions")))
    ta = typed_answers({"question": early}, "25,000")
    r = run({"question": early, "answers": ta or ""}, tmp)
    chk("typed '25,000' answers it -> goodwill 12,000", near(r["numbers"].get("goodwill"), 12000), str(ta))
    nob = up.replace(" | sold by s", "")
    r = run({"question": nob}, tmp)
    chk("unrealised profit without the seller -> question, not a guess", any(q["id"] == "unreal_by" for q in r.get("qcard", [])), r["summary"])
    ta = typed_answers({"question": nob}, "the subsidiary sold them")
    r = run({"question": nob, "answers": ta or ""}, tmp)
    chk("typed 'the subsidiary sold them' -> upstream result P&L 52,000", near(line(_analyse(_full_text({"question": nob, "answers": ta or ""}))["R"], "Profit and loss"), 52000)
        if r["files"] else False, str(ta))
    bad = I10.replace("h asset: PPE | 5,00,000", "h asset: PPE | 5,10,000")
    r = run({"question": bad}, tmp)
    chk("holding BS not tallying -> question with difference 10,000", any(q["id"] == "tally_h" and "10,000" in q["text"] for q in r.get("qcard", [])), r["summary"])
    r = run({"question": I10.replace("investment in s: 2,20,000 | 20,000 shares", "investment in s: 2,20,000")}, tmp)
    chk("shares held missing -> question", any(q["id"] == "holding" for q in r.get("qcard", [])), r["summary"])
    r = run({"question": SAMPLE.replace("8,000 shares", "18,000 shares")}, tmp)
    chk("holding over 100% -> question", any(q["id"] == "holding" for q in r.get("qcard", [])), r["summary"])
    r = run({"question": SAMPLE.replace("8,000 shares", "4,000 shares")}, tmp)
    chk("holding 40% -> runs with a control warning", any("control" in a for a in r["assumptions"]), r["summary"][:100])
    r = run({"question": I13.replace("s revalue: Furniture", "s revalue: Fixtures")}, tmp)
    chk("revalued asset not found -> question", any(q["id"].startswith("reval_") for q in r.get("qcard", [])), r["summary"])
    r = run({"question": "Please consolidate H and S"}, tmp)
    chk("free text with no lines -> format question", any(q["id"] == "format" for q in r.get("qcard", [])))
    chk("dates: 31st March, 20X1 / 1-7-2024 / 1 April 2024", _date("31st March, 20X1") == date(2001, 3, 31) and _date("1-7-2024") == date(2024, 7, 1) and _date("1 April 2024") == date(2024, 4, 1))
    chk("ready(): full sample True, empty False", ready({"question": SAMPLE}) and not ready({}))
    chk("known() reads names", known({"question": SAMPLE}).get("subsidiary") == "S Ltd")
    p = tmp / "virat.csv"
    with open(p, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["Line", "Value"])
        for ln in I12.splitlines():
            lab, _, rest = ln.partition(":")
            w.writerow([lab] + [x.strip() for x in rest.split("|")])
    r = run({"source": str(p)}, tmp)
    chk("CSV source gives the same I12 answer", near(r["numbers"].get("consolidated_total"), 1380000), r["summary"][:150])
    # 24 Dec test sets: 10 problems in different formats (plain English, Excel side by side, CSV, half-finished work,
    # lakhs with a debit balance, markdown table, invoices, not tallying, 40% with board control, Excel lines)
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import _consolidation_testsets as TS
    ts = tmp / "sets"
    EXP = TS.build(ts)
    KEYS = ("goodwill", "capital_reserve", "minority_interest", "reserves_and_surplus", "consolidated_total")
    for nm, e in EXP.items():
        p = ts / nm
        if nm.startswith("07_"):
            inp = {"question": "\n\n".join(f.read_text(encoding="utf-8") for f in [p] + sorted(x for x in p.parent.iterdir() if x != p))}
        elif p.suffix in (".txt", ".md"):
            inp = {"question": p.read_text(encoding="utf-8")}
        else:
            inp = {"source": str(p), "question": "Prepare the consolidated balance sheet"}
        r = run(inp, tmp / "o")
        if "expect_question" in e:
            qs = r.get("qcard") or []
            ok = bool(qs) and (e["expect_question"].split()[-1] in " ".join(q["text"] for q in qs).lower()
                               or (e["expect_question"] == "acquisition date" and qs[0]["id"] == "dates"))
            if ok and "after_answer" in e:
                r = run(dict(inp, answers=json.dumps({qs[0]["id"]: e["after_answer"]})), tmp / "o")
                ok = not r.get("questions") and all(near(r["numbers"].get(k), e[k]) for k in KEYS if k in e)
            chk(f"test set {nm}: asks ({e['expect_question']})", ok and len(qs) == 1, [q["text"][:80] for q in qs])
        else:
            bad = [(k, (r.get("numbers") or {}).get(k), e[k]) for k in KEYS if k in e and not (r.get("numbers") or {}).get(k) is not None
                   or k in e and abs(((r.get("numbers") or {}).get(k) or 0) - e[k]) > 0.05]
            if "expect_warning" in e and not any(e["expect_warning"] in a.lower() for a in r.get("assumptions") or []):
                bad.append("no control note")
            if nm.startswith("07_"):                                # the same stock without its profit rate: ask, then a plain amount
                r2 = run({"question": inp["question"].replace("Price basis: cost plus 20%", "")}, tmp / "o")
                q2 = r2.get("qcard") or []
                r3 = run({"question": inp["question"].replace("Price basis: cost plus 20%", ""),
                          "answers": json.dumps({q2[0]["id"]: "4,000"})}, tmp / "o") if q2 else {}
                chk("stock bought from S with no profit rate -> asks; '4,000' finishes it",
                    len(q2) == 1 and q2[0]["id"] == "unreal_rate_s" and near((r3.get("numbers") or {}).get("consolidated_total"), e["consolidated_total"]),
                    [q["text"][:90] for q in q2] + [r3.get("questions")])
            chk(f"test set {nm}", not r.get("questions") and not bad and all(c["pass"] for c in r.get("checks") or []),
                bad or r.get("questions"))
    return out


if __name__ == "__main__":
    res = tests()
    for n, ok, d in res:
        if not ok:
            print("FAIL", n, "|", str(d)[:300])
    print(f"{sum(1 for x in res if x[1])}/{len(res)} pass")
