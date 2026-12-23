"""Regression test for the S2 rule check (run: .venv-rag\\Scripts\\python.exe scripts\\test_s2_guard.py).

Why it exists: in the first mini test (12 Dec 2026) the AI booked two purchase bills to "Sales" and nothing stopped it.
This test makes sure the rule check would block every account that is impossible for the document type,
including the exact wrong answers from that run. If anyone changes the rules and breaks this, the test fails.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import mini_test as M

fails = []

# 1. accounting rules: what each document type may be booked to
must = {"sales": ({"Sales"}, {"Purchases", "Sales Returns", "Rent", "Cash"}),
        "credit_note": ({"Sales Returns"}, {"Sales", "Purchases"}),
        "purchase": ({"Purchases", "Rent", "Computers", "Audit Fees", "Staff Welfare"},
                     {"Sales", "Sales Returns", "Purchase Returns", "Cash", "Bank A/c", "Capital", "Input CGST", "Output CGST"})}
for kind, (yes, no) in must.items():
    ok = M.allowed_accounts(kind)
    fails += [f"{kind}: '{a}' should be allowed" for a in yes if a not in ok]
    fails += [f"{kind}: '{a}' should be BLOCKED" for a in no if a in ok]

# 2. replay the first (unguarded) run: every wrong account must be caught
old = M.OUT / "s2_decisions.json"
if old.exists():
    kinds = {"P": "purchase", "S": "sales", "C": "credit_note"}
    summ = M.OUT / "summary.json"
    gold = ({x["doc"]: x["key_decision"].split(" | ")[0] for x in json.loads(summ.read_text(encoding="utf-8"))["s2"]}
            if summ.exists() else {})
    for doc_id, dec in json.loads(old.read_text(encoding="utf-8")).items():
        allowed = dec["account"] in M.allowed_accounts(kinds[doc_id[0]])
        if gold and dec["account"] != gold.get(doc_id) and allowed:
            fails.append(f"{doc_id}: wrong answer '{dec['account']}' would NOT be caught")
        if doc_id in ("P-01", "P-05") and allowed:
            fails.append(f"{doc_id}: '{dec['account']}' on a purchase bill would NOT be caught")

print("S2 rule check:", "PASS" if not fails else "FAIL")
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
