"""Checks the accountant team's code parts against the answer key (no AI calls):
 - every CORRECT decision passes the rule checker (no false alarms), on all 836 documents (this year, hard set, last year)
 - code-made decisions (cash vs credit sale) equal the answer key
 - the narration party finder names the right party wherever the answer key's party appears in a bank line
 - typical wrong answers are caught

    python scripts/test_accountant_rules.py
"""
import accountant_agents as M
import classification as C

docs = C.load_eval() + C.load("history.jsonl")
ok = True
false_alarm = [(r["id"], p) for r in docs for p in [M.rule_check(r, C.label_of(r))] if p]
print(f"right answers flagged by the rules: {len(false_alarm)} of {len(docs)}")
for x in false_alarm[:12]:
    print("   ", x)
ok &= not false_alarm

bad_code = [r["id"] for r in docs if M.code_decides(r, C.label_of(r)) != C.label_of(r)]
print(f"code decisions that differ from the answer key: {len(bad_code)}  {bad_code[:8]}")
ok &= not bad_code

miss = []
for r in docs:
    if r["source"] == "bank_statement":
        acc = C.label_of(r)["account"]
        if M.ACC.get(acc) in M.PARTY_GROUPS and M.find_party(r["fields"]["narration"]) != [acc]:
            miss.append((r["id"], r["fields"]["narration"], acc, M.find_party(r["fields"]["narration"])))
print(f"bank lines where the party finder does not name exactly the right party: {len(miss)}")
for x in miss[:12]:
    print("   ", x)

caught = 0
wrong = [("purchase", {"account": "Sales", "itc": True, "cash": None}), ("deposit", {"account": "Rent", "itc": None, "cash": None})]
for r in docs:
    if r["source"] == "invoice" and r["fields"]["doc_type"] == "purchase":
        caught += bool(M.rule_check(r, wrong[0][1]))
        break
for r in docs:
    if r["source"] == "bank_statement" and float(r["fields"]["deposit"]) > 0:
        caught += bool(M.rule_check(r, wrong[1][1]))
        break
x80 = next(r for r in docs if r["id"] == "X-0080")                 # 16 Dec: "CHQ WDL SELF" outvoted to Bank Charges / Drawings
caught += bool(M.rule_check(x80, {"account": "Bank Charges", "itc": None, "cash": None}))
caught += any("CASH WITHDRAWAL" in f for f in M.facts(x80))
x12 = next(r for r in docs if r["id"] == "X-0012")                 # purchase booked to the supplier's own ledger
caught += bool(M.rule_check(x12, {"account": "Advocate R Venkatesh", "itc": True, "cash": None}))
print(f"typical wrong answers caught: {caught}/5")
ok &= caught == 5
print("\nALL PASS" if ok else "\nSOME FAILED")
raise SystemExit(0 if ok else 1)
