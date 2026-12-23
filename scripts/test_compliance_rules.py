"""Checks the compliance/auditor code parts with no AI calls:
 - the code checkers reach every planted problem and every trap
 - perfect answers pass the validator and score full marks (no false alarms from the rules)
 - typical wrong answers are caught (s.43B(h) for a medium enterprise, the 2025 Act cited for FY 2025-26, a lapsed ITC called fine, ...)

    python scripts/test_compliance_rules.py
"""
import compliance_audit as M

key = M.json.loads((M.DATA / "answer_key.json").read_text(encoding="utf-8"))
cands = M.checkers()
ok = True


def check(name, cond):
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL ") + name)


def plant_of(c):
    for k in key:
        if any(M.norm(r) and any(M.norm(r) == M.norm(x) or M.norm(r) in M.norm(x) for x in c["refs"] + [c["party"]]) for r in k["refs"]):
            return k
    return None


SECTION = {"msme_disallow": "s.43B(h) Income-tax Act 1961", "itc_reversal_180_days": "s.16(2) CGST Act, Rule 37", "itc_lapsed_16_4": "s.16(4) CGST Act",
           "disallow_40A3": "s.40A(3) Income-tax Act 1961", "violation_269ST": "s.269ST, s.271DA", "tds_default": "s.194J"}
items, bad = [], []
for c in cands:
    k = plant_of(c)
    r = k["reason"] if k and k["reason"] != "either" and k["check"] == c["check"] else "no_issue"
    a = {"reason": r, "law": SECTION.get(r, ""), "confidence": 0.95}
    p = M.validate(c, a)
    if p:
        bad.append((c["check"], c["refs"], r, p))
    items.append({"candidate": c, "answer": a, "problems": p, "status": "human_review" if r in M.HUMAN else "auto"})
check(f"perfect answers pass the validator ({len(cands)} candidates)", not bad)
for b in bad:
    print("    ", b)
res, extra = M.score(items, key)
s = M.summary("perfect", res, extra, [])
check(f"perfect answers score full marks: {s['right']}/{s['problems_planted']} right, traps {s['traps_cleared']}/{s['traps']}, false alarms {s['false_alarms']}",
      s["right"] == s["problems_planted"] and s["traps_cleared"] == s["traps"] and not s["false_alarms"])

by = {tuple(c["refs"]): c for c in cands}
find = lambda ref: next(c for c in cands if ref in c["refs"])
check("s.43B(h) for a MEDIUM enterprise is caught", M.validate(find("DWS/PLT/77"), {"reason": "msme_disallow", "law": "s.43B(h)"}))
check("micro supplier over the limit called 'no issue' is caught", M.validate(find("OE/PLT/501"), {"reason": "no_issue"}))
check("2025 Act section cited for FY 2025-26 is caught", M.validate(find("OE/PLT/501"), {"reason": "msme_disallow", "law": "s.37(2)(g) Income-tax Act 2025"}))
check("lapsed ITC called 'no issue' is caught", M.validate(find("SBP/PLT/990"), {"reason": "no_issue"}))
check("ITC filed in time called lapsed is caught", M.validate(find("SBP/PLT/975"), {"reason": "itc_lapsed_16_4", "law": "s.16(4)"}))
check("invalid GSTIN called 'no issue' is caught", M.validate(find("ST/2211"), {"reason": "no_issue"}))
check("K7 (14 Dec): Rs 15,000 cash called 'no issue' is caught", M.validate(find("PCV/25-26/P01"), {"reason": "no_issue"}))
check("K7b: transporter Rs 12,500 disallowed is caught", M.validate(find("PCV/25-26/P02"), {"reason": "disallow_40A3", "law": "s.40A(3)"}))
check("K8 (14 Dec): Rs 2,12,400 cash receipt called 'no issue' is caught", M.validate(find("SLE/25-26/C77"), {"reason": "no_issue"}))
check("K3 (14 Dec): trader disallowed outright is caught", M.validate(find("KA/PLT/930"), {"reason": "msme_disallow", "law": "s.43B(h)"}))
check("single answer without [ ] is read (14 Dec)", M.parse_list('{"item": 1, "reason": "no_issue"}') == [{"item": 1, "reason": "no_issue"}])
check("a reason from another check is caught", M.validate(find("PCV/25-26/P01"), {"reason": "msme_disallow", "law": "43B"}))
print("\nALL PASS" if ok else "\nSOME FAILED")
raise SystemExit(0 if ok else 1)
