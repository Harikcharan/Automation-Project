"""
reco_agents.py - the multi-agent reconciliation team (party, GST and bank) and a single-agent baseline, scored against the
planted answer key.

MULTI-AGENT (design: reports/multi_agent_design.html)
  1. Matcher (code)        matches our records with theirs line by line; what is left are the exceptions, with hints
                           (duplicate, digits swapped, near 31 March, same document unmatched in another party, IGST on an
                           intra-state supply, unknown supplier, ...). Format-only and small date differences are cleared by code.
  2. Explainer (AI maker)  for each exception: the reason (fixed list), who corrects it, the action, the correcting entry
  3. Validator (code)      the entry balances, uses real accounts, has the right amount; the reason fits the exception type
  4. Reviewer (AI checker) a DIFFERENT provider re-checks only doubtful items (low confidence or failed validation)
  5. Human review queue    anything still failing - never posted silently
SINGLE AGENT (baseline)    one AI gets both full lists and must find and explain every difference itself.

    .venv-rag/Scripts/python scripts/reco_agents.py                 # both systems, all three reconciliations
    .venv-rag/Scripts/python scripts/reco_agents.py --only multi    # or: --only single ; --fresh to ignore cached AI answers
"""
import csv
import json
import re
import sys
import time
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import agent as A                                    # noqa: E402  (AI providers with free-limit fallback)
import agent_tools_plus as TP                        # noqa: E402  (GSTIN check digit)

PROJECT = Path(__file__).resolve().parents[1]
DATA = PROJECT / "data" / "synthetic" / "sri_lakshmi_electricals" / "reco"
OUT = PROJECT / "results" / "reco"
CACHE = OUT / "ai_cache"
BANK = "HDFC Bank Current A/c"
CUTOFF = date(2026, 3, 31)
OUR_STATE = "29"
A.CHAINS["ma_maker"] = [("gemini", "gemini-3.5-flash"), ("gemini", "gemini-3-flash-preview"), ("gemini", "gemini-3.5-flash-lite"), ("ollama", "qwen2.5:7b")]
A.BRAINS.update({"ma_maker": ("gemini", "gemini-3.5-flash"), "ma_reviewer": ("groq", "openai/gpt-oss-120b")})
A.CHAINS["ma_reviewer"] = [("groq", "openai/gpt-oss-120b"), ("groq", "openai/gpt-oss-20b"), ("gemini", "gemini-3-flash-preview")]

REASONS = {
    "party": {
        "missing_in_our_books": "their invoice/payment/receipt is not in our books (we must record it)",
        "missing_in_their_books": "our invoice/payment is not in their books (they must record it; no entry for us)",
        "note_missing_in_our_books": "their credit/debit note (discount, rate difference, goods returned) is not in our books (we record it)",
        "note_missing_in_their_books": "our debit/credit note is not in their books (they must accept/record it; no entry for us)",
        "amount_error_ours": "the same document is in both books but OUR amount is wrong (we rectify the difference)",
        "amount_error_theirs": "the same document is in both books but THEIR amount is wrong (they correct; no entry for us)",
        "duplicate_in_our_books": "the same document is entered twice in our books (we reverse the extra entry)",
        "posted_to_wrong_party": "the document belongs to another party's account in our books (we transfer it)",
        "timing_in_transit": "payment/cheque/receipt around 31 March recorded by one side only, the other side records it after the period "
                             "(timing difference, no entry)",
        "opening_balance_difference": "the opening balances differ",
        "other": "anything else (explain)"},
    "gst": {
        "supplier_not_filed": "invoice in our purchase register but not in GSTR-2B (supplier has not filed): hold ITC and follow up, no entry",
        "not_in_our_books": "document in GSTR-2B but not in our register: record it if genuine (credit note: record and reduce ITC), "
                            "or verify if unknown supplier (possible wrong GSTIN / fake invoice: do not claim ITC)",
        "tax_head_mismatch": "supplier reported IGST instead of CGST+SGST or the reverse: supplier must amend, no entry",
        "taxable_value_mismatch": "supplier reported a different taxable value or tax: supplier must amend, no entry",
        "duplicate_in_our_books": "the same invoice is twice in our register (reverse the extra entry)",
        "gstin_mismatch": "different GSTIN for the same invoice",
        "other": "anything else (explain)"},
    "bank": {
        "cheque_not_presented": "cheque issued/payment in our cash book, not yet in the bank statement (BRS item, no entry)",
        "deposit_not_credited": "deposit in our cash book, not yet credited by the bank (BRS item, no entry)",
        "charges_not_in_books": "bank charges debited by the bank, not in our cash book (we record them)",
        "interest_not_in_books": "interest credited by the bank, not in our cash book (we record it)",
        "direct_credit_not_in_books": "a customer paid directly into the bank (NEFT/RTGS/UPI), not in our cash book (we record it)",
        "direct_debit_not_in_books": "a payment debited directly by the bank (ECS/NACH/standing instruction), not in our cash book (we record it)",
        "amount_error_in_books": "same transaction, our cash book amount is wrong (we rectify the difference)",
        "duplicate_in_books": "the same transaction is entered twice in our cash book (we reverse the extra entry)",
        "bank_error": "the bank made a mistake (ask the bank to correct; no entry)",
        "other": "anything else (explain)"}}
NO_ENTRY = {"missing_in_their_books", "note_missing_in_their_books", "amount_error_theirs", "timing_in_transit", "supplier_not_filed",
            "tax_head_mismatch", "taxable_value_mismatch", "cheque_not_presented", "deposit_not_credited", "bank_error", "gstin_mismatch"}
NO_ISSUE = {"no_issue"}

f2 = lambda x: round(float(x or 0), 2)
norm = lambda s: re.sub(r"[^A-Z0-9]", "", str(s).upper())
dt = lambda s: date.fromisoformat(str(s)[:10])


def read_csv(p):
    return list(csv.DictReader(open(p, encoding="utf-8")))


def chart():
    """Every account the agents may use: the books' chart + the parties + the bank."""
    acc = {r["account"] for r in csv.DictReader(open(DATA.parent / "s2" / "chart_of_accounts.csv", encoding="utf-8-sig"))}
    acc |= {r["party"] for r in read_csv(DATA / "our_party_ledgers.csv")} | {BANK}
    return acc


# =====================================================================================
# 1. MATCHER (code)
# =====================================================================================
def load_party():
    ours, theirs = defaultdict(list), defaultdict(list)
    for i, r in enumerate(read_csv(DATA / "our_party_ledgers.csv")):
        ours[r["party"]].append({"side": "ours", "n": i, "date": r["date"], "type": r["type"], "ref": r["ref"], "amount": f2(f2(r["debit"]) - f2(r["credit"])),
                                 "group": r["group"]})
    PARTY_GROUP.update({p: x[0]["group"] for p, x in ours.items()})
    names = {p.replace("&", "and").replace(" ", "_"): p for p in ours}
    for fp in sorted((DATA / "party_statements").glob("*.csv")):
        p = names[fp.stem]
        for i, r in enumerate(read_csv(fp)):
            typ = "opening" if r["particulars"] == "Opening balance" else r["particulars"]
            theirs[p].append({"side": "theirs", "n": i, "date": r["date"], "type": typ, "ref": r["doc_no"] or r["particulars"],
                              "amount": f2(f2(r["credit"]) - f2(r["debit"]))})      # their Cr = our Dr
    return ours, theirs


_SRC = {}
PARTY_GROUP = {}
WRONG_FOR = {"Trade Receivables": {"Purchases", "Purchase Returns", "Input CGST", "Input SGST", "Input IGST"},       # a customer never
             "Trade Payables": {"Sales", "Sales Returns", "Output CGST", "Output SGST", "Output IGST"}}             # a supplier never


def is_note(d):
    return isinstance(d, dict) and ("note" in str(d.get("type", "")).lower() or bool(re.search(r"\b(CN|DN)\b", str(d.get("ref", "")).upper().replace("/", " "))))


def refine(e, a):
    """Code decides what it can know for sure (14 Dec fix): a note is a note - "missing" becomes "note missing"."""
    r = a.get("reason")
    d = e.get("ours") or e.get("theirs")
    if r in ("missing_in_our_books", "missing_in_their_books") and is_note(d):
        a = dict(a, reason="note_" + r, reason_by="code")
    return a


def source():
    """The original documents (invoices, notes, bank lines) with their entries: code uses them to write exact reversals and to
    tell whose amount is right (14 Dec fix: the AI reversed a duplicate rent invoice against Sales; it could not tell whose amount was wrong)."""
    if not _SRC:
        num, narr = {}, defaultdict(list)
        for fn in ("history.jsonl", "transactions.jsonl"):
            for line in open(DATA.parent / "s2" / fn, encoding="utf-8"):
                r = json.loads(line)
                fl = r["fields"]
                g = [[a, float(dr), float(cr)] for a, _, dr, cr in r["gold"] if float(dr) or float(cr)]
                if fl.get("number"):
                    num[norm(fl["number"])] = {"total": float(fl.get("total") or 0), "gold": g}
                if fl.get("narration"):
                    narr[norm(fl["narration"])].append({"total": abs(float(fl.get("withdrawal") or 0) - float(fl.get("deposit") or 0)), "gold": g})
        _SRC.update(num=num, narr=narr)
    return _SRC


def is_money(d):
    """A payment / receipt / cheque line (not an invoice or note)."""
    t = str(d.get("type", "")).lower() + " " + str(d.get("ref", "")).upper()
    return any(k in t for k in ("payment", "receipt", "bank")) or bool(re.search(r"\b(CHQ|NEFT|RTGS|IMPS|UPI)\b", t.upper()))


def twob_refs():
    return {norm(i["inum"]) for s in json.load(open(DATA / "gstr2b.json", encoding="utf-8"))["docdata"]["b2b"] for i in s["inv"]}


def is_transposition(a, b):
    a, b = str(int(round(abs(a)))), str(int(round(abs(b))))
    if len(a) != len(b):
        return False
    d = [i for i in range(len(a)) if a[i] != b[i]]
    return len(d) == 2 and d[1] == d[0] + 1 and a[d[0]] == b[d[1]] and a[d[1]] == b[d[0]]


def match_party(ours, theirs):
    exc = []
    for p in sorted(ours):
        o = [x for x in ours[p] if x["type"] != "opening"]
        t = [x for x in theirs[p] if x["type"] != "opening"]
        oo = sum(x["amount"] for x in ours[p] if x["type"] == "opening")
        to = sum(x["amount"] for x in theirs[p] if x["type"] == "opening")
        if abs(oo - to) > 0.5:
            exc.append({"type": "opening_diff", "party": p, "ours": {"amount": oo}, "theirs": {"amount": to}, "amount": round(oo - to, 2)})
        used_t = set()
        by_ref = defaultdict(list)
        for x in t:
            by_ref[norm(x["ref"])].append(x)
        seen = defaultdict(int)
        for x in o:                                           # documents: same number on both sides
            k = norm(x["ref"])
            seen[k] += 1
            cands = [y for y in by_ref.get(k, []) if id(y) not in used_t]
            if not cands:
                continue
            y = cands[0]
            used_t.add(id(y))
            x["matched"] = True
            if abs(x["amount"] - y["amount"]) > 0.5:
                exc.append({"type": "amount_diff", "party": p, "ours": x, "theirs": y, "amount": round(x["amount"] - y["amount"], 2)})
        for x in o:                                           # payments/receipts without a common number: amount + date window
            if x.get("matched"):
                continue
            for y in t:
                if id(y) in used_t or abs(x["amount"] - y["amount"]) > 0.5:
                    continue
                if abs((dt(x["date"]) - dt(y["date"])).days) <= 10:
                    used_t.add(id(y))
                    x["matched"] = True
                    break
        left_o = [x for x in o if not x.get("matched")]
        left_t = [y for y in t if id(y) not in used_t]
        for x in left_o:                                      # a pair with digits swapped, same kind, close dates
            for y in left_t:
                if is_transposition(x["amount"], y["amount"]) and abs((dt(x["date"]) - dt(y["date"])).days) <= 10:
                    exc.append({"type": "amount_diff", "party": p, "ours": x, "theirs": y, "amount": round(x["amount"] - y["amount"], 2)})
                    x["matched"] = True
                    left_t.remove(y)
                    break
        dups = {k for k, n in seen.items() if n > 1}
        for x in left_o:
            if not x.get("matched"):
                exc.append({"type": "duplicate_ours" if norm(x["ref"]) in dups else "only_ours", "party": p, "ours": x, "amount": x["amount"]})
        for y in left_t:
            exc.append({"type": "only_theirs", "party": p, "theirs": y, "amount": y["amount"]})
    # hints
    refs = defaultdict(list)
    for e in exc:
        for s in ("ours", "theirs"):
            if isinstance(e.get(s), dict) and e[s].get("ref"):
                refs[norm(e[s]["ref"])].append(e)
    for e in exc:
        h = []
        d = e.get("ours") or e.get("theirs")
        if e["type"] == "amount_diff":
            if abs(e["amount"]) % 9 == 0 or is_transposition(e["ours"]["amount"], e["theirs"]["amount"]):
                h.append("difference divisible by 9 / digits look swapped (typing error)")
        if isinstance(d, dict) and d.get("date") and (CUTOFF - dt(d["date"])).days <= 7:
            h.append("a PAYMENT/RECEIPT dated in the last week of the year (possible timing difference)" if is_money(d) else
                     "an INVOICE/NOTE dated in the last week: a document is not a timing difference - it must be recorded")
        if isinstance(d, dict) and norm(d.get("ref", "")) in twob_refs():
            h.append("this document is also in GSTR-2B: the supplier really issued and filed it")
        if e["type"] == "duplicate_ours":
            h.append("the same document number appears twice in our ledger")
        if isinstance(d, dict) and d.get("ref"):
            other = [x["party"] for x in refs[norm(d["ref"])] if x["party"] != e["party"]]
            if other:
                h.append(f"the same document {d['ref']} is also unmatched in the account of {other[0]}")
                e["other_party"] = other[0]
        o = e.get("ours")
        if isinstance(o, dict) and source()["num"].get(norm(o.get("ref", ""))):
            tot = source()["num"][norm(o["ref"])]["total"]
            h.append(f"OUR amount {'agrees' if abs(abs(o['amount']) - tot) <= 0.5 else 'does NOT agree'} with the original document "
                     f"{o['ref']} (Rs {tot:,.2f})" + (" - so the difference is on THEIR side" if abs(abs(o["amount"]) - tot) <= 0.5 else ""))
        e["hints"] = h
    return exc


def load_gst():
    reg = read_csv(DATA / "our_purchase_register.csv")
    j = json.load(open(DATA / "gstr2b.json", encoding="utf-8"))
    b2b = [dict(i, ctin=s["ctin"], trdnm=s["trdnm"]) for s in j["docdata"]["b2b"] for i in s["inv"]]
    return reg, b2b


def match_gst(reg, b2b):
    exc, cleared = [], []
    used, seen = set(), defaultdict(int)
    vendors = {r["gstin"] for r in reg}
    for i, r in enumerate(reg):
        k = (r["gstin"], norm(r["inv_no"]))
        seen[k] += 1
        m = next((j for j, b in enumerate(b2b) if j not in used and (b["ctin"], norm(b["inum"])) == k), None)
        if m is None:                                         # same supplier, same value, date within 5 days: number written differently
            m = next((j for j, b in enumerate(b2b) if j not in used and b["ctin"] == r["gstin"] and abs(float(b["val"]) - f2(r["total"])) <= 1
                      and abs((dt(b["dt"]) - dt(r["date"])).days) <= 5), None)
            if m is not None:
                cleared.append({"what": "invoice number written differently", "books": r["inv_no"], "2b": b2b[m]["inum"]})
        if m is None:
            exc.append({"type": "duplicate_books" if seen[k] > 1 else "only_books", "party": r["supplier"], "books": r, "amount": f2(r["total"])})
            continue
        used.add(m)
        b = b2b[m]
        if seen[k] > 1:
            exc.append({"type": "duplicate_books", "party": r["supplier"], "books": r, "amount": f2(r["total"])})
            continue
        if b["dt"] != r["date"]:
            cleared.append({"what": "date differs by a few days (same invoice)", "books": r["inv_no"], "2b": b["inum"]})
        heads_b = (f2(r["igst"]) > 0, f2(r["cgst"]) > 0)
        heads_2 = (float(b["igst"]) > 0, float(b["cgst"]) > 0)
        if heads_b != heads_2:
            exc.append({"type": "head_diff", "party": r["supplier"], "books": r, "2b": b, "amount": f2(r["igst"]) + f2(r["cgst"]) + f2(r["sgst"])})
        elif abs(float(b["txval"]) - f2(r["taxable"])) > 1:
            exc.append({"type": "value_diff", "party": r["supplier"], "books": r, "2b": b, "amount": round(float(b["txval"]) - f2(r["taxable"]), 2)})
    for j, b in enumerate(b2b):
        if j not in used:
            exc.append({"type": "only_2b", "party": b["trdnm"], "2b": b, "amount": float(b["val"])})
    for e in exc:
        h = []
        g = (e.get("2b") or {}).get("ctin") or (e.get("books") or {}).get("gstin")
        if e["type"] == "only_2b":
            h.append("supplier is in our vendor list" if g in vendors else "supplier NOT in our vendor list (never bought from them)")
            chk = TP.gstin_check(g)
            h.append("GSTIN check digit correct" if "CORRECT" in chk else "GSTIN check digit WRONG")
            if "note" in e["2b"]:
                h.append("this 2B line is a CREDIT NOTE from the supplier")
        if e["type"] == "head_diff":
            h.append(f"supplier state code {g[:2]}, our state {OUR_STATE}: " + ("intra-state, CGST+SGST is correct" if g[:2] == OUR_STATE else "inter-state, IGST is correct"))
        if e["type"] == "duplicate_books":
            h.append("the same invoice number appears twice in our purchase register")
        e["hints"] = h
    return exc, cleared


def load_bank():
    cb = [{"side": "book", "date": r["date"], "text": r["particulars"], "ref": r["ref"], "amount": f2(f2(r["deposit"]) - f2(r["withdrawal"]))}
          for r in read_csv(DATA / "our_cash_book.csv")]
    st = [{"side": "bank", "date": r["date"], "text": r["narration"], "amount": f2(f2(r["deposit"]) - f2(r["withdrawal"]))}
          for r in read_csv(DATA / "bank_statement.csv")]
    return cb, st


def match_bank(cb, st):
    used = set()
    for x in cb:
        cands = [j for j, y in enumerate(st) if j not in used and abs(x["amount"] - y["amount"]) <= 0.005
                 and -3 <= (dt(y["date"]) - dt(x["date"])).days <= 10]
        if cands:
            j = min(cands, key=lambda j: (norm(st[j]["text"]) != norm(x["text"]), abs((dt(st[j]["date"]) - dt(x["date"])).days)))
            used.add(j)
            x["matched"] = True
    lb = [x for x in cb if not x.get("matched")]
    ls = [y for j, y in enumerate(st) if j not in used]
    exc = []
    for x in list(lb):                                        # same transaction, amount typed wrong
        for y in ls:
            if (x["amount"] > 0) == (y["amount"] > 0) and norm(x["text"]) == norm(y["text"]) and abs((dt(y["date"]) - dt(x["date"])).days) <= 10:
                exc.append({"type": "amount_diff", "book": x, "bank": y, "amount": round(x["amount"] - y["amount"], 2)})
                lb.remove(x)
                ls.remove(y)
                break
    keys = defaultdict(int)
    for x in cb:
        keys[(x["date"], x["text"], x["amount"])] += 1
    for x in lb:
        exc.append({"type": "duplicate_book" if keys[(x["date"], x["text"], x["amount"])] > 1 else "only_book", "book": x, "amount": x["amount"]})
    for y in ls:
        exc.append({"type": "only_bank", "bank": y, "amount": y["amount"]})
    for e in exc:
        h = []
        d = e.get("book") or e.get("bank")
        t = d["text"].upper()
        if e["type"] == "amount_diff" and (abs(e["amount"]) % 9 == 0 or is_transposition(e["book"]["amount"], e["bank"]["amount"])):
            h.append("difference divisible by 9 / digits look swapped")
        if (CUTOFF - dt(d["date"])).days <= 7:
            h.append("dated in the last week of the year")
        for kw, msg in ((r"\bCHQ\b|CHEQUE", "cheque"), (r"CHRG|CHGS|CHARGES", "bank charges"), (r"\bINT\b|INT\.CR|INTEREST", "interest"),
                        (r"NEFT CR", "incoming NEFT"), (r"RTGS CR", "incoming RTGS"), (r"CASH DEP", "cash deposit")):
            if re.search(kw, t):
                h.append(f"narration suggests: {msg}")
        if e["type"] == "duplicate_book":
            h.append("an identical line (same date, text, amount) appears twice in the cash book")
        e["hints"] = h
    return exc


# =====================================================================================
# 2-4. EXPLAINER (AI), VALIDATOR (code), REVIEWER (AI, other provider)
# =====================================================================================
def ask_json(brain, system, user, tag):
    """One AI call returning JSON; cached on disk so a re-run does not spend the free allowance again."""
    CACHE.mkdir(parents=True, exist_ok=True)
    import hashlib
    cf = CACHE / f"{tag}-{hashlib.md5((brain + system + user).encode()).hexdigest()[:16]}.json"
    from compliance_audit import parse_list          # 14 Dec fix: one answer written without [ ] was thrown away
    if cf.exists() and "--fresh" not in sys.argv:
        rec = json.loads(cf.read_text(encoding="utf-8"))
        return dict(rec, data=parse_list(rec["raw"]) or rec["data"])
    t0 = time.perf_counter()
    msg, usage = A.call_brain(brain, [{"role": "system", "content": system}, {"role": "user", "content": user}], tools=False)
    raw = A.clean(msg.get("content"))
    data = parse_list(raw)
    rec = {"data": data, "raw": raw[:4000], "provider": A.LAST_PROVIDER.get(brain, ""), "seconds": round(time.perf_counter() - t0, 1),
           "tokens": usage.get("total_tokens", 0)}
    cf.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
    return rec


SCHEMA = ('Answer ONLY with a JSON array, one object per item: {"item": <item number>, "reason": "<one reason code>", '
          '"who_corrects": "us" | "them" | "none", "action": "<one short sentence>", "entry": [["<account>", <debit>, <credit>], ...] '
          '(empty [] when we pass no entry), "confidence": <0 to 1>}')


def explainer_prompt(reco, accounts):
    rs = "\n".join(f"- {k}: {v}" for k, v in REASONS[reco].items())
    return (f"You are a careful Indian chartered accountant doing the {reco} reconciliation of Sri Lakshmi Electricals (sole proprietor, Karnataka, "
            f"GSTIN state 29) for FY 2025-26 (31 March 2026). The matching was done by code; you get only the items that did not match, "
            f"with hints from the code. For each item decide the reason, who must correct it, the action, and OUR correcting journal entry "
            f"(only when we must correct our books; amounts in rupees, debits = credits).\nReason codes:\n{rs}\n"
            f"Use only these accounts: {', '.join(sorted(accounts))}.\nFor duplicates and documents posted to the wrong party, code writes the "
            f"exact entry: you may leave entry []. Watch the side: an amount we must ADD to a party account in our books uses the same side as "
            f"in their statement; a customer's goods return is Sales Returns + Output GST, a supplier's credit note reduces Purchases + Input GST.\n{SCHEMA}")


def item_text(i, e):
    keep = lambda d: {k: v for k, v in d.items() if k in ("date", "type", "ref", "amount", "text", "supplier", "gstin", "inv_no", "taxable", "igst",
                                                         "cgst", "sgst", "total", "ctin", "trdnm", "inum", "dt", "txval", "val", "note")}
    parts = {k: keep(v) for k, v in e.items() if isinstance(v, dict)}
    g = PARTY_GROUP.get(e.get("party", ""))                     # 14 Dec fix (P9): the AI was not told a party is a CUSTOMER and used purchase accounts
    ptype = {"Trade Receivables": "CUSTOMER (Trade Receivables): use Sales / Sales Returns / Output GST, never Purchases / Input GST",
             "Trade Payables": "SUPPLIER (Trade Payables): use Purchases / Purchase Returns / Input GST, never Sales / Output GST"}.get(g, "")
    return json.dumps({"item": i, "exception": e["type"], "party": e.get("party", ""), **({"party_type": ptype} if ptype else {}),
                       "difference_or_amount": e["amount"], **parts,
                       "hints": e.get("hints", [])}, ensure_ascii=False)


ALLOWED = {"only_ours": {"missing_in_their_books", "note_missing_in_their_books", "timing_in_transit", "posted_to_wrong_party", "duplicate_in_our_books", "other"},
           "only_theirs": {"missing_in_our_books", "note_missing_in_our_books", "timing_in_transit", "posted_to_wrong_party", "other"},
           "duplicate_ours": {"duplicate_in_our_books"}, "amount_diff": {"amount_error_ours", "amount_error_theirs", "amount_error_in_books", "bank_error", "other"},
           "opening_diff": {"opening_balance_difference", "other"},
           "only_books": {"supplier_not_filed", "gstin_mismatch", "other"}, "only_2b": {"not_in_our_books", "gstin_mismatch", "other"},
           "duplicate_books": {"duplicate_in_our_books"}, "head_diff": {"tax_head_mismatch", "other"}, "value_diff": {"taxable_value_mismatch", "other"},
           "only_book": {"cheque_not_presented", "deposit_not_credited", "bank_error", "other"},
           "only_bank": {"charges_not_in_books", "interest_not_in_books", "direct_credit_not_in_books", "direct_debit_not_in_books", "bank_error", "other"},
           "duplicate_book": {"duplicate_in_books"}}


def validate(e, a, accounts):
    """Code checks on one AI answer. Returns a list of problems (empty = passed)."""
    p = []
    r = a.get("reason")
    if r not in ALLOWED.get(e["type"], set()):
        p.append(f"reason '{r}' is not possible for a '{e['type']}' item (allowed: {', '.join(sorted(ALLOWED.get(e['type'], [])))})")
    ent = a.get("entry") or []
    if r in NO_ENTRY and ent:
        p.append(f"'{r}' needs no entry in our books, but an entry was given")
    if r and r not in NO_ENTRY and r not in ("other", "not_in_our_books") and not ent:   # 2B-only: book it if genuine, not if fake
        p.append(f"'{r}' needs a correcting entry in our books")
    if ent:
        try:
            dr = sum(float(x[1] or 0) for x in ent)
            cr = sum(float(x[2] or 0) for x in ent)
        except Exception:
            return p + ["entry is not in the form [[account, debit, credit], ...]"]
        if abs(dr - cr) > 0.5:
            p.append(f"entry does not balance (Dr {dr:,.2f} vs Cr {cr:,.2f})")
        bad = [x[0] for x in ent if x[0] not in accounts]
        if bad:
            p.append(f"unknown account(s): {', '.join(map(str, bad))}")
        target = abs(e["amount"])
        if r not in ("other",) and abs(dr - target) > 1 and not any(abs(dr - t) <= 1 for t in _alt_targets(e)):
            p.append(f"entry total {dr:,.2f} does not equal the item amount/difference {target:,.2f}")
    req = required_net(e)
    if ent and req and r not in NO_ENTRY and r != "other":
        acc, need = req
        got = sum(float(x[1] or 0) - float(x[2] or 0) for x in ent if x[0] == acc)
        if abs(got - need) > 1:
            p.append(f"the entry must {'debit' if need > 0 else 'credit'} {acc} by {abs(need):,.2f} to remove this difference "
                     f"(it moves {acc} by {got:+,.2f}): wrong side or wrong account")
    bad_acc = WRONG_FOR.get(PARTY_GROUP.get(e.get("party", ""), ""), set()) & {x[0] for x in ent}
    if bad_acc:
        kind = "customer" if PARTY_GROUP.get(e.get("party")) == "Trade Receivables" else "supplier"
        p.append(f"{', '.join(sorted(bad_acc))} cannot be used for a {kind} ({e['party']}): a customer's return is Sales Returns + Output GST, "
                 f"a supplier's credit note reduces Purchases + Input GST")
    if r == "timing_in_transit" and not is_money(e.get("ours") or e.get("theirs") or e.get("book") or {}):
        p.append("only payments, cheques and receipts can be timing differences; an invoice or note must be recorded")
    if r == "timing_in_transit":
        d = (e.get("ours") or e.get("theirs") or {}).get("date")
        if d and (CUTOFF - dt(d)).days > 10:
            p.append("a timing difference must be dated close to 31 March")
    return p


def required_net(e):
    """Which account the correcting entry must move, and by how much (Dr +), so that our books end up agreeing with the other side.
    (14 Dec fix: entries with the right amount but on the WRONG SIDE passed the old checks.)"""
    t, a = e["type"], e["amount"]
    if t in ("only_theirs", "only_ours", "duplicate_ours", "amount_diff") and e.get("party") and ("ours" in e or "theirs" in e):
        return e["party"], (a if t == "only_theirs" else -a)
    if t in ("only_bank", "duplicate_book", "amount_diff") and ("book" in e or "bank" in e):
        return BANK, (a if t == "only_bank" else -a)
    return None


def code_entry(e, reason):
    """Entries that code can write exactly: reversing a duplicate, transferring between two parties. AI decides WHAT, code HOW MUCH."""
    if reason in ("duplicate_in_our_books", "duplicate_in_books"):
        d = e.get("ours") or e.get("books") or e.get("book") or {}
        src = source()["num"].get(norm(d.get("ref") or d.get("inv_no") or ""))
        if not src and d.get("text"):
            src = next((x for x in source()["narr"].get(norm(d["text"]), []) if abs(x["total"] - abs(e["amount"])) <= 0.5), None)
        if src:
            return [[a, cr, dr] for a, dr, cr in src["gold"]]
    if reason == "missing_in_our_books" and is_money(e.get("theirs") or {}) and required_net(e):     # their payment/receipt: always via bank
        acc, need = required_net(e)
        v = round(abs(need), 2)
        return [[acc, v, 0.0], [BANK, 0.0, v]] if need > 0 else [[BANK, v, 0.0], [acc, 0.0, v]]
    if reason == "posted_to_wrong_party" and e.get("other_party") and required_net(e):
        acc, need = required_net(e)
        v = round(abs(need), 2)
        return [[acc, v, 0.0], [e["other_party"], 0.0, v]] if need > 0 else [[e["other_party"], v, 0.0], [acc, 0.0, v]]
    return None


def _alt_targets(e):
    out = []
    for s in ("ours", "theirs", "books", "2b", "book", "bank"):
        d = e.get(s)
        if isinstance(d, dict):
            for k in ("amount", "total", "val", "taxable", "txval"):
                if d.get(k) not in (None, ""):
                    out.append(abs(float(d[k])))
            out.append(sum(abs(float(d.get(k) or 0)) for k in ("igst", "cgst", "sgst")))
    return out


def run_multi(reco, exc, accounts, log):
    sysm = explainer_prompt(reco, accounts)
    answers = {}
    for start in range(0, len(exc), 12):                       # batches of 12 items
        batch = list(enumerate(exc))[start:start + 12]
        rec = ask_json("ma_maker", sysm, "Items:\n" + "\n".join(item_text(i, e) for i, e in batch), f"{reco}-maker")
        log.append({"agent": "explainer", "reco": reco, "provider": rec["provider"], "seconds": rec["seconds"], "items": len(batch)})
        for a in rec["data"]:
            if isinstance(a, dict) and isinstance(a.get("item"), int):
                answers[a["item"]] = a
    out = []
    for i, e in enumerate(exc):
        a = refine(e, answers.get(i, {"reason": None, "entry": [], "confidence": 0, "action": "(no answer from the explainer)"}))
        ce = code_entry(e, a.get("reason"))
        if ce:
            a = dict(a, entry=ce, entry_by="code")
        probs = validate(e, a, accounts)
        status, final, review = "auto", a, None
        if probs or float(a.get("confidence") or 0) < 0.8:
            q = (f"Another accountant (AI) proposed this for a {reco} reconciliation item. Check it independently and correct it if needed.\n"
                 f"Item: {item_text(i, e)}\nProposal: {json.dumps(a, ensure_ascii=False)}\n"
                 f"Code checks found: {'; '.join(probs) if probs else 'no rule problem, but the accountant was not confident'}")
            rec = ask_json("ma_reviewer", sysm, q, f"{reco}-reviewer")
            log.append({"agent": "reviewer", "reco": reco, "provider": rec["provider"], "seconds": rec["seconds"], "items": 1})
            review = next((x for x in rec["data"] if isinstance(x, dict)), None)
            if review:
                final = refine(e, dict(review, item=i))
                ce = code_entry(e, final.get("reason"))
                if ce:
                    final = dict(final, entry=ce, entry_by="code")
                probs = validate(e, final, accounts)
            status = "human_review" if probs else "reviewed"
        out.append({"exception": e, "answer": final, "maker": a, "reviewer": review, "problems": probs, "status": status})
    return out


# =====================================================================================
# SINGLE AGENT (baseline): one AI, both full lists, no code matching, no checks
# =====================================================================================
def run_single(reco, accounts, log):
    rs = "\n".join(f"- {k}: {v}" for k, v in REASONS[reco].items())
    sysm = (f"You are a careful Indian chartered accountant. Reconcile the two lists for Sri Lakshmi Electricals, FY 2025-26 (31 March 2026). "
            f"Find EVERY difference. For each: the reason code, who must correct it, the action and OUR correcting journal entry (empty if none).\n"
            f"Reason codes:\n{rs}\nAccounts you may use: {', '.join(sorted(accounts))}.\n"
            'Answer ONLY with a JSON array: {"refs": "<document no./narration and amount of the item>", "party": "<party>", "reason": "<code>", '
            '"who_corrects": "us|them|none", "action": "...", "entry": [["<account>", <debit>, <credit>]], "confidence": <0-1>}')
    out = []
    if reco == "party":
        ours, theirs = load_party()
        for p in sorted(ours):
            u = (f"Party: {p}\nOUR ledger (Dr +, Cr -):\n" + "\n".join(f"{x['date']} | {x['type']} | {x['ref']} | {x['amount']}" for x in ours[p])
                 + "\n\nTHEIR statement converted to our sign (+ = they owe us / we paid them):\n"
                 + "\n".join(f"{x['date']} | {x['type']} | {x['ref']} | {x['amount']}" for x in theirs[p]))
            rec = ask_json("ma_maker", sysm, u, "party-single")
            log.append({"agent": "single", "reco": reco, "provider": rec["provider"], "seconds": rec["seconds"], "items": 1})
            out += [dict(x, party=x.get("party") or p) for x in rec["data"] if isinstance(x, dict)]
    elif reco == "gst":
        reg, b2b = load_gst()
        u = ("OUR PURCHASE REGISTER:\n" + "\n".join(" | ".join(str(r[k]) for k in ("supplier", "gstin", "inv_no", "date", "taxable", "igst", "cgst", "sgst", "total")) for r in reg)
             + "\n\nGSTR-2B:\n" + "\n".join(" | ".join(str(b.get(k, "")) for k in ("trdnm", "ctin", "inum", "dt", "txval", "igst", "cgst", "sgst", "val", "note")) for b in b2b))
        rec = ask_json("ma_maker", sysm, u, "gst-single")
        log.append({"agent": "single", "reco": reco, "provider": rec["provider"], "seconds": rec["seconds"], "items": 1})
        out = [x for x in rec["data"] if isinstance(x, dict)]
    else:
        cb, st = load_bank()
        u = ("OUR CASH BOOK (bank column; + deposit, - withdrawal):\n" + "\n".join(f"{x['date']} | {x['text']} | {x['amount']}" for x in cb)
             + "\n\nBANK STATEMENT:\n" + "\n".join(f"{x['date']} | {x['text']} | {x['amount']}" for x in st))
        rec = ask_json("ma_maker", sysm, u, "bank-single")
        log.append({"agent": "single", "reco": reco, "provider": rec["provider"], "seconds": rec["seconds"], "items": 1})
        out = [x for x in rec["data"] if isinstance(x, dict)]
    return out


# =====================================================================================
# SCORING against the planted answer key
# =====================================================================================
def entry_ok(got, want, alt):
    if not want:
        return not got
    if not got:
        return False
    flex = set(alt) | ({"Purchase Returns"} if alt else set())  # accounts accepted as equally right (e.g. rate-difference credit note)
    canon = lambda ent: sorted(("FLEX" if x[0] in flex else x[0], round(float(x[1] or 0)), round(float(x[2] or 0)))
                               for x in ent if float(x[1] or 0) or float(x[2] or 0))
    return canon(got) == canon(want)


def item_refs(it):
    e = it.get("exception")
    if e is None:
        return norm(it.get("refs", "")) + norm(it.get("party", ""))
    s = ""
    for k in ("ours", "theirs", "books", "2b", "book", "bank"):
        d = e.get(k)
        if isinstance(d, dict):
            s += " ".join(str(d.get(x, "")) for x in ("ref", "inv_no", "inum", "text", "amount", "total", "val"))
    return norm(s + e.get("party", ""))


def score(reco, items, key):
    plants = [k for k in key if k["reco"] == reco]
    res, used = [], set()
    for pl in plants:
        refs = [norm(r) for r in pl["refs"] if norm(r)]
        hits = [j for j, it in enumerate(items) if any(r in item_refs(it) for r in refs)
                and (not pl["party"] or any(norm(pp) in item_refs(it) or not it.get("exception") for pp in pl["party"].split(" / ")) or reco == "bank")]
        used |= set(hits)
        ans = [items[j].get("answer", items[j]) for j in hits]
        reason_ok = any(a.get("reason") == pl["reason"] for a in ans)
        wants = [pl["entry"]] + pl.get("alt_entries", [])          # alt_entries: other entries an accountant would accept as fully right
        ent_ok = any(entry_ok(a.get("entry") or [], w, set(pl["alt_accounts"])) for a in ans if a.get("reason") == pl["reason"] for w in wants)
        flagged = any(items[j].get("status") == "human_review" for j in hits)
        res.append({"plant": pl["id"], "reason": pl["reason"], "detected": bool(hits), "reason_ok": reason_ok, "entry_ok": ent_ok,
                    "correct": bool(hits) and reason_ok and ent_ok, "flagged_for_human": flagged,
                    "silent_error": not (bool(hits) and reason_ok and ent_ok) and not flagged,
                    "got": [{"reason": a.get("reason"), "entry": a.get("entry")} for a in ans][:3]})
    fa = [j for j in range(len(items)) if j not in used and (items[j].get("answer", items[j]).get("reason") not in NO_ISSUE)]
    return res, len(fa)


def summary(res, fa, log, sysname):
    n = len(res)
    k = lambda f: sum(1 for r in res if r[f])
    return {"system": sysname, "planted": n, "detected": k("detected"), "reason_ok": k("reason_ok"), "entry_ok": k("entry_ok"), "fully_correct": k("correct"),
            "flagged_for_human": k("flagged_for_human"), "silent_errors": k("silent_error"), "false_alarms": fa,
            "ai_calls": len(log), "ai_seconds": round(sum(x["seconds"] for x in log), 1),
            "providers": sorted({x["provider"] for x in log if x["provider"]})}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    key = json.load(open(DATA / "answer_key.json", encoding="utf-8"))
    accounts = chart()
    only = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else None
    ours, theirs = load_party()
    reg, b2b = load_gst()
    cb, st = load_bank()
    exc = {"party": match_party(ours, theirs)}
    exc["gst"], cleared = match_gst(reg, b2b)
    exc["bank"] = match_bank(cb, st)
    print("Matcher (code): exceptions party %d, gst %d, bank %d; cleared by code as not a problem: %d" %
          (len(exc["party"]), len(exc["gst"]), len(exc["bank"]), len(cleared)))
    results = {"cleared_by_code": cleared, "systems": {}}
    for sysname in ("multi", "single"):
        if only and only != sysname:
            continue
        allres, all_fa, log, items_all = [], 0, [], {}
        for reco in ("party", "gst", "bank"):
            print(f"{sysname}: {reco} ...", flush=True)
            items = run_multi(reco, exc[reco], accounts, log) if sysname == "multi" else run_single(reco, accounts, log)
            res, fa = score(reco, items, key)
            allres += [dict(r, reco=reco) for r in res]
            all_fa += fa
            items_all[reco] = items
        s = summary(allres, all_fa, log, sysname)
        results["systems"][sysname] = {"summary": s, "per_plant": allres, "items": items_all, "log": log}
        print(json.dumps(s))
        with open(OUT / "runs.jsonl", "a", encoding="utf-8") as fh:              # every run kept: AI answers vary, report the spread
            fh.write(json.dumps({"when": time.strftime("%Y-%m-%d %H:%M"), "fresh": "--fresh" in sys.argv, **s}) + "\n")
    prev = OUT / "results.json"
    if only and prev.exists():                                  # keep the other system's earlier result
        old = json.loads(prev.read_text(encoding="utf-8"))
        for k, v in old.get("systems", {}).items():
            results["systems"].setdefault(k, v)
    prev.write_text(json.dumps(results, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print(f"-> {prev}")


if __name__ == "__main__":
    main()
