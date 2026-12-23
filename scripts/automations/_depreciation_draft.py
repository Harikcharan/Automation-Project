"""Depreciation schedule: Companies Act (Schedule II, SLM / WDV) and Income-tax (block of assets, section 32).

Three ways in:
  * a typed question  -> "Machinery bought on 1 April 2023 for Rs 5,00,000, installation Rs 20,000, life 10 years,
                         scrap value Rs 20,000. Charge SLM. Prepare the machinery account for 3 years."
                         Purchases, installation / freight added to cost, residual value, life, rate, method, sales,
                         income-tax block openings and "put to use" dates are all read from the text.
  * a file            -> a fixed asset register (CSV / Excel) with columns like Asset, Class, Cost, Date put to use,
                         Residual, Life, Rate, Method, Opening accumulated depreciation, Sale date, Sale proceeds.
  * nothing           -> a worked sample plus an input template.

Anything the card cannot decide (a missing cost or date, an unknown asset type, SLM or WDV, how many years) comes back as a
question card; the answer is fed in and the schedule is redone.
"""

import calendar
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
    "id": "depreciation", "title": "Depreciation schedule (Companies Act / Income-tax)", "category": "Accounting",
    "summary": "Depreciation as per the Companies Act (Schedule II useful lives, SLM or WDV) and the Income-tax Act (block of "
               "assets, half rate under 180 days, capital gain on a block). Type the question as it is, or upload the fixed "
               "asset register. Asks when a cost, date, method or life is missing.",
    "inputs": [
        {"name": "question", "label": "Question / facts (type the problem as it is)", "type": "text", "default": ""},
        {"name": "source", "label": "Fixed asset register (CSV / Excel)", "type": "file", "default": ""},
        {"name": "basis", "label": "Which law", "type": "choice", "options": ["both", "Companies Act", "Income-tax"], "default": "both"},
        {"name": "method", "label": "Method (Companies Act)", "type": "choice", "options": ["auto", "SLM", "WDV"], "default": "auto"},
        {"name": "year_end", "label": "Up to which year (e.g. 2025-26 or 31-03-2026)", "type": "text", "default": ""},
        {"name": "residual_pct", "label": "Residual value % when not given", "type": "number", "default": 5},
        {"name": "answers", "label": "answers", "type": "hidden", "default": ""},
    ],
    "example": "Machinery bought on 1 April 2023 for Rs 5,00,000; installation Rs 20,000; useful life 10 years; scrap value "
               "Rs 20,000; SLM. Prepare the machinery account for 3 years.",
}

# key: (label, keyword regex, Schedule II life, IT block, IT rate)   -- most specific first
CLASSES = [
    ("goodwill", "Goodwill", r"goodwill", None, "Goodwill (not depreciable)", 0.0),
    ("land", "Land", r"\bland\b(?!\s*(?:and|&)\s*build)", None, "Land (not depreciable)", 0.0),
    ("factory_building", "Factory building", r"factory\s*(?:building|shed|premises)", 30, "Building", 0.10),
    ("residential", "Residential building", r"residential|staff quarters|\bquarters\b|\bflat\b|\bhouse\b", 60, "Building (residential)", 0.05),
    ("building", "Building", r"building|premises|godown|warehouse|\bshed\b|\boffice\s+(?:space|block)", 60, "Building", 0.10),
    ("server", "Servers and networks", r"server|network", 6, "Computers and software", 0.40),
    ("computer", "Computers / laptops / software", r"computer|laptop|desktop|software|printer|\bit equipment", 3, "Computers and software", 0.40),
    ("hire_vehicle", "Vehicles used on hire", r"taxi|on hire|hiring business|for hire", 6, "Motor vehicles on hire", 0.30),
    ("two_wheeler", "Two-wheeler", r"scooter|motor\s*cycle|motorbike|\bbike\b|two[\s-]*wheeler", 10, "Plant and machinery", 0.15),
    ("car", "Motor car", r"motor\s*car|\bcars?\b|\bjeep\b|\bsuv\b", 8, "Plant and machinery", 0.15),
    ("lorry", "Lorry / bus / vehicle", r"lorry|lorries|truck|\bbus\b|tempo|vehicle|van\b", 8, "Plant and machinery", 0.15),
    ("furniture", "Furniture and fittings", r"furniture|fixture|fitting|\btables?\b|chairs?|cupboard|almirah", 10, "Furniture and fittings", 0.10),
    ("electrical", "Electrical installations", r"electrical|wiring|\bfans?\b", 10, "Furniture and fittings", 0.10),
    ("office", "Office equipment", r"office equipment|air[\s-]*condition|\bac\b|telephone|mobile|photocop|xerox|projector", 5, "Plant and machinery", 0.15),
    ("plant", "Plant and machinery", r"plant|machine|machinery|equipment|generator|\btools?\b|lathe|boiler|dg set", 15, "Plant and machinery", 0.15),
    ("intangible", "Intangible asset", r"patent|trade\s*mark|copyright|licen[cs]e|intangible|know[\s-]*how|franchise", None, "Intangible assets", 0.25),
]
CLS = {c[0]: c for c in CLASSES}
WORDNUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
           "twelve": 12, "fifteen": 15, "twenty": 20, "thirty": 30}
MONTHS = r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?"
DATE_RX = re.compile(
    r"\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}|\d{4}-\d{2}-\d{2}|\d{1,2}[-\s]?(?:" + MONTHS + r")[-\s]\d{2,4}"
    r"|\d{1,2}(?:st|nd|rd|th)?\s+(?:of\s+)?(?:" + MONTHS + r")\w*,?\s+\d{4}"
    r"|(?:" + MONTHS + r")\w*\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4}|(?:" + MONTHS + r")\w*,?\s+\d{4}"
    r"|(?:a\.?y\.?|f\.?y\.?|assessment year|financial year|previous year|year)\s*\d{4}\s*[-–/]\s*\d{2,4}"
    r"|\b(?:19|20)\d{2}\s*[-–/]\s*\d{2,4}\b", re.I)
BUY = re.compile(r"\b(purchas\w*|bought|acquired|acquisition|buys?)\b", re.I)
SELL = re.compile(r"\b(sold|sells?|sale of|disposed|scrapped|discarded|realised|realized)\b", re.I)
ADDON = re.compile(r"install|erection|freight|carriage|cartage|transport|wages paid|overhaul|commissioning|registration", re.I)
RESID = re.compile(r"residual|scrap|salvage|break[\s-]*up", re.I)


# ---- small helpers --------------------------------------------------------------------------------------------------------------
def _answers(inputs):
    try:
        ans = json.loads(inputs.get("answers") or "{}")
    except (ValueError, TypeError):
        return {}
    return {str(a): str(b)[:500] for a, b in ans.items()} if isinstance(ans, dict) else {}


def _f(v):
    if v in (None, ""):
        return None
    s = str(v).replace(",", "").replace("₹", "").strip()
    s = re.sub(r"^(rs\.?|inr)\s*", "", s, flags=re.I)
    m = re.match(r"^\(?(-?\d+(?:\.\d+)?)\)?\s*(lakhs?|lacs?|crores?|cr)?\b", s, re.I)
    if not m:
        return None
    x = float(m.group(1))
    u = (m.group(2) or "").lower()
    return x * (1e5 if u.startswith("la") else 1e7 if u.startswith("cr") else 1)


def _words(text):
    return re.sub(r"\b(" + "|".join(WORDNUM) + r")\b", lambda m: str(WORDNUM[m.group(1).lower()]), text, flags=re.I)


def _amts(seg):
    """-> [(pos, value)] money amounts; dates, years, percentages and 'N years' are ignored."""
    s = DATE_RX.sub(lambda m: " " * len(m.group(0)), seg)
    s = re.sub(r"\d+(?:\.\d+)?\s*%|\d+(?:\.\d+)?\s*(?:years?|yrs?|months?|days?)\b|(?:no\.?|number|section|sec\.?|u/s)\s*\d+\w*",
               lambda m: " " * len(m.group(0)), s, flags=re.I)
    out = []
    for m in re.finditer(r"(?:(rs\.?|inr|₹)\s*)?(\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?)\s*(lakhs?|lacs?|crores?|cr\b)?", s, re.I):
        cur, num, unit = m.group(1), m.group(2), m.group(3)
        x = float(num.replace(",", ""))
        if not cur and not unit and ("," not in num and x < 1000):
            continue                                     # a bare small number is not money (unless written Rs / lakh)
        if not cur and not unit and "," not in num and 1900 <= x <= 2100:
            continue
        u = (unit or "").lower()
        x *= 1e5 if u.startswith("la") else 1e7 if u.startswith("cr") else 1
        out.append((m.start(), round(x, 2)))
    return out


def _dates(seg):
    return [(p, d) for p, d, _ in BD.dates_in(seg)]


def _fy_end(d, m=3):
    """Year-end date of the accounting year holding d (books close on the last day of month m)."""
    y = d.year if d.month <= m else d.year + 1
    return date(y, m, calendar.monthrange(y, m)[1])


def _fy_start(ye):
    m = ye.month % 12 + 1
    return date(ye.year - 1 if m != 1 else ye.year, m, 1)


def _next_ye(ye):
    return date(ye.year + 1, ye.month, calendar.monthrange(ye.year + 1, ye.month)[1])


def _fy_label(ye):
    return f"{ye.year - 1}-{str(ye.year)[2:]}" if ye.month != 12 else str(ye.year)


def _parse_year_end(s, m=3):
    s = str(s or "").strip()
    if not s:
        return None
    a = re.search(r"(?:a\.?\s?y\.?|assessment year)\s*(\d{4})\s*[-–/]\s*\d{2,4}", s, re.I)
    if a:
        return date(int(a.group(1)), 3, 31)
    a = re.search(r"\b((?:19|20)\d{2})\s*[-–/]\s*(\d{2,4})\b", s)
    if a:
        return date(int(a.group(1)) + 1, m, calendar.monthrange(int(a.group(1)) + 1, m)[1])
    ds = BD.dates_in(s)
    if ds:
        return _fy_end(ds[0][1], m)
    a = re.search(r"\b((?:19|20)\d{2})\b", s)
    if a:
        return date(int(a.group(1)), m, calendar.monthrange(int(a.group(1)), m)[1])
    return None


def _class_of(text):
    for c in CLASSES:
        if re.search(c[2], text, re.I):
            return c[0]
    return None


def _class_from_answer(ans):
    a = str(ans).strip()
    for c in CLASSES:
        if a.lower() == c[1].lower():
            return c[0]
    return _class_of(a)


def _frac(start, end, ys, ye):
    """Part of the year used. Whole months when the asset starts on the 1st and stops on a month end, else days."""
    if end < start:
        return 0.0
    month_end = end.day == calendar.monthrange(end.year, end.month)[1]
    if start.day == 1 and month_end:
        months = (end.year - start.year) * 12 + end.month - start.month + 1
        return min(months / 12, 1.0)
    return min(((end - start).days + 1) / ((ye - ys).days + 1), 1.0)


# ---- reading a typed question ---------------------------------------------------------------------------------------------------
def _sentences(text):
    t = re.sub(r"\b(rs|inr|no|ltd|co|pvt|nos|sec|viz|approx)\.", r"\1", text, flags=re.I)
    t = re.sub(r"p\.\s?a\.?", "pa", t, flags=re.I)
    t = re.sub(r"\b([ap])\.\s?y\.", r"\1y", t, flags=re.I)
    parts = re.split(r"(?<!\d)\.(?!\d)|;|\n|(?<=\d)\.\s+(?=[A-Z])", t)
    return [p.strip() for p in parts if p and p.strip()]


def _new_asset(i):
    return {"name": f"Asset {i}", "cls": None, "cost": None, "date": None, "residual": None, "residual_pct": None,
            "life": None, "rate": None, "method": None, "sale_date": None, "sale_value": None, "acc_open": None,
            "addons": 0.0, "ref": str(i), "src": "text"}


def _name_for(seg, cls, i):
    m = re.search(r"\b((?:machine|machinery|plant|asset|car|truck|vehicle|building|computer|furniture)\s+(?:no\.?\s*)?[A-Z0-9]{1,3})\b", seg)
    if m and not re.fullmatch(r"(?i)(?:\w+)\s+(?:on|for|at|in|of)", m.group(1)):
        return m.group(1).strip()
    return (CLS[cls][1] if cls else "Asset") + f" {i}"


def read_question(text, opts):
    """-> dict with assets, globals (method, rate, life, residual, horizon, year-end month), block openings, flags."""
    text = _words(text)
    G = {"method": None, "rate": None, "life": None, "residual": None, "residual_pct": None, "horizon": None,
         "full_life": False, "ye_month": 3, "year_end": None, "openings": {}, "additional": False, "it": False, "ca": False}
    low = text.lower()
    if re.search(r"31(?:st)?\s+dec|calendar year|december each year", low):
        G["ye_month"] = 12
    G["it"] = bool(re.search(r"income[\s-]*tax|\bblock\b|section\s*32|u/s\s*32|\ba\.?\s?y\.?\s*\d{4}|assessment year|it act", low))
    G["ca"] = bool(re.search(r"companies act|schedule\s*ii|\baccount\b|ledger|\bslm\b|straight[\s-]*line|useful life|residual|scrap", low))
    G["additional"] = bool(re.search(r"additional depreciation|32\s*\(1\)\s*\(iia\)", low))
    m = re.search(r"(?:for|first|next|of)\s+(\d{1,2})\s+(?:accounting\s+|financial\s+)?years?(?!\s*(?:of\s+)?(?:useful\s+)?life)", text, re.I)
    if m and not re.search(r"life|last|useful", text[max(0, m.start() - 25):m.start()], re.I):
        G["horizon"] = int(m.group(1))
    if re.search(r"(?:whole|entire|full)\s+(?:useful\s+)?life|over its life|till the end of its life", low):
        G["full_life"] = True
    ye = re.search(r"(?:a\.?\s?y\.?|assessment year)\s*(\d{4})\s*[-–/]\s*\d{2,4}", text, re.I)
    if ye:
        G["year_end"] = date(int(ye.group(1)), 3, 31)
    else:
        ye = re.search(r"(?:f\.?\s?y\.?|financial year|previous year|year ending|year ended)\s*(?:31[\w\s.-]*?)?((?:19|20)\d{2}\s*[-–/]\s*\d{2,4})", text, re.I)
        if ye:
            G["year_end"] = _parse_year_end(ye.group(1), G["ye_month"])
    assets, sales, notes = [], [], []
    for seg in _sentences(text):
        s = seg.lower()
        amts, dts = _amts(seg), _dates(seg)
        meth = "SLM" if re.search(r"\bslm\b|straight[\s-]*line|fixed[\s-]*instal+ment|original cost", s) else \
            "WDV" if re.search(r"\bwdv\b|written[\s-]*down|diminishing|reducing[\s-]*balance", s) else None
        rate = None
        for rm in re.finditer(r"(\d+(?:\.\d+)?)\s*%", seg):
            before = s[max(0, rm.start() - 40):rm.start()]
            if RESID.search(before) or "additional" in before:
                continue
            rate = float(rm.group(1)) / 100
            break
        life = None
        lm = re.search(r"(?:life|last|lasting|useful for|working life)[^\d%]{0,25}?(\d{1,2}(?:\.\d+)?)\s*years?"
                       r"|(\d{1,2}(?:\.\d+)?)\s*years?\s*(?:of\s+)?(?:useful\s+|working\s+|estimated\s+)?life", seg, re.I)
        if lm:
            life = float(lm.group(1) or lm.group(2))
        res_amt = res_pct = None
        rmm = RESID.search(seg)
        if rmm:
            pm = re.search(r"(\d+(?:\.\d+)?)\s*%", seg[rmm.start():rmm.start() + 60])
            if pm:
                res_pct = float(pm.group(1)) / 100
            else:
                near = [v for p, v in amts if p >= rmm.start() - 25]
                if near:
                    res_amt = near[0]
                elif re.search(r"\b(nil|no|zero)\s+(?:residual|scrap|salvage)|(?:residual|scrap|salvage)\s+value\s+(?:is\s+)?(?:nil|zero)", s):
                    res_amt = 0.0
            if re.search(r"\b(nil|no|zero)\s+(?:residual|scrap|salvage)|(?:residual|scrap|salvage)\s+value\s+(?:is\s+)?(?:nil|zero)", s):
                res_amt, res_pct = 0.0, None
        if re.search(r"opening\s+(?:wdv|written down value)|wdv\s+of\s+(?:the\s+)?block|block\b.*?\bas on|written down value of the block", s) and amts:
            cls = _class_of(seg) or "plant"
            G["openings"][(CLS[cls][4], rate if rate else CLS[cls][5])] = amts[0][1]
            G["it"] = True
            continue
        if SELL.search(seg) and not BUY.search(seg[:SELL.search(seg).start()]):
            sales.append({"seg": seg, "amts": amts, "dates": dts, "cls": _class_of(seg)})
            continue
        if BUY.search(seg) or (not assets and amts and _class_of(seg) and not ADDON.search(seg) and not RESID.search(seg)):
            a = _new_asset(len(assets) + 1)
            a["cls"] = _class_of(seg)
            a["name"] = _name_for(seg, a["cls"], len(assets) + 1)
            money = [(p, v) for p, v in amts]
            main = [(p, v) for p, v in money if not ADDON.search(seg[max(0, p - 45):p + 5])
                    and not RESID.search(seg[max(0, p - 30):p]) and v != res_amt]
            if main:
                a["cost"] = main[0][1]
            for p, v in money:
                if ADDON.search(seg[max(0, p - 45):p + 5]) and (not main or p != main[0][0]):
                    a["addons"] += v
            pu = re.search(r"put\s+to\s+use|installed\s+on|ready\s+for\s+use|commissioned", s)
            if dts:
                after = [d for p, d in dts if pu and p > pu.start()]
                a["date"] = after[0] if after else dts[0][1]
            a["life"], a["rate"], a["method"] = life, rate, meth
            a["residual"], a["residual_pct"] = res_amt, res_pct
            a["seg"] = seg
            assets.append(a)
            continue
        # a sentence that adds facts to the last asset, or to all of them
        if amts and ADDON.search(seg) and assets:
            assets[-1]["addons"] += sum(v for p, v in amts)
            continue
        if assets and len(assets) == 1 or (assets and re.search(r"\b(it|its|the (?:machine|asset))\b", s) and not re.search(r"\ball\b|each|every", s)):
            tgt = assets[-1]
            for k, v in (("life", life), ("residual", res_amt), ("residual_pct", res_pct)):
                if v is not None and tgt[k] is None:
                    tgt[k] = v
            if life is not None or res_amt is not None or res_pct is not None:
                life = res_amt = res_pct = None
        if meth:
            G["method"] = G["method"] or meth
        if rate is not None and not RESID.search(s):
            G["rate"] = G["rate"] if G["rate"] is not None else rate
        if life is not None:
            G["life"] = life
        if res_amt is not None:
            G["residual"] = res_amt
        if res_pct is not None:
            G["residual_pct"] = res_pct
        if not amts and not meth and rate is None and life is None:
            notes.append(seg)
    # attach each sale to an asset
    for sv in sales:
        seg, tgt = sv["seg"], None
        om = re.search(r"\b(first|second|third|fourth|1st|2nd|3rd|4th)\b", seg, re.I)
        nm = [a for a in assets if a["name"].lower() in seg.lower() and not a["name"].lower().startswith(("asset ",))
              and re.search(r"\s[A-Z0-9]{1,3}$", a["name"])]
        pdates = {a["date"]: a for a in assets if a["date"]}
        hit = [pdates[d] for p, d in sv["dates"] if d in pdates]
        if nm:
            tgt = nm[0]
        elif hit:
            tgt = hit[0]
        elif om:
            k = {"first": 0, "1st": 0, "second": 1, "2nd": 1, "third": 2, "3rd": 2, "fourth": 3, "4th": 3}[om.group(1).lower()]
            tgt = assets[k] if k < len(assets) else None
        else:
            free = [a for a in assets if a["sale_date"] is None and (not sv["cls"] or a["cls"] == sv["cls"])] or \
                   [a for a in assets if a["sale_date"] is None]
            tgt = free[0] if free else None
            if tgt and len(assets) > 1:
                notes.append(f"The sale '{seg[:60]}' was taken to be of {tgt['name']} (the oldest one not yet sold).")
        if tgt is None:
            continue
        sd = [d for p, d in sv["dates"] if d != tgt["date"]]
        tgt["sale_date"] = sd[-1] if sd else None
        sold_amt = [v for p, v in sv["amts"]]
        tgt["sale_value"] = sold_amt[-1] if sold_amt else (0.0 if re.search(r"scrapped|discarded", seg, re.I) else None)
        tgt["sale_seg"] = seg
    return {"assets": assets, "G": G, "notes": notes}


# ---- reading a fixed asset register ----------------------------------------------------------------------------------------------
COLS = {
    "name": r"asset|description|particular|item|name",
    "cls": r"class|category|type|block|group",
    "cost": r"cost|gross|amount|value of asset|purchase value|original",
    "date": r"date.*(?:use|capitali|purchase|acqui|install)|put to use|purchase date|acquisition date|date of purchase|^date$",
    "residual": r"residual|scrap|salvage",
    "life": r"life",
    "rate": r"rate|%",
    "method": r"method",
    "acc_open": r"accum|opening dep|dep(?:reciation)?\s*(?:till|to date|b/?f)|acc\.?\s*dep",
    "sale_date": r"sale date|date of sale|disposal date|date of disposal|sold on",
    "sale_value": r"sale (?:value|proceeds|price|amount)|proceeds|realis|sold for",
}


def read_register(path):
    path = Path(path)
    if path.suffix.lower() in (".pdf", ".txt", ".md"):
        if path.suffix.lower() == ".pdf":
            import fitz
            with fitz.open(path) as d:
                return None, "\n".join(p.get_text() for p in d)
        return None, path.read_text(encoding="utf-8", errors="ignore")
    rows = BD.sheet_rows(path)
    hi, cmap = None, {}
    for i, r in enumerate(rows[:30]):
        cells = [str(c or "").strip().lower() for c in r]
        if sum(1 for c in cells if re.search(r"cost|asset|date|life|rate|class", c)) >= 2:
            hi = i
            for j, c in enumerate(cells):
                if not c:
                    continue
                for key in ("sale_date", "sale_value", "acc_open", "residual", "date", "life", "method", "rate", "cls", "cost", "name"):
                    if key not in cmap and re.search(COLS[key], c):
                        cmap[key] = j
                        break
            break
    if hi is None or "cost" not in cmap:
        return None, "\n".join(" ".join(str(c or "") for c in r) for r in rows)
    assets = []
    for r in rows[hi + 1:]:
        def g(k):
            j = cmap.get(k)
            return str(r[j]).strip() if j is not None and j < len(r) and r[j] not in (None, "") else ""
        if not any(str(c or "").strip() for c in r):
            continue
        nm = g("name")
        if re.match(r"(?i)total|grand total", nm):
            continue
        cost = _f(g("cost"))
        if cost is None and not nm:
            continue
        a = _new_asset(len(assets) + 1)
        a["src"] = "file"
        a["name"] = nm or f"Asset {len(assets) + 1}"
        a["cls"] = _class_from_answer(g("cls")) if g("cls") else _class_of(nm)
        if a["cls"] is None:
            a["cls"] = _class_of(nm)
        a["cost"] = cost
        for k in ("date", "sale_date"):
            v = g(k)
            if v:
                ds = BD.dates_in(v.split(" ")[0] if re.match(r"\d{4}-\d{2}-\d{2} ", v) else v)
                a[k] = ds[0][1] if ds else None
        rv = g("residual")
        if rv:
            a["residual_pct"] = _f(rv.rstrip("%")) / 100 if rv.endswith("%") and _f(rv.rstrip("%")) is not None else None
            a["residual"] = None if rv.endswith("%") else _f(rv)
        lf = _f(g("life"))
        a["life"] = lf if lf else None
        rt = g("rate")
        if rt and _f(rt.rstrip("%")) is not None:
            x = _f(rt.rstrip("%"))
            a["rate"] = x / 100 if x > 1 else x
        mt = g("method").lower()
        a["method"] = "SLM" if re.search(r"slm|straight", mt) else "WDV" if re.search(r"wdv|written|diminish|reducing", mt) else None
        a["acc_open"] = _f(g("acc_open"))
        a["sale_value"] = _f(g("sale_value"))
        a["ref"] = a["name"]
        assets.append(a)
    return assets, ""


# ---- the analysis -------------------------------------------------------------------------------------------------------------
def _q(qs, qid, text, options=None):
    qs.append({"id": qid, "kind": "text", "text": text, "options": list(options or [])})


def _analyse(inputs):
    ans = _answers(inputs)
    qs, assumptions, problems = [], [], []
    text = str(inputs.get("question") or "").strip()
    src = str(inputs.get("source") or "").strip()
    mode = "text"
    assets = []
    G = {"method": None, "rate": None, "life": None, "residual": None, "residual_pct": None, "horizon": None, "full_life": False,
         "ye_month": 3, "year_end": None, "openings": {}, "additional": False, "it": False, "ca": False}
    if src:
        p = Path(src)
        if p.is_dir():
            cand = [f for f in p.iterdir() if f.suffix.lower() in (".csv", ".xlsx", ".xlsm", ".xls")]
            p = cand[0] if cand else p
        if p.is_file():
            try:
                reg, extra = read_register(p)
            except Exception as e:                                   # noqa: BLE001
                reg, extra = None, ""
                problems.append(f"{p.name}: {e}")
            if reg:
                assets, mode = reg, "file"
            elif extra:
                text = (text + "\n" + extra).strip()
        else:
            problems.append(f"{src} (file not found)")
    if text:
        Q = read_question(text, inputs)
        G = Q["G"]
        if mode == "file":
            for k in ("method", "rate", "life", "residual_pct", "additional", "it", "ca", "openings", "year_end", "ye_month"):
                if Q["G"].get(k):
                    G[k] = Q["G"][k]
        else:
            assets = Q["assets"]
        assumptions += Q["notes"][:0]
        for n in Q["notes"]:
            if n.startswith("The sale"):
                assumptions.append(n)
    basis = str(inputs.get("basis") or "both")
    if basis == "both" and text and mode == "text":
        if G["it"] and not G["ca"]:
            basis = "Income-tax"
        elif G["ca"] and not G["it"]:
            basis = "Companies Act"
    do_ca, do_it = basis in ("both", "Companies Act"), basis in ("both", "Income-tax")
    meth_in = str(inputs.get("method") or "auto")
    try:
        rp = float(inputs.get("residual_pct") if inputs.get("residual_pct") not in (None, "") else 5) / 100
    except (TypeError, ValueError):
        rp = 0.05
    M = G["ye_month"]
    ye_in = _parse_year_end(inputs.get("year_end"), M) or G["year_end"]

    # years hint for a missing date
    yr_hint = None
    yh = re.search(r"\b((?:19|20)\d{2})\b", text)
    if yh:
        yr_hint = int(yh.group(1))

    for i, a in enumerate(assets):
        key = a["ref"]
        # answers first
        for fld in ("cost", "date", "cls", "method", "sale_value", "life"):
            qid = BD.qkey("dep", key, fld)
            if qid not in ans:
                continue
            v = ans[qid]
            if fld == "cost" and _f(v) is not None:
                a["cost"] = _f(v)
            elif fld == "sale_value" and _f(v) is not None:
                a["sale_value"] = _f(v)
            elif fld == "date":
                ds = BD.dates_in(v)
                if ds:
                    a["date"] = ds[0][1]
                elif re.search(r"start of the year", v, re.I) and yr_hint:
                    a["date"] = _fy_start(_fy_end(date(yr_hint, M % 12 + 1, 1), M))
            elif fld == "cls":
                lm = re.search(r"(\d+(?:\.\d+)?)\s*years?", v)
                if lm:
                    a["life"] = float(lm.group(1))
                c = _class_from_answer(v)
                if c:
                    a["cls"] = c
                elif lm and not a["cls"]:
                    a["cls"] = "other"
            elif fld == "life":
                lm = re.search(r"(\d+(?:\.\d+)?)", v)
                if lm:
                    a["life"] = float(lm.group(1))
            elif fld == "method":
                a["method"] = "WDV" if re.search(r"wdv|written", v, re.I) else "SLM" if re.search(r"slm|straight", v, re.I) else a["method"]
        a["cost"] = (a["cost"] or 0) + a["addons"] if a["cost"] is not None else None
        if a["addons"]:
            assumptions.append(f"{a['name']}: installation / freight {inr(a['addons'])} added to the cost (AS 10 / Ind AS 16).")
            a["addons"] = 0.0
        # questions
        if a["cost"] is None:
            _q(qs, BD.qkey("dep", key, "cost"), f"What did {a['name']} cost (purchase price plus installation / freight)?")
        if a["date"] is None:
            opts = ["At the start of the year (1 April)"] if yr_hint else []
            _q(qs, BD.qkey("dep", key, "date"), f"On what date was {a['name']} bought / put to use? (e.g. 01-04-2024)", opts)
        if a["cls"] is None:
            if do_it and a["rate"] is None or do_ca and a["life"] is None and a["rate"] is None and G["life"] is None and G["rate"] is None:
                _q(qs, BD.qkey("dep", key, "cls"), f"What kind of asset is {a['name']}? (or type its useful life, e.g. '7 years')",
                   ["Plant and machinery", "Furniture and fittings", "Computers / laptops / software", "Motor car", "Building", "Office equipment"])
        if a["sale_date"] is None and a.get("sale_seg"):
            _q(qs, BD.qkey("dep", key, "date_sold"), f"On what date was {a['name']} sold?")
            sa = ans.get(BD.qkey("dep", key, "date_sold"))
            if sa and BD.dates_in(sa):
                a["sale_date"] = BD.dates_in(sa)[0][1]
                qs.pop()
        if a.get("sale_seg") and a["sale_value"] is None:
            _q(qs, BD.qkey("dep", key, "sale_value"), f"For how much was {a['name']} sold?", ["Scrapped for nothing (0)"])
            if re.search(r"nothing|\(0\)", ans.get(BD.qkey("dep", key, "sale_value"), "")):
                a["sale_value"] = 0.0
                qs.pop()
        # Companies Act settings
        if do_ca:
            if a["cls"] in ("land", "goodwill"):
                a["method"] = "none"
                continue
            if a["life"] is None and G["life"] is not None:
                a["life"] = G["life"]
            if a["rate"] is None and G["rate"] is not None:
                a["rate"] = G["rate"]
            if a["residual"] is None and a["residual_pct"] is None:
                if G["residual"] is not None and len(assets) == 1:
                    a["residual"] = G["residual"]
                elif G["residual_pct"] is not None:
                    a["residual_pct"] = G["residual_pct"]
            if a["method"] is None:
                a["method"] = G["method"] if G["method"] else (meth_in if meth_in in ("SLM", "WDV") else None)
            if a["cls"] == "intangible" and a["life"] is None and a["rate"] is None:
                _q(qs, BD.qkey("dep", key, "life"), f"Over how many years should {a['name']} be amortised? (intangible assets have no Schedule II life)",
                   ["3 years", "5 years", "10 years"])
                continue
            if a["life"] is None and a["rate"] is None and a["cls"] in CLS and CLS[a["cls"]][3]:
                a["life"] = float(CLS[a["cls"]][3])
                a["life_from_sch2"] = True
            if a["method"] is None:
                if a["rate"] is not None and (a["life"] is None or a.get("life_from_sch2")):
                    _q(qs, BD.qkey("dep", key, "method"), f"{a['name']}: the rate is {a['rate'] * 100:g}% — on straight line (original cost) or on written down value?",
                       ["SLM (straight line)", "WDV (written down value)"])
                else:
                    a["method"] = "SLM"
                    if a["cost"] is not None:
                        assumptions.append(f"{a['name']}: no method given, so straight line (SLM) was used.")
            if a.get("life_from_sch2") and a["cost"] is not None:
                assumptions.append(f"{a['name']}: useful life {a['life']:g} years taken from Schedule II ({CLS[a['cls']][1]}).")
            if a["residual"] is None and a["residual_pct"] is None and a["cost"] is not None:
                if a["life"] is not None and (a["rate"] is None or a["method"] == "WDV" and a["rate"] is None):
                    a["residual_pct"] = rp
                    assumptions.append(f"{a['name']}: residual value not given, so {rp * 100:g}% of cost was used (Schedule II limit).")
                else:
                    a["residual"] = 0.0
        # Income-tax: a class or a rate is needed for the block
        if do_it and a["cls"] is None and a["rate"] is None and not any(q["id"] == BD.qkey("dep", key, "cls") for q in qs):
            _q(qs, BD.qkey("dep", key, "cls"), f"Which income-tax block does {a['name']} belong to?",
               ["Plant and machinery", "Furniture and fittings", "Computers / laptops / software", "Building"])

    # how many years
    years = None
    if not qs and assets:
        first = min(_fy_end(a["date"], M) for a in assets if a["date"])
        if mode == "file":
            if not ye_in:
                qid = BD.qkey("dep", "file", "year")
                v = ans.get(qid)
                ye_in = _parse_year_end(v, M) if v else None
                if not ye_in:
                    today = date.today()
                    last = _fy_end(today, M)
                    _q(qs, qid, "For which financial year should the schedule be drawn up?",
                       [_fy_label(_fy_start(last) - timedelta(days=1)), _fy_label(last)])
            if ye_in:
                years = [ye_in]
        else:
            last = None
            qid = BD.qkey("dep", "text", "years")
            v = ans.get(qid, "")
            n = G["horizon"]
            if v:
                if re.search(r"full|whole|life", v, re.I):
                    G["full_life"] = True
                elif re.search(r"\d+", v):
                    n = int(re.search(r"\d+", v).group(0))
            if ye_in:
                last = ye_in
            elif n:
                last = first
                for _ in range(n - 1):
                    last = _next_ye(last)
            elif G["full_life"]:
                lives = [a["life"] or (1 / a["rate"] if a["rate"] else 10) for a in assets]
                last = first
                for _ in range(int(max(lives)) + (0 if all(a["date"].day == 1 and a["date"].month == (M % 12 + 1) for a in assets) else 1) - 1):
                    last = _next_ye(last)
            else:
                sold = [a["sale_date"] for a in assets if a["sale_date"]]
                buys = [a["date"] for a in assets]
                if len(assets) > 1 or sold:
                    last = _fy_end(max(sold + buys), M)
                    assumptions.append(f"Schedule drawn up to the year of the last purchase / sale ({_fy_label(last)}). Give 'for N years' to go further.")
                elif do_it and not do_ca:
                    last = first
                else:
                    _q(qs, qid, "For how many years should the depreciation be shown?", ["1", "3", "5", "Full life"])
            if last:
                years, y = [], first
                while y <= last and len(years) < 60:
                    years.append(y)
                    y = _next_ye(y)
    # income-tax opening for a register with older assets
    it_open_q = {}
    if not qs and do_it and mode == "file" and years:
        ys = _fy_start(_fy_end(years[0], 3))
        old = {}
        for a in assets:
            if a["date"] and a["date"] < ys and a["cls"] not in ("land", "goodwill"):
                blk = (CLS[a["cls"]][4], CLS[a["cls"]][5]) if a["cls"] in CLS else ("Block @ " + f"{(a['rate'] or 0) * 100:g}%", a["rate"] or 0)
                old[blk] = True
        for blk in old:
            if blk in G["openings"]:
                continue
            qid = BD.qkey("dep", "itopen", blk[0], blk[1])
            v = ans.get(qid)
            if v is None:
                _q(qs, qid, f"Opening written down value of the income-tax block '{blk[0]} @ {blk[1] * 100:g}%' on {ys:%d-%m-%Y}?",
                   ["Work it out from the asset dates", "No opening balance (new block)"])
            elif re.search(r"work it out", v, re.I):
                it_open_q[blk] = "compute"
            elif re.search(r"no opening|new block", v, re.I):
                G["openings"][blk] = 0.0
            elif _f(v) is not None:
                G["openings"][blk] = _f(v)
    return {"assets": assets, "G": G, "questions": qs, "assumptions": assumptions, "problems": problems, "mode": mode,
            "years": years, "do_ca": do_ca, "do_it": do_it, "M": M, "it_compute": it_open_q, "text": text}


# ---- Companies Act schedule -----------------------------------------------------------------------------------------------------
def ca_schedule(a, years, M):
    """-> rows for the display years: year, open, add, dep, disposal, close, proceeds, pl, rate_used."""
    if not years or a["date"] is None or a["cost"] is None:
        return []
    cost = a["cost"]
    res = a["residual"] if a["residual"] is not None else round(cost * (a["residual_pct"] or 0), 2)
    life, rate, meth = a["life"], a["rate"], a["method"]
    wdv_rate = rate
    if meth == "WDV" and not rate:
        wdv_rate = 1 - (max(res, 0.0001 * cost) / cost) ** (1 / life) if life else 0
        a["wdv_rate_calc"] = wdv_rate
    cap_res = res if (meth == "SLM" or life or a["residual"] not in (None, 0)) else 0
    nbv, rows = cost, []
    ye = _fy_end(a["date"], M)
    last = years[-1]
    first_show = years[0]
    while ye <= last:
        ys = _fy_start(ye)
        if a["sale_date"] and a["sale_date"] < ys:
            break
        if ye == first_show and a["acc_open"] is not None and a["date"] < ys:
            nbv = cost - a["acc_open"]
        opening = 0.0 if a["date"] >= ys else nbv
        addition = cost if a["date"] >= ys else 0.0
        start = max(ys, a["date"])
        sold = a["sale_date"] is not None and ys <= a["sale_date"] <= ye
        end = ye
        if sold:
            end = a["sale_date"] - timedelta(days=1) if a["sale_date"].day == 1 else a["sale_date"]
        fr = _frac(start, end, ys, ye)
        if meth == "none":
            dep = 0.0
        elif meth == "SLM":
            annual = (cost - res) / life if life and not rate else cost * (rate or 0)
            dep = annual * fr
        else:
            dep = nbv * (wdv_rate or 0) * fr
        dep = round(max(0.0, min(dep, nbv - cap_res)), 2) if meth != "none" else 0.0
        nbv = round(nbv - dep, 2)
        disposal = proceeds = pl = None
        if sold:
            disposal, proceeds = nbv, a["sale_value"] or 0.0
            pl = round(proceeds - nbv, 2)
            nbv = 0.0
        if ye >= first_show:
            rows.append({"year": ye, "asset": a["name"], "open": round(opening, 2), "add": round(addition, 2), "dep": dep,
                         "disposal": disposal or 0.0, "close": nbv, "proceeds": proceeds, "pl": pl, "frac": fr})
        if sold:
            break
        ye = _next_ye(ye)
    return rows


# ---- Income-tax block schedule -------------------------------------------------------------------------------------------------
def it_blocks(R):
    """-> rows per (year, block): rate, opening, add_full, add_half, sales, base, half, normal, halfdep, dep, add_dep, close, stcg, stcl."""
    assets, G = R["assets"], R["G"]
    disp = sorted({_fy_end(y, 3) for y in R["years"]}) if R["years"] else []
    if not disp:
        return []
    if R["mode"] == "file":
        dated = [a["date"] for a in assets if a["date"]]
        start = _fy_end(min(dated), 3) if dated else disp[0]
    else:
        start = min([_fy_end(a["date"], 3) for a in assets if a["date"]] + [disp[0]])
    lastd = disp[-1]
    for a in assets:
        if a["sale_date"]:
            lastd = max(lastd, _fy_end(a["sale_date"], 3)) if R["mode"] == "text" and not R["years"] else lastd

    def blk_of(a):
        if a["cls"] in CLS:
            return (CLS[a["cls"]][4], CLS[a["cls"]][5] if not (R["mode"] == "text" and a["rate"] and not R["do_ca"]) else a["rate"])
        return (f"Block @ {(a['rate'] or 0) * 100:g}%", a["rate"] or 0)
    blocks = {}
    for a in assets:
        if a["cls"] in ("land", "goodwill") or a["date"] is None or a["cost"] is None:
            continue
        blocks.setdefault(blk_of(a), []).append(a)
    for b in G["openings"]:
        blocks.setdefault(b, [])
    out, wdv = [], {}
    ye = start
    while ye <= lastd:
        ys = _fy_start(ye)
        for b, items in blocks.items():
            name, rate = b
            if ye == disp[0] and b in G["openings"]:
                opening = G["openings"][b]
            else:
                opening = wdv.get(b, 0.0)
            if ye < disp[0] and b in G["openings"]:
                continue                                              # the given opening already covers these years
            add_full = sum(a["cost"] for a in items if ys <= a["date"] <= ye and (ye - a["date"]).days + 1 >= 180)
            add_half = sum(a["cost"] for a in items if ys <= a["date"] <= ye and (ye - a["date"]).days + 1 < 180)
            sales = sum(a["sale_value"] or 0 for a in items if a["sale_date"] and ys <= a["sale_date"] <= ye)
            if not (opening or add_full or add_half or sales) and not any(a["date"] <= ye for a in items):
                continue
            base = opening + add_full + add_half - sales
            remaining = [a for a in items if a["date"] <= ye and not (a["sale_date"] and a["sale_date"] <= ye)]
            ceased = bool(items) and not remaining and b not in G["openings"]
            half = min(add_half, max(base, 0))
            normal = round(rate * (max(base, 0) - half), 2)
            halfdep = round(rate / 2 * half, 2)
            dep = 0.0 if ceased else round(normal + halfdep, 2)
            add_dep = 0.0
            if G["additional"] and name == "Plant and machinery":
                for a in items:
                    if ys <= a["date"] <= ye and a["cls"] == "plant":
                        add_dep += a["cost"] * (0.20 if (ye - a["date"]).days + 1 >= 180 else 0.10)
                add_dep = round(add_dep, 2)
            stcg = round(max(-base, 0), 2)
            stcl = round(max(base, 0), 2) if ceased else 0.0
            close = 0.0 if ceased else round(max(base, 0) - dep - add_dep, 2)
            wdv[b] = close
            if ye in disp:
                out.append({"year": ye, "block": name, "rate": rate, "open": round(opening, 2), "add_full": round(add_full, 2),
                            "add_half": round(add_half, 2), "sales": round(sales, 2), "base": round(base, 2), "half": round(half, 2),
                            "dep": dep, "add_dep": add_dep, "close": close, "stcg": stcg, "stcl": stcl, "ceased": ceased})
        ye = _next_ye(ye)
    return out


# ---- Excel ------------------------------------------------------------------------------------------------------------------
MONEY = "#,##,##0.00;(#,##,##0.00)"


def write_excel(R, ca_rows, it_rows, path):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    wb = Workbook()
    blue, bold = Font(color="0000FF"), Font(bold=True)
    head_fill = PatternFill("solid", fgColor="DDEBF7")

    def header(ws, row, names):
        for j, n in enumerate(names, 1):
            c = ws.cell(row=row, column=j, value=n)
            c.font, c.fill = bold, head_fill
            c.alignment = Alignment(wrap_text=True, vertical="top")

    ws = wb.active
    ws.title = "Assets"
    ws.append(["Fixed assets used (blue = taken from your question / file)"])
    ws["A1"].font = Font(bold=True, size=12)
    names = ["Asset", "Class", "Cost", "Date put to use", "Residual value", "Useful life (years)", "Rate %", "Method",
             "Opening accumulated dep.", "Sale date", "Sale proceeds", "IT block", "IT rate %"]
    header(ws, 3, names)
    for i, a in enumerate(R["assets"], 4):
        res = a["residual"] if a["residual"] is not None else (round((a["cost"] or 0) * (a["residual_pct"] or 0), 2))
        c = CLS.get(a["cls"])
        vals = [a["name"], c[1] if c else (a["cls"] or ""), a["cost"], a["date"], res, a["life"],
                round((a["rate"] or a.get("wdv_rate_calc") or 0) * 100, 4) or None, a["method"], a["acc_open"],
                a["sale_date"], a["sale_value"], c[4] if c else "", (c[5] * 100) if c else None]
        for j, v in enumerate(vals, 1):
            cell = ws.cell(row=i, column=j, value=v)
            cell.font = blue
            if j in (3, 5, 9, 11):
                cell.number_format = MONEY
            if j in (4, 10):
                cell.number_format = "dd-mm-yyyy"
    for col, w in zip("ABCDEFGHIJKLM", (26, 22, 14, 12, 13, 10, 9, 8, 14, 12, 13, 24, 8)):
        ws.column_dimensions[col].width = w

    if R["do_ca"] and ca_rows:
        ws = wb.create_sheet("Companies Act schedule")
        ws.append(["Depreciation schedule — Companies Act, 2013 (Schedule II)"])
        ws["A1"].font = Font(bold=True, size=12)
        header(ws, 3, ["Year", "Asset", "Opening NBV", "Additions", "Depreciation", "NBV of asset sold", "Closing NBV",
                       "Sale proceeds", "Profit / (loss) on sale", "Part of year"])
        r0 = 4
        for i, rw in enumerate(ca_rows, r0):
            ws.cell(row=i, column=1, value=_fy_label(rw["year"]))
            ws.cell(row=i, column=2, value=rw["asset"])
            for j, k in ((3, "open"), (4, "add"), (5, "dep"), (6, "disposal")):
                ws.cell(row=i, column=j, value=rw[k]).number_format = MONEY
            ws.cell(row=i, column=7, value=f"=C{i}+D{i}-E{i}-F{i}").number_format = MONEY
            if rw["proceeds"] is not None:
                ws.cell(row=i, column=8, value=rw["proceeds"]).number_format = MONEY
                ws.cell(row=i, column=9, value=f"=H{i}-F{i}").number_format = MONEY
            ws.cell(row=i, column=10, value=round(rw["frac"], 4))
        rN = r0 + len(ca_rows) - 1
        t = rN + 2
        ws.cell(row=t, column=1, value="Year totals").font = bold
        header(ws, t + 1, ["Year", "", "Opening NBV", "Additions", "Depreciation", "NBV of asset sold", "Closing NBV", "Sale proceeds", "Profit / (loss)"])
        for k, ye in enumerate(R["years"]):
            rr = t + 2 + k
            ws.cell(row=rr, column=1, value=_fy_label(ye))
            for j, col in ((3, "C"), (4, "D"), (5, "E"), (6, "F"), (7, "G"), (8, "H"), (9, "I")):
                ws.cell(row=rr, column=j, value=f"=SUMIF($A${r0}:$A${rN},$A{rr},{col}${r0}:{col}${rN})").number_format = MONEY
        for col, w in zip("ABCDEFGHIJ", (10, 26, 14, 14, 14, 14, 14, 14, 14, 9)):
            ws.column_dimensions[col].width = w

        # the ledger account, the way a textbook shows it
        ws = wb.create_sheet("Asset account")
        ws.append(["Asset account (one per year) — Dr side / Cr side"])
        ws["A1"].font = Font(bold=True, size=12)
        r = 3
        for ye in R["years"]:
            rows = [x for x in ca_rows if x["year"] == ye]
            if not rows:
                continue
            ys = _fy_start(ye)
            ws.cell(row=r, column=1, value=f"Year {_fy_label(ye)}").font = bold
            r += 1
            header(ws, r, ["Date", "Dr: Particulars", "Amount", "Date", "Cr: Particulars", "Amount"])
            r += 1
            dr, cr = [], []
            ob = round(sum(x["open"] for x in rows), 2)
            if ob:
                dr.append((ys, "To Balance b/d", ob))
            for x in rows:
                a = next(z for z in R["assets"] if z["name"] == x["asset"])
                if x["add"]:
                    dr.append((a["date"], f"To Bank ({x['asset']})", x["add"]))
                if x["pl"] is not None and x["pl"] > 0:
                    dr.append((a["sale_date"], f"To Profit & Loss (profit on sale of {x['asset']})", x["pl"]))
            for x in rows:
                a = next(z for z in R["assets"] if z["name"] == x["asset"])
                if x["proceeds"] is not None:
                    if x["dep"]:
                        cr.append((a["sale_date"], f"By Depreciation ({x['asset']}, to date of sale)", x["dep"]))
                    cr.append((a["sale_date"], f"By Bank (sale of {x['asset']})", x["proceeds"]))
                    if x["pl"] is not None and x["pl"] < 0:
                        cr.append((a["sale_date"], f"By Profit & Loss (loss on sale of {x['asset']})", -x["pl"]))
            dep_rest = round(sum(x["dep"] for x in rows if x["proceeds"] is None), 2)
            if dep_rest:
                cr.append((ye, "By Depreciation", dep_rest))
            cb = round(sum(x["close"] for x in rows), 2)
            if cb:
                cr.append((ye, "By Balance c/d", cb))
            n = max(len(dr), len(cr))
            for k in range(n):
                if k < len(dr):
                    ws.cell(row=r + k, column=1, value=dr[k][0]).number_format = "dd-mm-yyyy"
                    ws.cell(row=r + k, column=2, value=dr[k][1])
                    ws.cell(row=r + k, column=3, value=dr[k][2]).number_format = MONEY
                if k < len(cr):
                    ws.cell(row=r + k, column=4, value=cr[k][0]).number_format = "dd-mm-yyyy"
                    ws.cell(row=r + k, column=5, value=cr[k][1])
                    ws.cell(row=r + k, column=6, value=cr[k][2]).number_format = MONEY
            ws.cell(row=r + n, column=3, value=f"=SUM(C{r}:C{r + n - 1})").number_format = MONEY
            ws.cell(row=r + n, column=6, value=f"=SUM(F{r}:F{r + n - 1})").number_format = MONEY
            ws.cell(row=r + n, column=3).font = ws.cell(row=r + n, column=6).font = bold
            r += n + 3
        for col, w in zip("ABCDEF", (12, 44, 14, 12, 46, 14)):
            ws.column_dimensions[col].width = w

    if R["do_it"] and it_rows:
        ws = wb.create_sheet("Income-tax blocks")
        ws.append(["Depreciation under section 32 — block of assets (WDV)"])
        ws["A1"].font = Font(bold=True, size=12)
        header(ws, 3, ["Year", "Block", "Rate", "Opening WDV", "Additions used ≥180 days", "Additions used <180 days",
                       "Sale proceeds", "Total (C+D+E−F)", "Portion at half rate", "Normal depreciation", "Half-rate depreciation",
                       "Depreciation", "Additional depreciation", "Block ceases (1/0)", "Closing WDV", "Short-term capital gain",
                       "Short-term capital loss"])
        for i, rw in enumerate(it_rows, 4):
            ws.cell(row=i, column=1, value=_fy_label(rw["year"]))
            ws.cell(row=i, column=2, value=rw["block"])
            ws.cell(row=i, column=3, value=rw["rate"]).number_format = "0%"
            for j, k in ((4, "open"), (5, "add_full"), (6, "add_half"), (7, "sales"), (13, "add_dep")):
                c = ws.cell(row=i, column=j, value=rw[k])
                c.number_format, c.font = MONEY, blue
            ws.cell(row=i, column=14, value=1 if rw["ceased"] else 0).font = blue
            f = {8: f"=D{i}+E{i}+F{i}-G{i}", 9: f"=MIN(F{i},MAX(H{i},0))", 10: f"=ROUND(C{i}*(MAX(H{i},0)-I{i}),2)",
                 11: f"=ROUND(C{i}/2*I{i},2)", 12: f"=IF(N{i}=1,0,J{i}+K{i})", 15: f"=IF(N{i}=1,0,MAX(H{i},0)-L{i}-M{i})",
                 16: f"=MAX(-H{i},0)", 17: f"=IF(N{i}=1,MAX(H{i},0),0)"}
            for j, v in f.items():
                ws.cell(row=i, column=j, value=v).number_format = MONEY
        ws.column_dimensions["B"].width = 26
        for col in "DEFGHIJKLMOPQ":
            ws.column_dimensions[col].width = 14

    ws = wb.create_sheet("Notes")
    ws.append(["Assumptions and notes"])
    ws["A1"].font = Font(bold=True, size=12)
    for n in R["assumptions"] + R.get("extra_notes", []):
        ws.append([n])
    ws.column_dimensions["A"].width = 120

    ws = wb.create_sheet("Input template")
    ws.append(["Fill one row per asset and upload this sheet again"])
    header(ws, 2, ["Asset", "Class", "Cost", "Date put to use", "Residual value", "Useful life (years)", "Rate %", "Method",
                   "Opening accumulated depreciation", "Sale date", "Sale proceeds"])
    ws.append(["Lathe machine", "Plant and machinery", 500000, "01-04-2023", 25000, 15, "", "SLM", "", "", ""])
    ws.append(["Office furniture", "Furniture and fittings", 120000, "15-10-2024", "", "", 10, "WDV", "", "", ""])
    wb.save(path)


# ---- card API --------------------------------------------------------------------------------------------------------------
SAMPLE = ("Machinery A bought on 1 April 2023 for Rs 5,00,000; installation charges Rs 20,000; useful life 10 years; scrap value "
          "Rs 20,000. Machinery B bought on 1 October 2024 for Rs 2,00,000. Depreciation on straight line. Machinery A sold "
          "on 30 September 2025 for Rs 3,50,000. Prepare the machinery account for 3 years.")


def _compute(R):
    ca_rows = []
    if R["do_ca"]:
        for a in R["assets"]:
            ca_rows += ca_schedule(a, R["years"], R["M"])
        ca_rows.sort(key=lambda x: (x["year"], [a["name"] for a in R["assets"]].index(x["asset"])))
    it_rows = it_blocks(R) if R["do_it"] else []
    return ca_rows, it_rows


def ask(inputs, history=None, message=""):
    R = _analyse(dict(inputs or {}))
    return [(q["text"], "need") for q in R["questions"]]


def known(inputs):
    R = _analyse(dict(inputs or {}))
    return {"assets": len(R["assets"]), "years": [_fy_label(y) for y in (R["years"] or [])],
            "basis": "both" if R["do_ca"] and R["do_it"] else "Companies Act" if R["do_ca"] else "Income-tax"}


def run(inputs, outdir):
    inputs = dict(inputs or {})
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    sample = False
    if not any(str(inputs.get(k) or "").strip() for k in ("question", "source")):
        inputs["question"], sample = SAMPLE, True
    R = _analyse(inputs)
    if not R["assets"] and not R["G"]["openings"] and not sample and not R["questions"]:
        inputs["question"], sample = SAMPLE, True
        R = _analyse(inputs)
    assumptions = list(R["assumptions"]) + [f"Could not use {p}" for p in R["problems"]]
    if sample:
        assumptions.insert(0, "No assets were given, so this is a worked sample. Type your own problem, or upload the fixed asset register.")
    if R["questions"]:
        qtext = [q["text"] for q in R["questions"]]
        return {"summary": f"I need {len(qtext)} answer(s) before I can finish the depreciation schedule. "
                           f"So far: {len(R['assets'])} asset(s) read.",
                "files": [], "checks": [], "numbers": {"assets read": len(R["assets"])}, "assumptions": assumptions,
                "questions": qtext, "qcard": R["questions"], "relevant_inputs": ["question", "source", "basis", "method", "year_end"]}
    ca_rows, it_rows = _compute(R)
    if R["do_it"]:
        R["extra_notes"] = ["Income-tax: assets put to use for less than 180 days in the year get half the rate (second proviso to s. 32(1)).",
                            "Income-tax: if sale proceeds exceed the block, the excess is a short-term capital gain (s. 50); if the block "
                            "ends with no asset left, the balance is a short-term capital loss."]
        if R["G"]["additional"]:
            R["extra_notes"].append("Additional depreciation (s. 32(1)(iia)) is not allowed if the company has chosen the new tax regime (s. 115BAA / 115BAC).")
    if any(a["cls"] == "goodwill" for a in R["assets"]):
        assumptions.append("Goodwill: not depreciated (Ind AS 36 impairment test; no tax depreciation on goodwill after the Finance Act 2021).")
    if any(a["cls"] == "land" for a in R["assets"]):
        assumptions.append("Land is not depreciated.")
    xl = outdir / "depreciation_schedule.xlsx"
    write_excel(R, ca_rows, it_rows, xl)

    checks, numbers, lines = [], {}, []
    if R["do_ca"]:
        ok_res = True
        for a in R["assets"]:
            rs = [x for x in ca_rows if x["asset"] == a["name"]]
            res = a["residual"] if a["residual"] is not None else round((a["cost"] or 0) * (a["residual_pct"] or 0), 2)
            if a["method"] in ("SLM",) and rs and rs[-1]["proceeds"] is None and rs[-1]["close"] < res - 0.01:
                ok_res = False
        flow = all(abs(x["open"] + x["add"] - x["dep"] - x["disposal"] - x["close"]) < 0.02 for x in ca_rows)
        checks.append({"check": "Opening + additions − depreciation − disposals = closing (every year)", "pass": flow, "detail": f"{len(ca_rows)} row(s)"})
        checks.append({"check": "Book value never goes below the residual value", "pass": ok_res, "detail": "Schedule II"})
        for ye in R["years"]:
            rs = [x for x in ca_rows if x["year"] == ye]
            d = round(sum(x["dep"] for x in rs), 2)
            numbers[f"Companies Act depreciation {_fy_label(ye)}"] = d
            lines.append(f"{_fy_label(ye)}: depreciation {inr(d)}, closing book value {inr(sum(x['close'] for x in rs))}")
        for x in ca_rows:
            if x["pl"] is not None:
                numbers[f"profit / (loss) on sale of {x['asset']}"] = x["pl"]
                lines.append(f"{x['asset']} sold: book value {inr(x['disposal'])}, proceeds {inr(x['proceeds'])} → "
                             + (f"profit {inr(x['pl'])}" if x["pl"] >= 0 else f"loss {inr(-x['pl'])}"))
        if ca_rows:
            numbers["closing book value"] = round(sum(x["close"] for x in ca_rows if x["year"] == R["years"][-1]), 2)
    if R["do_it"]:
        okb = all(abs((0 if r["ceased"] else max(r["base"], 0) - r["dep"] - r["add_dep"]) - r["close"]) < 0.02 for r in it_rows)
        checks.append({"check": "Income-tax: block closing WDV = total − depreciation", "pass": okb, "detail": f"{len(it_rows)} block-year(s)"})
        for r in it_rows:
            tag = f"{r['block']} @ {r['rate'] * 100:g}% {_fy_label(r['year'])}"
            numbers[f"IT depreciation {tag}"] = round(r["dep"] + r["add_dep"], 2)
            extra = (f", short-term capital gain {inr(r['stcg'])}" if r["stcg"] else "") + \
                    (f", short-term capital loss {inr(r['stcl'])}" if r["stcl"] else "") + \
                    (f" (incl. additional {inr(r['add_dep'])})" if r["add_dep"] else "")
            lines.append(f"Income-tax {tag}: depreciation {inr(r['dep'] + r['add_dep'])}{extra}, closing WDV {inr(r['close'])}")
    basis = "Companies Act and Income-tax" if R["do_ca"] and R["do_it"] else "Companies Act" if R["do_ca"] else "Income-tax"
    summary = (("Worked sample. " if sample else "") + f"Depreciation ({basis}) for {len(R['assets'])} asset(s), "
               f"{_fy_label(R['years'][0])} to {_fy_label(R['years'][-1])}.\n" + "\n".join(lines[:14]))
    return {"summary": summary, "files": [str(xl)], "checks": checks, "numbers": numbers, "assumptions": assumptions}


# ---- self-tests -------------------------------------------------------------------------------------------------------------------
def tests():
    import tempfile
    out = []
    tmp = Path(tempfile.mkdtemp())

    def chk(name, cond, detail=""):
        out.append((name, bool(cond), detail))

    def num(r, prefix):
        return next((v for k, v in r["numbers"].items() if k.startswith(prefix)), None)

    # 1 SLM with life and scrap, installation added: (520000-20000)/10 = 50,000
    r = run({"question": "Machinery bought on 1 April 2023 for Rs 5,00,000; installation Rs 20,000; useful life 10 years; scrap value Rs 20,000; SLM. Prepare the machinery account for 3 years."}, tmp)
    chk("SLM (5,20,000 − 20,000)/10 = 50,000 a year", r["numbers"].get("Companies Act depreciation 2023-24") == 50000 and
        r["numbers"].get("Companies Act depreciation 2025-26") == 50000, r["summary"][:160])
    chk("closing after 3 years = 3,70,000", r["numbers"].get("closing book value") == 370000, str(r["numbers"].get("closing book value")))
    # 2 WDV @10% from 1 Oct: 2,00,000 x 10% x 6/12 = 10,000; next year 19,000
    r = run({"question": "A machine was purchased on 1 October 2024 for Rs 2,00,000. Depreciation @ 10% p.a. on written down value. Show for 2 years."}, tmp)
    chk("WDV @10% part year 10,000 then 19,000", r["numbers"].get("Companies Act depreciation 2024-25") == 10000 and
        r["numbers"].get("Companies Act depreciation 2025-26") == 19000, r["summary"][:160])
    # 3 rate only -> asks method
    r = run({"question": "Furniture purchased on 1 April 2024 for Rs 1,00,000. Depreciation @ 10% p.a. Show for 2 years."}, tmp)
    chk("rate without method asks SLM / WDV", any("written down" in q for q in r.get("questions", [])), str(r.get("questions")))
    qid = r["qcard"][0]["id"] if r.get("qcard") else ""
    r2 = run({"question": "Furniture purchased on 1 April 2024 for Rs 1,00,000. Depreciation @ 10% p.a. Show for 2 years.",
              "answers": json.dumps({qid: "WDV (written down value)"})}, tmp)
    chk("answer WDV → 10,000 then 9,000", r2["numbers"].get("Companies Act depreciation 2025-26") == 9000, r2["summary"][:140])
    # 4 missing cost asks
    r = run({"question": "A computer was bought on 1 April 2024. Charge depreciation on SLM for 3 years."}, tmp)
    chk("missing cost is asked", any("cost" in q.lower() for q in r.get("questions", [])), str(r.get("questions")))
    # 5 sale: profit / loss
    r = run({"question": SAMPLE}, tmp)
    pl = num(r, "profit / (loss) on sale of Machinery A")
    # A: 50,000 a year; to 30-9-2025 = 2 x 50,000 + 25,000 -> NBV 3,95,000; proceeds 3,50,000 -> loss 45,000
    chk("sale of A: loss 45,000", pl == -45000, str(pl))
    # B SLM with Sch II life 15 and 5% residual: (2,00,000 - 10,000)/15 x 6/12 = 6,333.33
    chk("B from Schedule II life 15 yrs, 5% residual", r["numbers"].get("Companies Act depreciation 2024-25") == round(50000 + 6333.33, 2),
        str(r["numbers"].get("Companies Act depreciation 2024-25")))
    # 6 empty input -> sample
    r = run({}, tmp)
    chk("empty input gives the worked sample", r["summary"].startswith("Worked sample") and r["files"], r["summary"][:60])
    # 7 IT: half rate under 180 days
    r = run({"question": "Income-tax: opening WDV of plant and machinery block (15%) as on 1 April 2024 Rs 10,00,000. Purchased a machine on 10 October 2024 for Rs 3,00,000 put to use on 15 December 2024. Sold a machine for Rs 50,000 on 5 January 2025. Compute depreciation for AY 2025-26."}, tmp)
    v = num(r, "IT depreciation Plant and machinery")
    # base 12,50,000; half portion 3,00,000 -> 9,50,000 x 15% + 3,00,000 x 7.5% = 1,42,500 + 22,500 = 1,65,000
    chk("IT block: 1,42,500 + 22,500 = 1,65,000", v == 165000, f"{v} | {r['summary'][:200]}")
    # 8 IT negative block -> STCG
    r = run({"question": "Income tax: WDV of the block of furniture @10% as on 1 April 2024 Rs 50,000. Sold furniture for Rs 80,000 on 1 June 2024. Compute depreciation for AY 2025-26."}, tmp)
    chk("negative block → STCG 30,000", "capital gain ₹30,000" in r["summary"] or "capital gain 30,000" in r["summary"], r["summary"][:200])
    # 9 land not depreciated
    r = run({"question": "Land purchased on 1 April 2024 for Rs 10,00,000 and a building purchased on 1 April 2024 for Rs 30,00,000 with useful life 60 years and nil residual value. Straight line. Show for 1 year. Companies Act."}, tmp)
    chk("land not depreciated, building 50,000", r["numbers"].get("Companies Act depreciation 2024-25") == 50000, r["summary"][:160])
    # 10 intangible asks life
    r = run({"question": "A patent was purchased on 1 April 2024 for Rs 6,00,000. Show amortisation for 2 years under the Companies Act."}, tmp)
    chk("intangible asks the life", any("amortised" in q for q in r.get("questions", [])), str(r.get("questions")))
    # 11 register CSV with opening acc dep, asks FY
    csvp = tmp / "far.csv"
    csvp.write_text("Asset,Class,Cost,Date put to use,Residual value,Useful life,Method,Opening accumulated depreciation\n"
                    "Lathe,Plant and machinery,500000,01-04-2022,25000,15,SLM,63333.33\n"
                    "Laptop,Computers,90000,01-10-2024,4500,3,SLM,\n", encoding="utf-8")
    r = run({"source": str(csvp), "basis": "Companies Act"}, tmp)
    chk("register without a year asks which year", any("financial year" in q for q in r.get("questions", [])), str(r.get("questions")))
    r = run({"source": str(csvp), "basis": "Companies Act", "year_end": "2024-25"}, tmp)
    # lathe 31,666.67; laptop (85,500/3) x 6/12 = 14,250
    chk("register 2024-25: 31,666.67 + 14,250", r["numbers"].get("Companies Act depreciation 2024-25") == round(31666.67 + 14250, 2),
        str(r["numbers"]))
    # 12 register with IT asks opening WDV
    r = run({"source": str(csvp), "basis": "Income-tax", "year_end": "2024-25"}, tmp)
    chk("register + IT asks the opening block WDV", any("Opening written down value" in q for q in r.get("questions", [])), str(r.get("questions"))[:200])
    q = r.get("qcard", [])
    if q:
        r = run({"source": str(csvp), "basis": "Income-tax", "year_end": "2024-25",
                 "answers": json.dumps({q[0]["id"]: "Work it out from the asset dates"})}, tmp)
        # P&M: 5,00,000 -> 22-23 75,000 -> 4,25,000 -> 23-24 63,750 -> 3,61,250 -> 24-25 54,187.50
        chk("worked-out block WDV → 54,187.50", num(r, "IT depreciation Plant and machinery") == 54187.5, r["summary"][:200])
    # 13 residual default 5% recorded
    r = run({"question": "Office equipment bought on 1 April 2024 for Rs 1,00,000. Useful life 5 years. Show for 1 year."}, tmp)
    chk("residual default 5% → 19,000", r["numbers"].get("Companies Act depreciation 2024-25") == 19000 and
        any("residual" in a.lower() for a in r["assumptions"]), r["summary"][:120])
    # 14 missing years asks
    r = run({"question": "Machinery purchased on 1 April 2024 for Rs 3,00,000 with useful life 10 years and nil scrap value. Charge SLM."}, tmp)
    chk("no period asks how many years", any("how many years" in q for q in r.get("questions", [])), str(r.get("questions")))
    # 15 Excel has formulas
    r = run({"question": SAMPLE}, tmp)
    from openpyxl import load_workbook
    wb = load_workbook(r["files"][0])
    chk("Excel has schedule, account, blocks and formulas", {"Companies Act schedule", "Asset account"} <= set(wb.sheetnames) and
        str(wb["Companies Act schedule"]["G4"].value).startswith("="), str(wb.sheetnames))
    # 16 days-based part year (bought on the 15th)
    r = run({"question": "Plant bought on 15 October 2024 for Rs 3,65,000, depreciation @ 10% on SLM (original cost). Show for 1 year."}, tmp)
    exp = round(36500 * 168 / 365, 2)
    chk("bought mid-month → by days", r["numbers"].get("Companies Act depreciation 2024-25") == exp, f"{r['numbers']} vs {exp}")
    return out


if __name__ == "__main__":
    res = tests()
    for n, ok, d in res:
        print("PASS" if ok else "FAIL", n, "" if ok else "| " + d)
    print(sum(ok for _, ok, _ in res), "/", len(res))
