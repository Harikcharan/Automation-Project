"""
test_connector.py - regression tests for the universal connector (no AI needed).

    .venv-rag/Scripts/python scripts/test_connector.py

1. Indian amounts and dates are read correctly.
2. A broken file is NEVER accepted silently: unbalanced voucher, trial balance that does not agree, bank balance that does not
   add up, ledger whose closing balance is wrong -> status "to human".
3. Cancelled rows (ERPNext is_cancelled = 1) are left out.
4. The 11 benchmark formats are understood by code alone where code can (no AI calls).
"""

import json
import sys
import tempfile
from datetime import date
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import universal_connector as U     # noqa: E402

ok = True


def check(name, cond, detail=""):
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL ") + name + (f"  ({detail})" if detail and not cond else ""))


# 1. values
check("(1,23,456.00) is negative", U.num("(1,23,456.00)") == -123456.0)
check("'1,234.50 Cr' is a credit (negative)", U.num("1,234.50 Cr") == -1234.5)
check("'₹ 2,00,000 Dr' is a debit", U.num("₹ 2,00,000 Dr") == 200000.0)
check("blank and '-' are zero", U.num("") == 0 and U.num("-") == 0)
check("text is not a number", U.num("Opening Balance") is None)
for v, d in (("20250401", date(2025, 4, 1)), ("01/04/2025", date(2025, 4, 1)), ("01-04-25", date(2025, 4, 1)),
             ("2025-04-01", date(2025, 4, 1)), ("1-Apr-2025", date(2025, 4, 1)), ("45748", date(2025, 4, 1))):
    check(f"date {v}", U.parse_date(v) == d, U.parse_date(v))

tmp = Path(tempfile.mkdtemp())


def run(name, text):
    p = tmp / name
    p.write_text(text, encoding="utf-8")
    return U.understand(p, "code", use_profiles=False)


# 2. broken files go to a person
r = run("bad_journal.csv", "Date,Voucher No,Account,Debit,Credit\n01/04/2025,V1,Rent,1000,\n01/04/2025,V1,Cash,,900\n02/04/2025,V2,Cash,500,\n02/04/2025,V2,Sales,,500\n")
t = r["tables"][0]
check("unbalanced voucher is caught", any("not equal" in i for i in t["issues"]) and t["status"] != "ok", t["issues"])
r = run("bad_tb.csv", "Particulars,Debit,Credit\nCash,1000,\nCapital,,900\n")
t = r["tables"][0]
check("trial balance that does not agree is caught", t["kind"] == "trial_balance" and any("does not agree" in i for i in t["issues"]), t["issues"])
r = run("bad_bank.csv", "Date,Narration,Withdrawal Amt.,Deposit Amt.,Closing Balance\n01/04/25,Opening,,1000,1000\n02/04/25,Rent,300,,600\n")
t = r["tables"][0]
check("bank running balance that does not add up is caught", t["kind"] == "bank_statement" and t["issues"], t["issues"])
grid = [["Ledger Report"], [], ["Account : Rent"], ["Date", "Particulars", "Debit", "Credit", "Balance"],
        ["", "Opening Balance", "", "", "0.00 Dr"], ["01-04-2025", "Cash", "1000", "", "1,000.00 Dr"], ["", "Closing Balance", "", "", "1,500.00 Dr"],
        [], ["Account : Cash"], ["Date", "Particulars", "Debit", "Credit", "Balance"], ["", "Opening Balance", "1000", "", "1,000.00 Dr"],
        ["01-04-2025", "Rent", "", "1000", "0.00 Dr"], ["", "Closing Balance", "", "", "0.00 Dr"]]
pd.DataFrame([r + [""] * (5 - len(r)) for r in grid]).to_csv(tmp / "bad_ledger.csv", index=False, header=False)
t = U.understand(tmp / "bad_ledger.csv", "code", use_profiles=False)["tables"][0]
check("ledger whose closing balance is wrong is caught", t["kind"] == "ledger" and any("closing balance" in i for i in t["issues"]), t["issues"])

# 3. cancelled rows
p = tmp / "gl.json"
p.write_text(json.dumps({"data": [
    {"posting_date": "2025-04-01", "voucher_no": "A", "account": "Rent", "debit": 100, "credit": 0, "is_cancelled": 0},
    {"posting_date": "2025-04-01", "voucher_no": "A", "account": "Cash", "debit": 0, "credit": 100, "is_cancelled": 0},
    {"posting_date": "2025-04-02", "voucher_no": "B", "account": "Rent", "debit": 999, "credit": 0, "is_cancelled": 1},
    {"posting_date": "2025-04-02", "voucher_no": "B", "account": "Cash", "debit": 0, "credit": 999, "is_cancelled": 1}]}))
t = U.understand(p, "code", use_profiles=False)["tables"][0]
check("cancelled entries are left out", t["balances"].get("Rent") == 100, t.get("balances"))
r = U.understand(tmp / "bad_journal.csv", "team", use_profiles=False)
check("team marks the unbalanced file 'to human'", r["tables"][0]["status"] == "to human", r["tables"][0]["status"])

# 4. benchmark formats by code alone
key = json.loads((U.TESTS / "answer_key.json").read_text(encoding="utf-8"))
for name in key:
    res = U.understand(U.TESTS / name, "code", use_profiles=False)
    sc = U.score(name, res, key)
    expect = name not in ("05_busy_ledger.xlsx", "11_hindi_journal.csv")      # these two need the AI step
    check(f"code alone: {name} {'fully right' if expect else 'sent on (needs AI)'}",
          sc["fully_right"] == expect and res["ai_calls"] == 0, sc.get("issues", ""))

print("ALL PASS" if ok else "SOME FAILED")
sys.exit(0 if ok else 1)
