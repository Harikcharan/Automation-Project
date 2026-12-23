"""
accountant_agents.py - the accountant (journal entry) step as a multi-agent team, compared with one AI working alone.
Build-order step 3 of reports/multi_agent_design.html.

Test set: the S2 HARD exam set (124 tricky transactions: new suppliers, abbreviated bank narrations, blocked GST credit,
fixed assets, owner's capital/drawings ...), where one AI alone got about 75% in S2. Also usable on the normal exam set.

SINGLE AGENT (baseline)  Gemini 3.5 Flash-Lite, with similar past entries (the best S2 set-up), answers alone; its answer is posted.

MULTI-AGENT TEAM
  1. Fact finder (code)   gives the AI what code already knows for sure: whose document it is, which known party a bank
                          narration names (also abbreviated: "D C A CONDUITS" = Deccan Cables & Conduits), the owner and staff,
                          service (SAC 99..) or goods (HSN), whether we sell this item, how this supplier was booked last year.
                          Code also DECIDES what it can: cash vs credit sale = does the buyer have a GSTIN.
  2. Three voters (AI)    three different companies' models answer independently: Google Gemini 3.5 Flash-Lite,
                          OpenAI GPT-OSS 20B (Groq), Alibaba Qwen 3.8 27B (Groq).
  3. Rule checker (code)  the account must suit the document (a purchase is never Sales, money in is never an expense,
                          a named supplier's payment goes to that supplier, food/meals for staff = GST credit blocked s.17(5) ...).
  4. Decision             all three agree, or 2 of 3 agree, AND the rules pass -> posted.
                          Otherwise -> 5. Reviewer (AI, Gemini 3.5 Flash) sees the votes and the rule problems and decides;
                          if the reviewer's answer still breaks a rule -> 6. human review queue (never posted silently).
  The entry itself (amounts, GST lines, round-off) is always written by code from the decision (AI decides WHAT, code HOW MUCH).

    .venv-rag/Scripts/python scripts/accountant_agents.py            # hard set (cached AI answers re-used)
    .venv-rag/Scripts/python scripts/accountant_agents.py --set test # the normal exam set (298)
    --fresh  ignore cached AI answers
"""
import hashlib
import json
import re
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import agent as A               # noqa: E402  (free AI providers)
import classification as C      # noqa: E402  (S2: prompt, past examples, entry builder, answer key)
from compliance_audit import parse_list  # noqa: E402  (reads a JSON list, or single objects written without [ ])

PROJECT = Path(__file__).resolve().parents[1]
OUT = PROJECT / "results" / "accountant_agents"
CACHE = OUT / "ai_cache"
BATCH = 4                                                   # documents per AI call (Groq free tier: about 8,000 tokens a minute)

# Gemini 3.5 Flash-Lite: the larger free allowance (14 Dec: Gemini 3 Flash ran out mid-run). The single agent uses the same model.
VOTERS = {"gemini": ("gemini", "gemini-3.5-flash-lite"), "gpt-oss": ("groq", "openai/gpt-oss-20b"), "qwen": ("groq", "qwen/qwen3.8-27b")}
for k, pm in VOTERS.items():                                # one model per voter, no fallback: a vote must be that model's own
    A.CHAINS[f"acc_{k}"] = [pm]
    A.BRAINS[f"acc_{k}"] = pm
A.CHAINS["acc_reviewer"] = [("gemini", "gemini-3.5-flash"), ("gemini", "gemini-3-flash-preview"), ("gemini", "gemini-3.5-flash-lite")]
A.BRAINS["acc_reviewer"] = ("gemini", "gemini-3.5-flash")

ACC = {c["account"]: c["group"] for c in C.chart()}
NAMES = list(ACC)
PARTY_GROUPS = {"Trade Receivables", "Trade Payables"}
EXPENSE_GROUPS = {"Other Expenses", "Employee Benefits Expense", "Finance Costs"}
CASH_WDL = re.compile(r"\bSELF\b|\bATW\b|\bATM\b|CASH WDL|CASH WITHDRAWAL|\bNWD\b", re.I)
CHARGE = re.compile(r"CHG|CHRG|CHARGE|FEE|COMMISSION|GST|SMS|AMC|PENAL", re.I)
BLOCKED = re.compile(C.BLOCKED + r"|lunch|dinner|breakfast|party|hotel stay|club", re.I)   # s.17(5) CGST Act: food etc.


# ------------------------------------------------------------------------------------------------ 1. fact finder (code)
def _clean(s):
    return re.sub(r"\s+", " ", re.sub(r"[^A-Z0-9 ]", " ", s.upper().replace("&", " AND "))).strip()


def party_patterns():
    """How a bank narration may write each known party: full name, initials + last word, or cut off after 15 letters."""
    pats = {}
    people = {C.OWNER: "OWNER", **{s: "STAFF" for s in C.STAFF}}
    for p in [a for a, g in ACC.items() if g in PARTY_GROUPS] + list(people):
        full = _clean(p)
        w = full.split()
        cands = {full, full[:15].strip()}
        if len(w) >= 3:
            cands.add(" ".join(x[0] for x in w[:-1]) + " " + w[-1])
        pats[p] = (people.get(p) or ACC[p], [c for c in cands if len(c) >= 6])
    return pats


PATS = party_patterns()


def find_party(narr):
    n = " " + _clean(narr) + " "
    hits = [p for p, (_, cs) in PATS.items() if any(f" {c} " in n or f" {c}" in n for c in cs)]
    if not hits:                                            # name cut short by the bank: "NANDI KRIS" = start of one party's name only
        for seg in re.split(r"[/\-]", narr):
            s = _clean(seg)
            if len(s) >= 8 and " " in s:
                pre = [p for p in PATS if _clean(p).startswith(s)]
                if len(pre) == 1:
                    hits = pre
    return hits


def history_index():
    """Last year's decisions by supplier and the items we sell."""
    by_seller, sold = {}, set()
    for h in C.load("history.jsonl"):
        f = h["fields"]
        if h["source"] == "invoice" and f.get("doc_type") == "purchase":
            by_seller.setdefault(f["seller"], Counter())[C.label_of(h)["account"]] += 1
        if h["source"] == "invoice" and f.get("doc_type") == "sales":
            sold |= {l["description"].lower() for l in f.get("lines", [])}
    return by_seller, sold


HIST, SOLD = history_index()


def facts(r):
    """What code knows for sure about this document - given to the AI, and used by the rule checker."""
    f, src, out = r["fields"], r["source"], []
    if src == "bank_statement":
        money_in = float(f["deposit"] or 0) > 0
        out.append(f"money {'IN (deposit)' if money_in else 'OUT (withdrawal)'}")
        if not money_in and CASH_WDL.search(f["narration"]):      # 16 Dec fix: "CHQ WDL SELF" was new wording; 2 voters called it Bank Charges/Drawings
            out.append("the narration is a CASH WITHDRAWAL from the bank (cheque to SELF / ATM): the money goes to the Cash account (petty cash)")
        for p in find_party(f["narration"]):
            kind = PATS[p][0]
            out.append({"OWNER": f"the narration names the OWNER {p}: owner's money = Capital (in) or Drawings (out)",
                        "STAFF": f"the narration names our STAFF member {p}: salary",
                        "Trade Payables": f"the narration names our SUPPLIER ledger '{p}'",
                        "Trade Receivables": f"the narration names our CUSTOMER ledger '{p}'"}[kind])
    elif src in ("invoice", "credit_note", "debit_note"):
        if f.get("doc_type") in ("sales", "credit_note"):
            out.append("buyer has a GSTIN: credit sale to a registered customer" if f.get("buyer_gstin") else
                       "buyer has NO GSTIN: walk-in customer paying cash")
        if f.get("doc_type") == "purchase":
            for l in f.get("lines", []):
                code = str(l.get("hsn", ""))
                kind = "a SERVICE (SAC 99..)" if code.startswith("99") else "GOODS (HSN)"
                we_sell = l["description"].lower() in SOLD
                out.append(f"'{l['description']}' is {kind}" + ("" if code.startswith("99") else
                           ("; we sell this item (stock for resale)" if we_sell else "; NOT an item we have sold before")))
            past = HIST.get(f["seller"])
            out.append(f"last year this supplier was booked to: {dict(past)}" if past else "new supplier (no history)")
    return out


def code_decides(r, lab):
    """Decisions code can make for sure override the AI."""
    lab = dict(lab)
    f = r["fields"]
    if r["source"] in ("invoice", "credit_note") and f.get("doc_type") in ("sales", "credit_note"):
        lab["cash"] = not f.get("buyer_gstin")
        lab["itc"] = None
    if r["source"] == "invoice" and f.get("doc_type") == "sales":
        lab["account"] = lab.get("account") or "Sales"
    if r["source"] != "invoice" or f.get("doc_type") != "purchase":
        lab["itc"] = None
    if r["source"] not in ("invoice", "credit_note") or f.get("doc_type") not in ("sales", "credit_note"):
        lab["cash"] = None
    return lab


# ------------------------------------------------------------------------------------------------ 3. rule checker (code)
def rule_check(r, lab):
    p, f, src = [], r["fields"], r["source"]
    acc = lab.get("account")
    g = ACC.get(acc)
    if acc not in ACC:
        return [f"'{acc}' is not in the chart of accounts"]
    kind = f.get("doc_type") if src in ("invoice", "credit_note", "debit_note") else src
    if kind == "sales" and acc != "Sales":
        p.append("a sales invoice is credited to Sales")
    if kind == "credit_note" and acc != "Sales Returns":
        p.append("our credit note for goods returned is Sales Returns")
    if kind == "debit_note" and acc != "Purchase Returns":
        p.append("our debit note to a supplier is Purchase Returns")
    if kind == "purchase":
        if g not in EXPENSE_GROUPS | {"Purchases of Stock-in-Trade", "Property, Plant and Equipment"} or acc == "Purchase Returns":
            p.append(f"a purchase invoice is debited to Purchases, an expense or a fixed asset, not '{acc}' ({g})")
        desc = " ".join(l["description"] for l in f.get("lines", []))
        if acc == "Purchases" and all(str(l.get("hsn", "")).startswith("99") for l in f.get("lines", [])):
            p.append("Purchases is for goods bought for resale; this invoice is only for services")
        if lab.get("itc") is None:
            p.append("say whether GST credit can be claimed (itc true/false)")
        elif lab.get("itc") is False and not BLOCKED.search(desc):
            p.append("GST credit is blocked only for items in s.17(5) (food, beverages, ...); this item is not one")
        elif lab.get("itc") is True and BLOCKED.search(desc):
            p.append("food / meals for staff: GST credit is blocked under s.17(5) CGST Act")
    if src == "bank_statement":
        money_in = float(f["deposit"] or 0) > 0
        if acc == C.BANK:
            p.append("the other account of a bank line cannot be the bank itself")
        if money_in and (g in EXPENSE_GROUPS | {"Purchases of Stock-in-Trade", "Property, Plant and Equipment"} or acc == "Drawings"):
            p.append(f"money came IN; '{acc}' ({g}) is not a source of money")
        if not money_in and (g in {"Revenue from Operations", "Other Income"} or acc in ("Capital", "Trade Receivables")):
            p.append(f"money went OUT; '{acc}' ({g}) is not a payment")
        if acc in ("Bank Charges", "Input CGST", "Input SGST", "Input IGST") and not CHARGE.search(f["narration"]):
            p.append(f"'{acc}' needs a bank-charge or GST word in the narration; this line has none")
        if CASH_WDL.search(f["narration"]) and not money_in and acc not in ("Cash", "Drawings"):
            p.append("a cash withdrawal (cheque to SELF / ATM) goes to Cash (or Drawings if for the owner's personal use)")
        named = find_party(f["narration"])
        trade = [x for x in named if PATS[x][0] in PARTY_GROUPS]
        if len(trade) == 1 and acc != trade[0]:
            p.append(f"the narration names the party '{trade[0]}'; the payment/receipt goes to that party's ledger")
        if len(named) == 1 and PATS[named[0]][0] == "OWNER" and acc not in ("Capital", "Drawings"):
            p.append("the owner's own money is Capital (in) or Drawings (out)")
    if src == "cash_voucher" and g not in EXPENSE_GROUPS:
        p.append("a petty cash voucher is an expense paid in cash")
    return p


# ------------------------------------------------------------------------------------------------ AI calls
def ask(brain, system, user, tag):
    """One AI call returning a JSON array; cached on disk so a re-run does not spend the free allowance again."""
    CACHE.mkdir(parents=True, exist_ok=True)
    cf = CACHE / f"{tag}-{hashlib.md5((brain + system + user).encode()).hexdigest()[:16]}.json"
    if cf.exists() and "--fresh" not in sys.argv:
        rec = json.loads(cf.read_text(encoding="utf-8"))
        return dict(rec, data=parse_list(rec["raw"]) or rec["data"], cached=True)
    t0 = time.perf_counter()
    try:
        msg, usage = A.call_brain(brain, [{"role": "system", "content": system}, {"role": "user", "content": user}], tools=False)
        raw = re.sub(r"<think>.*?</think>", "", A.clean(msg.get("content")), flags=re.S)
        err = ""
    except Exception as e:                                  # a voter that is unavailable simply does not vote
        raw, usage, err = "", {}, f"{type(e).__name__}: {str(e)[:200]}"
    data = parse_list(raw)                                  # 14 Dec fix: one answer written without [ ] was thrown away
    rec = {"data": data, "raw": raw[:8000], "error": err, "provider": A.LAST_PROVIDER.get(brain, ""),
           "seconds": round(time.perf_counter() - t0, 1), "tokens": (usage or {}).get("total_tokens", 0)}
    if not err:
        cf.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
    return rec


SCHEMA = ('\n\nYou get several documents, numbered. Answer ONLY with a JSON array, one object per document: '
          '[{"item": <number>, "account": "<ledger name>", "itc": true|false|null, "cash": true|false|null}, ...]')


def doc_block(i, r, ex, with_facts):
    s = f"### Item {i}\n{r['text'][:900]}\n"
    if with_facts:
        fs = facts(r)
        if fs:
            s += "Facts checked by code (certain): " + "; ".join(fs) + "\n"
    if ex:
        s += "Similar past entries: " + " || ".join(f"{h['text'][:200]!r} -> {json.dumps(C.label_of(h))}" for h in ex) + "\n"
    return s


def run_answers(brain, docs, ex, with_facts, tag, log):
    system = C.system_prompt() + SCHEMA
    out = {}
    for s in range(0, len(docs), BATCH):
        part = docs[s:s + BATCH]
        user = "\n".join(doc_block(j, r, ex.get(r["id"], []), with_facts) for j, r in enumerate(part))
        rec = ask(brain, system, user, tag)
        log.append({"agent": tag, "provider": rec["provider"], "seconds": rec["seconds"], "tokens": rec["tokens"], "error": rec["error"],
                    "cached": rec.get("cached", False)})
        for a in rec["data"]:
            if isinstance(a, dict) and isinstance(a.get("item"), int) and 0 <= a["item"] < len(part):
                out[part[a["item"]]["id"]] = C.parse_answer(json.dumps(a), NAMES)
        print(f"  {tag}: {min(s + BATCH, len(docs))}/{len(docs)}" + (f"  ({rec['error'][:80]})" if rec["error"] else ""), flush=True)
    return out


def key(lab):
    return (lab.get("account"), lab.get("itc"), lab.get("cash"))


def run_multi(docs, ex, log):
    votes = {k: run_answers(f"acc_{k}", docs, ex, True, f"vote-{k}", log) for k in VOTERS}
    items, doubt = {}, []
    for r in docs:
        vs = {k: code_decides(r, v[r["id"]]) for k, v in votes.items() if r["id"] in v}
        cnt = Counter(key(v) for v in vs.values())
        top, n = cnt.most_common(1)[0] if cnt else ((None, None, None), 0)
        lab = dict(zip(("account", "itc", "cash"), top))
        probs = rule_check(r, lab) if n else ["no voter answered"]
        how = "all agree" if n == len(VOTERS) else f"{n} of {len(vs)} agree"
        it = {"id": r["id"], "votes": {k: key(v) for k, v in vs.items()}, "facts": facts(r), "majority": lab, "majority_ok": n >= 2 and not probs}
        # 16 Dec fix: two weaker voters outvoted the strongest one on a new narration. Posted only when ALL agree; any split -> reviewer.
        if n == len(VOTERS) and not probs:
            items[r["id"]] = dict(it, answer=lab, status="posted", how=how, problems=[])
        else:
            items[r["id"]] = dict(it, answer=lab, status="doubt", how=how, problems=probs or [f"voters split ({how})"])
            doubt.append(r)
    # 5. reviewer: only the doubtful documents, with the votes and the rule problems
    system = C.system_prompt() + SCHEMA + ("\nOther accountants disagreed or broke a rule on these documents. Check each one carefully "
                                           "and give the correct decision. The facts checked by code are certain.")
    for s in range(0, len(doubt), BATCH):
        part = doubt[s:s + BATCH]
        user = "\n".join(doc_block(j, r, ex.get(r["id"], []), True) + f"Votes: {json.dumps(items[r['id']]['votes'])}\n"
                         f"Rule problems: {'; '.join(items[r['id']]['problems'])}\n" for j, r in enumerate(part))
        rec = ask("acc_reviewer", system, user, "reviewer")
        log.append({"agent": "reviewer", "provider": rec["provider"], "seconds": rec["seconds"], "tokens": rec["tokens"], "error": rec["error"]})
        got = {}
        for a in rec["data"]:
            if isinstance(a, dict) and isinstance(a.get("item"), int) and 0 <= a["item"] < len(part):
                got[part[a["item"]]["id"]] = code_decides(part[a["item"]], C.parse_answer(json.dumps(a), NAMES))
        for r in part:
            it = items[r["id"]]
            lab = got.get(r["id"])
            probs = rule_check(r, lab) if lab else ["no answer from the reviewer"]
            if lab and not probs:
                it.update(answer={k: lab[k] for k in ("account", "itc", "cash")}, status="posted", how="reviewer decided")
            else:
                it.update(status="human_review", reviewer=lab and key(lab), problems=it["problems"] + [f"after review: {'; '.join(probs)}"])
        print(f"  reviewer: {min(s + BATCH, len(doubt))}/{len(doubt)}", flush=True)
    return items, votes


def score(docs, items):
    res = []
    for r in docs:
        it = items.get(r["id"], {"status": "posted", "answer": {"account": None, "itc": None, "cash": None}})
        lab = it["answer"]
        right = bool(lab.get("account")) and C.same_entry(C.build_entry(r, lab), r["gold"])
        res.append({"id": r["id"], "category": r["category"], "right": right, "status": it["status"],
                    "silent_error": it["status"] == "posted" and not right, "gold": C.label_of(r), "got": lab, "how": it.get("how", "")})
    return res


def summary(name, res, log):
    n = len(res)
    posted = [x for x in res if x["status"] == "posted"]
    return {"system": name, "documents": n, "entry_right": sum(x["right"] for x in res),
            "posted": len(posted), "posted_right": sum(x["right"] for x in posted),
            "to_human": n - len(posted), "silent_errors": sum(x["silent_error"] for x in res),
            "ai_calls": sum(1 for l in log if not l.get("cached")), "ai_seconds": round(sum(l["seconds"] for l in log), 1),
            "tokens": sum(l.get("tokens") or 0 for l in log), "errors": sum(1 for l in log if l.get("error"))}


def main():
    which = sys.argv[sys.argv.index("--set") + 1] if "--set" in sys.argv else "hard"
    docs = [r for r in C.load_eval() if r["split"] == which]
    print(f"{len(docs)} documents ({which} set). Finding similar past entries ...", flush=True)
    ex = C.neighbours(docs, C.load("history.jsonl"), k=2)
    out = {"set": which, "when": datetime.now().isoformat(timespec="seconds"), "systems": {}}

    print("SINGLE agent (Gemini 3.5 Flash-Lite alone, past examples, no code facts, no checks):", flush=True)
    log1 = []
    single = run_answers("acc_gemini", docs, ex, False, "single", log1)
    items1 = {i: {"answer": a, "status": "posted"} for i, a in single.items()}         # posted as the AI said: no code facts, no checks
    res1 = score(docs, items1)
    out["systems"]["single"] = {"summary": summary("single", res1, log1), "per_doc": res1}

    print("MULTI-agent team:", flush=True)
    log2 = []
    items2, votes = run_multi(docs, ex, log2)
    res2 = score(docs, items2)
    out["systems"]["multi"] = {"summary": summary("multi", res2, log2), "per_doc": res2,
                               "items": items2}
    # the old design for comparison: majority vote of 2 of 3 (with the rules), no reviewer for 2-1 splits
    maj = {i: ({"answer": it["majority"], "status": "posted"} if it.get("majority_ok") else it) for i, it in items2.items()}
    resm = score(docs, maj)
    out["systems"]["majority_vote"] = {"summary": summary("majority vote 2 of 3 (old design)", resm, []), "per_doc": resm}
    # what each part adds (from the same answers, no extra AI calls)
    for k, v in votes.items():
        resk = score(docs, {i: {"answer": code_decides(next(r for r in docs if r["id"] == i), a), "status": "posted"} for i, a in v.items()})
        out["systems"][f"voter_{k}"] = {"summary": summary(f"{k} alone + code facts", resk, []), "per_doc": resk}
    for name, s in out["systems"].items():
        print(json.dumps(s["summary"]), flush=True)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"results_{which}.json").write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    with open(OUT / "runs.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps({"when": out["when"], "set": which, "fresh": "--fresh" in sys.argv,
                            **{k: v["summary"] for k, v in out["systems"].items()}}) + "\n")
    print(f"-> {OUT / f'results_{which}.json'}")


if __name__ == "__main__":
    main()
