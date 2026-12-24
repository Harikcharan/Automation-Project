"""Amalgamation of companies (AS 14): purchase consideration, the transferor's closing accounts and the transferee's entries.

How the problem is given (one fact per line; "|" separates the parts; ";" may also separate lines):
    transferor: Zed Ltd                       transferee: Wye Ltd                method: purchase | pooling
    equity capital: 8,00,000 | 100            (amount | face value of one share)
    pref capital: 4,00,000 | 100
    reserve: Profit and loss | 50,000         (a debit balance is written (20,000))
    reserve: Workmen compensation reserve | 8,000 | 5,000        (third part = liability portion taken over)
    reserve: Export profit reserve | 2,00,000 | statutory
    liability: 6% Debentures | 2,00,000 | 2,10,000               (book | agreed value; "retain paid 12,000"; "as 7% Debentures")
    asset: Land and building | 4,00,000 | 5,50,000               (book | agreed value; "less 10%"; "retain sold 30,000")
    cash: 70,000 | retain                     fictitious: Preliminary expenses | 10,000
    pay pref: cash 10 per share + 1 shares @ 100 face 100 per share as 9% Preference share capital
    pay equity: cash 20 per share + 1 shares @ 140 face 100 per share      ("shares worth 3,500 @ 10 face 10"; "balance @ 10.50 face 10")
    expenses: 12,500 | transferee pays 10,000
    mutual owing: 1,00,000                    unrealised profit: 10,000
    transferee asset: Land and building | 3,00,000   (also: transferee liability / capital / reserve -> combined balance sheet)

Code does all the arithmetic. Whatever is missing or does not add up comes back as a question; nothing is guessed silently.
AS 14 applies to companies that do not follow Ind AS (Ind AS 103 covers business combinations under Ind AS).
"""

import json
import re
import sys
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
    "id": "amalgamation", "title": "Amalgamation of companies (AS 14)", "category": "Mergers & acquisitions",
    "summary": "Purchase consideration, realisation account, shareholders' accounts and the transferee's journal entries by the "
               "purchase or the pooling of interests method, with goodwill / capital reserve and the combined balance sheet. "
               "Type the problem one fact per line (or upload a sheet in the same format). Asks when a fact is missing or the "
               "balance sheet does not tally. Excel with formulas.",
    "inputs": [
        {"name": "question", "label": "The problem, one fact per line", "type": "text", "default": "",
         "help": "e.g. transferor: Zed Ltd / transferee: Wye Ltd / equity capital: 8,00,000 | 100 / asset: Land | 4,00,000 | 5,50,000 / "
                 "liability: Trade payables | 1,20,000 / pay equity: cash 20 per share + 1 shares @ 140 face 100 per share"},
        {"name": "source", "label": "Sheet or text file with the same lines (optional)", "type": "file", "default": ""},
        {"name": "method", "label": "Method", "type": "choice", "default": "auto", "choices": ["auto", "purchase", "pooling"]},
        {"name": "answers", "label": "Your answers to my questions", "type": "text", "default": "", "hidden": True},
    ],
    "example": "transferor: Zed Ltd\ntransferee: Wye Ltd\nmethod: purchase\nequity capital: 8,00,000 | 100\npref capital: 4,00,000 | 100\n"
               "reserve: Capital reserve | 1,00,000\nreserve: Profit and loss | 50,000\nreserve: Workmen compensation reserve | 8,000 | 5,000\n"
               "liability: 6% Debentures | 2,00,000 | 2,10,000\nliability: Trade payables | 1,20,000\n"
               "liability: Interest payable on debentures | 12,000 | retain paid 12,000\nasset: Land and building | 4,00,000 | 5,50,000\n"
               "asset: Plant and machinery | 6,00,000 | 6,50,000\nasset: Goodwill | 2,40,000\nasset: Patents | 50,000 | 20,000\n"
               "asset: Inventories | 1,50,000\nasset: Trade receivables | 1,80,000\ncash: 70,000 | retain\n"
               "pay pref: cash 10 per share + 1 shares @ 100 face 100 per share as 9% Preference share capital\n"
               "pay equity: cash 20 per share + 1 shares @ 140 face 100 per share\nexpenses: 12,500 | transferee pays 10,000",
    "relevant_inputs": ["question", "source", "method"],
}

SAMPLE = META["example"]

LABELS = [
    (r"transferee assets?", "tee_asset"), (r"transferee liabilit(?:y|ies)", "tee_liab"),
    (r"transferee (?:share )?capital", "tee_cap"), (r"transferee reserves?(?: and surplus)?", "tee_res"),
    (r"(?:transferor|vendor)(?: company)?", "tor"), (r"(?:transferee|purchaser|purchasing)(?: company)?", "tee"),
    (r"method", "method"),
    (r"equity face(?: value)?", "eq_face"), (r"pref(?:erence)? face(?: value)?", "pref_face"),
    (r"equity(?: share)? capital", "eq"), (r"pref(?:erence)?(?: share)? capital", "pref"),
    (r"reserves?(?: and surplus)?|surplus", "res"), (r"liabilit(?:y|ies)", "liab"), (r"assets?", "asset"),
    (r"cash(?: and bank| at bank| and cash equivalents)?|bank(?: balance)?", "cash"), (r"fictitious(?: assets?)?", "fict"),
    (r"pay pref(?:erence)?(?: shareholders)?", "pay_pref"), (r"pay equity(?: shareholders)?", "pay_eq"),
    (r"(?:(?:liquidation|amalgamation|realisation|realization) )?expenses", "exp"),
    (r"mutual (?:owings?|debts?)", "mutual"), (r"unreali[sz]ed profit", "unreal"),
]
LINE_RE = re.compile(r"^\s*([A-Za-z][A-Za-z &'\-]{1,40}?)\s*:\s*(.*)$")
AMT = r"([\d,]+(?:\.\d+)?)"
ADJ = r"(?:(?:equity|preference|pref|fully[- ]paid|new|redeemable|convertible|\d+(?:\.\d+)?\s*%)\s+)*"
FACE = r"(?:\s*,?\s*(?:of\s+)?face(?:\s+value)?(?:\s+of)?\s+" + AMT + r")?"
STAT = r"export profit|investment allowance|development allowance|development rebate|statutory"
HN = {"eq": "equity", "pref": "preference"}
EX_PAY = {"eq": "pay equity: cash 20 per share + 1 shares @ 140 face 100 per share",
          "pref": "pay pref: shares worth 1,10,000 @ 100 face 100 as 9% Preference share capital"}
PREFIX = {"equity": "equity capital: ", "assets": "asset: ", "pay_equity": "pay equity: ", "pay_read_eq": "pay equity: ",
          "pay_pref": "pay pref: ", "pay_read_pref": "pay pref: ", "eq_face": "equity face: ", "pref_face": "pref face: "}
BP, TEMP = "Business purchase A/c", "temp"


# ---------------------------------------------------------------- reading
def _kind(label):
    lab = re.sub(r"\s+", " ", str(label).strip().lower())
    for rx, k in LABELS:
        if re.fullmatch(rx, lab):
            return k
    return None


def _amt(s):
    """'8,00,000' / 'Rs 2 lakh' / '(20,000)' / '12,500/-' -> number; None when it is not a plain amount."""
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


def _pct_or_amt(s, book):
    m = re.fullmatch(r"\s*(less|minus|plus|add)\s*([\d.]+)\s*%\s*", str(s).lower())
    if m:
        f = float(m.group(2)) / 100
        return round(book * (1 - f if m.group(1) in ("less", "minus") else 1 + f), 2)
    return _amt(s)


def _m(x):
    x = round(float(x), 2)
    return inr(x, 0) if abs(x - round(x)) < 0.005 else inr(x)


def _split_lines(text):
    out = []
    for ln in re.split(r"[\n;]", str(text or "")):
        ln = re.sub(r"^\s*(?:[-*•]|\d+[.)]|\([a-z]\))\s+", "", ln).strip()
        if ln:
            out.append(ln)
    return out


def _labelled(line):
    m = LINE_RE.match(line)
    return bool(m and _kind(m.group(1)))


def _parse(text):
    F = {"tor": "", "tee": "", "method": None, "eq": None, "eq_face": None, "pref": 0.0, "pref_face": None,
         "res": [], "liab": [], "asset": [], "fict": [], "cash": None, "cash_retain": False, "pay_eq": None, "pay_pref": None,
         "exp": 0.0, "exp_tee": 0.0, "mutual": 0.0, "unreal": 0.0, "tee_items": [], "notes": [], "n": 0}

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
        k, raw = _kind(m.group(1)), m.group(2).strip()
        if not k:
            F["notes"].append(f"Line not used (label not known): “{line[:80]}”.")
            continue
        F["n"] += 1
        if k in ("pay_eq", "pay_pref"):
            F[k] = raw
            continue
        P = [p.strip() for p in raw.split("|")]
        bad = lambda: F["notes"].append(f"Line not used (amount not readable): “{line[:80]}”.")   # noqa: E731
        if k in ("tor", "tee"):
            F[k] = P[0]
        elif k == "method":
            lo = raw.lower()
            F["method"] = "pooling" if re.search(r"pool|merger", lo) else "purchase" if "purchase" in lo else None
        elif k in ("eq", "pref"):
            a = _amt(P[0])
            if a is None:
                bad()
                continue
            F[k] = a
            if len(P) > 1 and _amt(P[1]):
                F[k + "_face"] = _amt(P[1])
        elif k in ("eq_face", "pref_face", "mutual", "unreal"):
            a = _amt(P[0])
            if a is None:
                bad()
                continue
            F[k] = a
        elif k == "cash":
            a = _amt(P[0])
            if a is None:
                bad()
                continue
            F["cash"], F["cash_retain"] = a, any(re.search(r"retain", p, re.I) for p in P[1:])
        elif k == "exp":
            a = _amt(P[0])
            if a is None:
                bad()
                continue
            F["exp"], F["exp_tee"] = a, 0.0
            for p in P[1:]:
                mm = re.search(r"transferee(?:\s+(?:pays|to pay|bears|will pay))?\s*(?:rs\.?|₹)?\s*([\d,.]+)?", p, re.I)
                if mm:
                    F["exp_tee"] = _amt(mm.group(1)) if mm.group(1) and _amt(mm.group(1)) is not None else a
        elif k.startswith("tee_"):
            if len(P) < 2 or _amt(P[1]) is None:
                bad()
                continue
            put(F["tee_items"], {"name": P[0], "amt": _amt(P[1]), "cls": {"tee_asset": "asset", "tee_liab": "liab", "tee_cap": "cap", "tee_res": "res"}[k]})
        elif k == "fict":
            name, a = ("Fictitious assets", _amt(P[0])) if len(P) == 1 else (P[0], _amt(P[1]))
            if a is None:
                bad()
                continue
            put(F["fict"], {"name": name, "book": a})
        elif k == "res":
            name, a, extra = ("Reserves", _amt(P[0]), []) if len(P) == 1 else (P[0], _amt(P[1]), P[2:])
            if a is None:
                bad()
                continue
            it = {"name": name, "book": a, "stat": bool(re.search(STAT, name, re.I)), "lpart": 0.0}
            for x in extra:
                if re.search(r"statutory", x, re.I):
                    it["stat"] = True
                mm = re.search(r"(?:liability(?: part| portion)?\s*)?" + AMT + r"\s*$", x, re.I)
                if mm and _amt(mm.group(1)) is not None:
                    it["lpart"] = _amt(mm.group(1))
            put(F["res"], it)
        elif k == "liab":
            if len(P) < 2 or _amt(P[1]) is None:
                bad()
                continue
            it = {"name": P[0], "book": _amt(P[1]), "agreed": None, "retain": False, "paid": None, "asname": None}
            for x in P[2:]:
                mr = re.match(r"\s*retain(?:ed)?(?:\s*(?:,\s*)?paid\s*(?:rs\.?|₹)?\s*([\d,.]+))?", x, re.I)
                ma = re.match(r"\s*as\s+(.+)$", x, re.I)
                if mr:
                    it["retain"] = True
                    it["paid"] = _amt(mr.group(1)) if mr.group(1) else None
                elif ma:
                    it["asname"] = ma.group(1).strip()
                elif _pct_or_amt(x, it["book"]) is not None:
                    it["agreed"] = _pct_or_amt(x, it["book"])
                elif x:
                    F["notes"].append(f"Part “{x}” of “{P[0]}” not understood - ignored.")
            if it["retain"] and it["paid"] is None:
                it["paid"] = it["book"]
                F["notes"].append(f"{P[0]}: kept by the transferor and paid at book value {_m(it['book'])} (no other amount given).")
            put(F["liab"], it)
        elif k == "asset":
            if len(P) < 2 or _amt(P[1]) is None:
                if len(P) == 1 and _amt(P[0]) is not None:
                    P = ["Assets", P[0]]
                else:
                    bad()
                    continue
            it = {"name": P[0], "book": _amt(P[1]), "agreed": None, "retain": False, "sold": None}
            for x in P[2:]:
                mr = re.match(r"\s*retain(?:ed)?(?:\s*(?:,\s*)?(?:sold|realised|realized)(?:\s+for)?\s*(?:rs\.?|₹)?\s*([\d,.]+))?", x, re.I)
                if mr:
                    it["retain"] = True
                    it["sold"] = _amt(mr.group(1)) if mr.group(1) else None
                elif _pct_or_amt(x, it["book"]) is not None:
                    it["agreed"] = _pct_or_amt(x, it["book"])
                elif x:
                    F["notes"].append(f"Part “{x}” of “{P[0]}” not understood - ignored.")
            if it["retain"] and it["sold"] is None:
                it["sold"] = it["book"]
                F["notes"].append(f"{P[0]}: kept by the transferor and taken as sold at book value {_m(it['book'])} (no sale value given).")
            put(F["asset"], it)
    return F


# ---------------------------------------------------------------- purchase consideration
def _pay_syntax(raw):
    """'cash 20 per share + 1 shares @ 140 face 100 per share' -> parts; errors as plain sentences."""
    s = str(raw or "").replace("₹", " ")
    s = re.sub(r"\b(?:rs\.?|inr)\s*(?=\d)", "", s, flags=re.I)
    parts, errs = [], []
    for p in [x.strip() for x in s.split("+")]:
        if not p:
            continue
        cls = None
        m = re.search(r"\s+as\s+(.+)$", p, re.I)
        if m:
            cls, p = m.group(1).strip(), p[:m.start()].strip()
        lo = re.sub(r"\s+", " ", p.lower().replace("/-", "")).strip()
        per = None
        m = re.search(r"\s*(?:per|each|for every\s+" + AMT + r")\s+(?:(?:equity|preference|pref)\s+)?shares?(?:\s+held)?\s*$", lo)
        if m:
            per = _amt(m.group(1)) if m.group(1) else 1.0
            lo = lo[:m.start()].strip()
        lo = re.sub(r"\s+each$", "", lo)
        d = {"cls": cls, "per": per}
        m1 = re.fullmatch(r"cash\s+(?:of\s+)?" + AMT, lo) or re.fullmatch(AMT + r"\s+(?:in\s+)?cash", lo)
        m2 = re.fullmatch(AMT + r"\s+" + ADJ + r"(shares?|debentures?)\s*(?:@|at)\s*" + AMT + FACE, lo)
        m3 = re.fullmatch(ADJ + r"(shares?|debentures?)\s+worth\s+" + AMT + r"\s*(?:@|at)\s*" + AMT + FACE, lo)
        m4 = re.fullmatch(r"balance(?:\s+in)?(?:\s+" + ADJ + r"(shares?|debentures?))?\s*(?:@|at)\s*" + AMT + FACE, lo)
        if m1:
            d.update(form="cash", amt=_amt(m1.group(1)))
        elif m2:
            d.update(form="n", n=_amt(m2.group(1)), sec=m2.group(2), price=_amt(m2.group(3)), face=_amt(m2.group(4)) if m2.group(4) else None)
        elif m3:
            d.update(form="worth", sec=m3.group(1), worth=_amt(m3.group(2)), price=_amt(m3.group(3)), face=_amt(m3.group(4)) if m3.group(4) else None)
        elif m4:
            d.update(form="balance", sec=m4.group(1) or "shares", price=_amt(m4.group(2)), face=_amt(m4.group(3)) if m4.group(3) else None)
        else:
            errs.append(f"the part “{p}” is not in a form I can read")
            continue
        if d["form"] != "cash":
            if not d.get("face"):
                errs.append(f"the face value is missing in “{p}” (add 'face 10')")
                continue
            if not d.get("price"):
                errs.append(f"the issue price is missing in “{p}”")
                continue
        parts.append(d)
    if not parts and not errs:
        errs.append("nothing was given")
    return parts, errs


def _pay_prepare(F):
    parsed, Q = {}, []
    for h in ("pref", "eq"):
        raw = F["pay_" + h]
        if raw is None:
            continue
        parts, errs = _pay_syntax(raw)
        for e in errs:
            Q.append(("pay_read_" + h, f"I could not read how the {HN[h]} shareholders are paid: {e}. Please write it like: {EX_PAY[h]}"))
        parsed[h] = parts
    if sum(p["form"] == "balance" for ps in parsed.values() for p in ps) > 1:
        Q.append(("pay_read_eq", "Only one part of the consideration can be the 'balance'. Please give the others as amounts."))
    for h, parts in parsed.items():
        cap, face = (F["eq"] or 0) if h == "eq" else (F["pref"] or 0), F[h + "_face"]
        for p in parts:
            if p["per"] is None:
                p["mult"] = 1.0
            elif face:
                p["mult"] = cap / face / p["per"]
            elif not any(q[0] == h + "_face" for q in Q):
                Q.append((h + "_face", f"The consideration is given per share. What is the face value of one {HN[h]} share of the transferor? (e.g. 100)"))
    return parsed, Q


def _pay_value(parsed, NA):
    pay = {h: {"cash": 0.0, "secs": [], "total": 0.0} for h in ("pref", "eq")}
    other, bal, Q = 0.0, None, []

    def sec(h, p, value):
        cls = p["cls"] or ("Debentures" if p["sec"].startswith("deb") else "Equity share capital" if h == "eq" else "Preference share capital")
        clsk = "liab" if p["sec"].startswith("deb") or re.search(r"debenture|loan|bond", cls, re.I) else "cap"
        cnt = value / p["price"]
        pay[h]["secs"].append({"cls": cls, "clsk": clsk, "count": round(cnt, 4), "price": p["price"], "face": p["face"],
                               "value": round(value, 2), "facev": round(cnt * p["face"], 2), "kind": p["form"]})

    for h, parts in parsed.items():
        for p in parts:
            if p["form"] == "cash":
                v = round(p["amt"] * p["mult"], 2)
                pay[h]["cash"] += v
                other += v
            elif p["form"] == "n":
                v = round(p["n"] * p["mult"] * p["price"], 2)
                sec(h, p, v)
                other += v
            elif p["form"] == "worth":
                v = round(p["worth"] * p["mult"], 2)
                sec(h, p, v)
                other += v
            else:
                bal = (h, p)
    if bal:
        v = round(NA - other, 2)
        if v <= 0.5:
            Q.append(("pay_read_" + bal[0], f"The 'balance' part comes to {_m(v)} (net assets {_m(NA)} less the other parts {_m(other)}), "
                                             "which is not positive. Please give the consideration as amounts."))
        else:
            sec(bal[0], bal[1], v)
    for h in pay:
        pay[h]["cash"] = round(pay[h]["cash"], 2)
        pay[h]["total"] = round(pay[h]["cash"] + sum(s["value"] for s in pay[h]["secs"]), 2)
    return pay, Q


# ---------------------------------------------------------------- analysis
def _analyse(text, choice="auto"):
    F = _parse(text)
    A = list(F["notes"])
    Q = []
    if not F["n"]:
        return {"F": F, "A": A, "R": None, "method": None, "Q": [("format",
                "Please give the problem one fact per line, for example:\ntransferor: Zed Ltd\ntransferee: Wye Ltd\n"
                "equity capital: 8,00,000 | 100\nreserve: Profit and loss | 50,000\nliability: Trade payables | 1,20,000\n"
                "asset: Land and building | 4,00,000 | 5,50,000\ncash: 70,000\npay equity: 1 shares @ 140 face 100 per share")]}
    if F["eq"] is None:
        Q.append(("equity", "What is the transferor's equity share capital and the face value of one share? Reply like: equity capital: 8,00,000 | 100"))
    if not F["asset"] and F["cash"] is None:
        Q.append(("assets", "Which assets does the transferor have? One per line, like: asset: Land and building | 4,00,000 | 5,50,000 (book | agreed value)"))
    if F["pay_eq"] is None:
        Q.append(("pay_equity", "How are the equity shareholders paid (the purchase consideration)? e.g. " + EX_PAY["eq"]))
    if (F["pref"] or 0) > 0 and F["pay_pref"] is None:
        Q.append(("pay_pref", "How are the preference shareholders paid? e.g. " + EX_PAY["pref"]))
    cash = F["cash"] or 0.0
    tot_a = sum(a["book"] for a in F["asset"]) + cash + sum(f["book"] for f in F["fict"])
    tot_l = (F["eq"] or 0) + (F["pref"] or 0) + sum(r["book"] for r in F["res"]) + sum(l["book"] for l in F["liab"])
    if F["eq"] is not None and (F["asset"] or F["cash"] is not None) and abs(tot_a - tot_l) > 0.5:
        Q.append(("tally", f"The transferor's balance sheet does not tally: assets {_m(tot_a)} but capital + reserves + liabilities "
                           f"{_m(tot_l)} (difference {_m(abs(tot_a - tot_l))}). Please correct the wrong line, e.g. 'asset: Patents | 50,000'."))
    retained = any(a["retain"] for a in F["asset"]) or any(l["retain"] for l in F["liab"]) or (F["cash"] is not None and F["cash_retain"])
    parsed, pq = _pay_prepare(F)
    cash_part = any(p["form"] == "cash" for ps in parsed.values() for p in ps)
    revalued = any(x["agreed"] is not None and abs(x["agreed"] - x["book"]) > 0.005 for x in F["asset"] + F["liab"])
    pool_ok = not (retained or cash_part or revalued)
    method = choice if choice in ("purchase", "pooling") else F["method"]
    if method is None:
        if pool_ok:
            Q.append(("method", "Is this amalgamation in the nature of merger (pooling of interests method) or in the nature of purchase "
                                "(purchase method)? Reply 'pooling' or 'purchase'."))
        else:
            method = "purchase"
            why = ", ".join(w for w, c in (("assets/liabilities kept by the transferor", retained), ("cash in the consideration", cash_part),
                                           ("assets/liabilities taken at new values", revalued)) if c)
            A.append(f"Purchase method used: the AS 14 conditions for a merger are not met ({why}).")
    elif method == "pooling" and not pool_ok:
        A.append("Warning: the AS 14 conditions for a merger may not be met (something is kept back, paid in cash or revalued); "
                 "pooling is used because you asked for it.")
    Q += pq
    if Q:
        return {"F": F, "A": A, "R": None, "method": method, "Q": _dedupe(Q)}
    # values taken over
    taken_a = []
    for a in F["asset"]:
        if a["retain"]:
            continue
        if method == "pooling":
            v = a["book"]
        elif a["agreed"] is not None:
            v = a["agreed"]
        elif re.search(r"goodwill", a["name"], re.I):
            v = 0.0
            A.append(f"The transferor's {a['name']} ({_m(a['book'])}) is not taken over (no agreed value), as AS 14 requires under the purchase method.")
        else:
            v = a["book"]
        taken_a.append((a, round(v, 2)))
    taken_l = [(l, round(l["book"] if method == "pooling" or l["agreed"] is None else l["agreed"], 2)) for l in F["liab"] if not l["retain"]]
    cash_taken = 0.0 if F["cash_retain"] else cash
    lparts = [(r, r["lpart"]) for r in F["res"] if r["lpart"]]
    NA = round(sum(v for _, v in taken_a) + cash_taken - sum(v for _, v in taken_l) - sum(v for _, v in lparts), 2)
    pay, pq2 = _pay_value(parsed, NA)
    if pq2:
        return {"F": F, "A": A, "R": None, "method": method, "Q": pq2}
    R = _compute(F, A, method, pay, NA, taken_a, taken_l, cash_taken, lparts, tot_a, tot_l)
    if R["cash_residual"] < -0.5:
        Q.append(("cash_short", f"The transferor's cash falls short by {_m(-R['cash_residual'])} after paying the liabilities it kept, the expenses "
                                "and the preference shareholders. Is a cash balance or a sale value missing? Give it as a line, e.g. 'cash: 70,000 | retain'."))
        return {"F": F, "A": A, "R": None, "method": method, "Q": Q}
    return {"F": F, "A": A, "R": R, "method": method, "Q": []}


def _dedupe(Q):
    seen, out = set(), []
    for q in Q:
        if q[0] not in seen:
            seen.add(q[0])
            out.append(q)
    return out


def _compute(F, A, method, pay, NA, taken_a, taken_l, cash_taken, lparts, tot_a, tot_l):
    tor, tee = F["tor"] or "Transferor Ltd", F["tee"] or "Transferee Ltd"
    cash = F["cash"] or 0.0
    PC = round(pay["pref"]["total"] + pay["eq"]["total"], 2)
    pc_cash = round(pay["pref"]["cash"] + pay["eq"]["cash"], 2)
    SP = round(sum(s["value"] - s["facev"] for h in pay for s in pay[h]["secs"]), 2)
    for h in pay:
        for s in pay[h]["secs"]:
            if s["price"] < s["face"]:
                A.append(f"Warning: {s['cls']} issued below face value ({_m(s['price'])} against {_m(s['face'])}); check that this is allowed.")
    exp, exp_tee = F["exp"], min(F["exp_tee"], F["exp"])
    acc = {}
    RA, CA, PS, ES, TA = "Realisation A/c", "Cash / Bank A/c", "Preference shareholders A/c", "Equity shareholders A/c", f"{tee} A/c"

    def post(a, side, part, amt):
        if abs(amt) > 0.005:
            acc.setdefault(a, {"dr": [], "cr": []})[side].append((part, round(amt, 2)))

    for a in F["asset"]:
        post(RA, "dr", f"{a['name']} (book value)", a["book"])
    post(RA, "dr", "Cash / bank taken over", cash_taken)
    prem = round(pay["pref"]["total"] - (F["pref"] or 0), 2)
    if prem > 0:
        post(RA, "dr", "Preference shareholders - extra paid to them", prem)
        post(PS, "cr", "Realisation A/c - extra paid", prem)
    elif prem < 0:
        post(RA, "cr", "Preference shareholders - amount they gave up", -prem)
        post(PS, "dr", "Realisation A/c - amount given up", -prem)
    post(RA, "dr", f"Cash - expenses borne by {tor}", exp - exp_tee)
    for l in F["liab"]:
        if not l["retain"]:
            post(RA, "cr", f"{l['name']} (taken over, book value)", l["book"])
        else:
            d = round(l["paid"] - l["book"], 2)
            post(RA, "dr" if d > 0 else "cr", f"{l['name']} - {'extra paid' if d > 0 else 'saving on payment'}", abs(d))
    for r, v in lparts:
        post(RA, "cr", f"{r['name']} - liability portion taken over", v)
    post(RA, "cr", f"{tee} - purchase consideration", PC)
    for a in F["asset"]:
        if a["retain"]:
            post(RA, "cr", f"Cash - {a['name']} sold", a["sold"])
    rbal = round(sum(x for _, x in acc[RA]["cr"]) - sum(x for _, x in acc[RA]["dr"]), 2)
    if rbal >= 0:
        post(RA, "dr", "Equity shareholders - profit on realisation", rbal)
        post(ES, "cr", "Realisation A/c - profit", rbal)
    else:
        post(RA, "cr", "Equity shareholders - loss on realisation", -rbal)
        post(ES, "dr", "Realisation A/c - loss", -rbal)
    # cash
    post(CA, "dr", "Balance b/d", cash)
    post(CA, "cr", f"Realisation A/c - taken over by {tee}", cash_taken)
    post(CA, "dr", f"{tee} - cash consideration", pc_cash)
    post(CA, "dr", f"{tee} - expenses reimbursed", exp_tee)
    for a in F["asset"]:
        if a["retain"]:
            post(CA, "dr", f"Realisation A/c - {a['name']} sold", a["sold"])
    for l in F["liab"]:
        if l["retain"]:
            post(CA, "cr", f"{l['name']} paid", l["paid"])
    post(CA, "cr", "Expenses paid", exp)
    post(CA, "cr", "Preference shareholders", pay["pref"]["cash"])
    ca = acc.get(CA, {"dr": [], "cr": []})
    residual = round(sum(x for _, x in ca["dr"]) - sum(x for _, x in ca["cr"]), 2)
    post(CA, "cr", "Equity shareholders - balance paid", residual)
    # shareholders
    post(PS, "cr", "Preference share capital", F["pref"] or 0)
    for s in pay["pref"]["secs"]:
        post(PS, "dr", f"{tee} - {s['cls']}", s["value"])
    post(PS, "dr", "Cash", pay["pref"]["cash"])
    post(ES, "cr", "Equity share capital", F["eq"] or 0)
    for r in F["res"]:
        net = round(r["book"] - r["lpart"], 2)
        post(ES, "cr" if net > 0 else "dr", r["name"], abs(net))
    for f in F["fict"]:
        post(ES, "dr", f"{f['name']} (written off)", f["book"])
    for s in pay["eq"]["secs"]:
        post(ES, "dr", f"{tee} - {s['cls']}", s["value"])
    post(ES, "dr", "Cash", residual)
    post(TA, "dr", "Realisation A/c - purchase consideration", PC)
    post(TA, "dr", "Cash - expenses paid on its behalf", exp_tee)
    post(TA, "cr", "Cash - cash consideration", pc_cash)
    post(TA, "cr", "Cash - expenses reimbursed", exp_tee)
    for h in ("pref", "eq"):
        for s in pay[h]["secs"]:
            post(TA, "cr", f"{s['cls']} received", s["value"])

    # ---------------- transferee's journal
    tees = F["tee_items"]
    find = lambda rx, cls, dflt: next((t["name"] for t in tees if t["cls"] == cls and re.search(rx, t["name"], re.I)), dflt)  # noqa: E731
    cash_name = find(r"cash|bank", "asset", "Cash and bank")
    pl_name = find(r"profit\s*(?:and|&)\s*loss|\bp\s*&\s*l\b|surplus|retained earning", "res", "Profit and loss")   # not "Export profit reserve"
    LQ = f"Liquidator of {tor}"
    J = []
    gw = 0.0

    def entry(narr, lines):
        J.append({"narr": narr, "lines": [(a, round(d, 2), round(c, 2), k) for a, d, c, k in lines if abs(d) > 0.005 or abs(c) > 0.005]})

    def adj(amount):
        nonlocal gw
        lines, avail = [], max(-gw, 0.0)
        a1 = min(amount, avail)
        if a1 > 0.005:
            lines.append(("Capital reserve", a1, 0, "res"))
        if amount - a1 > 0.005:
            lines.append(("Goodwill", amount - a1, 0, "asset"))
        gw = round(gw + amount, 2)
        return lines

    entry(f"Purchase consideration payable to the liquidator of {tor}", [(BP, PC, 0, TEMP), (LQ, 0, PC, TEMP)])
    L = [(a["name"], v, 0, "asset") for a, v in taken_a]
    L.append((cash_name, cash_taken, 0, "asset"))
    if method == "pooling":
        L += [(f["name"] if False else pl_name, f["book"], 0, "res") for f in F["fict"]]
    L += [(l["asname"] or l["name"], 0, v, "liab") for l, v in taken_l]
    L += [(f"{r['name']} (liability portion)", 0, v, "liab") for r, v in lparts]
    if method == "purchase":
        L.append((BP, 0, PC, TEMP))
        gw = round(PC - NA, 2)
        if gw > 0.005:
            L.append(("Goodwill", gw, 0, "asset"))
        elif gw < -0.005:
            L.append(("Capital reserve", 0, -gw, "res"))
        entry("Assets and liabilities taken over at agreed values (purchase method); the difference from the consideration is "
              + ("goodwill" if gw > 0.005 else "capital reserve" if gw < -0.005 else "nil"), L)
    else:
        for r in F["res"]:
            net = round(r["book"] - r["lpart"], 2)
            L.append((r["name"], 0 if net > 0 else -net, net if net > 0 else 0, "res"))
        L.append((BP, 0, PC, TEMP))
        diff = round(PC - (F["eq"] or 0) - (F["pref"] or 0), 2)
        if diff > 0.005:
            gr_open = sum(t["amt"] for t in tees if t["cls"] == "res" and re.search(r"general reserve", t["name"], re.I))
            if not tees:
                L.append(("General reserve", diff, 0, "res"))
                A.append(f"The excess of the consideration over the transferor's share capital ({_m(diff)}) is charged to the transferee's "
                         "general reserve (no transferee balances were given).")
            else:
                g = min(diff, max(gr_open, 0))
                L.append(("General reserve", g, 0, "res"))
                L.append((pl_name, diff - g, 0, "res"))
        elif diff < -0.005:
            L.append(("General reserve", 0, -diff, "res"))
        entry("Assets, liabilities and reserves taken over at book values (pooling of interests method); the difference between the "
              "consideration and the transferor's share capital is adjusted in reserves", L)
    L = [(LQ, PC, 0, TEMP)]
    for h in ("pref", "eq"):
        for s in pay[h]["secs"]:
            L.append((s["cls"], 0, s["facev"], s["clsk"]))
    if abs(SP) > 0.005:
        L.append(("Securities premium", 0 if SP > 0 else -SP, SP if SP > 0 else 0, "res"))
    L.append((cash_name, 0, pc_cash, "asset"))
    entry(f"Consideration paid to the liquidator of {tor} (shares at face value, premium to securities premium, cash)", L)
    if exp_tee > 0.005:
        if method == "purchase":
            entry("Amalgamation expenses paid by the transferee (added to goodwill / reduce capital reserve)", adj(exp_tee) + [(cash_name, 0, exp_tee, "asset")])
        else:
            entry("Amalgamation expenses paid by the transferee (charged to profit and loss)", [(pl_name, exp_tee, 0, "res"), (cash_name, 0, exp_tee, "asset")])
    aar = 0.0
    if method == "purchase":
        stat = [(r["name"], round(r["book"] - r["lpart"], 2)) for r in F["res"] if (r["stat"] or re.search(STAT, r["name"], re.I)) and r["book"] - r["lpart"] > 0.005]
        if stat:
            aar = round(sum(v for _, v in stat), 2)
            entry("Statutory reserves of the transferor kept alive (AS 14, para 39)", [("Amalgamation adjustment reserve", aar, 0, "res")] + [(n, 0, v, "res") for n, v in stat])
    if F["mutual"] > 0.005:
        entry("Mutual owings cancelled", [(find(r"payable|creditor", "liab", "Trade payables"), F["mutual"], 0, "liab"),
                                         (find(r"receivable|debtor", "asset", "Trade receivables"), 0, F["mutual"], "asset")])
    if F["unreal"] > 0.005:
        inv = find(r"inventor|stock", "asset", "Inventories")
        if method == "purchase":
            entry("Unrealised profit in inventory removed", adj(F["unreal"]) + [(inv, 0, F["unreal"], "asset")])
        else:
            entry("Unrealised profit in inventory removed", [(pl_name, F["unreal"], 0, "res"), (inv, 0, F["unreal"], "asset")])

    # ---------------- combined balance sheet
    BS = None
    if tees:
        bal = {}
        for t in tees:
            k = _norm(t["name"])
            if k in bal:
                bal[k][2] += t["amt"]
            else:
                bal[k] = [t["name"], t["cls"], t["amt"]]
        for e in J:
            for a, d, c, cls in e["lines"]:
                k = _norm(a)
                if k not in bal:
                    bal[k] = [a, cls, 0.0]
                b = bal[k]
                b[2] += (d - c) if b[1] in ("asset", TEMP) else (c - d)
        rows = [(n, c, round(v, 2)) for n, c, v in bal.values() if abs(v) > 0.005 or c == TEMP]
        tot = lambda cl: round(sum(v for _, c, v in rows if c in cl), 2)   # noqa: E731
        BS = {"rows": [r for r in rows if r[1] != TEMP], "assets": tot(("asset",)), "eql": tot(("cap", "res", "liab")),
              "cap": tot(("cap",)), "res": tot(("res",)), "liab": tot(("liab",)), "temp": round(sum(abs(v) for _, c, v in rows if c == TEMP), 2)}

    # ---------------- checks
    def closes(a):
        x = acc.get(a)
        return x is None or abs(sum(v for _, v in x["dr"]) - sum(v for _, v in x["cr"])) < 0.5

    gw_final = gw if method == "purchase" else 0.0
    checks = [
        {"check": "Transferor's balance sheet tallies", "pass": abs(tot_a - tot_l) <= 0.5, "detail": f"{_m(tot_a)} = {_m(tot_l)}"},
        {"check": "Realisation account balances", "pass": closes(RA), "detail": f"{'profit' if rbal >= 0 else 'loss'} {_m(abs(rbal))}"},
        {"check": "Cash is enough for every payment", "pass": residual >= -0.5, "detail": f"left for equity shareholders {_m(residual)}"},
        {"check": "Equity shareholders' account closes", "pass": closes(ES), "detail": ""},
        {"check": "Preference shareholders' account closes", "pass": closes(PS), "detail": ""},
        {"check": f"{tee}'s account closes", "pass": closes(TA), "detail": ""},
        {"check": "Purchase consideration = preference part + equity part", "pass": abs(PC - pay["pref"]["total"] - pay["eq"]["total"]) < 0.5,
         "detail": f"{_m(PC)} = {_m(pay['pref']['total'])} + {_m(pay['eq']['total'])}"},
        {"check": "Every journal entry: debit = credit", "pass": all(abs(sum(l[1] for l in e["lines"]) - sum(l[2] for l in e["lines"])) < 0.5 for e in J),
         "detail": f"{len(J)} entries"},
    ]
    if method == "purchase":
        want = round(PC - NA + exp_tee + F["unreal"], 2)
        checks.append({"check": "Goodwill / capital reserve = consideration - net assets (+ expenses, unrealised profit)", "pass": abs(gw_final - want) < 0.5,
                       "detail": f"{_m(gw_final)} = {_m(PC)} - {_m(NA)} + {_m(exp_tee)} + {_m(F['unreal'])}"})
    if BS:
        checks.append({"check": "Combined balance sheet tallies", "pass": abs(BS["assets"] - BS["eql"]) < 0.5, "detail": f"{_m(BS['assets'])} = {_m(BS['eql'])}"})
        checks.append({"check": "Business purchase and liquidator accounts are closed", "pass": BS["temp"] < 0.5, "detail": ""})
        neg = [n for n, c, v in BS["rows"] if c == "asset" and v < -0.5]
        if neg:
            A.append("Warning: these transferee balances turn negative after the entries: " + ", ".join(neg) + " (check the transferee's figures).")
    return {"tor": tor, "tee": tee, "method": method, "PC": PC, "pay": pay, "NA": NA, "SP": SP, "pc_cash": pc_cash, "acc": acc,
            "order": [RA, CA, TA, PS, ES], "rbal": rbal, "cash_residual": residual, "J": J, "BS": BS, "gw": gw_final, "aar": aar,
            "checks": checks, "taken_a": taken_a, "taken_l": taken_l, "cash_taken": cash_taken, "tot_a": tot_a}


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
        out = []
        if suf == ".csv":                 # rows have different lengths here; pandas refuses that, the csv module does not
            import csv
            with open(path, newline="", encoding="utf-8-sig", errors="replace") as fh:
                rows = list(csv.reader(fh))
        else:
            rows = BD.sheet_rows(path)
        for r in rows:
            cells = []
            for v in r:
                if isinstance(v, float) and v.is_integer():
                    v = int(v)
                s = str(v).strip()
                if s and s.lower() != "nan":
                    cells.append(s)
            if not cells or cells[0].lower() in ("line", "label", "particulars"):
                continue
            first = cells[0].rstrip(":")
            out.append(first + ": " + " | ".join(cells[1:]) if len(cells) > 1 else cells[0])
        return "\n".join(out)
    return ""


def _answer_lines(qid, txt):
    txt = str(txt or "").strip()
    if "→" in txt:
        txt = txt.split("→")[-1].strip()
    lines = _split_lines(txt)
    if lines and all(_labelled(l) for l in lines):
        return lines
    if qid == "method":
        lo = txt.lower()
        return ["method: pooling"] if re.search(r"pool|merger", lo) else ["method: purchase"] if "purchase" in lo else []
    if qid in PREFIX:
        return [PREFIX[qid] + " ".join(lines)] if lines else []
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
    parts = [_source_text(inputs), str(inputs.get("question") or "")]
    for qid, a in _answers(inputs).items():
        parts.append("\n".join(_split_lines(a)) if qid == "_text" else "\n".join(_answer_lines(qid, a)))
    return "\n".join(p for p in parts if p and p.strip())


def _choice(inputs):
    c = str(inputs.get("method") or "auto").strip().lower()
    return c if c in ("purchase", "pooling") else "auto"


def ask(inputs, history=None, message=""):
    try:
        t = _full_text(inputs)
        return [(q, "need") for _, q in _analyse(t, _choice(inputs))["Q"]] if t.strip() else []
    except Exception:
        return []


def ready(inputs):
    try:
        t = _full_text(inputs)
        return bool(t.strip()) and not _analyse(t, _choice(inputs))["Q"]
    except Exception:
        return False


def known(inputs):
    try:
        F = _parse(_full_text(inputs))
    except Exception:
        return {}
    return {k: v for k, v in (("transferor", F["tor"]), ("transferee", F["tee"]), ("method", F["method"])) if v}


def typed_answers(inputs, message):
    """Answers typed in the chat ('pooling', '100', 'pay equity: ...') -> the open questions. New answers JSON, or None."""
    msg = str(message or "").strip()
    if not msg:
        return None
    try:
        t = _full_text(inputs)
        if not t.strip():
            return None
        free = [q for q, _ in _analyse(t, _choice(inputs))["Q"]]
    except Exception:
        return None
    if not free or msg == str(inputs.get("question") or "").strip():
        return None
    if re.search(r"(?im)^\s*(?:transferor|vendor)[^:\n]*:", msg) and re.search(r"(?im)^\s*assets?\s*:", msg):
        return None                                   # a new problem, not answers
    msg = re.sub(r"(?im)^\s*my answers:?\s*$", "", msg).strip()
    parts = [p.strip() for p in re.split(r"(?m)^\s*(?:\d+[.)]|\(?[a-z]\)|[-*•])\s+", msg) if p.strip()]
    if len(parts) <= 1:
        parts = [msg]
    ans, changed, extra = _answers(inputs), False, 0
    for p in parts:
        if "→" in p:
            p = p.split("→")[-1].strip()
        lines = _split_lines(p)
        pick = None
        if lines and all(_labelled(l) for l in lines):
            kinds = {_kind(LINE_RE.match(l).group(1)) for l in lines}
            want = {"eq": "equity", "asset": "assets", "pay_eq": "pay_equity", "pay_pref": "pay_pref", "method": "method",
                    "eq_face": "eq_face", "pref_face": "pref_face"}
            pick = next((q for q in free if any(want.get(k) == q or (k == "pay_eq" and q == "pay_read_eq") or (k == "pay_pref" and q == "pay_read_pref")
                                                  for k in kinds)), None)
            if pick is None:
                extra += 1
                pick = f"extra_{len(ans) + extra}"
        elif "method" in free and re.search(r"pool|purchase|merger", p, re.I):
            pick = "method"
        elif re.fullmatch(r"(?:₹|rs\.?\s*)?[\d,]+(?:\.\d+)?\s*(?:/-)?\s*(?:each|per share)?", p.strip(), re.I) and ("eq_face" in free or "pref_face" in free):
            pick = "eq_face" if "eq_face" in free else "pref_face"
        elif re.search(r"\bpref", p, re.I) and ("pay_pref" in free or "pay_read_pref" in free):
            pick = "pay_pref" if "pay_pref" in free else "pay_read_pref"
        else:
            pick = next((q for q in free if q != "method"), None)
        if pick is None:
            continue
        ans[pick] = p[:1000]
        changed = True
        if pick in free:
            free.remove(pick)
    return json.dumps(ans, ensure_ascii=False) if changed else None


# ---------------------------------------------------------------- Excel
def write_excel(R, F, path):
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

    def widths(ws, ws_w):
        for col, w in zip("ABCDEFG", ws_w):
            ws.column_dimensions[col].width = w

    ws = wb.active
    ws.title = "Transferor BS"
    head(ws, 1, ["Side", "Item", "Book value", "Value taken over", "Treatment"])
    rows = [("Equity & liabilities", "Equity share capital", F["eq"] or 0, None, "")]
    if F["pref"]:
        rows.append(("Equity & liabilities", "Preference share capital", F["pref"], None, ""))
    rows += [("Equity & liabilities", r["name"], r["book"], r["lpart"] or None, "liability portion taken over" if r["lpart"] else "to equity shareholders") for r in F["res"]]
    tl = dict((id(l), v) for l, v in R["taken_l"])
    rows += [("Equity & liabilities", l["name"], l["book"], tl.get(id(l)), "kept and paid by the transferor" if l["retain"] else "taken over") for l in F["liab"]]
    ta = dict((id(a), v) for a, v in R["taken_a"])
    rows += [("Assets", a["name"], a["book"], ta.get(id(a)), "kept / sold by the transferor" if a["retain"] else "taken over") for a in F["asset"]]
    if F["cash"] is not None:
        rows.append(("Assets", "Cash and bank", F["cash"], R["cash_taken"] or None, "kept by the transferor" if F["cash_retain"] else "taken over"))
    rows += [("Assets", f["name"], f["book"], None, "written off to equity shareholders") for f in F["fict"]]
    for i, (s, n, b, v, t) in enumerate(rows, 2):
        ws.cell(i, 1, s)
        ws.cell(i, 2, n)
        money(ws.cell(i, 3, b)).font = BLUE
        if v is not None:
            money(ws.cell(i, 4, v))
        ws.cell(i, 5, t)
    n = len(rows) + 1
    for j, (lab, side) in enumerate((("Total equity & liabilities", "Equity & liabilities"), ("Total assets", "Assets")), n + 2):
        ws.cell(j, 2, lab).font = B
        money(ws.cell(j, 3, f'=SUMIF(A2:A{n},"{side}",C2:C{n})')).font = B
    ws.cell(n + 4, 2, "Net assets taken over").font = B
    money(ws.cell(n + 4, 4, R["NA"])).font = B
    widths(ws, [22, 40, 16, 18, 34])

    ws = wb.create_sheet("Purchase consideration")
    head(ws, 1, ["Paid to", "Part", "Number", "Issue price", "Face value", "Value"])
    r = 2
    for h in ("pref", "eq"):
        P = R["pay"][h]
        if P["cash"]:
            ws.cell(r, 1, HN[h].title() + " shareholders")
            ws.cell(r, 2, "Cash")
            money(ws.cell(r, 6, P["cash"]))
            r += 1
        for s in P["secs"]:
            ws.cell(r, 1, HN[h].title() + " shareholders")
            ws.cell(r, 2, s["cls"])
            ws.cell(r, 3, s["count"])
            money(ws.cell(r, 4, s["price"]))
            money(ws.cell(r, 5, s["face"]))
            money(ws.cell(r, 6, f"=C{r}*D{r}"))
            r += 1
    ws.cell(r, 2, "Purchase consideration").font = B
    money(ws.cell(r, 6, f"=SUM(F2:F{r - 1})")).font = B
    ws.cell(r + 1, 2, "Securities premium")
    money(ws.cell(r + 1, 6, R["SP"]))
    widths(ws, [24, 34, 12, 14, 14, 18])

    ws = wb.create_sheet("T-accounts")
    r = 1
    for a in R["order"]:
        x = R["acc"].get(a)
        if not x:
            continue
        ws.cell(r, 1, a).font = B
        head(ws, r + 1, ["Dr particulars", "Amount", "Cr particulars", "Amount"])
        k = max(len(x["dr"]), len(x["cr"]))
        for i in range(k):
            if i < len(x["dr"]):
                ws.cell(r + 2 + i, 1, x["dr"][i][0])
                money(ws.cell(r + 2 + i, 2, x["dr"][i][1]))
            if i < len(x["cr"]):
                ws.cell(r + 2 + i, 3, x["cr"][i][0])
                money(ws.cell(r + 2 + i, 4, x["cr"][i][1]))
        t = r + 2 + k
        ws.cell(t, 1, "Total").font = B
        money(ws.cell(t, 2, f"=SUM(B{r + 2}:B{t - 1})")).font = B
        ws.cell(t, 3, "Total").font = B
        money(ws.cell(t, 4, f"=SUM(D{r + 2}:D{t - 1})")).font = B
        r = t + 2
    widths(ws, [48, 16, 48, 16])

    ws = wb.create_sheet("Transferee journal")
    head(ws, 1, ["No", "Particulars", "Debit", "Credit"])
    r = 2
    for i, e in enumerate(R["J"], 1):
        for a, d, c, _ in e["lines"]:
            ws.cell(r, 1, i)
            ws.cell(r, 2, ("    To " + a) if c and not d else a + " Dr")
            if d:
                money(ws.cell(r, 3, d))
            if c:
                money(ws.cell(r, 4, c))
            r += 1
        ws.cell(r, 2, "(" + e["narr"] + ")").font = Font(italic=True)
        r += 1
    ws.cell(r, 2, "Total").font = B
    money(ws.cell(r, 3, f"=SUM(C2:C{r - 1})")).font = B
    money(ws.cell(r, 4, f"=SUM(D2:D{r - 1})")).font = B
    widths(ws, [6, 70, 16, 16])

    if R["BS"]:
        ws = wb.create_sheet("Combined BS")
        head(ws, 1, ["Class", "Item", "Amount"])
        lab = {"cap": "Share capital", "res": "Reserves and surplus", "liab": "Liabilities", "asset": "Assets"}
        rows = sorted(R["BS"]["rows"], key=lambda x: ["cap", "res", "liab", "asset"].index(x[1]))
        for i, (nm, c, v) in enumerate(rows, 2):
            ws.cell(i, 1, lab[c])
            ws.cell(i, 2, nm)
            money(ws.cell(i, 3, v))
        n = len(rows) + 1
        ws.cell(n + 2, 2, "Total equity & liabilities").font = B
        money(ws.cell(n + 2, 3, f'=SUMIF(A2:A{n},"Share capital",C2:C{n})+SUMIF(A2:A{n},"Reserves and surplus",C2:C{n})+SUMIF(A2:A{n},"Liabilities",C2:C{n})')).font = B
        ws.cell(n + 3, 2, "Total assets").font = B
        money(ws.cell(n + 3, 3, f'=SUMIF(A2:A{n},"Assets",C2:C{n})')).font = B
        widths(ws, [22, 44, 18])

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

    ws = wb.create_sheet("Summary", 0)    # every headline figure the card reports is visible in the workbook
    head(ws, 1, ["Figure", "Amount"])
    for i, (lab, v) in enumerate(R["summary_rows"], 2):
        ws.cell(i, 1, lab)
        money(ws.cell(i, 2, v))
    widths(ws, [52, 18])
    wb.save(path)


# ---------------------------------------------------------------- run
def run(inputs, outdir):
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    text, sample = _full_text(inputs), False
    if not text.strip():
        text, sample = SAMPLE, True
    X = _analyse(text, _choice(inputs))
    A = list(X["A"])
    if sample:
        A.insert(0, "No problem was given, so this is a worked sample (ICAI style: Zed Ltd taken over by Wye Ltd). Type your own problem in the same format.")
    A.append("AS 14 applies to companies that do not follow Ind AS; under Ind AS, business combinations follow Ind AS 103.")
    if X["Q"]:
        qtext = [q for _, q in X["Q"]]
        return {"summary": f"I need {len(qtext)} answer(s) before I can finish the amalgamation.", "files": [], "checks": [], "numbers": {},
                "assumptions": A, "questions": qtext, "qcard": [{"id": i, "kind": "text", "options": [], "text": q} for i, q in X["Q"]],
                "relevant_inputs": ["question", "source", "method"]}
    R = X["R"]
    R["assumptions"] = A
    pay, gw = R["pay"], R["gw"]
    numbers = {"purchase_consideration": R["PC"], "pc_pref": pay["pref"]["total"], "pc_equity": pay["eq"]["total"], "net_assets": R["NA"],
               "realisation_profit": R["rbal"], "paid_to_equity_cash": R["cash_residual"], "goodwill": round(max(gw, 0), 2),
               "capital_reserve": round(max(-gw, 0), 2), "securities_premium": R["SP"], "aar": R["aar"],
               "combined_total": R["BS"]["assets"] if R["BS"] else None}
    labels = {"purchase_consideration": "Purchase consideration", "pc_pref": "  of which to preference shareholders",
              "pc_equity": "  of which to equity shareholders", "net_assets": "Net assets taken over",
              "realisation_profit": "Profit (loss) on realisation", "paid_to_equity_cash": "Cash paid to equity shareholders at the end",
              "goodwill": "Goodwill", "capital_reserve": "Capital reserve", "securities_premium": "Securities premium",
              "aar": "Amalgamation adjustment reserve", "combined_total": "Combined balance sheet total"}
    R["summary_rows"] = [(labels[k], v) for k, v in numbers.items() if v is not None]
    xl = outdir / "amalgamation.xlsx"
    write_excel(R, X["F"], xl)
    lines = [f"Amalgamation of {R['tor']} into {R['tee']} - {R['method']} method (AS 14).",
             f"Purchase consideration: ₹{_m(R['PC'])}" + (f" (preference ₹{_m(pay['pref']['total'])}, equity ₹{_m(pay['eq']['total'])})" if pay["pref"]["total"] else "") + ".",
             f"Net assets taken over: ₹{_m(R['NA'])}."]
    if R["method"] == "purchase":
        lines.append(f"Goodwill: ₹{_m(gw)}." if gw > 0.005 else f"Capital reserve: ₹{_m(-gw)}." if gw < -0.005 else "No goodwill or capital reserve.")
    lines.append(f"{'Profit' if R['rbal'] >= 0 else 'Loss'} on realisation (transferor): ₹{_m(abs(R['rbal']))}.")
    if R["pc_cash"] or R["cash_residual"]:
        lines.append(f"Cash paid to the equity shareholders at the end: ₹{_m(R['cash_residual'])}.")
    if R["SP"]:
        lines.append(f"Securities premium: ₹{_m(R['SP'])}.")
    if R["aar"]:
        lines.append(f"Amalgamation adjustment reserve: ₹{_m(R['aar'])}.")
    if R["BS"]:
        lines.append(f"Combined balance sheet total: ₹{_m(R['BS']['assets'])}.")
    ok = sum(c["pass"] for c in R["checks"])
    lines.append(f"Checks: {ok} of {len(R['checks'])} pass." + ("" if ok == len(R["checks"]) else " Please look at the failed checks."))
    return {"summary": "\n".join(lines), "files": [str(xl)], "checks": R["checks"], "numbers": numbers, "assumptions": A}


# ---------------------------------------------------------------- gold tests (ICAI illustrations, verified by hand)
I8_Y = """transferor: Y Ltd
transferee: X Ltd
equity capital: 3,000 | 10
pref capital: 1,700 | 100
reserve: General reserve | 250
reserve: Export profit reserve | 200
reserve: Investment allowance reserve | 100
reserve: Profit and loss | 500
liability: 13% Debentures | 350
liability: Trade payables | 350
liability: Other current liabilities | 150
asset: Land and building | 1,550
asset: Plant and machinery | 1,700
asset: Furniture | 350
asset: Investments | 500
asset: Inventories | 950
asset: Trade receivables | 1,030
cash: 520
pay pref: shares worth 1,870 @ 100 face 100 as 15% Preference share capital
pay equity: shares worth 3,500 @ 10 face 10
transferee capital: Equity share capital | 5,000
transferee capital: Preference share capital | 2,200
transferee reserve: General reserve | 500
transferee reserve: Export profit reserve | 300
transferee reserve: Profit and loss | 750
transferee liability: 13% Debentures | 500
transferee liability: Trade payables | 450
transferee liability: Other current liabilities | 200
transferee asset: Land and building | 2,500
transferee asset: Plant and machinery | 3,250
transferee asset: Furniture | 575
transferee asset: Investments | 700
transferee asset: Inventories | 1,250
transferee asset: Trade receivables | 900
transferee asset: Cash and bank | 725"""

I10 = """transferor: Vayu Ltd
transferee: Hari Ltd
method: purchase
equity capital: 3,00,000 | 10
pref capital: 1,00,000 | 100
reserve: General reserve | 70,000
liability: Gratuity fund | 20,000
liability: Trade payables | 80,000
asset: Goodwill | 25,000 | 50,000
asset: Buildings | 1,00,000 | 1,50,000
asset: Machinery | 1,50,000 | 1,60,000
asset: Inventories | 1,75,000 | less 10%
asset: Trade receivables | 1,00,000 | less 7.5%
cash: 20,000
pay pref: shares worth 1,10,000 @ 100 face 100 as 9% Preference share capital
pay equity: balance @ 10.50 face 10
transferee capital: Equity share capital | 10,00,000
transferee capital: 9% Preference share capital | 1,00,000
transferee reserve: General reserve | 70,000
transferee liability: Gratuity fund | 50,000
transferee liability: Trade payables | 1,30,000
transferee asset: Land and building | 3,00,000
transferee asset: Plant and machinery | 5,00,000
transferee asset: Goodwill | 50,000
transferee asset: Inventories | 2,50,000
transferee asset: Trade receivables | 2,00,000
transferee asset: Cash and bank | 50,000"""


def tests():
    import csv
    import tempfile
    out = []
    tmp = Path(tempfile.mkdtemp())

    def chk(name, cond, detail=""):
        out.append((name, bool(cond), detail))

    def near(a, b):
        return a is not None and abs(a - b) < 0.5

    def tot(R, a, side):
        return sum(v for _, v in R["acc"][a][side])

    def jline(R, acct, side):
        return [l[1 if side == "dr" else 2] for e in R["J"] for l in e["lines"] if l[0] == acct and l[1 if side == "dr" else 2]]

    def bsv(R, name):
        return next((v for n, c, v in R["BS"]["rows"] if _norm(n) == _norm(name)), None)

    # Illus 5 - purchase method
    r = run({"question": SAMPLE}, tmp)
    N = r["numbers"]
    chk("I5 PC 17,20,000 (pref 4,40,000, equity 12,80,000)", near(N.get("purchase_consideration"), 1720000) and near(N["pc_pref"], 440000) and near(N["pc_equity"], 1280000), r["summary"][:200])
    chk("I5 net assets 12,15,000", near(N.get("net_assets"), 1215000), str(N.get("net_assets")))
    chk("I5 profit on realisation 3,82,500", near(N.get("realisation_profit"), 382500), str(N.get("realisation_profit")))
    chk("I5 goodwill 5,15,000; SP 3,20,000", near(N.get("goodwill"), 515000) and near(N["securities_premium"], 320000), str(N))
    chk("I5 cash to equity 2,15,500", near(N.get("paid_to_equity_cash"), 215500), str(N.get("paid_to_equity_cash")))
    chk("I5 all checks pass", r["checks"] and all(c["pass"] for c in r["checks"]), str([c for c in r["checks"] if not c["pass"]]))
    chk("I5 Excel written", r["files"] and Path(r["files"][0]).is_file(), str(r["files"]))
    X = _analyse(SAMPLE)
    R = X["R"]
    chk("I5 realisation Dr 16,62,500 / Cr 20,45,000 before profit", near(tot(R, "Realisation A/c", "dr") - 382500, 1662500) and near(tot(R, "Realisation A/c", "cr"), 2045000))
    ca = R["acc"]["Cash / Bank A/c"]
    chk("I5 cash in 2,80,000, out 64,500 before equity", near(tot(R, "Cash / Bank A/c", "dr"), 280000) and near(tot(R, "Cash / Bank A/c", "cr") - 215500, 64500), str(ca)[:200])
    chk("I5 equity shareholders total 13,35,500", near(tot(R, "Equity shareholders A/c", "cr"), 1335500))
    chk("I5 J2 goodwill 5,05,000 then 10,000 for expenses", jline(R, "Goodwill", "dr") == [505000, 10000], str(jline(R, "Goodwill", "dr")))
    chk("I5 goodwill of Zed not taken over (assumption)", any("not taken over" in a for a in X["A"]))
    chk("I5 debentures taken at 2,10,000; workmen liability 5,000", jline(R, "6% Debentures", "cr") == [210000] and jline(R, "Workmen compensation reserve (liability portion)", "cr") == [5000])
    chk("empty input -> sample", "worked sample" in " ".join(run({}, tmp)["assumptions"]))

    # Illus 8 - pooling and purchase
    r = run({"question": I8_Y, "method": "pooling"}, tmp)
    R = _analyse(I8_Y, "pooling")["R"]
    chk("I8 pooling: loss on realisation 550", near(r["numbers"]["realisation_profit"], -550), r["summary"][:200])
    chk("I8 pooling: equity shareholders 4,050", near(tot(R, "Equity shareholders A/c", "cr"), 4050))
    chk("I8 pooling: GR Dr 500 and P&L Dr 170", jline(R, "General reserve", "dr") == [500] and jline(R, "Profit and loss", "dr") == [170], str(R["J"][1]["lines"])[:200])
    chk("I8 pooling: reserves 1,930 (GR 250, EPR 500, IAR 100, P&L 1,080)", near(R["BS"]["res"], 1930) and near(bsv(R, "General reserve"), 250)
        and near(bsv(R, "Export profit reserve"), 500) and near(bsv(R, "Investment allowance reserve"), 100) and near(bsv(R, "Profit and loss"), 1080), str(R["BS"]["rows"])[:200])
    chk("I8 pooling: share capital 12,570; total 16,500", near(R["BS"]["cap"], 12570) and near(r["numbers"]["combined_total"], 16500))
    chk("I8 pooling: all checks pass", all(c["pass"] for c in r["checks"]), str([c for c in r["checks"] if not c["pass"]]))
    r = run({"question": I8_Y, "method": "purchase"}, tmp)
    N = r["numbers"]
    R = _analyse(I8_Y, "purchase")["R"]
    chk("I8 purchase: NA 5,750, PC 5,370, CR 380", near(N["net_assets"], 5750) and near(N["purchase_consideration"], 5370) and near(N["capital_reserve"], 380), str(N))
    chk("I8 purchase: AAR 300; reserves 1,930; total 16,500", near(N["aar"], 300) and near(R["BS"]["res"], 1930) and near(N["combined_total"], 16500) and near(bsv(R, "Amalgamation adjustment reserve"), -300))
    chk("I8 purchase: all checks pass", all(c["pass"] for c in r["checks"]), str([c for c in r["checks"] if not c["pass"]]))
    r = run({"question": I8_Y}, tmp)
    chk("I8 no method + auto -> method question", "method" in [q["id"] for q in r.get("qcard", [])] and not r["files"], r["summary"])
    ta = typed_answers({"question": I8_Y}, "pooling")
    chk("typed 'pooling' answers the method question", ta and json.loads(ta).get("method") == "pooling", str(ta))
    r = run({"question": I8_Y, "answers": ta or ""}, tmp)
    chk("answers flow: pooling then total 16,500", near(r["numbers"].get("combined_total"), 16500), r["summary"][:150])
    chk("typed new full problem -> None", typed_answers({"question": I8_Y}, I10) is None)

    # Illus 10 - balance @ premium, % reductions
    r = run({"question": I10}, tmp)
    N = r["numbers"]
    R = _analyse(I10)["R"]
    eqs = R["pay"]["eq"]["secs"][0]
    chk("I10 NA = PC = 5,30,000", near(N["net_assets"], 530000) and near(N["purchase_consideration"], 530000), str(N))
    chk("I10 profit 50,000; equity shareholders 4,20,000", near(N["realisation_profit"], 50000) and near(tot(R, "Equity shareholders A/c", "cr"), 420000))
    chk("I10 40,000 shares; SP 20,000; no goodwill / capital reserve", near(eqs["count"], 40000) and near(N["securities_premium"], 20000) and N["goodwill"] == 0 and N["capital_reserve"] == 0, str(eqs))
    chk("I10 realisation Dr 5,80,000 before profit", near(tot(R, "Realisation A/c", "dr") - 50000, 580000))
    chk("I10 combined total 19,80,000", near(N["combined_total"], 1980000) and all(c["pass"] for c in r["checks"]), str([c for c in r["checks"] if not c["pass"]]))

    # Illus 9 - "8 for every 6", preference at a discount, debentures at a premium, 5% reductions, mutual owing, expenses
    I9 = """transferor: Q Ltd
transferee: P Ltd
method: purchase
equity capital: 3,00,000 | 10
pref capital: 1,00,000 | 100
reserve: Reserves and surplus | 1,70,000
liability: 12% Debentures | 1,50,000 | plus 8% | as 12% Debentures in Q Ltd
liability: Sundry creditors | 1,25,000
liability: Bills payable | 25,000
asset: Property, plant and equipment | 2,50,000 | plus 15%
asset: Non-current investments | 80,000
asset: Inventories | 3,20,000 | less 5%
asset: Debtors | 1,90,000 | less 5%
asset: Bills receivable | 20,000
cash: 10,000
pay pref: shares worth 90,000 @ 100 face 100 as 10% Preference share capital
pay equity: 8 shares @ 10 face 10 for every 6 shares held
expenses: 30,000 | transferee pays 30,000
mutual owing: 10,000"""
    r = run({"question": I9}, tmp)
    N = r["numbers"]
    R = _analyse(I9)["R"]
    chk("I9 PC 4,90,000 (equity 4,00,000; pref 90,000); NA 5,70,000", near(N.get("purchase_consideration"), 490000) and near(N["pc_equity"], 400000) and near(N["net_assets"], 570000), str(N))
    chk("I9 capital reserve 80,000 in J2, 50,000 after expenses", jline(R, "Capital reserve", "cr") == [80000] and near(N["capital_reserve"], 50000), str(jline(R, "Capital reserve", "cr")))
    chk("I9 debentures taken at 1,62,000; mutual owing 10,000", jline(R, "12% Debentures in Q Ltd", "cr") == [162000] and jline(R, "Trade payables", "dr") == [10000])
    chk("I9 loss 70,000; nothing left in cash; all checks pass", near(N["realisation_profit"], -70000) and near(N["paid_to_equity_cash"], 0) and all(c["pass"] for c in r["checks"]), str([c for c in r["checks"] if not c["pass"]]))

    # questions, answers and guards
    no_pay = "\n".join(l for l in SAMPLE.splitlines() if not l.startswith("pay equity"))
    r = run({"question": no_pay}, tmp)
    chk("missing pay equity -> question, no files", "pay_equity" in [q["id"] for q in r.get("qcard", [])] and not r["files"], r["summary"])
    chk("ask() gives the question; ready() is False", len(ask({"question": no_pay})) == 1 and not ready({"question": no_pay}))
    chk("ready() True for full I5; False for empty", ready({"question": SAMPLE}) and not ready({}))
    r = run({"question": no_pay, "answers": "pay equity: cash 20 per share + 1 shares @ 140 face 100 per share"}, tmp)
    chk("plain answer text completes it (PC 17,20,000)", near(r["numbers"].get("purchase_consideration"), 1720000), r["summary"][:120])
    r = run({"question": no_pay, "answers": json.dumps({"pay_equity": "cash 20 per share + 1 shares @ 140 face 100 per share"})}, tmp)
    chk("question-card answer JSON completes it", near(r["numbers"].get("purchase_consideration"), 1720000), r["summary"][:120])
    ta = typed_answers({"question": no_pay}, "cash 20 per share + 1 shares @ 140 face 100 per share")
    chk("typed unlabelled pay answer -> pay_equity", ta and "pay_equity" in json.loads(ta), str(ta))
    bad = SAMPLE.replace("asset: Patents | 50,000 | 20,000", "asset: Patents | 60,000 | 20,000")
    r = run({"question": bad}, tmp)
    chk("BS not tallying -> tally question with difference 10,000", any(q["id"] == "tally" and "10,000" in q["text"] for q in r.get("qcard", [])), r["summary"])
    r = run({"question": SAMPLE.replace("pay equity: cash 20 per share + 1 shares @ 140 face 100 per share", "pay equity: some mystery")}, tmp)
    chk("unreadable pay -> pay_read question", any(q["id"] == "pay_read_eq" for q in r.get("qcard", [])), r["summary"])
    r = run({"question": SAMPLE.replace("@ 140 face 100 per share", "@ 140 per share")}, tmp)
    chk("face value missing -> question, not a guess", any(q["id"] == "pay_read_eq" and "face value" in q["text"] for q in r.get("qcard", [])), str(r.get("questions")))
    r = run({"question": I10.replace("liability: Trade payables | 80,000", "liability: Trade payables | 80,000 | retain paid 80,000")}, tmp)
    chk("cash short (liability kept, cash handed over) -> question", any(q["id"] == "cash_short" and "80,000" in q["text"] for q in r.get("qcard", [])), r["summary"])
    chk("P&L finder skips 'Export profit reserve'", all("Export profit reserve" not in str(e["lines"]) or e["narr"].startswith("Statutory") or "pooling" in e["narr"] for e in _analyse(I8_Y, "pooling")["R"]["J"])
        and jline(_analyse(I8_Y, "pooling")["R"], "Export profit reserve", "dr") == [])
    r = run({"question": "Please solve the amalgamation of A Ltd and B Ltd"}, tmp)
    chk("free text with no lines -> format question", any(q["id"] == "format" for q in r.get("qcard", [])), r["summary"])
    chk("amounts: 2 lakh, (20,000), Rs 12,500/-", _amt("2 lakh") == 200000 and _amt("(20,000)") == -20000 and _amt("Rs 12,500/-") == 12500)
    chk("unknown label ignored with a note", any("label not known" in n for n in _parse("colour: blue\nequity capital: 100 | 10")["notes"]))
    chk("known() reads names", known({"question": SAMPLE}).get("transferee") == "Wye Ltd")
    # a sheet in the same format
    p = tmp / "vayu.csv"
    with open(p, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["Line", "Value"])
        for ln in I10.splitlines():
            lab, _, rest = ln.partition(":")
            w.writerow([lab] + [x.strip() for x in rest.split("|")])
    r = run({"source": str(p)}, tmp)
    chk("CSV source gives the same I10 answer", near(r["numbers"].get("combined_total"), 1980000), r["summary"][:150])
    return out


if __name__ == "__main__":
    res = tests()
    for n, ok, d in res:
        if not ok:
            print("FAIL", n, "|", str(d)[:200])
    print(f"{sum(1 for x in res if x[1])}/{len(res)} pass")
