"""Internal reconstruction (reduction of capital): journal entries, capital reduction account and the balance sheet after the scheme.

How the problem is given (one fact per line; "|" separates the parts; ";" may also separate lines):
  balance sheet before the scheme
    company: A & Co Ltd
    equity capital: 7,50,000 | 10                 (amount | face value of one share)
    pref capital: 6% Preference share capital | 4,00,000 | 100
    reserve: Profit and loss | (5,35,000)          (a debit balance in brackets)
    liability: Bank overdraft | 1,95,000           (netted with cash)
    asset: Freehold property | 4,25,000            cash: 20,000
  the scheme
    reduce equity: 10 to 2                         (per share; or "by 6,00,000")      reduce pref: 100 to 75
    convert pref: pref shares 4,80,000 as 5% Preference share capital + shares 1,80,000
    arrears: 96,000 | 25% in equity shares         (the rest is waived; "| 10% in cash")
    revalue: Freehold property | 3,87,500 | remaining      (value after the parts given away below; without "remaining" = whole asset)
    write off: Goodwill                            write off: Inventories | 65,000     write off: Trademarks | balance
    provision: Trade receivables | 68,500
    settle: Loan from directors | shares 90% | cash 5% | waive 5%
    settle: 6% Debentures | 1,20,000 | asset Freehold property 1,20,000      (parts: shares, pref shares .. as NAME, cash, waive,
                                                                              asset NAME AMT [book AMT], new NAME AMT)
    pay: Interest payable on debentures            issue: 8% Debentures | 1,30,000      sell: Investments | 1,40,000
    expense: Penalty on cancelling contracts | 12,500

Order used: reductions and conversions, arrears, revaluations and write-offs, settlements / payments / issues / sales / expenses,
then "write off ... | balance", and whatever credit is left in the capital reduction account goes to capital reserve.
Code does all the arithmetic. Anything missing or not adding up comes back as a question.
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
    "id": "internal_reconstruction", "title": "Internal reconstruction (capital reduction)", "category": "Accounting",
    "summary": "Reduction of share capital and the reconstruction scheme: journal entries, capital reduction account and the balance "
               "sheet after the scheme. Type the balance sheet and the scheme one fact per line (or upload a sheet in the same "
               "format). Asks when something is missing or does not add up. Excel with formulas.",
    "inputs": [
        {"name": "question", "label": "Balance sheet and scheme, one fact per line", "type": "text", "default": "",
         "help": "e.g. equity capital: 7,50,000 | 10 / reserve: Profit and loss | (5,35,000) / asset: Goodwill | 1,30,000 / "
                 "reduce equity: 10 to 2 / write off: Goodwill / write off: Profit and loss"},
        {"name": "source", "label": "Sheet or text file with the same lines (optional)", "type": "file", "default": ""},
        {"name": "answers", "label": "Your answers to my questions", "type": "text", "default": "", "hidden": True},
    ],
    "example": "company: Rebuilt Ltd\nequity capital: 7,50,000 | 50\npref capital: 7% Cumulative preference share capital | 6,00,000 | 50\n"
               "reserve: Profit and loss | (4,51,000)\nliability: Loan | 5,73,000\nliability: Trade payables | 2,07,000\n"
               "liability: Other current liabilities | 35,000\nasset: Building | 4,00,000\nasset: Plant | 2,68,000\n"
               "asset: Trademarks and goodwill | 3,18,000\nasset: Inventories | 4,00,000\nasset: Trade receivables | 3,28,000\n"
               "reduce equity: 50 to 2.50\nissue: Equity share capital | 1,12,500\n"
               "convert pref: pref shares 4,80,000 as 5% Preference share capital + shares 1,80,000\n"
               "settle: Loan | 1,50,000 | pref shares 1,20,000 as 5% Preference share capital | shares 30,000\n"
               "issue: Equity share capital | 1,00,000\npay: Loan | 2,00,000\nwrite off: Profit and loss\nwrite off: Plant | 35,000\n"
               "write off: Trademarks and goodwill | balance",
    "relevant_inputs": ["question", "source"],
}
SAMPLE = META["example"]

LABELS = [
    (r"company(?: name)?", "company"), (r"equity(?: share)? capital", "eq"), (r"pref(?:erence)?(?: share)? capital", "pref"),
    (r"reserves?(?: and surplus)?", "res"), (r"liabilit(?:y|ies)", "liab"), (r"assets?", "asset"),
    (r"cash(?: and bank| at bank| and cash equivalents)?|bank(?: balance)?", "cash"),
    (r"reduce equity|equity reduction|reduce equity shares", "red_eq"), (r"reduce pref(?:erence)?(?: shares)?|pref(?:erence)? reduction", "red_pref"),
    (r"convert pref(?:erence)?(?: shares)?", "conv_pref"), (r"(?:pref(?:erence)? )?(?:dividend )?arrears(?: of (?:pref(?:erence)? )?dividends?)?", "arrears"),
    (r"revalue|revaluation", "revalue"), (r"write off|write-off|writeoff", "writeoff"), (r"provision(?: for (?:bad|doubtful) debts)?", "provision"),
    (r"settle|settlement", "settle"), (r"pay|repay", "pay"), (r"issue|fresh issue|new issue", "issue"), (r"sell|sale", "sell"),
    (r"expenses?|scheme expenses|penalty", "expense"), (r"transfer book", "tbook"),
]
LINE_RE = re.compile(r"^\s*([A-Za-z][A-Za-z &'\-]{1,40}?)\s*:\s*(.*)$")
NUM = r"(\(?[\d,]+(?:\.\d+)?\)?)"
CRA, BANK = "Capital reduction A/c", "Bank"
OD = r"overdraft|\bod\b|cash credit"


def _kind(label):
    lab = re.sub(r"\s+", " ", str(label).strip().lower())
    for rx, k in LABELS:
        if re.fullmatch(rx, lab):
            return k
    return None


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


def _split_lines(text):
    out = []
    for ln in re.split(r"[\n;]", str(text or "")):
        ln = re.sub(r"^\s*(?:[-*•]|\d+[.)]|\([a-z]\)|\([ivx]+\))\s+", "", ln).strip()
        if ln:
            out.append(ln)
    return out


def _labelled(line):
    m = LINE_RE.match(line)
    return bool(m and _kind(m.group(1)))


def _parse(text):
    F = {"company": "", "eq": None, "eq_face": None, "pref": None, "pref_name": "Preference share capital", "pref_face": None,
         "items": [], "cash": 0.0, "scheme": [], "tbook": {}, "notes": [], "n": 0}

    def put(item):
        k = (item["cls"], _norm(item["name"]))
        for i, x in enumerate(F["items"]):
            if (x["cls"], _norm(x["name"])) == k:
                F["items"][i] = item
                return
        F["items"].append(item)

    for line in _split_lines(text):
        m = LINE_RE.match(line)
        if not m:
            continue
        k, raw = _kind(m.group(1)), m.group(2).strip()
        if not k:
            F["notes"].append(f"Line not used (label not known): “{line[:80]}”.")
            continue
        F["n"] += 1
        P = [p.strip() for p in raw.split("|")]
        bad = lambda: F["notes"].append(f"Line not used (amount not readable): “{line[:80]}”.")   # noqa: E731
        if k == "company":
            F["company"] = P[0]
        elif k == "eq":
            nums = [_amt(p) for p in P if _amt(p) is not None]
            if not nums:
                bad()
                continue
            F["eq"] = nums[0]
            F["eq_face"] = nums[1] if len(nums) > 1 else F["eq_face"]
        elif k == "pref":
            if _amt(P[0]) is None:
                F["pref_name"], P = P[0], P[1:]
            nums = [_amt(p) for p in P if _amt(p) is not None]
            if not nums:
                bad()
                continue
            F["pref"] = nums[0]
            F["pref_face"] = nums[1] if len(nums) > 1 else F["pref_face"]
        elif k in ("res", "liab", "asset"):
            if len(P) == 1 and _amt(P[0]) is not None:
                P = [{"res": "Reserves", "liab": "Liabilities", "asset": "Assets"}[k], P[0]]
            if len(P) < 2 or _amt(P[1]) is None:
                bad()
                continue
            put({"cls": {"res": "res", "liab": "liab", "asset": "asset"}[k], "name": P[0], "amt": _amt(P[1])})
        elif k == "cash":
            if _amt(P[0]) is None:
                bad()
                continue
            F["cash"] = _amt(P[0])
        elif k == "tbook":
            if len(P) >= 2 and _amt(P[1]) is not None:
                F["tbook"][_norm(P[0])] = _amt(P[1])
        else:
            F["scheme"].append({"k": k, "P": P, "line": line})
    return F


# ---------------------------------------------------------------- the scheme
def _parts(spec, base, F):
    """'shares 90% | cash 5% | waive 5%' or 'pref shares 4,80,000 as 5% Preference share capital + shares 1,80,000' -> parts."""
    out, errs = [], []
    for p in [x.strip() for x in re.split(r"\s*[|+]\s*", spec) if x.strip()]:
        cls = None
        m = re.search(r"\s+as\s+(.+)$", p, re.I)
        if m:
            cls, p = m.group(1).strip(), p[:m.start()].strip()
        m = re.fullmatch(r"(pref(?:erence)? shares?|equity shares?|shares?|cash|waive[ds]?|waiver|asset|new)\s+(.*)$", p, re.I)
        if not m:
            errs.append(f"“{p}” is not a part I can read (use shares / pref shares / cash / waive / asset NAME / new NAME)")
            continue
        kind, rest = m.group(1).lower(), m.group(2).strip()
        name, book = None, None
        if kind in ("asset", "new"):
            mm = re.fullmatch(r"(.+?)\s+(\(?[\d,]+(?:\.\d+)?\)?%?)(?:\s+book\s+([\d,]+(?:\.\d+)?))?", rest, re.I)
            if not mm:
                errs.append(f"“{p}” needs a name and an amount (e.g. asset Freehold property 1,20,000)")
                continue
            name, rest, book = mm.group(1).strip(), mm.group(2), _amt(mm.group(3)) if mm.group(3) else None
        mp = re.fullmatch(r"([\d.]+)\s*%", rest)
        v = round(base * float(mp.group(1)) / 100, 2) if mp else _amt(rest)
        if v is None:
            errs.append(f"the amount in “{p}” is not readable")
            continue
        if kind.startswith("pref"):
            out.append({"kind": "sec", "acct": cls or "Preference share capital", "cls": "cap", "amt": v})
        elif kind.startswith(("equity", "share")):
            out.append({"kind": "sec", "acct": cls or "Equity share capital", "cls": "liab" if cls and re.search(r"debenture|loan|bond", cls, re.I) else "cap", "amt": v})
        elif kind == "cash":
            out.append({"kind": "cash", "acct": BANK, "cls": "asset", "amt": v})
        elif kind.startswith("waive"):
            out.append({"kind": "waive", "acct": CRA, "cls": "temp", "amt": v})
        elif kind == "asset":
            out.append({"kind": "asset", "acct": name, "cls": "asset", "amt": v, "book": book})
        else:
            out.append({"kind": "new", "acct": name, "cls": "liab", "amt": v})
    return out, errs


PHASE = {"red_eq": 0, "red_pref": 0, "conv_pref": 0, "arrears": 1, "revalue": 2, "writeoff": 2, "provision": 2,
         "settle": 3, "pay": 3, "issue": 3, "sell": 3, "expense": 3}


def _analyse(text):
    F = _parse(text)
    A, Q = list(F["notes"]), []
    if not F["n"]:
        return {"F": F, "A": A, "R": None, "Q": [("format", "Please give the balance sheet and the scheme one fact per line, for example:\n"
                                                  "equity capital: 7,50,000 | 10\nreserve: Profit and loss | (5,35,000)\nliability: Trade payables | 3,00,000\n"
                                                  "asset: Goodwill | 1,30,000\nasset: Plant | 9,55,000\nreduce equity: 10 to 2\nwrite off: Goodwill\n"
                                                  "write off: Profit and loss")]}
    if F["eq"] is None:
        Q.append(("equity", "What is the equity share capital before the scheme and the face value of one share? Reply like: equity capital: 7,50,000 | 10"))
    if not F["scheme"]:
        Q.append(("scheme", "What does the scheme say? One step per line, e.g. reduce equity: 10 to 2 / write off: Goodwill / settle: Loan | shares 90% | waive 10%"))
    assets = sum(x["amt"] for x in F["items"] if x["cls"] == "asset") + F["cash"]
    eql = (F["eq"] or 0) + (F["pref"] or 0) + sum(x["amt"] for x in F["items"] if x["cls"] in ("res", "liab"))
    if F["eq"] is not None and F["items"] and abs(assets - eql) > 0.5:
        Q.append(("tally", f"The balance sheet before the scheme does not tally: assets {_m(assets)} but capital + reserves + liabilities {_m(eql)} "
                           f"(difference {_m(abs(assets - eql))}). Please correct the wrong line."))
    if Q:
        return {"F": F, "A": A, "R": None, "Q": Q}
    return _run_scheme(F, A, assets, eql)


def _run_scheme(F, A, before_a, before_l):
    Q = []
    bal = {}                                  # key -> [display name, cls, amount] ; asset/temp: +dr, others: +cr

    def key(name):
        return _norm(name)

    def open_(name, cls, amt):
        bal[key(name)] = [name, cls, amt]

    open_("Equity share capital", "cap", F["eq"] or 0)
    if F["pref"]:
        open_(F["pref_name"], "cap", F["pref"])
    od = 0.0
    for x in F["items"]:
        if x["cls"] == "liab" and re.search(OD, x["name"], re.I):
            od += x["amt"]
            continue
        open_(x["name"], x["cls"], x["amt"])
    open_(BANK, "asset", F["cash"] - od)
    open_(CRA, "temp", 0.0)
    J = []

    def find(name, cls=None):
        k = key(name)
        if k in bal and (cls is None or bal[k][1] in cls):
            return bal[k]
        cand = [v for kk, v in bal.items() if (cls is None or v[1] in cls) and (k in kk or kk in k) and len(k) >= 4]
        return cand[0] if len(cand) == 1 else None

    def post(lines, narr):
        """lines: (account name, dr, cr, cls for a new account)."""
        L = [(a, round(d, 2), round(c, 2), cl) for a, d, c, cl in lines if abs(d) > 0.005 or abs(c) > 0.005]
        for a, d, c, cl in L:
            b = find(a)
            if b is None:
                open_(a, cl, 0.0)
                b = bal[key(a)]
            b[2] += (d - c) if b[1] in ("asset", "temp") else (c - d)
        J.append({"narr": narr, "lines": [(a, d, c) for a, d, c, _ in L]})

    def cra():
        return -bal[key(CRA)][2]              # a credit balance is positive here

    steps = sorted(enumerate(F["scheme"]), key=lambda t: (PHASE[t[1]["k"]] + (2 if t[1]["k"] == "writeoff" and any(re.fullmatch(r"balance(?: of capital reduction)?", p, re.I) for p in t[1]["P"][1:]) else 0), t[0]))
    transfers = {}                            # asset key -> amount given away at valuation (for "remaining" revaluations)
    for s in F["scheme"]:
        if s["k"] == "settle":
            for p in s["P"][1:]:
                mm = re.match(r"\s*asset\s+(.+?)\s+([\d,]+(?:\.\d+)?)\b", p, re.I)
                if mm:
                    transfers[key(mm.group(1))] = transfers.get(key(mm.group(1)), 0) + (_amt(mm.group(2)) or 0)
    revalued = {key(s["P"][0]) for s in F["scheme"] if s["k"] == "revalue" and s["P"]}
    balance_step = None
    for idx, s in steps:
        k, P, line = s["k"], s["P"], s["line"]
        if k in ("red_eq", "red_pref"):
            acct = "Equity share capital" if k == "red_eq" else F["pref_name"]
            b = find(acct, ("cap",))
            cap = b[2] if b else 0
            face = F["eq_face"] if k == "red_eq" else F["pref_face"]
            m1 = re.fullmatch(r"\s*(?:from\s+)?(?:rs\.?|₹)?\s*([\d,.]+)\s*(?:each\s*)?(?:to|->|→)\s*(?:rs\.?|₹)?\s*([\d,.]+)\s*(?:each|per share)?\s*", P[0], re.I)
            m2 = re.fullmatch(r"\s*by\s+" + NUM + r"\s*", P[0], re.I)
            if m1:
                old, new = _amt(m1.group(1)), _amt(m1.group(2))
                if face and abs(face - old) > 0.005 and abs(cap - old) > 0.5:
                    Q.append((f"face_{idx}", f"“{line}”: the face value given earlier is {_m(face)}, not {_m(old)}. Which is right?"))
                    continue
                if abs(cap - old) <= 0.5 and old > 1000:      # "7,50,000 to 1,50,000" = amounts
                    red = old - new
                else:
                    red = cap / old * (old - new)
            elif m2:
                red = _amt(m2.group(1))
            else:
                Q.append((f"read_{idx}", f"I could not read “{line}”. Write it like: reduce equity: 10 to 2 (per share) or reduce equity: by 6,00,000"))
                continue
            if red <= 0 or red > cap + 0.5:
                Q.append((f"read_{idx}", f"“{line}” reduces {acct} by {_m(red)}, but it stands at {_m(cap)}. Please check."))
                continue
            post([(acct, red, 0, "cap"), (CRA, 0, red, "temp")], f"{acct} reduced by {_m(red)} as per the scheme")
        elif k == "conv_pref":
            b = find(F["pref_name"], ("cap",))
            old = b[2] if b else 0
            if old <= 0:
                Q.append((f"read_{idx}", "There is no preference share capital to convert. Please give it as: pref capital: NAME | amount | face value"))
                continue
            parts, errs = _parts(" | ".join(P), old, F)
            for e in errs:
                Q.append((f"read_{idx}", f"“{line}”: {e}."))
            if errs:
                continue
            new = sum(p["amt"] for p in parts if p["kind"] != "waive")
            diff = round(old - new, 2)
            post([(b[0], old, 0, "cap")] + [(p["acct"], 0, p["amt"], p["cls"]) for p in parts if p["kind"] != "waive"]
                 + [(CRA, 0 if diff > 0 else -diff, diff if diff > 0 else 0, "temp")], f"{b[0]} converted as per the scheme")
        elif k == "arrears":
            tot = _amt(P[0])
            if tot is None:
                Q.append((f"read_{idx}", f"I could not read the arrears amount in “{line}”."))
                continue
            for x in P[1:]:
                mm = re.fullmatch(r"\s*([\d.]+%|[\d,]+(?:\.\d+)?)\s*(?:in|by|as|paid in|settled (?:in|by))?\s*(equity shares?|pref(?:erence)? shares?|cash)\s*", x, re.I)
                if not mm:
                    if not re.search(r"waive", x, re.I):
                        Q.append((f"read_{idx}", f"“{x}” in “{line}” is not clear. Write it like: arrears: 96,000 | 25% in equity shares"))
                    continue
                v = round(tot * float(mm.group(1)[:-1]) / 100, 2) if mm.group(1).endswith("%") else _amt(mm.group(1))
                to = mm.group(2).lower()
                acct, cl = (BANK, "asset") if to == "cash" else (("Preference share capital", "cap") if to.startswith("pref") else ("Equity share capital", "cap"))
                post([(CRA, v, 0, "temp"), (acct, 0, v, cl)], f"Arrears of preference dividend settled ({_m(v)} of {_m(tot)} by {to}); the rest is waived")
        elif k == "revalue":
            b = find(P[0], ("asset",))
            if b is None or len(P) < 2 or _amt(P[1]) is None:
                Q.append((f"name_{idx}", f"“{line}”: I cannot find “{P[0]}” among the assets, or the new value is missing."))
                continue
            new = _amt(P[1])
            if any(re.search(r"remain|after|balance", x, re.I) for x in P[2:]):
                new += transfers.get(key(b[0]), 0)
            g = round(new - b[2], 2)
            post([(b[0], g if g > 0 else 0, 0 if g > 0 else -g, "asset"), (CRA, 0 if g > 0 else -g, g if g > 0 else 0, "temp")],
                 f"{b[0]} revalued at {_m(new)} ({'gain' if g > 0 else 'loss'} {_m(abs(g))})")
        elif k in ("writeoff", "provision"):
            b = find(P[0], ("asset", "res"))
            if b is None:
                Q.append((f"name_{idx}", f"“{line}”: I cannot find “{P[0]}” in the balance sheet. Please use the same name as there."))
                continue
            if any(re.fullmatch(r"balance(?: of capital reduction)?", x, re.I) for x in P[1:]):
                balance_step = (idx, b)
                continue
            if b[1] == "res":
                if b[2] >= 0:
                    Q.append((f"name_{idx}", f"“{line}”: {b[0]} has a credit balance; only a debit balance (a loss) can be written off here."))
                    continue
                v = -b[2] if len(P) < 2 or _amt(P[1]) is None else abs(_amt(P[1]))
                post([(CRA, v, 0, "temp"), (b[0], 0, v, "res")], f"Debit balance of {b[0]} written off")   # a credit clears the debit balance
                continue
            v = b[2] if len(P) < 2 or _amt(P[1]) is None else _amt(P[1])
            if v > b[2] + 0.5:
                Q.append((f"read_{idx}", f"“{line}” writes off {_m(v)}, but {b[0]} stands at {_m(b[2])}."))
                continue
            shown = f"Provision for doubtful debts ({b[0]})" if k == "provision" else b[0]
            post([(CRA, v, 0, "temp"), (b[0], 0, v, "asset")], ("Provision made on " if k == "provision" else "Written off: ") + f"{b[0]} {_m(v)}")
            if k == "provision":
                J[-1]["lines"][1] = (shown, 0, round(v, 2))
        elif k == "settle":
            b = find(P[0], ("liab",))
            if b is None:
                Q.append((f"name_{idx}", f"“{line}”: I cannot find the liability “{P[0]}”. Please use the same name as in the balance sheet."))
                continue
            rest = P[1:]
            amt = b[2]
            if rest and _amt(rest[0]) is not None:
                amt, rest = _amt(rest[0]), rest[1:]
            parts, errs = _parts(" | ".join(rest), amt, F)
            for e in errs:
                Q.append((f"read_{idx}", f"“{line}”: {e}."))
            if errs:
                continue
            tot = round(sum(p["amt"] for p in parts), 2)
            if abs(tot - amt) > 0.5 or amt > b[2] + 0.5:
                Q.append((f"sum_{idx}", f"“{line}”: the parts add up to {_m(tot)} but {_m(amt)} is being settled (balance {_m(b[2])}). Please make them equal, "
                                        "e.g. add 'waive N' for the part given up."))
                continue
            L = [(b[0], amt, 0, "liab")]
            for p in parts:
                if p["kind"] == "asset":
                    ab = find(p["acct"], ("asset",))
                    if ab is None:
                        Q.append((f"name_{idx}", f"“{line}”: I cannot find the asset “{p['acct']}”."))
                        L = None
                        break
                    bk = p["book"] if p["book"] is not None else F["tbook"].get(key(ab[0]))
                    if key(ab[0]) in revalued or bk is None and abs(ab[2] - p["amt"]) < 0.5:
                        L.append((ab[0], 0, p["amt"], "asset"))
                    elif bk is None:
                        Q.append((f"book_{idx}", f"“{line}”: what is the book value of the part of {ab[0]} given away? Reply like: "
                                                 f"transfer book: {ab[0]} | 1,00,000 (or give a 'revalue' line for it)"))
                        L = None
                        break
                    else:
                        g = round(p["amt"] - bk, 2)
                        L += [(ab[0], 0, bk, "asset"), (CRA, 0 if g > 0 else -g, g if g > 0 else 0, "temp")]
                elif p["kind"] == "cash":
                    L.append((BANK, 0, p["amt"], "asset"))
                elif p["kind"] == "waive":
                    L.append((CRA, 0, p["amt"], "temp"))
                else:
                    L.append((p["acct"], 0, p["amt"], p["cls"]))
            if L:
                post(L, f"{b[0]} ({_m(amt)}) settled as per the scheme")
        elif k == "pay":
            b = find(P[0], ("liab",))
            if b is None:
                Q.append((f"name_{idx}", f"“{line}”: I cannot find the liability “{P[0]}”."))
                continue
            v = b[2] if len(P) < 2 or _amt(P[1]) is None else _amt(P[1])
            post([(b[0], v, 0, "liab"), (BANK, 0, v, "asset")], f"{b[0]} paid {_m(v)}")
        elif k == "issue":
            v = _amt(P[1]) if len(P) > 1 else None
            if v is None:
                Q.append((f"read_{idx}", f"“{line}”: the amount is missing. Write it like: issue: 8% Debentures | 1,30,000"))
                continue
            cl = "liab" if re.search(r"debenture|loan|bond|borrow", P[0], re.I) else "cap"
            post([(BANK, v, 0, "asset"), (P[0], 0, v, cl)], f"{P[0]} issued for cash {_m(v)}")
        elif k == "sell":
            b = find(P[0], ("asset",))
            v = _amt(P[1]) if len(P) > 1 else None
            if b is None or v is None:
                Q.append((f"name_{idx}", f"“{line}”: I cannot find the asset “{P[0]}”, or the sale price is missing."))
                continue
            g = round(v - b[2], 2)
            post([(BANK, v, 0, "asset"), (b[0], 0, b[2], "asset"), (CRA, 0 if g > 0 else -g, g if g > 0 else 0, "temp")],
                 f"{b[0]} sold for {_m(v)} ({'profit' if g >= 0 else 'loss'} {_m(abs(g))} to capital reduction)")
        elif k == "expense":
            v = next((_amt(x) for x in P if _amt(x) is not None), None)
            if v is None:
                Q.append((f"read_{idx}", f"“{line}”: the amount is missing."))
                continue
            post([(CRA, v, 0, "temp"), (BANK, 0, v, "asset")], f"{P[0] if _amt(P[0]) is None else 'Expenses'} paid {_m(v)} (charged to capital reduction)")
    if Q:
        return {"F": F, "A": A, "R": None, "Q": Q}
    if balance_step:
        idx, b = balance_step
        v = min(max(cra(), 0), b[2] if b[1] == "asset" else -b[2])
        if v > 0.005:
            post([(CRA, v, 0, "temp"), (b[0], 0, v, b[1])], f"Balance of the capital reduction account used to write down {b[0]} ({_m(v)})")
    left = round(cra(), 2)
    if left < -0.5:
        return {"F": F, "A": A, "R": None, "Q": [("cra_short", f"The scheme writes off {_m(-left)} more than the shareholders and creditors give up, so the capital "
                                                                 "reduction account would end with a debit balance. Please check the scheme (a larger reduction, or a smaller write-off).")]}
    if left > 0.5:
        post([(CRA, left, 0, "temp"), ("Capital reserve", 0, left, "res")], f"Balance of the capital reduction account transferred to capital reserve ({_m(left)})")
    # balance sheet after the scheme
    rows = []
    for name, cls, amt in bal.values():
        if cls == "temp" or abs(amt) < 0.005:
            continue
        if name == BANK:
            rows.append(("asset", "Cash and bank", round(amt, 2)) if amt > 0 else ("liab", "Bank overdraft", round(-amt, 2)))
        else:
            rows.append((cls, name, round(amt, 2)))
    order = ["cap", "res", "liab", "asset"]
    rows.sort(key=lambda r: order.index(r[0]))
    tot = lambda cl: round(sum(v for c, _, v in rows if c in cl), 2)   # noqa: E731
    after_a, after_l = tot(("asset",)), tot(("cap", "res", "liab"))
    for c, n, v in rows:
        if c == "res" and v < -0.5:
            A.append(f"Warning: {n} still shows a debit balance of {_m(-v)} after the scheme (not written off).")
        if c in ("asset", "liab") and v < -0.5:
            A.append(f"Warning: {n} is negative ({_m(v)}) after the scheme; check the scheme lines.")
    dr = round(sum(l[1] for e in J for l in e["lines"] if l[0] == CRA), 2)
    cr = round(sum(l[2] for e in J for l in e["lines"] if l[0] == CRA), 2)
    checks = [
        {"check": "Balance sheet before the scheme tallies", "pass": abs(before_a - before_l) <= 0.5, "detail": f"{_m(before_a)} = {_m(before_l)}"},
        {"check": "Every journal entry: debit = credit", "pass": all(abs(sum(l[1] for l in e["lines"]) - sum(l[2] for l in e["lines"])) < 0.5 for e in J), "detail": f"{len(J)} entries"},
        {"check": "Capital reduction account is closed", "pass": abs(bal[key(CRA)][2]) < 0.5, "detail": f"debits {_m(dr)} = credits {_m(cr)}"},
        {"check": "Balance sheet after the scheme tallies", "pass": abs(after_a - after_l) < 0.5, "detail": f"{_m(after_a)} = {_m(after_l)}"},
        {"check": "No accumulated loss left in reserves", "pass": not any(c == "res" and v < -0.5 for c, _, v in rows), "detail": ""},
    ]
    eq_after = next((v for c, n, v in rows if c == "cap" and _norm(n) == _norm("Equity share capital")), 0.0)
    return {"F": F, "A": A, "Q": [], "R": {"company": F["company"] or "The company", "J": J, "rows": rows, "after": after_a, "before": before_a,
                                          "cra_dr": dr, "cra_cr": cr, "cap_reserve": max(left, 0.0), "eq_after": eq_after,
                                          "pref_after": round(sum(v for c, n, v in rows if c == "cap" and re.search(r"pref", n, re.I)), 2),
                                          "cash_after": round(bal[key(BANK)][2], 2), "checks": checks}}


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
        out = []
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
            out.append(cells[0].rstrip(":") + ": " + " | ".join(cells[1:]) if len(cells) > 1 else cells[0])
        return "\n".join(out)
    return ""


def _answers(inputs):
    raw = inputs.get("answers") or ""
    if isinstance(raw, dict):
        return {str(k): str(v) for k, v in raw.items()}
    try:
        d = json.loads(raw) if str(raw).strip().startswith("{") else None
    except (ValueError, TypeError):
        d = None
    return {str(k): str(v) for k, v in d.items()} if isinstance(d, dict) else ({"_text": str(raw)} if str(raw).strip() else {})


def _answer_lines(qid, txt):
    txt = str(txt or "").strip()
    if "→" in txt:
        txt = txt.split("→")[-1].strip()
    lines = _split_lines(txt)
    if qid == "equity" and lines and not all(_labelled(l) for l in lines):
        return ["equity capital: " + " ".join(lines)]
    return [l for l in lines if _labelled(l)]


def _full_text(inputs):
    parts = [_source_text(inputs), str(inputs.get("question") or "")]
    for qid, a in _answers(inputs).items():
        parts.append("\n".join(_split_lines(a) if qid == "_text" else _answer_lines(qid, a)))
    return "\n".join(p for p in parts if p and p.strip())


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
    return {"company": F["company"]} if F["company"] else {}


def typed_answers(inputs, message):
    """Lines typed in the chat that answer the open questions (labelled lines, or the equity capital). New answers JSON, or None."""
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
    if re.search(r"(?im)^\s*equity(?: share)? capital\s*:", msg) and re.search(r"(?im)^\s*assets?\s*:", msg) and re.search(r"(?im)^\s*(?:reduce|write off|settle)", msg):
        return None                                   # a new problem, not answers
    msg = re.sub(r"(?im)^\s*my answers:?\s*$", "", msg).strip()
    lines = _split_lines(msg.split("→")[-1] if "→" in msg else msg)
    ans = _answers(inputs)
    if lines and all(_labelled(l) for l in lines):
        ans[f"extra_{len(ans) + 1}"] = msg[:2000]
    elif "equity" in free:
        ans["equity"] = msg[:500]
    else:
        return None
    return json.dumps(ans, ensure_ascii=False)


# ---------------------------------------------------------------- Excel
def write_excel(R, path):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    MONEY = "#,##,##0.00;(#,##,##0.00)"
    B, FILL = Font(bold=True), PatternFill("solid", fgColor="DDEBF7")
    wb = Workbook()

    def head(ws, r, vals):
        for j, v in enumerate(vals, 1):
            c = ws.cell(r, j, v)
            c.font, c.fill = B, FILL

    def money(c):
        c.number_format = MONEY
        return c

    def widths(ws, w):
        for col, x in zip("ABCDEF", w):
            ws.column_dimensions[col].width = x

    ws = wb.active
    ws.title = "Summary"
    head(ws, 1, ["Figure", "Amount"])
    for i, (lab, v) in enumerate(R["summary_rows"], 2):
        ws.cell(i, 1, lab)
        money(ws.cell(i, 2, v))
    widths(ws, [52, 18])

    ws = wb.create_sheet("Journal")
    head(ws, 1, ["No", "Particulars", "Debit", "Credit"])
    r = 2
    for i, e in enumerate(R["J"], 1):
        for a, d, c in e["lines"]:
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

    ws = wb.create_sheet("Capital reduction A-c")
    head(ws, 1, ["Dr particulars", "Amount", "Cr particulars", "Amount"])
    dr = [(e["narr"], l[1]) for e in R["J"] for l in e["lines"] if l[0] == CRA and l[1]]
    cr = [(e["narr"], l[2]) for e in R["J"] for l in e["lines"] if l[0] == CRA and l[2]]
    for i in range(max(len(dr), len(cr))):
        if i < len(dr):
            ws.cell(i + 2, 1, dr[i][0])
            money(ws.cell(i + 2, 2, dr[i][1]))
        if i < len(cr):
            ws.cell(i + 2, 3, cr[i][0])
            money(ws.cell(i + 2, 4, cr[i][1]))
    t = max(len(dr), len(cr)) + 2
    ws.cell(t, 1, "Total").font = B
    money(ws.cell(t, 2, f"=SUM(B2:B{t - 1})")).font = B
    ws.cell(t, 3, "Total").font = B
    money(ws.cell(t, 4, f"=SUM(D2:D{t - 1})")).font = B
    widths(ws, [60, 16, 60, 16])

    ws = wb.create_sheet("Balance sheet after")
    lab = {"cap": "Share capital", "res": "Reserves and surplus", "liab": "Liabilities", "asset": "Assets"}
    head(ws, 1, ["Class", "Item", "Amount"])
    for i, (c, n, v) in enumerate(R["rows"], 2):
        ws.cell(i, 1, lab[c])
        ws.cell(i, 2, n)
        money(ws.cell(i, 3, v))
    n = len(R["rows"]) + 1
    ws.cell(n + 2, 2, "Total equity & liabilities").font = B
    money(ws.cell(n + 2, 3, "=" + "+".join(f'SUMIF(A2:A{n},"{lab[c]}",C2:C{n})' for c in ("cap", "res", "liab")))).font = B
    ws.cell(n + 3, 2, "Total assets").font = B
    money(ws.cell(n + 3, 3, f'=SUMIF(A2:A{n},"Assets",C2:C{n})')).font = B
    ws.cell(n + 5, 2, f"{R['company']} (and reduced)")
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
        A.insert(0, "No problem was given, so this is a worked sample (ICAI style: Rebuilt Ltd). Type your own problem in the same format.")
    A.append("Reduction of capital needs the approval of the shareholders and the Tribunal (Companies Act 2013, section 66); "
             "the entries here follow the scheme as given.")
    if X["Q"]:
        qtext = [q for _, q in X["Q"]]
        return {"summary": f"I need {len(qtext)} answer(s) before I can finish the reconstruction.", "files": [], "checks": [], "numbers": {},
                "assumptions": A, "questions": qtext, "qcard": [{"id": i, "kind": "text", "options": [], "text": q} for i, q in X["Q"]],
                "relevant_inputs": ["question", "source"]}
    R = X["R"]
    R["assumptions"] = A
    numbers = {"capital_reduction_credits": R["cra_cr"], "capital_reduction_debits": R["cra_dr"], "capital_reserve": round(R["cap_reserve"], 2),
               "equity_capital_after": R["eq_after"], "pref_capital_after": R["pref_after"], "cash_after": R["cash_after"], "total_after": R["after"]}
    labels = {"capital_reduction_credits": "Capital reduction account - credits (sacrifices and gains)",
              "capital_reduction_debits": "Capital reduction account - debits (losses and write-offs)", "capital_reserve": "Capital reserve (balance left)",
              "equity_capital_after": "Equity share capital after the scheme", "pref_capital_after": "Preference share capital after the scheme",
              "cash_after": "Cash and bank after the scheme (negative = overdraft)", "total_after": "Balance sheet total after the scheme"}
    R["summary_rows"] = [(labels[k], v) for k, v in numbers.items()]
    xl = outdir / "internal_reconstruction.xlsx"
    write_excel(R, xl)
    lines = [f"Internal reconstruction of {R['company']}: {len(R['J'])} journal entries.",
             f"Capital reduction account: credits ₹{_m(R['cra_cr'])}, debits ₹{_m(R['cra_dr'])}" + (f"; balance ₹{_m(R['cap_reserve'])} to capital reserve." if R["cap_reserve"] > 0.005 else "; nothing left over."),
             f"Equity share capital after: ₹{_m(R['eq_after'])}" + (f"; preference share capital after: ₹{_m(R['pref_after'])}." if R["pref_after"] else "."),
             f"Cash and bank after: ₹{_m(R['cash_after'])}." if R["cash_after"] >= 0 else f"Bank overdraft after: ₹{_m(-R['cash_after'])}.",
             f"Balance sheet total: ₹{_m(R['before'])} before, ₹{_m(R['after'])} after."]
    ok = sum(c["pass"] for c in R["checks"])
    lines.append(f"Checks: {ok} of {len(R['checks'])} pass." + ("" if ok == len(R["checks"]) else " Please look at the failed checks."))
    return {"summary": "\n".join(lines), "files": [str(xl)], "checks": R["checks"], "numbers": numbers, "assumptions": A}


# ---------------------------------------------------------------- gold tests (ICAI illustrations, verified by hand)
I3 = """company: A & Co Ltd
equity capital: 7,50,000 | 10
pref capital: 6% Cumulative preference share capital | 4,00,000 | 100
reserve: Profit and loss | (5,35,000)
liability: 6% Debentures | 3,75,000
liability: Trade payables | 3,00,000
liability: Bank overdraft | 1,95,000
liability: Loan from directors | 1,00,000
liability: Interest payable on debentures | 22,500
asset: Freehold property | 4,25,000
asset: Plant | 50,000
asset: Goodwill | 1,30,000
asset: Patents | 37,500
asset: Investments | 55,000
asset: Inventories | 4,25,000
asset: Trade receivables | 4,85,000
reduce equity: 10 to 2
reduce pref: 100 to 75
arrears: 96,000 | 25% in equity shares
pay: Interest payable on debentures
settle: 6% Debentures | 1,20,000 | asset Freehold property 1,20,000
issue: 8% Debentures | 1,30,000
write off: Patents
write off: Goodwill
write off: Inventories | 65,000
provision: Trade receivables | 68,500
revalue: Freehold property | 3,87,500 | remaining
sell: Investments | 1,40,000
settle: Loan from directors | shares 90% | cash 5% | waive 5%
expense: Penalty on cancelling capital commitments | 12,500
write off: Profit and loss"""


def tests():
    import csv
    import tempfile
    out = []
    tmp = Path(tempfile.mkdtemp())

    def chk(name, cond, detail=""):
        out.append((name, bool(cond), detail))

    def near(a, b):
        return a is not None and abs(a - b) < 0.5

    def row(R, name):
        return next((v for c, n, v in R["rows"] if _norm(n) == _norm(name)), None)

    def allok(r):
        return r["checks"] and all(c["pass"] for c in r["checks"])

    # Illus 4 (the sample)
    r = run({"question": SAMPLE}, tmp)
    N = r["numbers"]
    R = _analyse(SAMPLE)["R"]
    chk("I4 capital reduction credits 7,12,500 = debits 7,12,500; no capital reserve", near(N.get("capital_reduction_credits"), 712500)
        and near(N["capital_reduction_debits"], 712500) and N["capital_reserve"] == 0, str(N))
    chk("I4 equity 4,60,000; 5% pref 6,00,000; loan 2,23,000; cash 12,500", near(N["equity_capital_after"], 460000) and near(row(R, "5% Preference share capital"), 600000)
        and near(row(R, "Loan"), 223000) and near(N["cash_after"], 12500), str(R["rows"])[:300])
    chk("I4 goodwill written down by the balance 1,66,500 to 1,51,500; plant 2,33,000", near(row(R, "Trademarks and goodwill"), 151500) and near(row(R, "Plant"), 233000))
    chk("I4 preference conversion debits capital reduction 60,000", any(e["narr"].endswith("converted as per the scheme") and (CRA, 60000.0, 0) in e["lines"] for e in R["J"]), str(R["J"][2:4])[:300])
    chk("I4 total 15,25,000; all checks pass; Excel written", near(N["total_after"], 1525000) and allok(r) and Path(r["files"][0]).is_file(), str([c for c in r["checks"] if not c["pass"]]))
    chk("empty input -> sample", "worked sample" in " ".join(run({}, tmp)["assumptions"]))
    # Illus 3
    r = run({"question": I3}, tmp)
    N = r["numbers"]
    R = _analyse(I3)["R"]
    chk("I3 capital reduction credits 8,72,500 = debits; nothing left", near(N.get("capital_reduction_credits"), 872500) and near(N["capital_reduction_debits"], 872500)
        and N["capital_reserve"] == 0, str(N))
    chk("I3 equity 2,64,000; pref 3,00,000; debentures 2,55,000 + 8% 1,30,000", near(N["equity_capital_after"], 264000) and near(N["pref_capital_after"], 300000)
        and near(row(R, "6% Debentures"), 255000) and near(row(R, "8% Debentures"), 130000), str(R["rows"])[:300])
    chk("I3 property 3,87,500; inventories 3,60,000; receivables 4,16,500; overdraft cleared, cash 35,000", near(row(R, "Freehold property"), 387500)
        and near(row(R, "Inventories"), 360000) and near(row(R, "Trade receivables"), 416500) and near(N["cash_after"], 35000) and row(R, "Bank overdraft") is None)
    chk("I3 revaluation gain 82,500 (remaining 3,87,500 + 1,20,000 given away - 4,25,000)", any((CRA, 0, 82500.0) in e["lines"] for e in R["J"]))
    chk("I3 total 12,49,000; all checks pass", near(N["total_after"], 1249000) and allok(r), str([c for c in r["checks"] if not c["pass"]]))
    alt = I3.replace("revalue: Freehold property | 3,87,500 | remaining", "revalue: Freehold property | 5,07,500")
    r = run({"question": alt}, tmp)
    chk("I3 written as whole-asset value 5,07,500 gives the same total", near(r["numbers"].get("total_after"), 1249000), r["summary"][:120])
    bk = I3.replace("revalue: Freehold property | 3,87,500 | remaining\n", "").replace("asset Freehold property 1,20,000", "asset Freehold property 1,20,000 book 1,00,000")
    r = run({"question": bk + "\nrevalue: Freehold property | 3,87,500 | remaining"}, tmp)
    chk("I3 transfer with its book value given + remaining revalued -> same total", near(r["numbers"].get("total_after"), 1249000), r["summary"][:150])
    # Illus 7 - share surrender written the equivalent way (reduction + settlements out of the surrendered shares)
    I7 = """company: Revise Ltd
equity capital: 10,00,000 | 100
reserve: Profit and loss | (6,00,000)
liability: 12% Debentures | 2,00,000
liability: Trade payables | 72,000
liability: Interest payable on debentures | 24,000
liability: Provision for taxation | 24,000
asset: Machinery | 1,00,000
asset: Inventory | 3,20,000
asset: Trade receivables | 2,70,000
cash: 30,000
reduce equity: by 5,00,000
settle: 12% Debentures | 1,50,000 | pref shares 1,00,000 as 12% Preference share capital | waive 50,000
settle: Interest payable on debentures | 18,000 | waive 18,000
settle: Trade payables | shares 50% | waive 50%
write off: Profit and loss"""
    r = run({"question": I7}, tmp)
    N = r["numbers"]
    R = _analyse(I7)["R"]
    chk("I7 capital reserve 4,000; equity 5,36,000; pref 1,00,000; debentures 50,000; interest 6,000; total 7,20,000",
        near(N.get("capital_reserve"), 4000) and near(N["equity_capital_after"], 536000) and near(N["pref_capital_after"], 100000)
        and near(row(R, "12% Debentures"), 50000) and near(row(R, "Interest payable on debentures"), 6000) and near(N["total_after"], 720000) and allok(r), str(N))

    # questions and guards
    r = run({"question": SAMPLE.replace("asset: Plant | 2,68,000", "asset: Plant | 2,78,000")}, tmp)
    chk("BS not tallying -> question with difference 10,000", any(q["id"] == "tally" and "10,000" in q["text"] for q in r.get("qcard", [])), r["summary"])
    r = run({"question": I3.replace("waive 5%", "waive 2%")}, tmp)
    chk("settlement parts not adding up -> question", any(q["id"].startswith("sum_") for q in r.get("qcard", [])), r["summary"])
    r = run({"question": SAMPLE.replace("write off: Plant | 35,000", "write off: Machinery | 35,000")}, tmp)
    chk("unknown item name -> question, not a guess", any(q["id"].startswith("name_") and "Machinery" in q["text"] for q in r.get("qcard", [])), r["summary"])
    r = run({"question": SAMPLE.replace("reduce equity: 50 to 2.50", "reduce equity: 50 to 45")}, tmp)
    chk("losses bigger than the sacrifice -> question (capital reduction would be in debit)", any(q["id"] == "cra_short" for q in r.get("qcard", [])), str(r.get("questions")))
    nb = I3.replace("revalue: Freehold property | 3,87,500 | remaining\n", "")
    r = run({"question": nb}, tmp)
    chk("asset given away at a value without its book value -> question", any(q["id"].startswith("book_") for q in r.get("qcard", [])), str(r.get("questions"))[:200])
    simple = "equity capital: 10,00,000 | 10\nreserve: Profit and loss | (3,00,000)\nliability: Trade payables | 2,00,000\nasset: Plant | 9,00,000\nreduce equity: 10 to 6\nwrite off: Profit and loss"
    r = run({"question": simple}, tmp)
    chk("leftover credit goes to capital reserve (4,00,000 - 3,00,000 = 1,00,000)", near(r["numbers"].get("capital_reserve"), 100000) and allok(r), r["summary"][:200])
    noeq = "\n".join(l for l in simple.splitlines() if not l.startswith("equity"))
    r = run({"question": noeq}, tmp)
    chk("equity missing -> question", any(q["id"] == "equity" for q in r.get("qcard", [])))
    ta = typed_answers({"question": noeq}, "10,00,000 | 10")
    r = run({"question": noeq, "answers": ta or ""}, tmp)
    chk("typed '10,00,000 | 10' answers it", near(r["numbers"].get("capital_reserve"), 100000), str(ta))
    r = run({"question": "Please reconstruct my company"}, tmp)
    chk("free text with no lines -> format question", any(q["id"] == "format" for q in r.get("qcard", [])))
    chk("ready(): sample True, empty False", ready({"question": SAMPLE}) and not ready({}))
    p = tmp / "rebuilt.csv"
    with open(p, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        for ln in SAMPLE.splitlines():
            lab, _, rest = ln.partition(":")
            w.writerow([lab] + [x.strip() for x in rest.split("|")])
    r = run({"source": str(p)}, tmp)
    chk("CSV source gives the same I4 answer", near(r["numbers"].get("total_after"), 1525000), r["summary"][:150])
    return out


if __name__ == "__main__":
    res = tests()
    for n, ok, d in res:
        if not ok:
            print("FAIL", n, "|", str(d)[:300])
    print(f"{sum(1 for x in res if x[1])}/{len(res)} pass")
