"""
test_workspace.py - regression tests for the Finance Workspace (router checks, Builder safety, sandbox, Excel checks, built-in cards).
No AI calls: everything here is code. Run:  .venv-rag/Scripts/python scripts/test_workspace.py
Each test that comes from a real bug says so.
"""

import re
import subprocess
import sys
import tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent

sys.path.insert(0, str(Path(__file__).resolve().parent))
import automations as AU        # noqa: E402
import workspace_agent as W     # noqa: E402
W.OCR = lambda png: ""           # tests never read scanned pages over the internet; the scan test below fakes the reader

RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok)))
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail and not ok else ""))


def wb(path, cells):
    from openpyxl import Workbook
    b = Workbook()
    for k, v in cells.items():
        b.active[k] = v
    b.save(path)
    return path


GOOD = '''META = {"id": "x", "title": "T", "category": "Other", "summary": "s", "inputs": [{"name": "a", "label": "A", "type": "number", "default": 2}]}
from openpyxl import Workbook
def run(inputs, outdir):
    a = float(inputs.get("a", 2))
    b = Workbook(); ws = b.active; ws["A1"] = a; ws["B1"] = "=A1*10"; ws["C1"] = '=IF(B1=A1*10,"OK","CHECK")'; b.save(outdir / "x.xlsx")
    return {"summary": "ok", "files": ["x.xlsx"], "checks": [{"check": "c", "pass": True, "detail": ""}], "numbers": {"ten_a": a * 10}, "assumptions": []}
def tests():
    return [("t1", True, ""), ("t2", True, ""), ("t3", True, "")]
'''

# ---- 1. numbers in Indian format ------------------------------------------------------------------------------------
check("inr: 12,34,567.50", AU.inr(1234567.5) == "12,34,567.50")
check("inr: 6,42,605.63 (17 Dec: summaries showed 642,605.63)", AU.inr(642605.63) == "6,42,605.63")
check("inr: small and negative", AU.inr(-999.5) == "-999.50" and AU.inr(100000, 0) == "1,00,000")

# ---- 2. router: code checks the AI's inputs ---------------------------------------------------------------------------
meta = AU.registry()["derivatives"]
got, prob = W.clean_inputs(meta, {"spot": "₹4,20", "strike": "400", "option_type": "Call", "volatility": "30%", "made_up": 5, "years": "soon"})
check("router: numbers cleaned (₹, commas, %)", got.get("spot") == 420 and got.get("volatility") == 30)
check("router: choice matched case-insensitively", got.get("option_type") == "call")
check("router: unknown input names dropped", "made_up" not in got)
check("router: unreadable value reported, not guessed", "years" not in got and any("soon" in p for p in prob))
check("router: lakh / crore understood", W.to_number("5 lakh") == 500000 and W.to_number("2.5 crore") == 25000000)
got, prob = W.clean_inputs(meta, {"instrument": "swap"})
check("router: a choice outside the list is refused", "instrument" not in got and prob)
r = W.keyword_route("price an option with black scholes greeks", AU.registry())
DER = AU.registry()["derivatives"]
kept, dropped = W.ground_inputs(DER, {"spot": 100.0, "strike": 95.0, "years": 1.0, "volatility": 20.0, "rate": 0.0, "contracts": 1.0,
                                      "notional": 100000.0, "option_type": "call"}, "delta and gamma for a call with S=100, K=95, T=1 year, sigma 20%")
check("guard: invented figures dropped (17 Dec local-model test: rate 0, 1 contract, notional 1 lakh made up)",
      {"rate", "notional"} <= set(dropped) and kept.get("spot") == 100 and kept.get("option_type") == "call", (kept, dropped))
kept, dropped = W.ground_inputs(DER, {"spot": 200.0, "strike": 210.0, "years": 0.2466, "notional": 500000.0},
                                "Spot is 200, strike is 5% above spot, 90 days to expiry, USD 5 lakh")
check("guard: worked-out figures kept (5% above 200 = 210, 90 days, 5 lakh)", not dropped, dropped)
kept, dropped = W.ground_inputs(DER, {"rate": 0.0}, "the risk-free rate is zero here")
check("guard: a zero the user said is kept", not dropped, dropped)
kept, dropped = W.ground_inputs(AU.registry()["dcf_valuation"], {"revenue": 25000000000.0, "net_debt": -3000000000.0},
                                "revenue of 2,500 crore and net cash of 300 crore")
check("guard: full rupees in a crore box are converted back (17 Dec: 2,500 crore came back as 25,00,00,00,000)",
      kept.get("revenue") == 2500 and kept.get("net_debt") == -300 and not dropped, (kept, dropped))
kept, dropped = W.ground_inputs(AU.registry()["financial_statements"], {"source": "books.xlsx"}, "Generate the Schedule III balance sheet")
check("guard: a made-up file name is dropped (17 Dec fine-tuned exam: 'books.xlsx')", "source" in dropped, (kept, dropped))
kept, dropped = W.ground_inputs(AU.registry()["dcf_valuation"], {"company": "Pharma Ltd", "ticker": "INFY.NS"}, "pharma client, ticker INFY.NS")
check("guard: a made-up company name is dropped, a typed ticker kept", "company" in dropped and kept.get("ticker") == "INFY.NS", (kept, dropped))
check("router fallback (no AI): loose words go to chat, not a guessed card (23 Dec rule)", r["action"] == "chat")
r = W.keyword_route("price an option in the Options and forwards card", AU.registry())
check("router fallback (no AI): a card named by its title still runs", r["action"] == "run" and r["card"] == "derivatives")

for text, want in [("run sqlite:///D:/My Books/data 2025/accounts.sqlite please", "sqlite:///D:/My Books/data 2025/accounts.sqlite"),
                   (r"file D:\Books 2025\tally export.xml thanks", r"D:\Books 2025\tally export.xml"),
                   ("sheet https://docs.google.com/spreadsheets/d/abc/edit, ok", "https://docs.google.com/spreadsheets/d/abc/edit")]:
    m = W.LINK.search(text)
    check(f"chat link reader: {want[:30]}… (17 Dec: a path with a space was cut)", m and m.group(1).rstrip(".,)") == want, m and m.group(1))

# ---- 3. Builder: code reads the AI's file before anything runs it ------------------------------------------------------
check("static check: a good file passes", W.static_check(GOOD) == [], W.static_check(GOOD))
for bad, what in [("import os", "import of 'os'"), ("import subprocess", "import of 'subprocess'"), ("import requests", "import of 'requests'"),
                  ("x = open('a.txt')", "open()"), ("eval('1')", "eval()"), ("from pathlib import Path\nPath('a').unlink()", ".unlink"),
                  ("().__class__", ".__class__"), ("from pathlib import Path\nPath.home()", ".home")]:
    probs = W.static_check(GOOD + "\n" + bad + "\n")
    check(f"static check blocks {what}", any(what in p for p in probs), probs)
probs = W.static_check(GOOD.replace('"default": 2', '"default": str(2)'))
check("static check: META with a call is named (17 Dec: feedback said only 'ValueError')", any("str(2)" in p for p in probs), probs)
probs = W.static_check('x = "a" \\ b\n')
check("static check: syntax error shows the line and a hint (17 Dec)", any("The line is" in p and "raw strings" in p for p in probs), probs)
check("static check: missing tests() is caught", any("missing tests" in p for p in W.static_check(GOOD.split("def tests")[0])))

# ---- 4. code extraction from the AI's reply ----------------------------------------------------------------------------
check("extract: normal ```python block", W.extract_code("Here:\n```python\nx = 1\n```\nbye") == "x = 1\n")
check("extract: reply cut off before closing ``` (17 Dec: 'syntax error on line 1')", W.extract_code("```python\nx = 1\ny = 2") == "x = 1\ny = 2\n")
check("extract: cut-off is detected", W.was_cut_off("```python\nx = 1") and not W.was_cut_off("```python\nx\n```"))
check("reviewer JSON with LaTeX backslashes is readable (17 Dec)", (W.parse_json(r'{"verdict": "fix", "problems": ["use \(x\) and \sum"]}') or {}).get("verdict") == "fix")

# ---- 5. Excel checks --------------------------------------------------------------------------------------------------
with tempfile.TemporaryDirectory() as d:
    d = Path(d)
    n, errs, nums = W.excel_recalc(wb(d / "ok.xlsx", {"A1": 5, "B1": "=A1*2", "C1": '=IF(B1=10,"OK","CHECK")'}))
    check("Excel recalc: good workbook has no errors", n == 2 and not errs and 10 in nums, errs)
    n, errs, _ = W.excel_recalc(wb(d / "nested.xlsx", {"A1": 5, "B1": "=ROUND(=A1*2, 2)"}))
    check("Excel recalc: '=ROUND(=...' is caught (17 Dec: looked like a formula, broken in Excel)", errs, errs)
    n, errs, _ = W.excel_recalc(wb(d / "div.xlsx", {"A1": 0, "B1": "=1/A1"}))
    check("Excel recalc: #DIV/0! is caught", errs, errs)
    n, errs, _ = W.excel_recalc(wb(d / "chk.xlsx", {"A1": 5, "B1": '=IF(A1=6,"OK","CHECK")'}))
    check("Excel recalc: a check cell showing CHECK fails the build (17 Dec: swapped columns)", any("CHECK" in e for e in errs), errs)
check("Excel vs Python: matching numbers pass", W.excel_agrees({"emi": 20758.36}, [1, 20758.3552]) == [])
check("Excel vs Python: different numbers are listed (17 Dec: 245501.60 vs 245501.31)", W.excel_agrees({"interest": 245501.60}, [245501.31]) != [])

# ---- 6. the locked sandbox ----------------------------------------------------------------------------------------------
with tempfile.TemporaryDirectory() as d:
    d = Path(d)
    (d / "good.py").write_text(GOOD, encoding="utf-8")
    out, probs = W.sandbox_check(d / "good.py", {"a": 3}, d / "o1")
    check("sandbox: a good card passes every check", not probs and out["result"]["numbers"]["ten_a"] == 30, probs)
    (d / "net.py").write_text(GOOD.replace("a = float", "import socket; socket.create_connection(('example.com', 80)); a = float"), encoding="utf-8")
    out = W.sandbox(d / "net.py", {}, d / "o2", mode="run")
    check("sandbox: no internet inside", out["error"] and "No internet" in out["error"], (out["error"] or "")[-200:])
    (d / "slow.py").write_text(GOOD.replace("a = float", "import time; time.sleep(30); a = float"), encoding="utf-8")
    out = W.sandbox(d / "slow.py", {}, d / "o3", mode="run", timeout=5)
    check("sandbox: time limit stops a slow card", out["error"] and "longer than" in out["error"])
    (d / "rupee.py").write_text(GOOD.replace('"summary": "ok"', '"summary": "₹ 10,00,000"'), encoding="utf-8")
    out = W.sandbox(d / "rupee.py", {}, d / "o4", mode="run")
    check("sandbox: ₹ in the result does not crash it (17 Dec: cp1252 error)", not out["error"] and "₹" in out["result"]["summary"], out["error"])
    (d / "liar.py").write_text(GOOD.replace('"numbers": {"ten_a": a * 10}', '"numbers": {"ten_a": a * 11}'), encoding="utf-8")
    _, probs = W.sandbox_check(d / "liar.py", {"a": 3}, d / "o5")
    check("sandbox: Python answer different from the Excel is caught", any("same answers" in p for p in probs), probs)

# ---- 7. built-in cards: own textbook tests, and their Excel recalculates to the same answers -----------------------------
INV = Path(__file__).resolve().parents[1] / "data" / "synthetic" / "sri_lakshmi_electricals" / "invoices"
check("a folder of invoice PDFs goes to the invoice card (17 Dec: the folder could not be attached)",
      W.default_file_card(INV / "digital", AU.registry()) == "invoice_register" and W.default_file_card(INV / "photo", AU.registry()) == "invoice_register")
with tempfile.TemporaryDirectory() as d:
    AU.load_trusted("invoice_register").write_excel([], [{"file": "x.jpg", "how": "OCR", "why": "not found"}], "", Path(d) / "e.xlsx")
    check("invoices: nothing readable gives a clean workbook (17 Dec: empty ranges showed #NULL!)", W.excel_recalc(Path(d) / "e.xlsx")[1] == [])
with tempfile.TemporaryDirectory() as d:
    r = AU.load_trusted("financial_statements").run({"source": str(INV / "digital")}, Path(d))
    check("statements card given a folder of invoices reads them instead of crashing (17 Dec: 'entry not balanced')",
          r["files"] == ["invoice_register.xlsx"] and "not books" in r["summary"], r["summary"][:120])
with tempfile.TemporaryDirectory() as d:
    r = AU.load_trusted("invoice_register").run({"source": str(INV / "digital")}, Path(d))
    from openpyxl import load_workbook
    names = load_workbook(Path(d) / "invoice_register.xlsx").sheetnames
    check("invoices go all the way to the balance sheet (17 Dec: the Excel stopped at the journal)",
          all(x in names for x in ("Journal", "Ledgers", "Trial balance", "P&L", "Balance sheet"))
          and any(c["check"].startswith("Trial balance agrees") and c["pass"] for c in r["checks"]), names)
# ---- 7b. 17 Dec (user): "first see the business: sole proprietor, partnership, LLP or company - then journal to Schedule III" -------
IR = AU.load_trusted("invoice_register")
check("a choice keeps the list's spelling (17 Dec: 'partnership firm' in small letters was not recognised)",
      W.clean_inputs(AU.registry()["invoice_register"], {"business_type": "partnership firm"})[0] == {"business_type": "Partnership firm"}
      and W.clean_inputs(AU.registry()["invoice_register"], {"business_type": "company"})[0] == {"business_type": "Company"})
check("no business type: the invoice card's own code asks with options A-D",
      any("A) Sole proprietor" in q and "D) Company" in q for q, _ in W.card_questions("invoice_register", {})))
check("no business type: the run says Schedule III is not made yet, and the type check fails",
      not next(c for c in r["checks"] if c["check"].startswith("Type of business"))["pass"] and "Schedule III" not in names, names)
check("'B' after the A-D question means Partnership firm (code maps the letter, not the AI)",
      W.letter_answer(AU.registry()["invoice_register"], [{"role": "assistant", "text": W.card_questions("invoice_register", {})[0][0]}], "B")
      == {"business_type": "Partnership firm"})
check("partnership without partners: asks names, ratio and capital",
      any("partners" in q.lower() for q, _ in W.card_questions("invoice_register", {"business_type": "Partnership firm"})))
check("partners' shares 70 + 40: 'are you sure?'",
      any(k == "sure" for _, k in W.card_questions("invoice_register", {"business_type": "Partnership firm", "partners": "A 70 100; B 40 100"})))
check("'yes' after 'are you sure?' is accepted and not asked again",
      not W.card_questions("invoice_register", {"business_type": "Partnership firm", "partners": "A 70 100; B 40 100"},
                           [{"role": "assistant", "text": "The shares add up to 110%. Are you sure?"}], "yes, that is right"))
check("company with owner's drawings: 'are you sure this is a company?'",
      any("company" in q.lower() and k == "sure" for q, k in W.card_questions("invoice_register", {"business_type": "Company", "share_capital": 100, "drawings": 50})))
check("partners typed as '12 lakh' are read as ₹12,00,000", IR.parse_partners("Ravi 60% 12 lakh; Sita 40% 8 lakh") == [("Ravi", 60.0, 1.2e6), ("Sita", 40.0, 8e5)])
check("ground guard keeps '1200000' when the user wrote '12 lakh' in a text box",
      W.ground_inputs({"inputs": [{"name": "partners", "type": "text"}]}, {"partners": "Ravi 60 1200000"}, "partners Ravi 60% capital 12 lakh")[1] == {})
BASE = dict(source=str(INV / "digital"), opening_stock=1777163.85, closing_stock=280928.23, drawings=7137.50, opening_capital=2000000)
TYPES_IN = {"Sole proprietor": {}, "Partnership firm": {"partners": "Ravi 60 1200000; Sita 40 800000", "interest_on_capital": 6},
            "LLP": {"partners": "Ravi 50 10 lakh; Sita 50 10 lakh"}, "Company": {"share_capital": 2000000, "drawings": 0}}
for kind, extra in TYPES_IN.items():
    with tempfile.TemporaryDirectory() as d:
        r = IR.run({**BASE, "business_type": kind, **extra}, Path(d))
        n, errs, nums = W.excel_recalc(Path(d) / "invoice_register.xlsx")
        names = load_workbook(Path(d) / "invoice_register.xlsx").sheetnames
        want = {"Schedule III"} | ({"Partners"} if kind in ("Partnership firm", "LLP") else set())
        check(f"{kind}: Schedule III (+ partners' accounts) with formulas; Balance Sheet agrees; Excel = Python",
              want <= set(names) and not errs and not W.excel_agrees(r["numbers"], nums) and all(c["pass"] for c in r["checks"]),
              (names[-3:], errs[:3], W.excel_agrees(r["numbers"], nums)[:3]))
sole = 730938.06                                  # profit before tax from the 126 invoices with the stock boxes
check("sole proprietor: no income tax in the accounts", r is not None and IR.schedule3_numbers(sole, {"business_type_name": "Sole proprietor"})["tax"] == 0)
check("partnership: interest on capital 6% of ₹20 lakh = ₹1,20,000 is deducted before firm tax 31.2%",
      IR.schedule3_numbers(sole, {"business_type_name": "Partnership firm", "interest_on_capital": 6,
                                  "partners_list": [("R", 60, 1.2e6), ("S", 40, 8e5)]})["tax"] == round((sole - 120000) * 0.312, 2))
check("company: 25.17% (section 115BAA)", IR.schedule3_numbers(sole, {"business_type_name": "Company"})["tax"] == round(sole * 0.2517, 2))

with tempfile.TemporaryDirectory() as d:
    r = AU.load_trusted("derivatives").run({}, Path(d))
    x = next(f for f in r["files"] if f.endswith(".xlsx"))
    v = W.sheet_view(Path(d) / x)
    cells = [c for sh in v["sheets"] for row in sh["rows"] for c in row if isinstance(c, list) and c[1]]
    check("workspace Excel view: formulas shown with Excel's calculated values (17 Dec: user wants to see the workbook in the workspace)",
          cells and all(c[0] is not None for c in cells), len(cells))
# 17 Dec regression: right after a server restart, two workbook views were built at the same moment, the 'formulas' library
# was imported half-way ("circular import") and the ICAI workbooks showed BLANK formula cells. A fresh process builds 5 views at once.
PAR = r"""
import sys, shutil, tempfile, threading; from pathlib import Path
sys.path.insert(0, 'scripts'); import workspace_agent as W, final_accounts_general as G
d = Path(tempfile.mkdtemp()); out = []
fs = sorted(Path('ICAI_test_files_to_attach').glob('*.xlsx'))
for f in fs: G.run_file(f, d, name=f.stem + '.xlsx')
def go(x):
    v = W.sheet_view(d / (x.stem + '.xlsx'))
    cells = [c for sh in v['sheets'] for row in sh['rows'] for c in row if isinstance(c, list) and c[1]]
    out.append(sum(c[0] is not None for c in cells) / max(len(cells), 1))
ts = [threading.Thread(target=go, args=(f,)) for f in fs]; [t.start() for t in ts]; [t.join() for t in ts]
print('RATIOS', min(out) if len(out) == len(fs) else 0)
shutil.rmtree(d, ignore_errors=True)
"""
_r = subprocess.run([sys.executable, "-c", PAR], capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=str(ROOT))
_ratio = float((re.findall(r"RATIOS ([0-9.]+)", _r.stdout) or ["0"])[0])
check("5 workbook views built at the same moment in a fresh process: formula cells have values (no half-loaded library)",
      _ratio > 0.9, (_ratio, _r.stderr[-300:]))
# 17 Dec 2026: REAL raw books (FreeCAD Project Association 2025: monthly payment + balance reports, last year's statement, VAT workbook).
# Answer = its filed accounts (data/real_books/freecad_fpa/answer_2025.json, never given to the workspace).
_fpa = ROOT / "data" / "real_books" / "freecad_fpa" / "upload_2025"
if _fpa.exists():
    import json as _json
    import real_eval as _RE
    _fs = AU.load_trusted("financial_statements")
    check("raw books folder: questions about what the documents cannot tell (fees, exchange, missing assets)", len(_fs.ask({"source": str(_fpa)})) >= 3)
    with tempfile.TemporaryDirectory() as d:
        _r = _fs.run({"source": str(_fpa)}, Path(d))
        _x = Path(d) / _r["files"][0]
        _n, _errs, _nums = W.excel_recalc(_x)
        check("raw books (real, FreeCAD 2025): 12 payment reports read, each adds up to its own total; Balance Sheet agrees; no Excel errors",
              _r["checks"][0]["pass"] and _r["checks"][-1]["pass"] and not _errs and "149 payments" in _r["checks"][0]["detail"], (_r["checks"], _errs[:3]))
        _res = {x["line"]: x for x in _RE.compare(_x, _json.loads((_fpa.parent / "answer_2025.json").read_text(encoding="utf-8")))}
        check("raw books vs filed accounts: remuneration, equipment, stock, investments, cash exact; total payments within 1%",
              all(_res[k]["match"] for k in ("Remuneration (Remunerations)", "Equipment (Machines, installations et outillage)", "Stock",
                                             "Short-term investments (Placements de tresorerie)", "Cash and bank (Fonds de roulement)"))
              and abs(_res["Total payments"]["pct"]) <= 1, {k: (v["ours"], v["official"]) for k, v in _res.items() if not v["match"]})
    import raw_books as _RB
    check("amounts: '2 016,51 €', '1.011,94', '1915.7542' read right; a page-break copy '€1 044 00' is not an amount",
          _RB.money("2 016,51 €") == 2016.51 and _RB.money("1.011,94") == 1011.94 and _RB.money("1915.7542") == 1915.7542 and not _RB.is_amount("€1 044 00"))
check("a books file still goes to the statements card", W.default_file_card(Path("books.xlsx"), AU.registry()) == "financial_statements")
check("a BRS screenshot file goes to the BRS card (underscore in name)", W.default_file_card(Path("Screenshot_BRS.pdf"), AU.registry()) == "bank_reconciliation" and W.default_file_card(Path("hdfc-pass-book.pdf"), AU.registry()) == "bank_reconciliation")

for cid in AU.registry():
    if not AU.registry()[cid]["trusted"]:
        continue
    mod = AU.load_trusted(cid)
    t = mod.tests()
    check(f"card {cid}: its {len(t)} textbook tests pass", all(x[1] for x in t), [x for x in t if not x[1]])
    if cid == "financial_statements":
        continue                                            # its 15-sheet workbook is verified by final_accounts_excel.py --verify
    for inp in ({}, {"instrument": "forward"}) if cid == "derivatives" else \
            ({"business_type": "Partnership firm", "partners": "Ravi 60 1200000; Sita 40 800000", "interest_on_capital": 6},) if cid == "invoice_register" else ({},):
        with tempfile.TemporaryDirectory() as d:
            r = mod.run(inp, Path(d))
            for f in [f for f in r["files"] if f.endswith(".xlsx")]:
                n, errs, nums = W.excel_recalc(Path(d) / f)
                check(f"card {cid} {inp or ''}: Excel has formulas, no errors, same answers as Python",
                      n > 0 and not errs and not W.excel_agrees(r["numbers"], nums), (n, errs, W.excel_agrees(r["numbers"], nums)))
            check(f"card {cid} {inp or ''}: all its checks pass", all(c["pass"] for c in r["checks"]))

fs = AU.load_trusted("financial_statements")
db = Path(__file__).resolve().parents[1] / "data" / "synthetic" / "sri_lakshmi_electricals" / "connector_tests" / "09_accounts.sqlite"
with tempfile.TemporaryDirectory() as d:
    r = fs.run({"source": str(db)}, Path(d))
    ob = next((c for c in r["checks"] if c["check"] == "Opening balances present"), None)
    check("statements from a journal-only database warn that opening balances are missing (17 Dec: draft GP ₹26 lakh vs real ₹11 lakh)",
          ob is not None and not ob["pass"] and "⚠" in r["summary"], ob)

# ---- 8. 17 Dec (user): "test on data we did not make, with the answer known" - real ICAI questions, ICAI's own answers -------------
import icai_eval as IE                                                   # noqa: E402
FSC = AU.load_trusted("financial_statements")
for cid, case in IE.cases().items():
    with tempfile.TemporaryDirectory() as d:
        IE.make_upload(case, Path(d) / "books.xlsx")
        r = FSC.run({"source": str(Path(d) / "books.xlsx")}, Path(d))
        xl = Path(d) / "final_accounts.xlsx"
        n, errs, nums = W.excel_recalc(xl)
        rows = IE.compare(case, IE.workbook_numbers(xl))
        head = [x for x in rows if x["kind"] == "headline"]
        check(f"ICAI {cid}: the workspace card gets ICAI's headline figures ({sum(x['found'] for x in head)}/{len(head)}); Excel has no errors; Excel = Python",
              head and all(x["found"] for x in head) and not errs and not W.excel_agrees(r["numbers"], nums),
              ([x["item"] for x in head if not x["found"]], errs[:3], W.excel_agrees(r["numbers"], nums)[:3]))
check("ICAI hotel: the code asks whether room rent is main-business revenue (names cannot tell)",
      any("main business" in q for q in __import__("final_accounts_general").model_from(
          {"business": {"type": "Company"}, "trial_balance": [{"account": "Rent of Rooms", "debit": 0, "credit": 100}, {"account": "Cash", "debit": 100, "credit": 0}]}).questions))
FG = __import__("final_accounts_general")
check("names: 'Motor Car Expenses' is an expense, 'Bank Loan' a loan, 'Profit on sale of machinery' income (17 Dec ICAI test)",
      (FG.classify("Motor Car Expenses", 1, 0), FG.classify("Bank Loan (at 12%)", 0, 1), FG.classify("Profit on sale of machinery", 0, 1),
       FG.classify("Miscellaneous Receipts", 0, 1), FG.classify("Freight on purchases", 1, 0))
      == ("Other expenses", "Long-term borrowings", "Other income", "Other income", "Direct expenses"))
with tempfile.TemporaryDirectory() as d:                                 # 17 Dec (user): attached the FOLDER of ICAI files -> crash
    src = Path(d) / "in" / "ICAI_test_files_to_attach"
    src.mkdir(parents=True)
    for cid in ("03_partnership_weak_able_lazy", "05_company_international_hotels"):
        IE.make_upload(IE.cases()[cid], src / f"{cid}.xlsx")
    r = FSC.run({"source": str(Path(d) / "in")}, Path(d))
    check("a folder of books files: one set of final accounts per file, all checks OK (17 Dec: 'DataFrame has no attribute account')",
          len(r["files"]) == 2 and all(c["pass"] for c in r["checks"]), (r["files"], [c for c in r["checks"] if not c["pass"]]))
    (Path(d) / "junk.xlsx").write_bytes(b"not a workbook")
    r = FSC.run({"source": str(Path(d) / "junk.xlsx")}, Path(d))
    check("a file that is not books: a plain message, not a crash", not r["files"] and not r["checks"][0]["pass"], r["summary"][:80])
check("no type in the file: the model asks A-D", any("A) Sole proprietor" in q for q in FG.model_from({"business": {}, "trial_balance": []}).questions))

# 18 Dec 2026: fixes from the UNSEEN-data test (data the AI cannot have memorised; answers kept aside).
check("treatments (CA Sep 2026, Gama / Karan): calls in arrear, inventory of loose tools, interest accrued on loans, related-party loan, "
      "interest on capital / drawings",
      (FG.classify("Calls in Arrear", 15, 0), FG.classify("Inventory of Loose Tools", 50, 0), FG.classify("Inventory of Finished Goods", 1, 0),
       FG.classify("Interest accrued but not due on loans", 0, 110), FG.classify("Loans and advances from related parties", 0, 600),
       FG.classify("Interest on capital", 1, 0), FG.classify("Interest on drawings", 0, 1), FG.classify("Interest accrued on investments", 1, 0))
      == ("Share capital", "Inventories", "Inventories", "Other current liabilities", "Short-term borrowings", "Finance costs", "Other income",
          "Other current assets"))
import incomplete_records as IRC
ir = IRC.convert([{"account": "Cash in Hand", "opening": 300, "closing": 500}, {"account": "Cash at Bank", "opening": 12000, "closing": 17000},
                  {"account": "Sundry Debtors", "opening": 17500, "closing": 25000}, {"account": "Sundry Creditors", "opening": 34100, "closing": 37500},
                  {"account": "Inventories", "opening": 25000, "closing": 18700}, {"account": "Furniture", "opening": 20000, "closing": None}],
                 [{"item": "Salaries Paid", "amount": 35000}, {"item": "Cash Receipt from Debtors", "amount": 312500},
                  {"item": "Payment to creditors through bank and trade expenses in cash", "amount": 200000},
                  {"item": "Cash deposit into bank-business", "amount": 187500}, {"item": "Payment into bank-Additional Capital", "amount": 2500},
                  {"item": "Payment from bank account-Personal use", "amount": 32500}, {"item": "Cash Payment - Personal use", "amount": 9100},
                  {"item": "General Expenses Paid", "amount": 33200}])
tbv = {r["account"]: r["debit"] - r["credit"] for r in ir["trial_balance"]}
check("incomplete records (CA Sep 2026, Monu Singh): opening capital 40,700, credit sales 3,20,000, purchases 1,55,900, cash/bank split, TB agrees",
      (tbv.get("Capital"), tbv.get("Credit sales"), tbv.get("Credit purchases"), tbv.get("Trade expenses"), round(sum(tbv.values()), 2), ir["questions"])
      == (-40700, -320000, 155900, 47500, 0, []), (tbv, ir["questions"]))
with tempfile.TemporaryDirectory() as d:          # 21 Dec 2026: ICAI Ill. 10 (Mr. Anup) - bills, contra, provision, p.m. items, bank plug
    IE.make_upload(IE.cases()["06_incomplete_records_anup"], Path(d) / "anup.xlsx")
    m, xl = FG.run_file(Path(d) / "anup.xlsx", d, name="anup_out.xlsx")
    W.excel_recalc(xl)
    nums = [t[0] for t in IE.workbook_numbers(xl)]
    want = {"GP": 588650, "NP": 257700, "BS total": 777300, "closing capital": 513100, "credit sales": 959750,
            "credit purchases": 454100, "cash from debtors": 897150, "building": 372000, "opening capital": 238200}
    miss = [k for k, v in want.items() if not any(abs(x - v) <= 1 for x in nums)]
    check("incomplete records (ICAI Ill. 10, Mr. Anup): GP 5,88,650, NP 2,57,700, BS 7,77,300, capital 5,13,100 and the workings "
          "(credit sales, purchases, debtors' cash, building)", not miss, miss)
UP = ROOT / "data" / "unseen_test_pack" / "ca_sep2026"
if (UP / "cases").exists():
    IE.PACK = UP
    with tempfile.TemporaryDirectory() as d:
        for cid, case in IE.cases().items():
            IE.make_upload(case, Path(d) / f"{cid}.xlsx")
            m, xl = FG.run_file(Path(d) / f"{cid}.xlsx", d, name=f"{cid}_out.xlsx")
            n, errs, nums = W.excel_recalc(xl)
            head = [x for x in IE.compare(case, IE.workbook_numbers(xl)) if x["kind"] == "headline"]
            check(f"UNSEEN {cid}: ICAI's headline figures ({sum(x['found'] for x in head)}/{len(head)}); Excel has no errors",
                  head and all(x["found"] for x in head) and not errs, ([x["item"] for x in head if not x["found"]], errs[:3]))
    with tempfile.TemporaryDirectory() as d:     # 18 Dec (user): a folder of books workbooks was taken for raw bank documents
        IE.make_upload(IE.cases()["unseen_01_sole_monu_singh"], Path(d) / "monu.xlsx")
        IE.make_upload(IE.cases()["unseen_02_sole_karan_kumar"], Path(d) / "karan.xlsx")
        import raw_books as RBK
        r = FSC.run({"source": d}, Path(d))
        check("a folder of books workbooks is NOT read as raw bank documents (18 Dec: it asked for 'last year's balance sheet' and platform fees)",
              not RBK.is_raw_books(d) and len(r["files"]) == 2 and all(c["pass"] for c in r["checks"]) and "platform" not in r["summary"].lower(),
              (r["files"], r["summary"][:120]))
    with tempfile.TemporaryDirectory() as d:     # 18 Dec (user): the chat asked the business type although both files state it
        IE.make_upload(IE.cases()["unseen_01_sole_monu_singh"], Path(d) / "monu.xlsx")
        IE.make_upload(IE.cases()["unseen_02_sole_karan_kumar"], Path(d) / "karan.xlsx")
        real_ask = W.ask
        W.ask = lambda *a, **k: ('{"reply": "Could you please let me know the business type?", "inputs": {}, '
                                 '"questions": ["What is the type of business (Sole proprietor, Partnership firm, LLP, Company)?"], "run": false}', "fake")
        try:
            r = W.intake("financial_statements", [], "Use this file", {}, attachment=d)
        finally:
            W.ask = real_ask
        check("the chat does not re-ask what the attached books state (business type read by code, AI question dropped)",
              r["inputs"].get("business_type") == "Sole proprietor" and not r["questions"] and "?" not in r["reply"], (r["reply"], r["questions"]))
# 18 Dec 2026 (user pasted the MapLibre Open Collective link): a one-sided cash book was read as a journal -> "entry not balanced"
import cash_ledger as CLD
for slug, rec, pay, close in (("01_MapLibre_2025_REAL/maplibre_transactions_2025.csv", 303693.31, 256985.69, 742583.61),
                              ("02_Babel_2025_REAL/babel_transactions_2025.csv", 262866.19, 170519.21, 144934.35)):
    f = ROOT / "data" / "real_world_test_packs" / slug.replace("/", "/attach_files/")
    if f.exists():
        with tempfile.TemporaryDirectory() as d:
            r = FSC.run({"source": str(f)}, Path(d))
            nb = r.get("numbers", {})
            n, errs, _ = W.excel_recalc(Path(d) / r["files"][0]) if r.get("files") else (0, ["no file"], [])
            check(f"REAL cash book {slug.split('/')[0]}: read as a cash book, receipts / payments / closing = official ledger, Excel has no errors",
                  (nb.get("total_receipts"), nb.get("total_payments"), nb.get("closing_balance")) == (rec, pay, close) and not errs
                  and all(c["pass"] for c in r["checks"]) and r.get("relevant_inputs") == [], (nb, errs[:2]))
jr = __import__("pandas").DataFrame({"date": ["2025-04-01"] * 4, "account": ["Cash", "Sales", "Rent", "Cash"], "debit": ["100", "", "40", ""],
                                     "credit": ["", "100", "", "40"]})
check("a real journal (many accounts, debit = credit) is NOT taken for a cash book", not CLD.is_cash_ledger(jr))
page = (ROOT / "scripts" / "workspace_page.html").read_text(encoding="utf-8")
check("the file box names what is really used: a pasted link replaces the old folder's name (18 Dec screenshot)",
      "function srcLabel" in page and "srcLabel(T, i.name, v)" in page and "delete T.labels[name]" in page)
# 18 Dec 2026 - Godavari Hardware run 1 (the user's folder of bills + bank statement + last year's BS + petty cash + owner's note):
# 27/45 bills right, 0 headline figures. Root causes and their guards:
INVR = AU.load_trusted("invoice_register")
check("photo OCR slip in our GSTIN ('W1ZI' read 'W1Z1', '36' read 'S6') still recognised as ours; another firm's GSTIN is not",
      INVR.has_gstin("Party GSTIN: S6HUXPV7661W12) State Code: 36", "36HUXPV7661W1ZI") and INVR.has_gstin("GSTIN 36HUXPV7661W1Z1", "36HUXPV7661W1ZI")
      and not INVR.has_gstin("GSTIN: 36KBAFB4991Z1Z1", "36HUXPV7661W1ZI"))
ours = ("36HUXPV7661W1ZI", "Godavari Hardware & Paints")
check("side of a bill by WHERE our name sits: letterhead = our sale; after 'M/s' / 'Billed To' = our purchase; absent = unknown (never a sale)",
      INVR.our_side(["Godavari Hardware & Paints", "Shop No. 14", "INVOICE", "Billed To", "Vijaya Constructions"], *ours) == "seller"
      and INVR.our_side(["Balaji Paint Distributors", "GSTIN: 36KBAFB4991Z1Z1", "GST BILL", "Ms Godavar1 Hardware & Paints, Shop No. 4"], *ours) == "buyer"
      and INVR.our_side(["Airwave Broadband", "Billed To Invoice # AB/925", "Godavari Hardware & Paints Invoice Date 28/06/2025"], *ours) == "buyer"
      and INVR.our_side(["Sentinel General Insurance", "Policy schedule", "Premium 14,000.00"], *ours) is None)
check("copy labels are not role headings: '(Original for Recipient)' on our letterhead GSTIN line and 'Supplier State' in the customer block "
      "still mean OUR sale (18 Dec: 7 Godavari sales had flipped to purchases)",
      INVR.our_side(["Godavari Hardware & Paints INVOICE", "Shop No. 14, Ramnagar Main Road, Hyderabad",
                     "GSTIN 36HUXPV7661W1ZI Tax Invoice (Original for Recipient)", "Billed To Invoice # GHP/25-26/005",
                     "Coastal Homes Invoice Date 10/06/2025", "GSTIN: 37AVUFQ568401ZR Supplier State Telangana (36)"], *ours) == "seller")
check("total in words read as a second reading of the total (OCR smudged a digit of 2,80,359)",
      INVR.words_amount("Rupees Two Lakh Eighty Thousand Three Hundred Fifty Nine Only") == 280359
      and INVR.words_amount("Rupees One Thousand Three Hundred Five Only") == 1305 and INVR.words_amount("Rupees Tw0 Lakh Only") is None)
from decimal import Decimal as _D
_x = INVR._combine([("Rupees Two Lakh Eighty Thousand Three Hundred Fifty Nine Only",
                     {"taxable_value": _D("237592.77"), "cgst": _D("21383.35"), "sgst": _D("21389.35"), "igst": None, "total": _D("200350.00")}),
                    ("", {"taxable_value": _D("237592.77"), "cgst": _D("21383.35"), "sgst": _D("21383.35"), "igst": None, "total": None})])
check("OCR versions combined: a set of figures that adds up wins (taxable 2,37,592.77 + 2 x 21,383.35 = 2,80,359 in words)",
      _x is not None and _x["total"] == 280359 and _x["sgst"] == _D("21383.35"), _x)
_y = INVR._from_item_line("PVC Pipe | 1106.28 | 9957 | 9957 |\nState: Telangana (Code 36)\nState: Telangana (Code 36)", _D("1305"))
check("credit note with unreadable tax lines: taxable 1,106.28 at 18% = 1,305; CGST and SGST each rounded (99.57 + 99.57)",
      _y is not None and _y["taxable_value"] == _D("1106.28") and _y["cgst"] == _D("99.57") and _y["sgst"] == _D("99.57"), _y)
import books_from_documents as BDOC
_bs = BDOC.read_balance_sheet("Balance Sheet as at 31st March 2025\nLiabilities Rs. Assets Rs.\n"
                              "Capital account (B. Ramesh Babu) 11,13,000.00 | Furniture and fittings (WDV) 1,35,000.00\n"
                              "Sundry creditors: Balaji Paint Distributors 72,600.00 | Stock in trade (at cost) 2,68,450.00\n"
                              "Cash in hand 18,500.00\nTotal 11,85,600.00 | Total 4,21,950.00\nSchedule: Stock in trade\nPaint 12 4,200.00 50,400.00")
check("last year's balance sheet: two-column lines split into liability | asset; one-item line placed by meaning; schedule not read",
      [(i["side"], i["amount"]) for i in _bs[0]] == [("L", 1113000.0), ("A", 135000.0), ("L", 72600.0), ("A", 268450.0), ("A", 18500.0)]
      and BDOC.bs_account("Sundry creditors: Balaji Paint Distributors", "L") == ("party", "Balaji Paint Distributors")
      and BDOC.bs_account("Cash at bank (Krishna Valley Bank CA)", "A")[0] == "Bank", _bs)
_bk = BDOC.read_bank("Statement of account\n01-04-2025\nOPENING BALANCE\n5,25,000.00\n02-04-2025\nCHQ WDL-SELF (PETTY CASH)\n4,000.00\n5,21,000.00\n"
                     "16-04-2025\nNEFT CR-VIJAYA CONSTRUCTIONS\n64,800.00\n5,85,800.00\n31-03-2026\nCLOSING BALANCE\n5,85,800.00")
check("bank statement: withdrawal or deposit told by the running balance; the closing line is not a transaction",
      _bk["opening"] == 525000 and [(r["withdrawal"], r["deposit"]) for r in _bk["rows"]] == [(4000, 0), (0, 64800)] and _bk["closing"] == 585800
      and not _bk["unclear"], _bk)
check("a bank narration cut short still names its party; another party sharing one word does not",
      BDOC.in_narration("Balaji Paint Distributors", "NEFT-BALAJI PAINT DISTRIBUT-BPD/587")
      and not BDOC.in_narration("Ramnagar Estates (Landlord)", "CASH DEPOSIT-BRANCH RAMNAGAR"))
check("folder detection: client documents -> documents route; Tally exports / bills only / a cash-book link folder -> their own routes",
      BDOC.is_document_folder(ROOT / "data" / "invoice_case_2026" / "godavari_hardware" / "ATTACH_THIS_FOLDER")
      and not BDOC.is_document_folder(ROOT / "REAL_WORLD_TESTS_to_attach" / "03_Tally_sample_vouchers_INDIA")
      and not BDOC.is_document_folder(ROOT / "data" / "synthetic" / "sri_lakshmi_electricals" / "invoices" / "digital"))
check("the folder's own words answer the business type (owner's note: 'proprietor') - the chat must not ask it",
      INVR.known({"source": str(ROOT / "data" / "invoice_case_2026" / "godavari_hardware" / "ATTACH_THIS_FOLDER")}).get("business_type") == "Sole proprietor"
      and INVR.ask({"source": str(ROOT / "data" / "invoice_case_2026" / "godavari_hardware" / "ATTACH_THIS_FOLDER")}) == [])
if "--quick" not in sys.argv:
    import doc_case_eval as DCE                                          # the whole case, against the answer key (about 2-3 minutes: OCR)
    _ex, _n, _rows, _res = DCE.main()
    check(f"GODAVARI full case: every answer-key figure exact to the paisa ({_ex}/{_n}); every proof passes; no question left",
          _ex == _n and all(c["pass"] for c in _res["books"].checks) and not _res["case"]["pre_questions"],
          [r for r in _rows if abs(r[1] - (r[2] or 0)) >= 0.005])
    _bills = {r["file"]: r for r in _res["bills"]}
    import json as _json
    _key = _json.load(open(ROOT / "data" / "invoice_case_2026" / "godavari_hardware" / "_ANSWER_KEY_do_not_attach" / "documents_index.json", encoding="utf-8"))
    _good = [k["file"] for k in _key if k["file"] in _bills and abs(_bills[k["file"]]["total"] - k["total"]) < 0.01
             and abs(_bills[k["file"]]["taxable"] - k["taxable"]) < 0.01
             and _bills[k["file"]]["kind"].lower().startswith({"sales": "sales", "purchase": "purchase", "credit_note": "sales return"}[k["type"]])]
    check(f"GODAVARI bills: {len(_good)}/45 read with the right side, taxable value and total (run 1: 27/45; photos 0/14)", len(_good) == 45,
          [k["file"] for k in _key if k["file"] not in _good])
# 18 Dec 2026 - Vaigai Electric Mart, the BLIND run (a partnership; documents made by an independent agent): bills 26/39, net profit
# -37.8 lakh against +3.7 lakh, the bank statement / cash book / e-mail not recognised, final-looking statements despite failed proofs.
# Root causes and their guards:
vo = ("33LOLFV2098S2Z3", "VAIGAI ELECTRIC MART")
check("VAIGAI: two-column header on one OCR line ('RECEIVER (BILLED & SHIPPED TO) SUPPLIER'): our name on the RIGHT = we are the supplier",
      INVR.our_side(["INVOICE", "RECEIVER (BILLED & SHIPPED TO) SUPPLIER", "M/s. Ezhil Constructions VAIGAI ELECTRIC MART",
                     "GSTIN/UIN : 33ABOCG1063M3ZB GSTIN : 33LOLFV2098S2Z3"], *vo) == "seller"
      and INVR.our_side(["INVOICE", "BUYER SELLER", "VAIGAI ELECTRIC MART Kongu Cables Pvt Ltd"], *vo) == "buyer")
check("VAIGAI: header smudged, but the signature block 'for VAIGAI ELECTRIC MART' says we issued it; 'Mis' (OCR of M/s) + 'Party GSTIN' = we bought",
      INVR.our_side(["INVOICE", "[ Recewen ax 0 & SHIPPED TO) SS iF |", "M's. Kalaivani Wiring Works | Vaicar ELECTRIC MART |", "Value of goods 3,01,989.00",
                     "INVOICE VALUE 3,56,347.00", "for VAIGAI ELECTRIC MART", "Partner"], *vo) == "seller"
      and INVR.our_side(["Meenakshi Power Accessories", "GSTIN: 33GBOPI3942S3ZS", "GST BILL", "Bill No: MPA 318",
                         "Mis VAIGAI ELECTRIC MART, 14/3 North Masi Street", "Party GSTIN: 33LOLFV2098S2Z23 State Code: 33"], *vo) == "buyer")
_l4 = INVR._fields("INVOICE\nInv. Ref\nVEM/0052/25-26\nValue of goods\n4,05,789.00\nHSN/SAC\nTaxable Value\nCGST 9%\nSGST 9%\nTotal Tax\n3917\n76,629.00\n"
                   "Value of goods\n4,05,789.00\nAdd CGST\n36,521.01\nAdd SGST\n36,521.01\nRounded off\n-0.02\nINVOICE VALUE\n4,78,831.00")
_eb = INVR._fields("PANDYA NADU POWER DISTRIBUTION BOARD\nLT BILL CUM DEMAND NOTICE\nEnergy charges 919 units @ 8.70 | 7,995.30 |\n"
                   "NET AMOUNT PAYABLE 8,685.00\nNot a GST invoice - electricity is exempt from GST.")
check("VAIGAI: bill labels 'Value of goods / Add CGST / INVOICE VALUE / Inv. Ref' read; a no-GST power notice is a bill with tax 0",
      INVR.proves(_l4) and float(_l4["taxable_value"]) == 405789 and float(_l4["cgst"]) == 36521.01 and float(_l4["total"]) == 478831
      and _l4["invoice_no"] == "VEM/0052/25-26" and INVR.proves(_eb) and float(_eb["taxable_value"]) == 8685, (_l4, _eb))
check("VAIGAI: a reading with CGST different from SGST does not 'prove' (a one-digit OCR slip hid inside the Rs 1 round-off)",
      not INVR.proves({"taxable_value": 301989, "cgst": 27178.01, "sgst": 27179.01, "igst": None, "total": 356347})
      and INVR.proves({"taxable_value": 301989, "cgst": 27179.01, "sgst": 27179.01, "igst": None, "total": 356347}))
_vb = BDOC.read_bank("Statement Period: 01-Apr-2025 to 31-Mar-2026\nOpening Balance\nTotal Debits\nTotal Credits\nClosing Balance\n1,00,000.00 Cr\n"
                     "12,000.00\n5,000.00\n93,000.00 Cr\nTran Date\nValue Date\nParticulars\nChq/Ref No.\nDebit\nCredit\nBalance\n02/04/25\n02/04/25\n"
                     "NEFT TO P REVATHI-REMUNERATION APR25\nN206664452\n12,000.00\n88,000.00 Cr\n17/04/25\n17/04/25\nCASH DEP BY SELF-SIMMAKKAL\n"
                     "5,000.00\n93,000.00 Cr\n** End of statement **")
check("VAIGAI: bank statement with a summary box, dd/mm/yy dates printed twice and 'Cr' balances: every line read, totals = the box",
      _vb["opening"] == 100000 and _vb["closing"] == 93000 and [(r["withdrawal"], r["deposit"]) for r in _vb["rows"]] == [(12000, 0), (0, 5000)]
      and _vb["totals"] == {"total debits": 12000, "total credits": 5000} and str(_vb["end"]) == "2026-03-31" and not _vb["unclear"], _vb)
_vbs = ("BALANCE SHEET AS AT 31ST MARCH, 2025\nParticulars Sch. As at 31.03.2025 As at 31.03.2024\nI. SOURCES OF FUNDS\n1. Partners' Funds\n"
        "(a) Partners' Capital Accounts A 17,50,000.00 17,50,000.00\n2. Loan Funds - Secured\nTerm loan from Vaanavil Bank Ltd\n"
        "(hypothecation of stock and book debts) 3,20,000.00 4,12,600.00\n3. Current Liabilities & Provisions B 1,10,000.00 1,61,320.00\n"
        "TOTAL 21,80,000.00 23,68,100.00\nII. APPLICATION OF FUNDS\n1. Fixed Assets (net block) Cc 3,36,000.00 6,25,000.00\n"
        "2. Current Assets D 18,44,000.00 15,43,100.00\nTOTAL 21,80,000.00 23,68,100.00\nSchedules A to D form an integral part of this Balance Sheet.\n"
        "Schedule A - Partners' Accounts K. Senthilnathan P. Revathi Total\nCapital account (fixed as per deed) 10,50,000.00 7,00,000.00 17,50,000.00\n"
        "Profit sharing ratio 3 2\nSchedule B - Current Liabilities & Provisions Rs.\nSundry creditors - Kongu Cables Pvt Ltd 86,400.00\n"
        "Wages payable for March 2025 23,600.00\nTotal 1,10,000.00\nSchedule C - Fixed Assets Gross / WDV b/f Depreciation to date Net block\n"
        "Goods carrier - bought 01.04.2023 (SLM 15% on cost) 4,80,000.00 1,44,000.00 3,36,000.00\nSchedule D - Current Assets Rs.\n"
        "Sundry debtors - Nila Lights & Sounds 18,49,000.00\nLess: Provision for doubtful debts (5,000.00)\nTotal 18,44,000.00")
_vi, _vt, _va = BDOC.read_balance_sheet(_vbs)
check("VAIGAI: vertical balance sheet (Sources / Application of funds) with schedules: partners' capitals, wrapped loan name, schedule details, "
      "'Less: provision' kept as a minus, the date 01.04.2023 not read as an amount, gross cost kept for straight-line depreciation",
      [(i["name"], i["amount"], i["side"]) for i in _vi] == [("K. Senthilnathan - Capital", 1050000, "L"), ("P. Revathi - Capital", 700000, "L"),
                                                           ("Term loan from Vaanavil Bank Ltd", 320000, "L"), ("Sundry creditors - Kongu Cables Pvt Ltd", 86400, "L"),
                                                           ("Wages payable for March 2025", 23600, "L"), ("Goods carrier - bought 01.04.2023 (SLM 15% on cost)", 336000, "A"),
                                                           ("Sundry debtors - Nila Lights & Sounds", 1849000, "A"), ("Provision for doubtful debts", -5000, "A")]
      and _vi[5].get("cost") == 480000 and _vt == [2180000, 2180000] and str(_va) == "2025-03-31"
      and [(p["name"], p["share"]) for p in BDOC.partners_from_bs(_vbs)] == [("K. Senthilnathan", 3), ("P. Revathi", 2)], _vi)
import tempfile as _tmpf
_cbf = Path(_tmpf.mkdtemp()) / "Cash Book.csv"
_cbf.write_text("Dt,Vr No,Head,Details,Cash In,Cash Out,Bal\n01.04.2025,,B/F,Opening cash in drawer,,,36850.00\n"
                "07.04.2025,P001,Wages,Salary Mar-25,,18000.00,18850.00\n15.04.2025,R001,Counter sales (B2C),\"Cash sales; taxable 57,729.00 + GST 10,391.22\",68120.22,,86970.22\n"
                "31.03.2026,,C/F,Closing cash in drawer,,,86970.22\n", encoding="utf-8")
_cb = BDOC.read_cash_book(_cbf)
check("VAIGAI: cash book with Dt / Head / Details / Cash In / Cash Out / Bal (was 'other spreadsheet'): opening, entries with the client's heads, closing",
      BDOC.kind_of(_cbf, "", {}) == "cash book" and _cb[0] == {"opening": 36850.0, "date": __import__("datetime").date(2025, 4, 1)}
      and [(r.get("head"), r.get("payment"), r.get("receipt")) for r in _cb[1:3]] == [("Wages", 18000, 0), ("Counter sales (B2C)", 0, 68120.22)]
      and _cb[-1]["closing"] == 86970.22 and BDOC.tidy_head("Shop exp") == "Shop expenses", _cb)
_ps = ["Kongu Cables Pvt Ltd", "Shakti Switchgear Distributors", "Pandian Hardwares", "R. Natarajan & Associates", "NetVeena Broadband Pvt Ltd",
       "Kalaivani Wiring Works", "Annai Electrical Contractors", "Deccan Polymers"]
check("VAIGAI: bank narrations with shortened names find their party ('SHAKTI SWGR DIST', 'KALAIVANI WIRI', 'RNATARAJAN AND AS', 'PANDIAN HW'); "
      "rent to a landlord finds none",
      [BDOC.party_in(_ps, n) for n in ("CHQ PAID-SHAKTI SWGR DIST 112233", "NEFT INW KALAIVANI WIRI", "IMPS TO RNATARAJAN AND AS",
                                       "UPI/CR/5129084471/PANDIAN HW/pandianhw@okaxis", "TRF TO DECCAN POLY PUNE", "NEFT DR S ARUMUGAM RENT APR25")]
      == ["Shakti Switchgear Distributors", "Kalaivani Wiring Works", "R. Natarajan & Associates", "Pandian Hardwares", "Deccan Polymers", None])
_pp = [{"name": "K. Senthilnathan", "share": 3}, {"name": "P. Revathi", "share": 2}]
_ppl = [{"name": p["name"], "partner": p} for p in _pp]
check("VAIGAI: partners named the bank's way ('SENTHILNATHAN K/IOBA/self' is a partner's drawing, not cash; 'Senthil took ...'); lakh amounts",
      BDOC.person_in(_ppl, "UPI/DR/278017997289/SENTHILNATHAN K/IOBA/self")["name"] == "K. Senthilnathan"
      and BDOC.person_in(_ppl, "Senthil took 2 ceiling fans")["name"] == "K. Senthilnathan" and BDOC.person_in(_ppl, "CASH DEP BY SELF") is None
      and BDOC.rs_amounts("capitals Rs 10.5 lakh and Rs 7 lakh; Rs 7,000.00") == [1050000, 700000, 7000])
_dd = BDOC.deed_terms("Partnership deed: profit and loss shared 3:2 between Senthil and me; capitals are fixed at Rs 10.5 lakh and Rs 7 lakh and carry 6% "
                      "interest per year; I get Rs 12,000.00 per month as working partner's salary (I have been taking it monthly through NEFT); "
                      "no interest is charged on drawings.", _pp, _pp[1])
check("VAIGAI: deed terms from an e-mail: ratio with 'me' = the sender, 6% interest on capital, Rs 12,000.00 a month = 1,44,000 salary",
      _pp[0]["share"] == 3 and _pp[1]["share"] == 2 and _pp[0]["interest_on_capital_pct"] == 6 and _pp[1].get("salary") == 144000 and not _pp[0].get("salary"), _dd)
_si = BDOC.stock_table("   Ceiling Fan 1200 mm Sweep        47 Nos     cost Rs  1,650.00 each\n   8-Way SPN Distribution Board    16 Nos   cost Rs 1,350.00 each\n"
                       "   FR PVC Wire 2.5 sq mm - 90 m coil  21 Coil  cost Rs 1,840.00 each\n   Spike Guard 4+1 Socket, 2 m cord   44 Nos  cost Rs 285.00 each")
_wd = BDOC.write_downs("Out of the ceiling fans, 18 pieces are the old non-star model - nobody wants them now and the best offer we have is Rs 1,100.00 a piece. "
                       "Also 30 spike guards had their cartons damaged in the October rain; they work fine but we will have to sell them at about Rs 240.00 each.", _si)
check("VAIGAI: stock list from an e-mail (incl. an item starting with a digit) and two write-downs to net realisable value (9,900 + 1,350)",
      len(_si) == 4 and round(sum(x["value"] for x in _si), 2) == 77550 + 21600 + 38640 + 12540 and [w for *_, w in _wd] == [9900, 1350]
      and BDOC.item_match(_si, "coils of 2.5 sq mm wire")["rate"] == 1840, (_si, _wd))
_np = BDOC.note_points("From: Revathi P <r@x.in>\nSubject: closing\n\nDear sir,\n\nThings paid only after 31st March:\n - March salary paid on 7th April.\n"
                       " - March rent paid on 4th April.\n\nRegards,\nRevathi")
check("VAIGAI: a prose e-mail split into points; each bullet keeps its lead-in ('paid only after 31st March'); headers dropped",
      _np[:2] == ["Things paid only after 31st March: March salary paid on 7th April.", "Things paid only after 31st March: March rent paid on 4th April."]
      and not any(p.startswith(("From", "Subject")) for p in _np), _np)
_vf = ROOT / "data" / "invoice_case_2026" / "vaigai_electric_mart" / "ATTACH_THIS_FOLDER"
if _vf.exists():
    check("VAIGAI: the folder's e-mail (.txt) and bank statement answer type and name - the chat must not ask them",
          BDOC.facts(_vf).get("business_type") == "Partnership firm" and BDOC.facts(_vf).get("business_name") == "Vaigai Electric Mart"
          and INVR.ask({"source": str(_vf)}) == [])
if "--quick" not in sys.argv and _vf.exists():
    _vout = Path(tempfile.mkdtemp())
    _vex, _vn, _vrows, _vres = DCE.main(_vf, _vf.parent / "_ANSWER_KEY_do_not_attach" / "answer.json", _vout)
    # 21 Dec 2026 - user: "yes, change it and add the reconciliation table" - the adjusted TB must ALSO show the
    # answer-key layout (closing stock below the TB, carrier at cost + acc. dep., drawings netted, goods withdrawn
    # as a separate credit) and a reconciliation that explains the difference from the one-line-per-balance total.
    _vxl = _vout / "final_accounts.xlsx"
    _vnf, _verrs, _ = W.excel_recalc(_vxl)
    _vsol = W._xl_calculate(_vxl)
    _vws = __import__("openpyxl").load_workbook(_vxl)["Adjusted TB"]
    def _vcell(c):
        for k, x in _vsol.items():
            if str(k).upper().endswith("ADJUSTED TB'!" + c):
                try: return x.value[0][0]
                except Exception: return x
    _vrow = {str(_vws.cell(r, 1).value): r for r in range(1, _vws.max_row + 1) if _vws.cell(r, 1).value}
    _vt = _vrow.get("Total (answer-key style)")
    _vr = _vrow.get("Total after re-arrangement")
    _vch = [_vcell(f"J{_vrow.get(n, 0)}") for n in ("Check: answer-key style trial balance agrees", "Check: equals the answer-key style total")]
    check("VAIGAI adjusted TB: answer-key style total 81,68,168.98 both sides, reconciliation explains the gap, both checks OK, no formula errors",
          _vt and _vr and abs((_vcell(f"J{_vt}") or 0) - 8168168.98) < 0.01 and abs((_vcell(f"K{_vt}") or 0) - 8168168.98) < 0.01
          and abs((_vcell(f"J{_vr}") or 0) - 8168168.98) < 0.01 and _vch == ["OK", "OK"] and not _verrs,
          (_vt and _vcell(f"J{_vt}"), _vt and _vcell(f"K{_vt}"), _vch, _verrs[:3]))
    check(f"VAIGAI full case (was blind; tuned after the run): every answer-key figure exact ({_vex}/{_vn}); every proof passes; no question left",
          _vex == _vn and all(c["pass"] for c in _vres["books"].checks) and not _vres["case"]["pre_questions"],
          [r for r in _vrows if abs(r[1] - (r[2] or 0)) >= 0.005])
    _vkey = _json.load(open(_vf.parent / "_ANSWER_KEY_do_not_attach" / "documents_index.json", encoding="utf-8"))
    _vbills = {r["file"]: r for r in _vres["bills"]}
    _vside = {"sale": "sales", "purchase": "purchase", "expense": "purchase", "fixed_asset": "purchase", "credit_note": "sales return"}
    _vgood = [k["file"] for k in _vkey if k["file"] in _vbills and abs(_vbills[k["file"]]["total"] - float(k["total"])) < 0.01
              and abs(_vbills[k["file"]]["taxable"] - float(k["taxable"])) < 1.01 and _vbills[k["file"]]["kind"].lower().startswith(_vside[k["type"]])]
    check(f"VAIGAI bills: {len(_vgood)}/39 with the right side, taxable value and total (blind run: 26/39)", len(_vgood) == 39,
          [k["file"] for k in _vkey if k["file"] not in _vgood])
# 18 Dec 2026 - user: "if he wants a new chat ... see his chat history ... work on a previous chat?" - chats are saved on the laptop
import tempfile as _tf2
import json
import workspace as WSV
_old_chats = WSV.CHATS
WSV.CHATS = Path(_tf2.mkdtemp()) / "chats"
_r1 = WSV.chat_save({"id": "abc123def", "key": "card:financial_statements", "label": "Financial statements", "title": "Vaigai", "messages": 2,
                     "html": "<div class='msg me'>x</div>", "state": {"history": [{"role": "user", "text": "x"}], "inputs": {"business_type": "Partnership firm"}}})
_c1 = json.loads((WSV.CHATS / "abc123def.json").read_text(encoding="utf-8"))
_bad = []
for _b in ({"id": "../../x", "key": "assistant"}, {"id": "abc123def", "key": "../etc"}, {"id": "ab", "key": "assistant"}):
    try:
        WSV.chat_save(_b)
    except ValueError:
        _bad.append(True)
WSV.chat_save({"id": "abc123def", "key": "card:financial_statements", "title": "Vaigai", "messages": 3, "html": "", "state": {}})
_c2 = json.loads((WSV.CHATS / "abc123def.json").read_text(encoding="utf-8"))
check("chat history: a chat is saved with its context (history, details); bad names/paths refused; saving again keeps its start time",
      _r1["ok"] and _c1["state"]["inputs"]["business_type"] == "Partnership firm" and len(_bad) == 3 and _c2["created"] == _c1["created"]
      and _c2["messages"] == 3 and [c["id"] for c in WSV.chat_list()] == ["abc123def"], (_c1, _bad))
WSV.CHATS = _old_chats
_pg = (ROOT / "scripts" / "workspace_page.html").read_text(encoding="utf-8")
check("page has New chat in every chat, the Chats menu, All chats page, reopen + carry on, and the hover-open scrolling menu",
      all(k in _pg for k in ('id="newc"', 'id="newchat"', "function chatsView", "function openChat", "saveChat(ACTIVE)", ".side:hover", "overflow-y:auto")))

# 18 Dec 2026 - user's Test 4: Tally's own voucher sample files failed ("entry not balanced: Dr 64192.00 vs Cr 0.00"): the Dr/Cr column was ignored
import tally_vouchers as TVO
_tf = ROOT / "REAL_WORLD_TESTS_to_attach" / "03_Tally_sample_vouchers_INDIA"
if _tf.exists():
    _v1, _c1, _p1 = TVO.build(_tf / "Vouchers in Default Template.xlsx")
    _tb1 = {r["account"]: round(r["debit"] - r["credit"], 2) for r in _c1["trial_balance"]}
    check("TALLY sample 1: trial balance = Tally's answer (HDFC 200 Dr, National 3,000 Dr, United 13,200 Dr, Purchase 22,000 Dr, Titan 7,000 Cr, Sales 31,400 Cr)",
          _tb1 == {"HDFC Bank": 200, "National Traders": 3000, "United Traders": 13200, "Purchase": 22000, "Titan Corporation": -7000, "Sales": -31400} and not _p1, _tb1)
    check("TALLY: the year end comes from the voucher dates (April 2023 -> 31-03-2024), not '...'", _c1["business"].get("year_end") == "31-03-2024", _c1["business"])
    _v2, _c2, _p2 = TVO.build(_tf / "Sales Voucher in Default Template with GST, E-way and E-invoice details.xlsx")
    _tot = [v["lines"][0][1] for v in _v2]
    _g2 = {r["account"]: r["group"] for r in _c2["trial_balance"]}
    check("TALLY sample 2: invoice totals 3,540 / 2,360 / 13,098 / 13,098 (formula amounts read); GST ledgers are liabilities, buyers are debtors",
          _tot == [3540, 2360, 13098, 13098] and not _p2 and _g2["Tax - CGST @ 9 %"] == "Other current liabilities" and _g2["Titan Corporation"] == "Trade receivables",
          (_tot, _g2))
    check("a supplier in a Purchase voucher is a creditor even when its name sounds like income ('Titan Corporation' was Other income)",
          {r["account"]: r["group"] for r in _c1["trial_balance"]}["Titan Corporation"] == "Trade payables")
check("GST ledgers: output tax (credit) = liability, input credit (debit) = asset - never income",
      FG.classify("Tax - CGST @ 9 %", 0, 270) == "Other current liabilities" and FG.classify("Input IGST", 500, 0) == "Other current assets")
KT = ROOT / "data" / "real_books" / "kerala_panchayat_2025_26"
if (KT / "FY2025-26_trial_balance.pdf").exists():
    import tb_eval as TE, raw_books as RBK, json
    res = TE.compare(FG.model_from(RBK.build_from_trial_balance(KT / "FY2025-26_trial_balance.pdf")["case"]), json.loads((KT / "answer_2025_26.json").read_text(encoding="utf-8")))
    ok = sum(1 for r in res if r.get("match"))
    check(f"Kerala panchayat FY25-26 (account codes, NMAM): {ok}/{len(res)} official figures exact (was 2/11 on names only)", ok >= 10, ok)

# ---- Books setup guard (2026-12-21): ask() had been pasted into the middle of __init__, so .opening/.additions only existed
# after a question was asked (crash: 'Books' object has no attribute 'opening') and every question wiped them. ----
_bk = BDOC.Books()
_ok1 = hasattr(_bk, "opening") and hasattr(_bk, "additions")
if _ok1:
    _bk.opening["Capital"] = -100.0
    _bk.additions["Furniture"].append(("2026-04-01", 500.0))
    _bk.ask("q_test", "test question?", ["Yes", "No"])
check("books: opening balances and asset additions exist from the start and survive a question (21 Dec crash)",
      _ok1 and _bk.opening.get("Capital") == -100.0 and len(_bk.additions["Furniture"]) == 1)

# ---- Speed guards (2026-12-21): chat must never wait minutes again. Mocks only, no real AI calls. ----
import time as _t
import numpy as _np
import requests as _rq
import chat_verifier  # noqa: F401  (registers FAST["verifier"])
A = W.A
check("speed: chat chain starts with a fast provider", A.CHAINS["chat"][0][0] in ("groq", "cerebras"))
check("speed: FAST covers chat/router/maker/reviewer/verifier",
      all(k in A.FAST for k in ("chat", "ws_router", "ws_maker", "ws_reviewer", "verifier")))
check("speed: router starts on groq", A.CHAINS["ws_router"][0][0] == "groq")
check("speed: benchmark brain untouched (not FAST)", A.FAST.get("gpt-oss-120b") is None)

_saved = dict(post=_rq.post, sleep=A.time.sleep, ready=A.provider_ready, prov=dict(A.PROVIDERS),
              blocked=dict(A._blocked), now=dict(A._brain_now), key=A.GROQ_KEY)
_posts, _sleeps = [], [0]
try:
    def _fake_timeout(*a, **kw):
        _posts.append(kw.get("timeout"))
        raise _rq.exceptions.Timeout("mock timeout")
    _rq.post = _fake_timeout
    A.time.sleep = lambda *_a, **_k: _sleeps.__setitem__(0, _sleeps[0] + 1)
    A.provider_ready = lambda prov: True
    for _k, _v in list(A.PROVIDERS.items()):
        A.PROVIDERS[_k] = (_v[0], None)
    A._blocked.clear()
    _t0 = _t.time()
    _raised = False
    try:
        A.call_brain("chat", [{"role": "user", "content": "hi"}], tools=False)
    except Exception:
        _raised = True
    _dt = _t.time() - _t0
    check("speed: dead providers -> chat fails fast, no sleeping",
          _raised and _sleeps[0] == 0 and _dt < 5, f"raised={_raised} sleeps={_sleeps[0]} dt={_dt:.1f}s")
    check("speed: every try uses the short FAST timeout",
          len(_posts) >= 2 and all(x == A.FAST["chat"] for x in _posts), str(_posts))

    class _R429:
        status_code = 429
        headers = {"retry-after": "20"}
        text = "rate limit per minute"
        ok = False
        def json(self):
            return {"error": {"message": "rate limit per minute"}}
    _rq.post = lambda *a, **kw: _R429()
    A._blocked.clear(); _sleeps[0] = 0
    A._brain_now["b"] = "chat"
    _busy = False
    try:
        A._call_provider("groq", "m", [{"role": "user", "content": "hi"}], None)
    except A._Busy:
        _busy = True
    except Exception:
        pass
    check("speed: 429 on chat -> skip provider, no sleep", _busy and _sleeps[0] == 0)

    _kf = Path(tempfile.mkdtemp()) / "k.txt"
    _kf.write_text("x", encoding="utf-8")
    A.GROQ_KEY = _kf
    _sleeps[0] = 0
    _rt = False
    try:
        A.groq_small("m", [{"role": "user", "content": "hi"}], max_wait=5, timeout=15)
    except RuntimeError:
        _rt = True
    except Exception:
        pass
    check("speed: quick guard call gives up on 429, no sleep", _rt and _sleeps[0] == 0)
finally:
    _rq.post = _saved["post"]; A.time.sleep = _saved["sleep"]; A.provider_ready = _saved["ready"]
    A.PROVIDERS.clear(); A.PROVIDERS.update(_saved["prov"])
    A._blocked.clear(); A._blocked.update(_saved["blocked"])
    A._brain_now.clear(); A._brain_now.update(_saved["now"])
    A.GROQ_KEY = _saved["key"]

class _FakeEnc:
    calls = 0
    def encode(self, texts, **kw):
        _FakeEnc.calls += 1
        return _np.array([[len(t)] * 384 for t in texts], _np.float32)
_saved_mem, _saved_dir = dict(A._mem), A.MEMORY
try:
    A._mem["m"] = _FakeEnc()
    A.MEMORY = Path(tempfile.mkdtemp())
    _e1 = A._embed_cached(["alpha"], "t"); _c1 = _FakeEnc.calls
    _e2 = A._embed_cached(["alpha"], "t"); _c2 = _FakeEnc.calls - _c1
    _e3 = A._embed_cached(["alpha", "beta12"], "t"); _c3 = _FakeEnc.calls - _c1 - _c2
    check("speed: memory embeddings cached on disk (no re-encode)",
          _c1 == 1 and _c2 == 0 and _np.allclose(_e1, _e2) and _c3 == 1 and _e3.shape == (2, 384),
          f"c1={_c1} c2={_c2} c3={_c3} shape={getattr(_e3, 'shape', None)}")
finally:
    A._mem.clear(); A._mem.update(_saved_mem); A.MEMORY = _saved_dir

# ---- 23 Dec: wrong answers in the workspace chat (chat mxysa56358vid1 / mxy99p98wmknyh) --------------------------------
_reg = AU.registry()
_r = W.keyword_route("test several models like ARIMA, LSTM and regression to predict the stock price, compare them, "
                     "show the register of errors and invoice the best", _reg)
check("chat fix: AI-down fallback does not run invoice_register on two loose words", _r["action"] == "chat", _r)
_r = W.keyword_route("run the bank reconciliation statement", _reg)
check("chat fix: fallback still runs a card named in full", _r["action"] == "run" and _r["card"] == "bank_reconciliation", _r)
_dcf = _reg["dcf_valuation"]
check("chat fix: DCF with only 'Apple' is NOT own data (ran Example Ltd before)", not W.has_own_data(_dcf, {"company": "Apple"}, None))
check("chat fix: DCF with ticker TCS.NS is own data", W.has_own_data(_dcf, {"ticker": "TCS.NS"}, None))
_num = next(i["name"] for i in _dcf["inputs"] if i["type"] in ("number", "percent"))
check("chat fix: DCF with a typed number is own data", W.has_own_data(_dcf, {_num: 12}, None))
check("chat fix: an attachment is own data", W.has_own_data(_dcf, {}, "x.xlsx"))
_h = W.history_text([{"q": "predict TCS stock price", "a": "Momentum model: 4,120"}, {"text": "hi"}])
check("chat fix: history text for the router", "User: predict TCS stock price" in _h and "Assistant: Momentum model" in _h, _h)

_saved_ask, _saved_ground = W.ask, getattr(W, "ground_inputs", None)
try:
    def _ask_ok(*a, **k):
        return ('{"action": "run", "card": "dcf_valuation", "inputs": {"company": "Apple"}, "why": "follow-up"}', "fake")
    W.ask = _ask_ok
    _r = W.route("can you do one prediction like this for apple",
                 history=[{"q": "predict the stock price of TCS", "a": "Momentum model gives 4,120"}])
    check("chat fix: 'like this for apple' is chat, not DCF on example figures", _r["action"] == "chat", _r)
    _r = W.route("run the DCF valuation example")
    check("chat fix: asking for the card's example still runs it", _r["action"] == "run" and _r["card"] == "dcf_valuation", _r)
    def _ask_down(*a, **k):
        raise TimeoutError("read timeout")
    W.ask = _ask_down
    _r = W.route("test several models to predict the stock price and register the errors")
    check("chat fix: router AI down -> chat, not a random card", _r["action"] == "chat", _r)
finally:
    W.ask = _saved_ask

# ---- 23 Dec: a setup-guide PDF ran the invoice card ("Read 0 of 1 invoices"); a non-invoice document goes to chat ----
import pymupdf as _pm
with tempfile.TemporaryDirectory() as _d:
    _guide = Path(_d) / "Setup_Guide.pdf"
    _doc = _pm.open(); _pg = _doc.new_page()
    _pg.insert_textbox(_pg.rect + (40, 40, -40, -40), "Setup guide for two free tools. Step 1: install Node.js. Step 2: clone the "
                       "repository and run npm install. Step 3: add your API keys for each provider. Free credits are given "
                       "every month. Step 4: open the dashboard at localhost and test a model. Troubleshooting: restart the "
                       "service if a provider fails. " * 3)
    _doc.save(str(_guide)); _doc.close()
    check("doc kind: a setup guide PDF is 'other'", W.doc_kind(_guide) == "other", W.doc_kind(_guide))
    check("doc kind: a guide PDF is not treated as invoices", not W.looks_like_invoices(_guide))
    check("doc kind: invoice PDF still goes to the invoice card",
          W.doc_kind(next((INV / "digital").glob("*.pdf"))) in ("invoice", None) and W.default_file_card(INV / "digital", AU.registry()) == "invoice_register")
    _tb = KT / "FY2025-26_trial_balance.pdf"
    check("doc kind: a trial balance PDF is 'books' and goes to statements, not invoices",
          W.doc_kind(_tb) == "books" and W.default_file_card(_tb, AU.registry()) == "financial_statements", W.doc_kind(_tb))
    _cq = W.chat_with_file("Explain this document", _guide)
    check("chat with file: the file's text is given to chat", "ATTACHED FILE: Setup_Guide.pdf" in _cq and "install Node.js" in _cq, _cq[:200])
    check("chat with file: no file text -> question unchanged", W.chat_with_file("hello", None) == "hello")

# ---- 23 Dec: a screenshot saved as PDF was refused ("I can't read it... run OCR"). Its page pictures must be read ----
import io as _io
from PIL import Image as _Img, ImageDraw as _Draw
with tempfile.TemporaryDirectory() as _d:
    _png = _Img.new("RGB", (900, 400), "white")
    _Draw.Draw(_png).text((30, 30), "Bank statement screenshot", fill="black")
    _buf = _io.BytesIO(); _png.save(_buf, "PNG")
    _scan = Path(_d) / "Screenshot_statement.pdf"
    _doc = _pm.open(); _pg = _doc.new_page(width=900, height=400)
    _pg.insert_image(_pg.rect, stream=_buf.getvalue())           # a picture only - no text layer
    _doc.save(str(_scan)); _doc.close()
    _seen = []
    _old_ocr = W.OCR
    W.OCR = lambda png: (_seen.append(Path(png).suffix) or
                         "ABC Bank | Statement of account | 1 Apr 2026 to 30 Apr 2026\nBalance as per pass book | 2,00,300 Cr\n"
                         "Cheque issued not presented | 45,000\nCheque deposited not credited | 32,000")
    try:
        W._PAGES.clear(); W._KIND.clear()
        check("scanned PDF: the page has no text layer", not W.file_text(_scan).strip())
        _pages = W.file_pages(_scan)
        check("scanned PDF: the page picture is read", _pages and "2,00,300" in _pages[0] and W.SCAN_NOTE.strip() in _pages[0], _pages[:1])
        check("scanned PDF: the reader got a page picture (png)", _seen[:1] == [".png"], _seen)
        _cq = W.chat_with_file("What is the pass book balance?", _scan)
        check("scanned PDF: chat gets the read text, not a refusal", "2,00,300" in _cq and "run OCR" not in _cq, _cq[:300])
        _n = len(_seen); W._PAGES.clear()
        W.file_pages(_scan)
        check("scanned PDF: the same scan is not read twice (disk cache)", len(_seen) == _n, (_n, len(_seen)))
        W.OCR = lambda png: ""
        _scan2 = Path(_d) / "Blank_scan.pdf"
        _doc = _pm.open(); _doc.new_page(); _doc.save(str(_scan2)); _doc.close()
        _cq = W.chat_with_file("What is this?", _scan2)
        check("unreadable scan: chat asks for a clearer copy and never says 'run OCR yourself'",
              "clearer copy" in _cq and "Do NOT tell them to run OCR" in _cq, _cq[:300])
    finally:
        W.OCR = _old_ocr; W._PAGES.clear(); W._KIND.clear()
    try:
        W.ask = lambda *a, **k: ('{"action": "run", "card": "invoice_register", "inputs": {}, "why": "file attached"}', "fake")
        _r = W.route("Explain this document", str(_guide))
        check("route: a guide PDF is answered in chat even if the AI picks the invoice card", _r["action"] == "chat" and _r["card"] is None, _r)
        _r = W.route("Prepare the financial statements from this file", str(_tb))
        check("route: a trial balance PDF never runs the invoice card", _r["action"] == "run" and _r["card"] == "financial_statements", _r)
    finally:
        W.ask = _saved_ask

# ---- 23 Dec: a folder of 5 TCS annual reports ran the invoice card ("Read 0 of 5 invoices"); reports are read in chat ----
with tempfile.TemporaryDirectory() as _d:
    _rep = Path(_d) / "TCS Annual Reports"; _rep.mkdir()
    for _y, _np in (("2023-24", "45,908"), ("2024-25", "48,553")):
        _doc = _pm.open()
        _pg = _doc.new_page()
        _pg.insert_textbox(_pg.rect + (40, 40, -40, -40), f"Integrated Annual Report {_y}. Letter to shareholders from the Chairman. "
                           "Our company grew across all markets. Board's Report and Management Discussion and Analysis. "
                           "The balance sheet and statement of profit and loss are given later in this report. " * 2)
        _pg = _doc.new_page()
        _pg.insert_textbox(_pg.rect + (40, 40, -40, -40), f"Financial highlights {_y}. Net profit for the year was Rs {_np} crore. "
                           "Dividend per share was declared by the board. Revenue from operations grew. " * 3)
        _doc.save(str(_rep / f"annual-report-{_y}.pdf")); _doc.close()
    (_rep / "Links.txt").write_text("")                       # an empty file in the folder must not matter
    check("doc kind: an annual report PDF is 'other', not books, even though it says 'balance sheet'",
          W.doc_kind(_rep / "annual-report-2023-24.pdf") == "other", W.doc_kind(_rep / "annual-report-2023-24.pdf"))
    check("doc kind: a folder of annual reports is 'other' and not invoices", W.doc_kind(_rep) == "other" and not W.looks_like_invoices(_rep))
    check("doc kind: an invoice folder is still invoices", W.looks_like_invoices(INV / "digital"))
    _cq = W.chat_with_file("What was the net profit each year?", _rep)
    check("chat with folder: pages from every report are given to chat, with file and page",
          "45,908" in _cq and "48,553" in _cq and "annual-report-2023-24.pdf, page 2" in _cq and "ATTACHED FILES:" in _cq, _cq[:300])
    _cq = W.chat_with_file("Read these invoices", _rep)
    check("chat with folder: the default ask becomes 'explain and compare the years' and picks the highlights pages", "compare the key figures year by year" in _cq and "45,908" in _cq and "48,553" in _cq, _cq[:300])
    try:
        W.ask = lambda *a, **k: ('{"action": "run", "card": "invoice_register", "inputs": {}, "why": "file attached"}', "fake")
        _r = W.route("Read these invoices", str(_rep))
        check("route: a folder of annual reports is answered in chat, never the invoice card", _r["action"] == "chat" and _r["card"] is None, _r)
    finally:
        W.ask = _saved_ask

# ---- 23 Dec: a study-material PDF sent with no message ran the statements card (294 s, "entry not balanced") ----
with tempfile.TemporaryDirectory() as _d:
    _sm = Path(_d) / "Accounting_Essentials_Study material.pdf"
    _doc = _pm.open(); _pg = _doc.new_page()
    _pg.insert_textbox(_pg.rect + (40, 40, -40, -40), "STUDY MATERIAL. Accounting and Financial Reporting Essentials. Contents: "
                       "Learning objectives. 1. The three financial statements. 2. Journal entries, debit and credit, the trial "
                       "balance and the balance sheet. 3. Bank reconciliation statement. Chapter summary. Glossary. "
                       "Multiple choice questions. Answer key. " * 3)
    _doc.save(str(_sm)); _doc.close()
    check("doc kind: a textbook / study-material PDF is 'other', even though it says 'trial balance'", W.doc_kind(_sm) == "other", W.doc_kind(_sm))
    check("doc kind: a trial balance PDF stays 'books' after the textbook rule", W.doc_kind(KT / "FY2025-26_trial_balance.pdf") == "books")
    try:
        W.ask = lambda *a, **k: ('{"action": "run", "card": "financial_statements", "inputs": {}, "why": "file attached"}', "fake")
        _r = W.route("Explain this document", str(_sm))
        check("route: a study-material PDF with no message is explained in chat, never the statements card", _r["action"] == "chat" and _r["card"] is None, _r)
    finally:
        W.ask = _saved_ask
_pgsrc = (Path(__file__).resolve().parent / "workspace_page.html").read_text(encoding="utf-8")
check("page: follow-up questions keep the attached file(s); a new file clears a pending card question",
      "T.lastAttach" in _pgsrc and "if (att) T.pending = null;" in _pgsrc)

import agent_chat as _AC
_n = _AC.work_notes([{"tool": "safety_check", "args": {}, "result": "ok"},
                     {"tool": "python", "args": {"code": "price = 330.92 * 1.0372"}, "result": "343.22"}])
check("chat fix: working notes keep the method and numbers", "python" in _n and "330.92" in _n and "343.22" in _n
      and "safety_check" not in _n, _n)
_src = (Path(__file__).resolve().parent / "agent.py").read_text(encoding="utf-8")
check("chat fix: chat memory keeps 6 turns and the working notes", "(history or [])[-6:]" in _src and 'h.get("notes")' in _src)

# 23 Dec: Groq hit its limit halfway, Gemini took over and refused Groq's tool calls (no thought_signature) -> 'Something went wrong'
import agent as _A
_m = [{"role": "user", "content": "x"},
      {"role": "assistant", "content": "", "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "python", "arguments": "{}"}}]},
      {"role": "tool", "tool_call_id": "c1", "content": "84"}]
_g = _A._for_provider("gemini", _m)
check("chat fix: Gemini gets a stand-in signature on tool calls another AI made",
      _g[1]["tool_calls"][0].get("extra_content", {}).get("google", {}).get("thought_signature") == _A.GEMINI_SKIP_SIG
      and "extra_content" not in _m[1]["tool_calls"][0])
_k = _A._for_provider("groq", _g)
check("chat fix: other AIs never get Gemini's extra field", "extra_content" not in _k[1]["tool_calls"][0] and _k[2] == _m[2])
check("chat fix: the request sent to every AI goes through _for_provider", '"messages": _for_provider(prov, messages)' in _src)
# 23 Dec: Tesla answer came back blank - Yahoo gave today's row as 'nan' and the AI then replied with nothing
_tp = (Path(__file__).resolve().parent / "agent_tools_plus.py").read_text(encoding="utf-8")
check("chat fix: share prices skip today's empty 'nan' row", _src.count('dropna(subset=["Close"])') >= 1 and 'dropna(subset=["Close"])' in _tp)
check("chat fix: a blank AI reply is never shown - it is asked once more", "empty_nudged = True" in _src and "    if not answer:" in _src)

# 23 Dec: the assistant is a conversation partner first (like ChatGPT), not an automation that jumps into card work
_wc = {"": True, "make the BRS": True, "Read these invoices": True, "prepare the balance sheet from this": True,
       "what is in this file?": False, "how do I reconcile this?": False, "Explain this document": False, "teach me python": False}
check("conversation: only a clear work request runs a card on a file", all(W.wants_card_work(k) == v for k, v in _wc.items()),
      {k: W.wants_card_work(k) for k in _wc})
# 23 Dec (user: "I uploaded one PDF and it says you haven't uploaded any file"): after an upload ran a card the page dropped
# the file, so follow-ups reached the server with no attachment. The page now keeps it (and saves it with the chat).
check("file memory: the page keeps the uploaded file after a card run",
      "if (att) T.lastAttach = null" not in _pgsrc and "if (att) T.lastAttach = att; showRunHere" in _pgsrc)
# 23 Dec (user: "I click the cross mark on the attached file but it is still there"): CSS display:flex beat [hidden].
check("attach box: the cross mark hides the file box and the chat forgets the file",
      ".attach[hidden]{display:none}" in _pgsrc and "T.attach=null; T.lastAttach=null; showAttach(T); }; } }" in _pgsrc)
check("file memory: a saved / reopened chat remembers its file",
      "lastAttach:T.lastAttach||null" in _pgsrc and "lastAttach:st.lastAttach||null" in _pgsrc)
_fu = {"i want you to read and explain me": False, "it's already uploaded": False, "read and explain this chapter": False, "make the BRS": True}
check("file memory: a follow-up question about the kept file is chat, a work request still runs the card",
      all(W.wants_card_work(k) == v for k, v in _fu.items()), {k: W.wants_card_work(k) for k in _fu})
_conv = ["teach me Python", "how to do algo trading in India?", "what is this workspace, how should I work?", "hi",
         "which stock market is better for beginners, NSE or BSE?", "give me a roadmap to learn financial modelling"]
check("conversation: learning / general / workspace questions are always chat",
      all(W.is_conversation(m) for m in _conv), {m: W.is_conversation(m) for m in _conv})
check("conversation: work requests are not forced to chat",
      not any(W.is_conversation(m) for m in ["run the bank reconciliation statement", "run the DCF valuation example",
                                              "can you do one prediction like this for apple", ""]))
for _m in ("teach me Python", "how to do algo trading"):
    _r = W.route(_m)
    check(f"conversation: '{_m}' routes to chat without asking the router AI", _r["action"] == "chat" and _r["provider"] == "rule", _r)
_gp = W.chat_prompt("what is this workspace, how should I work?")
check("conversation: a workspace question gets the workspace guide", "WORKSPACE GUIDE" in _gp and "Bank" in _gp, _gp[:300])
check("conversation: a normal question gets no guide", W.chat_prompt("teach me Python") == "teach me Python")
check("conversation: the persona has the tutor, files-first and no-jumping rules",
      all(w in _A.PERSONA for w in ("conversation partner first", "runnable", "promise profits", "files are attached")), "")
check("conversation: the slow local model is not in the chat chain", all(p != "ollama" for p, _ in _A.CHAINS["chat"]))

# 23 Dec: learn from anything on the internet (videos, forums, PDFs, any link a user teaches) and keep it for every later user
_ll = {"learn this https://www.youtube.com/watch?v=GjjvV1dUKrw": "https://www.youtube.com/watch?v=GjjvV1dUKrw",
       "please remember this: https://icai.org/a.pdf.": "https://icai.org/a.pdf",
       "https://icai.org/a.pdf what does this say?": None, "what is BRS": None,
       "save D:\\data\\x.csv": None}   # 23 Dec: a second LINK regex (file paths) had silently replaced the web-link one
check("learning: 'learn / remember this <link>' is a teach request, a plain question about a link is not",
      all(W.learn_link(k) == v for k, v in _ll.items()), {k: W.learn_link(k) for k in _ll})
import agent_learn as _L
_sv = (_L.A.attack_score, _L.ethics_ok)
_L.A.attack_score, _L.ethics_ok = (lambda t: 0.0), (lambda t: (True, ""))   # no AI calls in this suite: stub the two safety models
try:
    _g_user, _g_self = _L.gates("BRS text", "https://someblog.example/brs", user_link=True), _L.gates("BRS text", "https://someblog.example/brs")
finally:
    _L.A.attack_score, _L.ethics_ok = _sv
check("learning: a user-taught link from an unknown site is allowed, self-study from it is not",
      _g_user[0] and not _g_self[0], (_g_user, _g_self))
_nr_w, _nr_o = _L.note_record("x", "https://www.youtube.com/watch?v=GjjvV1dUKrw"), _L.note_record("x", "https://www.icai.org/a.pdf")
check("learning: video / forum notes are marked 'not official' and expire sooner than official notes",
      "not official" in _nr_w["source"] and _nr_w["format"] == "video" and "not official" not in _nr_o["source"]
      and _nr_w["expires"] < _nr_o["expires"], (_nr_w["source"], _nr_o["source"]))
check("learning: the question is cleaned of attached-file text before it goes on the study list",
      _AC.plain_question("what is goodwill?\n\n[ATTACHED FILE: x]\nbody") == "what is goodwill?")
check("learning: an unsure answer is noticed, a sure one is not",
      bool(_AC.UNSURE.search("I don't know the exact rate")) and not _AC.UNSURE.search("The rate is 18%."))
check("learning: the note writer is told to keep lessons and worked examples, not only news (teaching videos were answered NOTHING)",
      "worked example" in _L.NOTE_PROMPT and "lesson" in _L.NOTE_PROMPT)
_wp = (Path(__file__).resolve().parent / "workspace_page.html").read_text(encoding="utf-8")
check("learning: chat answers have thumbs up / down that reach /api/feedback", "function wireRate" in _wp and "/api/feedback" in _wp)
check("learning: practice never runs out (old right answers are revised weekly)", "bank used up" in (Path(__file__).resolve().parent / "agent_learn.py").read_text(encoding="utf-8"))

# 23 Dec: the chat as a full assistant - recordings in, pictures / screen grabs read, images / charts / videos made
import media_tools as _M
_gen = {"generate an image of a balance sheet poster": "image", "make a bar chart of sales 2023 100, 2024 150": "chart",
        "create a short video explaining depreciation": "video", "how do I make a chart in Excel?": None,
        "prepare the chart of accounts": None, "what is a flow chart": None, "make the BRS for ABC": None}
check("media: 'make an image / chart / video' is spotted; questions and 'chart of accounts' are not",
      all(_M.wants_generation(k) == v for k, v in _gen.items()), {k: _M.wants_generation(k) for k in _gen})
check("media: a Share-screen grab is spotted even after the upload adds its time stamp (23 Dec: 'screen-' never matched)",
      WSV.is_screen("20261223-101010-screen-x.png") and WSV.is_screen("screen-1.png") and not WSV.is_screen("20261223-101010-bill.png"))
check("media: a screen grab or photo goes to the vision model; a photo of invoices goes to the invoice reader",
      WSV.wants_vision("what is this?", "a/20261223-101010-screen-x.png") and WSV.wants_vision("explain", "a/x.jpg")
      and not WSV.wants_vision("read these invoices", "a/x.jpg") and WSV.wants_vision("read these invoices", "a/1-screen-2.png")
      and not WSV.wants_vision("explain", "a/x.pdf"), "")
check("media: video and audio uploads are allowed (server and page) with a 200 MB cap",
      {".mp4", ".mp3", ".wav"} <= WSV.UPLOAD_TYPES and "mp4" in _wp and "mp3" in _wp
      and "200 if M.is_media" in (Path(__file__).resolve().parent / "workspace.py").read_text(encoding="utf-8"))
check("media: the page has the Share screen button", 'id="shot"' in _wp and "getDisplayMedia" in _wp)


class _FakeResp:
    def __init__(self, code, text="", content=b"", ctype="application/json"):
        self.status_code, self.text, self.content, self.headers = code, text, content, {"content-type": ctype}


_calls, _waits, _slept = [], [], []
_png = b"\x89PNG" + b"0" * 5000
_resps = [_FakeResp(402, '{"code":"FREE_LIMIT","message":"Retry after 7s"}'), _FakeResp(200, content=_png, ctype="image/png")]
_sv_get, _sv_sleep = _M.requests.get, _M.time.sleep
_M.requests.get = lambda url, timeout=0: (_calls.append(url), _resps.pop(0))[1]
_M.time.sleep = _slept.append
try:
    _img = _M.fetch_image("a machine", 64, 64, 1, on_wait=_waits.append)
finally:
    _M.requests.get, _M.time.sleep = _sv_get, _sv_sleep
check("media: the free picture service's 'Retry after 7s' is obeyed and the user is told (23 Dec: video scenes went missing)",
      _img == _png and _slept == [9] and len(_calls) == 2 and _waits and "45 seconds" in _waits[0], (_slept, _waits))

# 24 Dec 2026: amalgamation card (AS 14) - ICAI Illustrations 5, 8, 9, 10 as gold cases
import automations.amalgamation as AMAL
_am = AMAL.tests()
check(f"amalgamation card: all {len(_am)} gold tests pass (ICAI Illus 5, 8, 9, 10; questions; answers)", all(ok for _, ok, _ in _am),
      [n for n, ok, _ in _am if not ok])
_reg = AU.registry()
check("amalgamation: in the catalog, trusted, routed from a file name and from 'prepare the amalgamation'",
      "amalgamation" in _reg and _reg["amalgamation"]["trusted"] and W.default_file_card("x/amalgamation_q.csv", _reg, "") == "amalgamation"
      and W.wants_card_work("prepare the amalgamation entries") and not W.wants_card_work("what is amalgamation?")
      and W.default_file_card("x/Screenshot_BRS.pdf", _reg, "") == "bank_reconciliation", "")
real_ask = W.ask           # 24 Dec live test: the AI's reply asked for 'the purchase consideration' although it was given; the card asked only the method
W.ask = lambda *a, **k: ('{"reply": "I will need the purchase consideration and the method. Could you provide them?", "inputs": {}, '
                         '"questions": ["What is the purchase consideration?"], "run": false}', "fake")
try:
    _r = W.intake("amalgamation", [], AMAL.I8_Y, {})
finally:
    W.ask = real_ask
check("amalgamation: when the card's code asks (method), the AI's wrong 'I need the purchase consideration' is not shown",
      "purchase consideration" not in _r["reply"].lower() and len(_r["questions"]) == 1 and "pooling" in _r["questions"][0], (_r["reply"], _r["questions"]))

# 24 Dec 2026: consolidation card (AS 21) - ICAI Illustrations 8, 10, 11, 12, 13 as gold cases
import automations.consolidation as CONS
_cs = CONS.tests()
check(f"consolidation card: all {len(_cs)} gold tests pass (ICAI AS 21 Illus 8, 10, 11, 12, 13; questions; answers)", all(ok for _, ok, _ in _cs),
      [n for n, ok, _ in _cs if not ok])
_reg = AU.registry()
check("consolidation: in the catalog, trusted, routed from a file name and from 'prepare the consolidated balance sheet'",
      "consolidation" in _reg and _reg["consolidation"]["trusted"] and W.default_file_card("x/holding_subsidiary.csv", _reg, "") == "consolidation"
      and W.wants_card_work("prepare the consolidated balance sheet") and W.default_file_card("x/amalgamation_q.csv", _reg, "") == "amalgamation"
      and W.default_file_card("x/Screenshot_BRS.pdf", _reg, "") == "bank_reconciliation", "")
check("consolidation: a date typed as 1-7-20X1 is read as July 2001, not cut to '20' (24 Dec bug)",
      "acquisition date: 1-7-20X1" in CONS._answer_lines("dates", "bought on 1-7-20X1"), CONS._answer_lines("dates", "bought on 1-7-20X1"))

# 24 Dec 2026 (user's consolidation chat): answers typed while a question was open (page sends rerun=True) were ignored,
# and the chat said "I need 4 answers" but showed 3
real_ask = W.ask
W.ask = lambda *a, **k: ('{"reply": "Thanks.", "inputs": {}, "questions": [], "run": false}', "fake")
try:
    _nod = "\n".join(l for l in CONS.SAMPLE.splitlines() if not l.startswith("acquisition date"))
    _r = W.intake("consolidation", [{"role": "user", "text": _nod}], "My answers:\n1. When were the shares bought? → acquisition date: 1-7-20X1",
                  {"question": _nod}, rerun=True)
    _r4 = W.intake("consolidation", [], "holding: H Ltd\nsubsidiary: S Ltd\nh asset: PPE | 1,00,000", {})
finally:
    W.ask = real_ask
check("card chat: a reply typed while the card's question is open is read (rerun) - no repeat of the same question",
      "acquisition date: 1-7-20X1" in str(_r["inputs"].get("answers")) and not _r["questions"], (_r["inputs"].get("answers"), _r["questions"]))
_n4 = len(CONS.ask({"question": "holding: H Ltd\nsubsidiary: S Ltd\nh asset: PPE | 1,00,000"}))
check(f"card chat: all {_n4} of the card's questions are shown (it said 4 and showed 3)", _n4 > 3 and len(_r4["questions"]) == _n4, (_n4, _r4["questions"]))

real_ask = W.ask           # 24 Dec: the router AI sent the user's complete consolidation problem to chat ("need to clarify missing information")
W.ask = lambda *a, **k: ('{"action": "chat", "card": null, "inputs": {}, "why": "Need to clarify missing information before proceeding"}', "fake")
try:
    _rt = W.route(CONS.USER_I11)
    _rq = W.route("What is the difference between AS 21 and Ind AS 110 for a subsidiary?")
finally:
    W.ask = real_ask
W.ask = lambda *a, **k: (json.dumps({"action": "run", "card": "consolidation", "inputs": {"question": " ".join(CONS.USER_I11.split())[:400]}, "why": "x"}), "fake")
try:
    _rf = W.route(CONS.USER_I11)
finally:
    W.ask = real_ask
check("main chat: the card gets the user's exact words, not the AI's copy with the line breaks removed (24 Dec)",
      _rf["inputs"].get("question") == CONS.USER_I11, str(_rf["inputs"].get("question"))[:120])
check("main chat: a complete consolidation problem runs the card even when the router AI says 'chat'; a question stays in chat",
      _rt["action"] == "run" and _rt["card"] == "consolidation" and _rq["action"] == "chat", (_rt["action"], _rt["card"], _rq["action"]))

# 24 Dec 2026: internal reconstruction card - ICAI ch 14 Illustrations 3, 4, 7 as gold cases
import automations.internal_reconstruction as IRC
_ir = IRC.tests()
check(f"internal reconstruction card: all {len(_ir)} gold tests pass (ICAI Illus 3, 4, 7; questions; answers)", all(ok for _, ok, _ in _ir),
      [n for n, ok, _ in _ir if not ok])
_reg = AU.registry()
check("internal reconstruction: in the catalog, trusted, routed from a file name and from 'prepare the reconstruction entries'",
      "internal_reconstruction" in _reg and _reg["internal_reconstruction"]["trusted"]
      and W.default_file_card("x/capital_reduction_scheme.csv", _reg, "") == "internal_reconstruction"
      and W.wants_card_work("prepare the reconstruction entries") and W.default_file_card("x/holding_subsidiary.csv", _reg, "") == "consolidation", "")

bad = [n for n, ok in RESULTS if not ok]
print(f"\n{len(RESULTS) - len(bad)}/{len(RESULTS)} passed" + ("" if not bad else ":  FAILED " + "; ".join(bad)))
sys.exit(1 if bad else 0)
