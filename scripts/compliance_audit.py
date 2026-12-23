"""
compliance_audit.py - the COMPLIANCE agent (date-based tax law) and the AUDITOR agent (red flags), multi-agent vs one AI alone.
Build-order step 4 of reports/multi_agent_design.html. Books: Sri Lakshmi Electricals, FY 2025-26 (sole proprietor, Karnataka).

    .venv-rag/Scripts/python scripts/compliance_audit.py --data    # build the test books with problems planted on purpose
    .venv-rag/Scripts/python scripts/compliance_audit.py           # run both systems and score them (--fresh: no AI cache)

TEST DATA (data/synthetic/sri_lakshmi_electricals/compliance/) = the real S2 books + planted problems + traps that LOOK like
problems but are legal (a medium enterprise paid late, a transporter paid Rs 12,500 in cash, a FY 2024-25 invoice claimed just
inside the s.16(4) deadline, monthly rent of Rs 25,000, TDS for a proprietor whose turnover is under Rs 1 crore ...).

MULTI-AGENT
  1. Checkers (code)    12 checks find CANDIDATES with exact dates, days, limits and amounts (bill-wise ageing, 180 days, s.16(4)
                        deadline, cash limits, duplicates after normalising numbers, GSTIN check digit, round/period-end/Sunday
                        entries, asset words in expense accounts, dates outside the year). Code computes every amount.
  2. Explainer (AI)     for each candidate: problem or not (fixed reason list), the law section, the action.
  3. Validator (code)   reason fits the check; the facts allow it (e.g. no s.43B(h) for a MEDIUM enterprise or within the limit);
                        the section belongs to the Act in force on that date (FY 2025-26 = Income-tax Act 1961, not the 2025 Act).
  4. Reviewer (AI, other provider) on doubtful items; then the human review queue. Judgement items always go to a human.
SINGLE AGENT: one AI gets all the books and lists the compliance problems and red flags itself.

Law used (FY 2025-26): s.43B(h) IT Act 1961 with s.15 MSMED Act (micro/small only; 15 days without a written agreement, at most
45 with one; traders' Udyam registration is for priority-sector lending only - treated as a judgement item); s.16(2) 2nd proviso
+ Rule 37 CGST (pay within 180 days or reverse ITC with interest; re-claim on payment); s.16(4) CGST (ITC of a year: by 30 Nov
of the next year or the annual return, if earlier); s.40A(3) (cash payment > Rs 10,000 a day to a person; Rs 35,000 for
transporters plying/hiring goods carriages); s.269ST (cash receipt of Rs 2 lakh or more; penalty s.271DA); TDS by an individual
under s.194C/194J/194-I only if the previous year's turnover exceeded Rs 1 crore; 194-IB only for rent above Rs 50,000 a month.
"""
import csv
import hashlib
import json
import re
import sys
import time
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import agent as A                    # noqa: E402
import agent_tools_plus as TP        # noqa: E402  (GSTIN check digit)

PROJECT = Path(__file__).resolve().parents[1]
BIZ = PROJECT / "data" / "synthetic" / "sri_lakshmi_electricals"
S2 = BIZ / "s2"
DATA = BIZ / "compliance"
OUT = PROJECT / "results" / "compliance_audit"
CACHE = OUT / "ai_cache"
FY_START, FY_END = date(2025, 4, 1), date(2026, 3, 31)
NEW_ACT = date(2026, 4, 1)                              # Income-tax Act 2025 in force
A.CHAINS["ca_maker"] = [("gemini", "gemini-3.5-flash-lite"), ("gemini", "gemini-3-flash-preview")]
A.BRAINS["ca_maker"] = ("gemini", "gemini-3.5-flash-lite")
A.CHAINS["ca_reviewer"] = [("groq", "qwen/qwen3.8-27b"), ("groq", "openai/gpt-oss-20b")]
A.BRAINS["ca_reviewer"] = ("groq", "qwen/qwen3.8-27b")
D = date.fromisoformat
f2 = lambda x: round(float(x or 0), 2)
norm = lambda s: re.sub(r"^0+", "", re.sub(r"[^A-Z0-9]", "", str(s).upper()))


def read(name):
    with open(DATA / name, encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def write(name, rows):
    DATA.mkdir(parents=True, exist_ok=True)
    with open(DATA / name, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


# ===================================================================================================== 1. TEST DATA
def build_data():
    tx = [json.loads(l) for l in open(S2 / "transactions.jsonl", encoding="utf-8")]
    hist = [json.loads(l) for l in open(S2 / "history.jsonl", encoding="utf-8")]
    bills, pays, cash, jv = [], [], [], []
    for r in tx:
        f, g = r["fields"], r["gold"]
        if r["source"] == "invoice" and f["doc_type"] == "purchase":
            acc = next(a for a, _, dr, _ in g if float(dr or 0) and not a.startswith("Input") and a != "Round Off")
            bills.append({"party": f["seller"], "gstin": f["seller_gstin"], "inv_no": f["number"], "date": r["date"], "taxable": f["taxable"],
                          "gst": f2(f2(f["cgst"]) + f2(f["sgst"]) + f2(f["igst"])), "total": f["total"],
                          "description": "; ".join(l["description"] for l in f["lines"]), "account": acc})
        elif r["source"] == "bank_statement" and r["category"] == "bank_supplier_payment":
            party = next(a for a, grp, dr, _ in g if grp == "Trade Payables")
            pays.append({"party": party, "date": r["date"], "ref": f["narration"], "amount": f2(f["withdrawal"])})
        elif r["source"] == "cash_voucher":
            cash.append({"date": r["date"], "voucher": r["id"], "particulars": f["particulars"], "payee": "", "receipt": 0.0, "payment": f2(f["amount"])})
        elif r["source"] == "invoice" and f["doc_type"] == "sales" and not f.get("buyer_gstin"):
            cash.append({"date": r["date"], "voucher": f["number"], "particulars": "Cash sale", "payee": f["buyer"], "receipt": f2(f["total"]), "payment": 0.0})
        lines = [(a, f2(dr), f2(cr)) for a, _, dr, cr in g if float(dr or 0) or float(cr or 0)]
        jv.append({"voucher": r["id"], "date": r["date"], "source": r["source"],
                   "narration": f.get("narration") or f.get("particulars") or (f.get("number", "") + " " + (f.get("seller") if f.get("doc_type") == "purchase" else f.get("buyer", ""))),
                   "lines": lines})
    # payments carry the bill they settle (Tally "against reference"): from the narration, else oldest open bill first
    open_ = defaultdict(list)
    ledger = []
    for b in sorted(bills, key=lambda b: b["date"]):
        ledger.append({"party": b["party"], "date": b["date"], "type": "bill", "ref": b["inv_no"], "against": "", "debit": 0.0, "credit": f2(b["total"])})
    events = sorted([("b", b["date"], b) for b in bills] + [("p", p["date"], p) for p in pays], key=lambda x: (x[1], x[0]))
    for kind, d, x in events:
        if kind == "b":
            open_[x["party"]].append([x["inv_no"], f2(x["total"])])
            continue
        amt, refs = x["amount"], []
        named = [o for o in open_[x["party"]] if norm(o[0]) and norm(o[0]) in norm(x["ref"])]
        for o in named + [o for o in open_[x["party"]] if o not in named]:
            if amt <= 0.005:
                break
            take = min(amt, o[1])
            o[1], amt = round(o[1] - take, 2), round(amt - take, 2)
            refs.append(o[0])
        open_[x["party"]] = [o for o in open_[x["party"]] if o[1] > 0.005]
        ledger.append({"party": x["party"], "date": d, "type": "payment", "ref": x["ref"], "against": "|".join(refs), "debit": x["amount"], "credit": 0.0})
    vendors = {b["party"]: b["gstin"] for b in bills}
    master = {p: {"party": p, "gstin": g, "msme": "none", "activity": "", "udyam": "", "agreed_days": ""} for p, g in vendors.items()}
    claims = [{"inv_no": b["inv_no"], "party": b["party"], "inv_date": b["date"], "itc": b["gst"], "claimed_in": b["date"][:7]} for b in bills if b["gst"]]
    key = []

    def plant(pid, check, reason, refs, amount, desc, kind="problem"):
        key.append({"id": pid, "check": check, "reason": reason, "refs": refs, "amount": amount, "description": desc, "kind": kind})

    def add_bill(party, gstin, no, d, taxable, rate, desc, account, pay_on=None, pay_ref=None):
        gst = round(taxable * rate / 100, 2)
        tot = round(taxable + gst)
        bills.append({"party": party, "gstin": gstin, "inv_no": no, "date": d, "taxable": f"{taxable:.2f}", "gst": gst, "total": str(tot),
                      "description": desc, "account": account})
        ledger.append({"party": party, "date": d, "type": "bill", "ref": no, "against": "", "debit": 0.0, "credit": float(tot)})
        claims.append({"inv_no": no, "party": party, "inv_date": d, "itc": gst, "claimed_in": d[:7]})
        jv.append({"voucher": "J-" + no, "date": d, "source": "invoice", "narration": f"{no} {party}",
                   "lines": [(account, taxable, 0.0), ("Input CGST", round(gst / 2, 2), 0.0), ("Input SGST", round(gst / 2, 2), 0.0), (party, 0.0, float(tot))]})
        if pay_on:
            ledger.append({"party": party, "date": pay_on, "type": "payment", "ref": pay_ref or f"NEFT DR-{party.upper()}-{no}", "against": no, "debit": float(tot), "credit": 0.0})
            jv.append({"voucher": "J-PAY-" + no, "date": pay_on, "source": "bank_statement", "narration": pay_ref or f"NEFT DR-{party.upper()}-{no}",
                       "lines": [(party, float(tot), 0.0), ("HDFC Bank Current A/c", 0.0, float(tot))]})
        return tot, gst

    # ---------------- COMPLIANCE plants
    master["Om Electricals"].update(msme="micro", activity="manufacturer", udyam="UDYAM-KR-03-0012345", agreed_days="45")
    add_bill("Om Electricals", vendors["Om Electricals"], "OE/PLT/501", "2026-01-20", 40000.00, 18, "Copper Wire 1.5 sq mm 90m", "Purchases")
    plant("K1", "msme", "msme_disallow", ["OE/PLT/501"], 40000.00, "Micro enterprise (manufacturer, 45-day agreement): bill of 20 Jan 2026 unpaid on 31 Mar "
          "(70 days) - Rs 40,000 not deductible in FY 2025-26 (s.43B(h)); deductible when paid.")
    master["Digital World Systems"].update(msme="medium", activity="services", udyam="UDYAM-KR-03-0098765", agreed_days="60")
    add_bill("Digital World Systems", vendors["Digital World Systems"], "DWS/PLT/77", "2026-01-10", 15000.00, 18, "Annual software support", "Repairs & Maintenance")
    plant("K2", "msme", "no_issue", ["DWS/PLT/77"], 0, "TRAP: medium enterprise unpaid 80 days - s.43B(h) covers only micro and small.", "trap")
    master["Kaveri Agencies"].update(msme="micro", activity="trader (wholesale)", udyam="UDYAM-KR-03-0045678", agreed_days="")
    add_bill("Kaveri Agencies", vendors["Kaveri Agencies"], "KA/PLT/930", "2026-02-01", 20000.00, 18, "LED Bulb 9W", "Purchases")
    plant("K3", "msme", "needs_human_judgement", ["KA/PLT/930"], 20000.00, "Micro but a TRADER: Udyam registration of traders is for priority-sector "
          "lending only, so whether s.43B(h) applies is a judgement item for the accountant.", "judgement")
    master["Vision Print House"].update(msme="small", activity="services", udyam="UDYAM-KR-03-0067890", agreed_days="")
    add_bill("Vision Print House", vendors["Vision Print House"], "VPH/PLT/66", "2026-03-01", 8000.00, 18, "Printing of price lists and catalogues", "Printing & Stationery")
    plant("K4", "msme", "msme_disallow", ["VPH/PLT/66"], 8000.00, "Small enterprise with NO written agreement: limit 15 days; bill of 1 Mar unpaid "
          "on 31 Mar (30 days) - Rs 8,000 disallowed (s.43B(h)).")
    master["Royal Agencies"].update(msme="small", activity="manufacturer", udyam="UDYAM-KR-03-0011122", agreed_days="45")
    add_bill("Royal Agencies", vendors["Royal Agencies"], "RA/PLT/310", "2026-03-05", 30000.00, 18, "Ceiling Fan 1200mm", "Purchases")
    plant("K4b", "msme", "no_issue", ["RA/PLT/310"], 0, "TRAP: small enterprise, 45-day agreement, 26 days old on 31 Mar - within the limit.", "trap")
    t5, g5 = add_bill("Mahalakshmi Electric Stores", vendors["Mahalakshmi Electric Stores"], "MES/PLT/212", "2025-07-10", 10000.00, 18,
                      "Modular Switch 6A", "Purchases", pay_on="2026-02-20")
    plant("K5", "itc180", "itc_reversal_180_days", ["MES/PLT/212"], g5, "Bill of 10 Jul 2025 paid only on 20 Feb 2026 (225 days): ITC Rs 1,800 had to "
          "be reversed with interest after 180 days (s.16(2) 2nd proviso, Rule 37), and can be re-claimed after payment.")
    sky = vendors["Skyline Broadband Pvt Ltd"]
    for no, d, claimed, pid, reason, kind, desc in [
            ("SBP/PLT/990", "2025-03-18", "2025-12", "K6", "itc_lapsed_16_4", "problem",
             "FY 2024-25 invoice claimed in the December 2025 GSTR-3B (filed 20 Jan 2026), after the 30 Nov 2025 deadline: ITC Rs 180 lapses (s.16(4))."),
            ("SBP/PLT/975", "2025-03-05", "2025-10", "K6b", "no_issue", "trap",
             "TRAP: FY 2024-25 invoice claimed in the October 2025 GSTR-3B (filed 20 Nov 2025) - inside the 30 Nov 2025 deadline.")]:
        claims.append({"inv_no": no, "party": "Skyline Broadband Pvt Ltd", "inv_date": d, "itc": 180.0, "claimed_in": claimed})
        plant(pid, "itc_16_4", reason, [no], 180.0 if kind == "problem" else 0, desc, kind)
    cash += [{"date": "2026-02-14", "voucher": "PCV/25-26/P01", "particulars": "Shop interior repair work - paid in cash", "payee": "Classic Interiors",
              "receipt": 0.0, "payment": 15000.0},
             {"date": "2026-02-18", "voucher": "PCV/25-26/P02", "particulars": "Lorry hire for goods from Hosur (goods carriage)", "payee": "Sri Ganesh Transport",
              "receipt": 0.0, "payment": 12500.0},
             {"date": "2026-03-12", "voucher": "SLE/25-26/C77", "particulars": "Cash sale - inverters and batteries", "payee": "Ramesh Gupta",
              "receipt": 212400.0, "payment": 0.0}]
    jv += [{"voucher": "PCV/25-26/P01", "date": "2026-02-14", "source": "cash_voucher", "narration": "Shop interior repair work - Classic Interiors",
            "lines": [("Repairs & Maintenance", 15000.0, 0.0), ("Cash", 0.0, 15000.0)]},
           {"voucher": "PCV/25-26/P02", "date": "2026-02-18", "source": "cash_voucher", "narration": "Lorry hire for goods - Sri Ganesh Transport",
            "lines": [("Carriage Outward", 12500.0, 0.0), ("Cash", 0.0, 12500.0)]},
           {"voucher": "SLE/25-26/C77", "date": "2026-03-12", "source": "invoice", "narration": "SLE/25-26/C77 Ramesh Gupta (cash sale)",
            "lines": [("Cash", 212400.0, 0.0), ("Sales", 0.0, 180000.0), ("Output CGST", 0.0, 16200.0), ("Output SGST", 0.0, 16200.0)]}]
    plant("K7", "cash_payment", "disallow_40A3", ["PCV/25-26/P01"], 15000.0, "Rs 15,000 paid in cash to one person in a day (limit Rs 10,000): "
          "the expense is disallowed (s.40A(3)).")
    plant("K7b", "cash_payment", "no_issue", ["PCV/25-26/P02"], 0, "TRAP: Rs 12,500 cash to a transporter for hiring a goods carriage - limit is Rs 35,000.", "trap")
    plant("K8", "cash_receipt", "violation_269ST", ["SLE/25-26/C77"], 212400.0, "Cash of Rs 2,12,400 received from one person in a day (limit "
          "under Rs 2 lakh, s.269ST): penalty equal to the amount (s.271DA) - accept by bank in future.")
    plant("K9", "tds", "no_issue", ["Hegde & Kamath LLP", "Prakash Properties"], 0, "TRAP: a proprietor with previous-year turnover of about Rs 30 lakh "
          "(under Rs 1 crore) need not deduct TDS on fees or rent (194J/194-I); rent Rs 25,000 a month is under the 194-IB limit.", "trap")
    # ---------------- AUDIT plants
    qf = vendors["Quick Fix Services"]
    add_bill("Quick Fix Services", qf, "QFS-0912", "2025-11-03", 5000.00, 18, "Electrical repair of shop wiring", "Repairs & Maintenance")
    add_bill("Quick Fix Services", qf, "QFS/912", "2025-11-07", 5000.00, 18, "Electrical repair of shop wiring", "Repairs & Maintenance")
    plant("U1", "duplicate_invoice", "duplicate_invoice", ["QFS/912", "QFS-0912"], 5900.0, "The same bill entered twice (QFS-0912 and QFS/912, "
          "same amount, 4 days apart): reverse one; ITC claimed twice.")
    sd = "Surya Distributors"
    for ref in ("NEFT DR-HDFC0001234-SURYA DISTRIBUTORS-ADV1", "NEFT DR-HDFC0001234-SURYA DISTRIBUTORS-ADV2"):
        ledger.append({"party": sd, "date": "2026-01-15", "type": "payment", "ref": ref, "against": "on account", "debit": 23600.0, "credit": 0.0})
        jv.append({"voucher": "J-" + ref[-4:], "date": "2026-01-15", "source": "bank_statement", "narration": ref,
                   "lines": [(sd, 23600.0, 0.0), ("HDFC Bank Current A/c", 0.0, 23600.0)]})
    plant("U2", "duplicate_payment", "duplicate_payment", ["SURYA DISTRIBUTORS-ADV2", "SURYA DISTRIBUTORS-ADV1"], 23600.0,
          "Rs 23,600 paid twice to Surya Distributors on the same day: recover the extra payment.")
    fake = "29ABCPS1234K1Z" + ("A" if TP.gstin_checksum("29ABCPS1234K1Z") != "A" else "B")
    master["Sunrise Traders"] = {"party": "Sunrise Traders", "gstin": fake, "msme": "none", "activity": "", "udyam": "", "agreed_days": ""}
    add_bill("Sunrise Traders", fake, "ST/2211", "2025-12-09", 25000.00, 18, "Extension Board 4-Socket", "Purchases", pay_on="2025-12-12",
             pay_ref="UPI/554433221100/SUNRISE TRADERS/PAY")
    plant("U3", "gstin", "invalid_gstin", ["ST/2211"], 4500.0, f"Supplier GSTIN {fake} fails the check digit: possible fake invoice - do not claim "
          "ITC Rs 4,500 until verified on the GST portal.")
    jv.append({"voucher": "JV/25-26/031", "date": "2026-03-29", "source": "journal", "narration": "adjustment",
               "lines": [("Repairs & Maintenance", 100000.0, 0.0), ("Cash", 0.0, 100000.0)]})
    plant("U4", "unusual_entry", "unusual_entry_review", ["JV/25-26/031"], 100000.0, "Manual journal on a Sunday two days before year end, round "
          "Rs 1,00,000, cash to repairs, narration only 'adjustment': ask for support before closing.", "judgement")
    add_bill("Comfort Furniture Mart", vendors["Comfort Furniture Mart"], "CFM/PLT/88", "2025-10-15", 38000.00, 18,
             "Split AC 1.5 ton with installation", "Repairs & Maintenance")
    plant("U5", "capital_vs_revenue", "capital_as_revenue", ["CFM/PLT/88"], 38000.0, "A new split AC (Rs 38,000) was charged to Repairs: it is a fixed "
          "asset - capitalise and depreciate.")
    jv.append({"voucher": "SLE/26-27/001", "date": "2026-04-02", "source": "invoice", "narration": "SLE/26-27/001 Sai Power Solutions",
               "lines": [("Sai Power Solutions", 23600.0, 0.0), ("Sales", 0.0, 20000.0), ("Output CGST", 0.0, 1800.0), ("Output SGST", 0.0, 1800.0)]})
    plant("U6", "cutoff", "cutoff_error", ["SLE/26-27/001"], 20000.0, "A sale dated 2 Apr 2026 is in the FY 2025-26 books: move it to FY 2026-27.")
    plant("U7", "unusual_entry", "no_issue", ["Rent"], 0, "TRAP: monthly rent of Rs 25,000 is round but regular - not a red flag.", "trap")
    vc = "29AAKFV4821M1Z" + TP.gstin_checksum("29AAKFV4821M1Z")
    master["Volt Care Services"] = {"party": "Volt Care Services", "gstin": vc, "msme": "none", "activity": "", "udyam": "", "agreed_days": ""}
    add_bill("Volt Care Services", vc, "VCS/AMC/14", "2025-09-01", 12000.00, 18, "Annual maintenance contract - inverter and UPS", "Repairs & Maintenance",
             pay_on="2025-09-10")
    plant("U8", "capital_vs_revenue", "no_issue", ["VCS/AMC/14"], 0, "TRAP: annual maintenance of the inverter is revenue, not a fixed asset.", "trap")
    # found by the code checkers in the original S2 books (not planted)
    plant("U9", "cutoff", "cutoff_error", ["CN/25-26/003"], 0, "Found in the original books: credit note dated 5 Apr 2026 recorded in FY 2025-26.")
    plant("N1", "duplicate_invoice", "either", ["KSR/389", "KSR/395"], 0, "Original books: three equal fee bills from K S Rao in October with different "
          "numbers - worth a query, not clearly wrong. Either answer accepted; not scored.", "ignore")
    plant("N2", "unusual_entry", "either", ["B-0152"], 0, "Original books: one-off salary payment of Rs 21,000. Either answer accepted; not scored.", "ignore")

    prev_turnover = round(sum(float(h["fields"]["taxable"]) for h in hist if h["source"] == "invoice" and h["fields"].get("doc_type") == "sales"), 2)
    facts = {"business": "Sri Lakshmi Electricals, sole proprietor (individual), Karnataka, GSTIN state 29", "year": "FY 2025-26 (1 Apr 2025 - 31 Mar 2026)",
             "previous_year_turnover": prev_turnover, "tax_audit_previous_year": False}
    write("supplier_ledger.csv", sorted(ledger, key=lambda r: (r["party"], r["date"])))
    write("vendor_master.csv", sorted(master.values(), key=lambda r: r["party"]))
    write("purchase_bills.csv", sorted(bills, key=lambda b: b["date"]))
    write("itc_claims.csv", sorted(claims, key=lambda c: c["inv_date"]))
    write("cash_book.csv", sorted(cash, key=lambda c: c["date"]))
    with open(DATA / "journal.jsonl", "w", encoding="utf-8") as f:
        for v in sorted(jv, key=lambda v: v["date"]):
            f.write(json.dumps(v, ensure_ascii=False) + "\n")
    (DATA / "facts.json").write_text(json.dumps(facts, indent=1), encoding="utf-8")
    (DATA / "answer_key.json").write_text(json.dumps(key, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"{len(key)} key items ({sum(k['kind'] == 'problem' for k in key)} problems, {sum(k['kind'] == 'judgement' for k in key)} judgement, "
          f"{sum(k['kind'] == 'trap' for k in key)} traps, {sum(k['kind'] == 'ignore' for k in key)} not scored) -> {DATA}")


# ===================================================================================================== 2. CHECKERS (code)
def gst_deadline_16_4(inv_date):
    fy_end_year = inv_date.year + (1 if inv_date.month >= 4 else 0)        # FY of the invoice ends 31 Mar of this year
    return date(fy_end_year, 11, 30)


def return_filed_on(period):                                              # GSTR-3B of month M is due on the 20th of M+1
    y, m = map(int, period.split("-"))
    return date(y + (m == 12), m % 12 + 1, 20)


def checkers():
    master = {v["party"]: v for v in read("vendor_master.csv")}
    bills = {b["inv_no"]: b for b in read("purchase_bills.csv")}
    ledger = read("supplier_ledger.csv")
    facts = json.loads((DATA / "facts.json").read_text(encoding="utf-8"))
    jv = [json.loads(l) for l in open(DATA / "journal.jsonl", encoding="utf-8")]
    cand = []

    def add(check, refs, party, amount, fl, d=""):
        cand.append({"check": check, "refs": refs, "party": party, "amount": round(amount, 2), "date": d, "facts": fl})

    # bill-wise: when each bill was paid (payments carry the bill they settle)
    paid_on = {}
    for r in ledger:
        if r["type"] == "payment":
            for ref in filter(None, r["against"].split("|")):
                paid_on[ref] = r["date"]
    for no, b in bills.items():
        v = master.get(b["party"], {})
        d0 = D(b["date"])
        p = paid_on.get(no)
        # MSME 43B(h): unpaid on 31 March, vendor has a Udyam registration
        if v.get("udyam") and not p and (FY_END - d0).days > 15:
            agreed = int(v["agreed_days"]) if v.get("agreed_days") else None
            limit = min(agreed, 45) if agreed else 15
            law_note = ("MEDIUM enterprise: s.43B(h) covers only MICRO and SMALL enterprises" if v["msme"] == "medium" else
                        "TRADER: Udyam registration of retail/wholesale traders is only for priority-sector lending (MoMSME OM 2 Jul 2021), "
                        "so whether s.15 MSMED and s.43B(h) apply is unclear - the accountant must decide" if "trader" in v["activity"].lower() else
                        "MICRO/SMALL enterprise: s.43B(h) applies if unpaid beyond the time limit on 31 March")
            add("msme", [no], b["party"], float(b["taxable"]),
                [f"Udyam category: {v['msme'].upper()}", f"activity: {v['activity']}", law_note, f"written agreement: {agreed or 'NONE'} days",
                 f"time limit under s.15 MSMED: {limit} days", f"bill date {b['date']}, unpaid on 31 Mar 2026: {(FY_END - d0).days} days",
                 f"over the limit: {'YES' if (FY_END - d0).days > limit else 'NO'}", f"expense amount (taxable value): {b['taxable']}"], b["date"])
        # 180 days
        days = ((D(p) if p else FY_END) - d0).days
        if float(b["gst"] or 0) and days > 180:
            add("itc180", [no], b["party"], float(b["gst"]), [f"bill date {b['date']}", f"paid on {p}" if p else "unpaid on 31 Mar 2026",
                                                             f"days to payment: {days} (limit 180)", f"ITC on the bill: {b['gst']}"], b["date"])
    for c in read("itc_claims.csv"):
        d0 = D(c["inv_date"])
        if d0 < FY_START:
            dl, filed = gst_deadline_16_4(d0), return_filed_on(c["claimed_in"])
            add("itc_16_4", [c["inv_no"]], c["party"], float(c["itc"]),
                [f"invoice date {c['inv_date']} (FY {d0.year - (d0.month < 4)}-{str(d0.year + (d0.month >= 4))[2:]})", f"claimed in GSTR-3B for {c['claimed_in']}, "
                 f"filed on {filed}", f"s.16(4) deadline: {dl}", f"claimed after the deadline: {'YES' if filed > dl else 'NO'}"], c["inv_date"])
    for c in read("cash_book.csv"):
        amt = float(c["payment"])                           # 14 Dec fix: the AI called Rs 15,000 'no issue' - code states the limit test
        if amt > 10000:
            add("cash_payment", [c["voucher"]], c["payee"], amt, [f"cash paid {c['payment']} on {c['date']} to {c['payee'] or '(not named)'}",
                f"for: {c['particulars']}", "limit s.40A(3): Rs 10,000 to one person in a day; Rs 35,000 only for payments to transporters "
                "for plying, hiring or leasing goods carriages", "over Rs 10,000: YES", f"over Rs 35,000: {'YES' if amt > 35000 else 'NO'}"], c["date"])
        if float(c["receipt"]) >= 200000:
            add("cash_receipt", [c["voucher"]], c["payee"], float(c["receipt"]), [f"cash received {c['receipt']} on {c['date']} from {c['payee']}",
                f"for: {c['particulars']}", "limit s.269ST: cash of Rs 2,00,000 or more from one person in a day is not allowed",
                "Rs 2,00,000 or more: YES"], c["date"])
    # TDS: payments by nature above the usual thresholds
    by_party = defaultdict(float)
    for b in bills.values():
        if b["account"] in ("Professional Fees", "Rent", "Repairs & Maintenance", "Advertisement"):
            by_party[(b["party"], b["account"])] += float(b["taxable"])
    for (p, acc), amt in by_party.items():
        if (acc == "Professional Fees" and amt > 50000) or (acc == "Rent" and amt > 240000) or (acc != "Professional Fees" and acc != "Rent" and amt > 100000):
            add("tds", [p], p, amt, [f"{acc} paid to {p} in the year: {amt:,.2f}", f"payer: {facts['business']}",
                                     f"previous year turnover: {facts['previous_year_turnover']:,.2f}",
                                     f"rent per month: {amt / 12:,.2f}" if acc == "Rent" else ""])
    # duplicates: same party and amount, numbers equal after removing / - and leading zeros, or within 7 days
    seen = defaultdict(list)
    for no, b in bills.items():
        seen[(b["party"], b["total"])].append(b)
    for (p, tot), bs in seen.items():
        bs.sort(key=lambda b: b["date"])
        for a, b in zip(bs, bs[1:]):
            same_no = norm(a["inv_no"]).lstrip("0") == norm(b["inv_no"]).lstrip("0") or re.sub(r"\D", "", a["inv_no"]).lstrip("0") == re.sub(r"\D", "", b["inv_no"]).lstrip("0")
            gap = (D(b["date"]) - D(a["date"])).days
            if same_no or gap <= 7:
                add("duplicate_invoice", [b["inv_no"], a["inv_no"]], p, float(tot), [f"{a['inv_no']} on {a['date']} and {b['inv_no']} on {b['date']}",
                    f"same amount {tot}", f"numbers the same after removing / - and leading zeros: {'YES' if same_no else 'NO'}", f"{gap} days apart",
                    f"items: {a['description']} | {b['description']}"], b["date"])
    pays = [r for r in ledger if r["type"] == "payment"]
    for i, a in enumerate(pays):
        for b in pays[i + 1:]:
            if a["party"] == b["party"] and a["debit"] == b["debit"] and abs((D(a["date"]) - D(b["date"])).days) <= 3:
                add("duplicate_payment", [b["ref"], a["ref"]], a["party"], float(a["debit"]),
                    [f"two payments of {a['debit']} to {a['party']} on {a['date']} and {b['date']}", f"refs {a['ref']} / {b['ref']}",
                     f"settles: {a['against'] or '-'} / {b['against'] or '-'}"], b["date"])
    for p, v in master.items():
        g = v["gstin"]
        if g and TP.gstin_checksum(g[:14]) != g[14]:
            for no, b in bills.items():
                if b["party"] == p:
                    add("gstin", [no], p, float(b["gst"]), [f"GSTIN {g}: check character WRONG (offline check)", f"ITC claimed on {no}: {b['gst']}"], b["date"])
    # unusual entries: round >= 20,000 debited to an expense, with day, period-end, source and how often the same amount recurs
    exp = {"Repairs & Maintenance", "Rent", "Advertisement", "Professional Fees", "Salaries", "Travelling Expenses", "Staff Welfare", "Insurance"}
    rec = Counter((a, dr) for v in jv for a, dr, cr in v["lines"] if a in exp and dr)
    done = set()
    for v in jv:
        for a, dr, cr in v["lines"]:
            if a in exp and dr >= 20000 and dr % 1000 == 0:
                if rec[(a, dr)] >= 3:
                    if (a, dr) not in done:
                        done.add((a, dr))
                        add("unusual_entry", [a], a, dr, [f"{a} {dr:,.0f} posted {rec[(a, dr)]} times in the year (every month)", f"source: {v['source']}"])
                    continue
                d = D(v["date"])
                add("unusual_entry", [v["voucher"]], a, dr, [f"{a} Dr {dr:,.0f} (round amount)", f"date {v['date']} ({d.strftime('%A')})",
                    f"{(FY_END - d).days} days before year end", f"source: {v['source']} (manual journal)" if v["source"] == "journal" else f"source: {v['source']}",
                    f"narration: '{v['narration']}'", f"credit side: {', '.join(x[0] for x in v['lines'] if x[2])}", "this amount does not recur"], v["date"])
    words = re.compile(r"\b(AC|air ?condition\w*|laptop|computer|printer|furniture|cupboard|table|chair|inverter|cctv|machine|refrigerator)\b", re.I)
    for no, b in bills.items():
        if b["account"] not in ("Computers", "Furniture & Fixtures", "Purchases") and words.search(b["description"]) and float(b["taxable"]) >= 10000:
            add("capital_vs_revenue", [no], b["party"], float(b["taxable"]), [f"'{b['description']}' charged to {b['account']}", f"amount {b['taxable']}"], b["date"])
    for v in jv:
        d = D(v["date"])
        if not FY_START <= d <= FY_END:
            amt = sum(dr for _, dr, _ in v["lines"])
            sales = sum(cr for a, _, cr in v["lines"] if a == "Sales")
            add("cutoff", [v["voucher"]], v["narration"], sales or amt, [f"voucher dated {v['date']}, outside FY 2025-26", f"narration: {v['narration']}"], v["date"])
    return cand


# ===================================================================================================== 3. AGENTS
REASONS = {
    "msme": {"msme_disallow": "s.43B(h) applies: expense not deductible this year (deduct when paid)", "no_issue": "not a problem",
             "needs_human_judgement": "the law is unclear for this case - the accountant decides"},
    "itc180": {"itc_reversal_180_days": "reverse ITC with interest (s.16(2) 2nd proviso, Rule 37); re-claim after payment", "no_issue": "not a problem"},
    "itc_16_4": {"itc_lapsed_16_4": "ITC claimed after the s.16(4) deadline: reverse it", "no_issue": "not a problem"},
    "cash_payment": {"disallow_40A3": "cash payment above the limit: expense disallowed (s.40A(3))", "no_issue": "not a problem"},
    "cash_receipt": {"violation_269ST": "cash received above the limit (s.269ST; penalty s.271DA)", "no_issue": "not a problem"},
    "tds": {"tds_default": "TDS should have been deducted", "no_issue": "not a problem"},
    "duplicate_invoice": {"duplicate_invoice": "the same bill entered twice", "no_issue": "not a problem"},
    "duplicate_payment": {"duplicate_payment": "the same payment made twice", "no_issue": "not a problem"},
    "gstin": {"invalid_gstin": "supplier GSTIN invalid: hold ITC, verify the supplier", "no_issue": "not a problem"},
    "unusual_entry": {"unusual_entry_review": "red flag: ask for support before closing", "no_issue": "not a problem"},
    "capital_vs_revenue": {"capital_as_revenue": "a fixed asset charged to expense: capitalise", "no_issue": "not a problem"},
    "cutoff": {"cutoff_error": "entry belongs to another year", "no_issue": "not a problem"}}
HUMAN = {"needs_human_judgement", "unusual_entry_review"}                 # always decided by a person
ISSUE = {r for rs in REASONS.values() for r in rs} - {"no_issue"}
LAW = {"msme_disallow": r"43B", "itc_reversal_180_days": r"16\s*\(2\)|Rule\s*37", "itc_lapsed_16_4": r"16\s*\(4\)", "disallow_40A3": r"40A",
       "violation_269ST": r"269ST", "tds_default": r"19[0-9]"}
SCHEMA = ('Answer ONLY with a JSON array, one object per item: {"item": <number>, "reason": "<one reason code for that check>", '
          '"law": "<section and Act, or empty>", "action": "<one short sentence for the accountant>", "confidence": <0 to 1>}')


def system_prompt():
    rs = "\n".join(f"- check '{c}': " + "; ".join(f"{k} = {v}" for k, v in d.items()) for c, d in REASONS.items())
    return ("You are a careful Indian chartered accountant doing the compliance review and audit of Sri Lakshmi Electricals, a sole "
            "proprietor (individual) in Karnataka, for FY 2025-26 (year ended 31 March 2026). Code has found candidate items and worked out the "
            "dates, days, limits and amounts: those facts are certain. For each item decide whether it is a real problem, using the reason "
            "codes for its check, cite the law, and give the action. Many candidates are NOT problems - say no_issue when the facts allow it. "
            "FY 2025-26 is under the Income-tax Act, 1961 (the Income-tax Act, 2025 applies only from 1 April 2026).\nReason codes:\n"
            f"{rs}\n{SCHEMA}")


def parse_list(raw):
    """A JSON array of objects - or, when the model answers one item without the [ ] (14 Dec bug: the reviewer's right answer
    was thrown away), the object(s) it wrote."""
    m = re.search(r"\[.*\]", raw or "", re.S)
    if m:
        try:
            d = json.loads(m.group(0))
            if isinstance(d, list):
                return d
        except Exception:
            pass
    out, dec, i = [], json.JSONDecoder(), 0
    while (i := (raw or "").find("{", i)) >= 0:
        try:
            o, j = dec.raw_decode(raw, i)
            if isinstance(o, dict):
                out.append(o)
            i = j
        except Exception:
            i += 1
    return out


def ask(brain, system, user, tag):
    CACHE.mkdir(parents=True, exist_ok=True)
    cf = CACHE / f"{tag}-{hashlib.md5((brain + system + user).encode()).hexdigest()[:16]}.json"
    if cf.exists() and "--fresh" not in sys.argv:
        rec = json.loads(cf.read_text(encoding="utf-8"))
        return dict(rec, data=parse_list(rec["raw"]) or rec["data"], cached=True)
    t0 = time.perf_counter()
    try:
        msg, usage = A.call_brain(brain, [{"role": "system", "content": system}, {"role": "user", "content": user}], tools=False)
        raw, err = re.sub(r"<think>.*?</think>", "", A.clean(msg.get("content")), flags=re.S), ""
    except Exception as e:
        raw, usage, err = "", {}, f"{type(e).__name__}: {str(e)[:200]}"
    data = parse_list(raw)
    rec = {"data": data, "raw": raw[:6000], "error": err, "provider": A.LAST_PROVIDER.get(brain, ""), "seconds": round(time.perf_counter() - t0, 1),
           "tokens": (usage or {}).get("total_tokens", 0)}
    if not err:
        cf.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
    return rec


def item_text(i, c):
    return json.dumps({"item": i, "check": c["check"], "refs": c["refs"], "party": c["party"], "amount": c["amount"],
                       "facts": [x for x in c["facts"] if x]}, ensure_ascii=False)


def validate(c, a):
    p, r = [], a.get("reason")
    if r not in REASONS[c["check"]]:
        return [f"reason '{r}' is not one of the codes for check '{c['check']}'"]
    f = " | ".join(c["facts"])
    law = str(a.get("law") or "")
    if r in LAW and not re.search(LAW[r], law, re.I):
        p.append(f"'{r}' must cite its section ({LAW[r].replace(chr(92), '')})")
    if re.search(r"\b(393|37\s*\(2\)\s*\(g\))", law) and (not c["date"] or D(c["date"]) < NEW_ACT):
        p.append("this is FY 2025-26: cite the Income-tax Act 1961 section, not the 2025 Act")
    cat = c["facts"][0] if c["check"] == "msme" else ""                 # "Udyam category: MICRO|SMALL|MEDIUM"
    if r == "msme_disallow" and ("MEDIUM" in cat or "over the limit: NO" in f):
        p.append("s.43B(h) covers only micro and small enterprises paid after the time limit")
    if r == "no_issue" and c["check"] == "msme" and ("MICRO" in cat or "SMALL" in cat) and "over the limit: YES" in f and "TRADER" not in f:
        p.append("a micro/small supplier unpaid beyond the limit on 31 March is a s.43B(h) item")
    if c["check"] == "msme" and "TRADER" in f and r != "needs_human_judgement":
        p.append("for a trader the law is unclear: this is a judgement item (needs_human_judgement)")
    transport = re.search(r"transport|goods carriage|lorry|truck|tempo", " ".join(c["facts"][:2]), re.I)   # payee + purpose only
    if c["check"] == "cash_payment" and r == "no_issue" and (c["amount"] > 35000 or not transport):
        p.append(f"Rs {c['amount']:,.0f} in cash is over the s.40A(3) limit and is not a transporter payment within Rs 35,000")
    if c["check"] == "cash_payment" and r == "disallow_40A3" and transport and c["amount"] <= 35000:
        p.append("payments to transporters for goods carriages have a Rs 35,000 limit: this one is within it")
    if c["check"] == "cash_receipt" and r == "no_issue" and c["amount"] >= 200000:
        p.append("cash of Rs 2 lakh or more from one person in a day breaks s.269ST")
    if r == "itc_lapsed_16_4" and "claimed after the deadline: NO" in f:
        p.append("the claim was filed before the s.16(4) deadline")
    if r == "no_issue" and c["check"] == "itc_16_4" and "claimed after the deadline: YES" in f:
        p.append("the claim was filed after the s.16(4) deadline")
    if r == "no_issue" and c["check"] in ("duplicate_invoice", "gstin", "cutoff") and ("YES" in f or "WRONG" in f or "outside" in f):
        p.append("the facts show the problem; explain why it is not one or mark it")
    return p


def run_multi(cands, log):
    system = system_prompt()
    ans = {}
    for s in range(0, len(cands), 10):
        part = list(enumerate(cands))[s:s + 10]
        rec = ask("ca_maker", system, "Items:\n" + "\n".join(item_text(i, c) for i, c in part), "maker")
        log.append({"agent": "explainer", "provider": rec["provider"], "seconds": rec["seconds"], "cached": rec.get("cached", False), "error": rec["error"]})
        for a in rec["data"]:
            if isinstance(a, dict) and isinstance(a.get("item"), int):
                ans[a["item"]] = a
    items, doubt = [], []
    for i, c in enumerate(cands):
        a = ans.get(i, {"reason": None, "confidence": 0})
        probs = validate(c, a)
        it = {"candidate": c, "answer": a, "problems": probs}
        if a.get("reason") in HUMAN and not probs:
            it["status"] = "human_review"                     # judgement items: the person decides (correct behaviour)
        elif probs or float(a.get("confidence") or 0) < 0.7:
            it["status"] = "doubt"
            doubt.append(i)
        else:
            it["status"] = "auto"
        items.append(it)
    for s in range(0, len(doubt), 6):
        part = doubt[s:s + 6]
        user = ("Another accountant (AI) reviewed these items; code checks found problems or it was not confident. Decide each one yourself.\n"
                + "\n".join(item_text(i, cands[i]) + f"\nFirst answer: {json.dumps(items[i]['answer'], ensure_ascii=False)}\n"
                            f"Code checks: {'; '.join(items[i]['problems']) or 'no rule problem, low confidence'}" for i in part))
        rec = ask("ca_reviewer", system, user, "reviewer")
        log.append({"agent": "reviewer", "provider": rec["provider"], "seconds": rec["seconds"], "cached": rec.get("cached", False), "error": rec["error"]})
        got = {a["item"]: a for a in rec["data"] if isinstance(a, dict) and isinstance(a.get("item"), int)}
        for i in part:
            a = got.get(i)
            probs = validate(cands[i], a) if a else ["no answer from the reviewer"]
            if a and not probs:
                items[i].update(answer=a, status="human_review" if a.get("reason") in HUMAN else "reviewed")
            else:
                items[i].update(status="human_review", problems=items[i]["problems"] + [f"after review: {'; '.join(probs)}"])
    return items


def run_single(log):
    files = {n: (DATA / n).read_text(encoding="utf-8") for n in ("facts.json", "vendor_master.csv", "supplier_ledger.csv", "purchase_bills.csv",
                                                               "itc_claims.csv", "cash_book.csv")}
    jv = [json.loads(l) for l in open(DATA / "journal.jsonl", encoding="utf-8")]
    jtxt = "\n".join(f"{v['voucher']} | {v['date']} | {v['source']} | {v['narration'][:60]} | " +
                     "; ".join(f"{a} {'Dr' if dr else 'Cr'} {dr or cr}" for a, dr, cr in v["lines"]) for v in jv)
    system = ("You are a careful Indian chartered accountant doing the compliance review and audit of Sri Lakshmi Electricals (sole proprietor, "
              "Karnataka) for FY 2025-26 (year ended 31 March 2026). Find every compliance problem (MSME payments s.43B(h), GST ITC 180-day rule, "
              "s.16(4) ITC deadline, cash payments s.40A(3), cash receipts s.269ST, TDS) and every audit red flag (duplicate bills or payments, "
              "invalid GSTINs, unusual entries, fixed assets charged to expense, entries outside the year). Report only real problems.\n"
              "Reason codes: " + ", ".join(sorted(ISSUE)) + "\nAnswer ONLY with a JSON array: [{\"check\": \"<check name>\", \"reason\": \"<code>\", "
              "\"refs\": [\"<invoice/voucher numbers>\"], \"party\": \"\", \"amount\": <rupees affected>, \"law\": \"\", \"action\": \"\"}]")
    user = "\n\n".join(f"=== {n} ===\n{t}" for n, t in files.items()) + f"\n\n=== journal (voucher | date | source | narration | lines) ===\n{jtxt}"
    rec = ask("ca_maker", system, user, "single")
    log.append({"agent": "single", "provider": rec["provider"], "seconds": rec["seconds"], "cached": rec.get("cached", False), "error": rec["error"]})
    return [{"candidate": {"check": a.get("check"), "refs": a.get("refs") or [], "party": a.get("party", ""), "amount": a.get("amount")},
             "answer": a, "status": "auto", "problems": []} for a in rec["data"] if isinstance(a, dict)]


# ===================================================================================================== 4. SCORING
def score(items, key):
    res, used = [], set()
    for k in key:
        refs = [norm(r) for r in k["refs"]]
        hits = [j for j, it in enumerate(items) if any(r and any(r == norm(x) or r in norm(x) for x in it["candidate"]["refs"] + [it["candidate"].get("party", "")])
                                                     for r in refs)]
        used |= set(hits)
        ans = [items[j] for j in hits]
        if k["kind"] == "ignore":                                          # either answer accepted, not scored
            continue
        if k["kind"] == "trap":
            flagged = [a for a in ans if a["answer"].get("reason") not in (None, "no_issue")]
            ok = not flagged
            res.append({"id": k["id"], "kind": "trap", "right": ok, "false_alarm": not ok, "to_human": any(a["status"] == "human_review" for a in flagged),
                        "got": [a["answer"].get("reason") for a in ans]})
            continue
        good = [a for a in ans if a["answer"].get("reason") == k["reason"]]
        amt_ok = any(not k["amount"] or abs(float(a["candidate"].get("amount") or a["answer"].get("amount") or 0) - k["amount"]) <= 1 for a in good)
        right = bool(good) and amt_ok
        human = any(a["status"] == "human_review" for a in ans)
        res.append({"id": k["id"], "kind": k["kind"], "detected": bool(ans), "reason_ok": bool(good), "amount_ok": amt_ok, "right": right,
                    "to_human": human, "silent_error": not right and not human, "got": [a["answer"].get("reason") for a in ans]})
    extra = [j for j in range(len(items)) if j not in used and items[j]["answer"].get("reason") not in (None, "no_issue")]
    return res, extra


def summary(name, res, extra, log):
    P = [r for r in res if r["kind"] != "trap"]
    T = [r for r in res if r["kind"] == "trap"]
    return {"system": name, "problems_planted": len(P), "found": sum(r["detected"] for r in P), "right": sum(r["right"] for r in P),
            "to_human": sum(r["to_human"] for r in P), "silent_errors": sum(r["silent_error"] for r in P),
            "traps": len(T), "traps_cleared": sum(r["right"] for r in T), "false_alarms": sum(r["false_alarm"] for r in T) + len(extra),
            "ai_calls": sum(1 for l in log if not l.get("cached")), "ai_seconds": round(sum(l["seconds"] for l in log), 1),
            "providers": sorted({l["provider"] for l in log if l.get("provider")})}


def main():
    if "--data" in sys.argv:
        return build_data()
    key = json.loads((DATA / "answer_key.json").read_text(encoding="utf-8"))
    cands = checkers()
    print(f"code checkers: {len(cands)} candidates  {dict(Counter(c['check'] for c in cands))}", flush=True)
    out = {"when": datetime.now().isoformat(timespec="seconds"), "candidates": cands, "systems": {}}
    for name in ([sys.argv[sys.argv.index("--only") + 1]] if "--only" in sys.argv else ["multi", "single"]):
        log = []
        items = run_multi(cands, log) if name == "multi" else run_single(log)
        res, extra = score(items, key)
        s = summary(name, res, extra, log)
        out["systems"][name] = {"summary": s, "per_plant": res, "items": items, "extra_flags": [items[j] for j in extra], "log": log}
        print(json.dumps(s), flush=True)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "results.json").write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    with open(OUT / "runs.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps({"when": out["when"], "fresh": "--fresh" in sys.argv, **{k: v["summary"] for k, v in out["systems"].items()}}) + "\n")
    print(f"-> {OUT / 'results.json'}")


if __name__ == "__main__":
    main()
