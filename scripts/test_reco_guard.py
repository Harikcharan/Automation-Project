"""Regression test for the reconciliation agents' safety checks (no AI calls).
Each past AI mistake is replayed here: the validator must catch it, and the facts the AI was missing must now be in its input.

Run:  python scripts/test_reco_guard.py
"""
import json
import reco_agents as R

ok = True


def check(name, cond):
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL ") + name)


accounts = R.chart()
ours, theirs = R.load_party()
exc = R.match_party(ours, theirs)
find = lambda party, ref: next(e for e in exc if e.get("party") == party and ref in json.dumps(e))

# P9 (14 Dec): customer's debit note booked with purchase accounts
p9 = find("Sai Power Solutions", "SPS/DN/07")
check("P9 item tells the AI the party is a CUSTOMER", "CUSTOMER" in R.item_text(0, p9))
bad = {"reason": "note_missing_in_our_books", "entry": [["Input GST", 4720.0, 0.0], ["Purchases", 0.0, 4720.0]]}
check("P9 old wrong answer is rejected", R.validate(p9, bad, accounts))
good = {"reason": "note_missing_in_our_books",
        "entry": [["Sales Returns", 4000.0, 0], ["Output CGST", 360.0, 0], ["Output SGST", 360.0, 0], ["Sai Power Solutions", 0, 4720.0]]}
check("P9 correct answer passes", not R.validate(p9, good, accounts))

# Supplier side: a supplier's note must not use Sales accounts
p5 = find("Royal Agencies", "RA/CN/014")
check("P5 item tells the AI the party is a SUPPLIER", "SUPPLIER" in R.item_text(0, p5))
check("P5 Sales-side answer is rejected",
      R.validate(p5, {"reason": "note_missing_in_our_books", "entry": [["Royal Agencies", 2360.0, 0], ["Sales Returns", 0, 2360.0]]}, accounts))

# P1 (14 Dec): an invoice can never be a timing difference
p1 = find("Kaveri Agencies", "KA/889")
check("P1 'timing' for an invoice is rejected", R.validate(p1, {"reason": "timing_in_transit", "entry": []}, accounts))

print("\nALL PASS" if ok else "\nSOME FAILED")
raise SystemExit(0 if ok else 1)
