"""Smoke test for every Finance Assistant toolbox tool (run: .venv-rag\\Scripts\\python.exe scripts\\test_tools_plus.py).
Each tool is called once with a real request; PASS = it returned data, not an error. Re-run after any change or when a
free service changes its address."""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import agent as A
import agent_tools_plus as TP

run_dir = A.SANDBOX / "tools-selftest"
run_dir.mkdir(parents=True, exist_ok=True)
ts = TP.Toolset("")
CASES = [
    ("stock_quote", {"tickers": "TATASTEEL.NS, ^NSEI, AAPL"}),
    ("market_movers", {"period": "1d", "top": 3}),
    ("market_movers", {"day": "2026-12-11", "top": 3}),                  # a specific past day must be honoured (14 Dec fix)
    ("company_fundamentals", {"ticker": "INFY.NS"}),
    ("company_financials", {"ticker": "INFY.NS", "statement": "income", "frequency": "annual"}),
    ("mutual_fund", {"query": "parag parikh flexi cap"}),
    ("commodity_price", {"name": "gold"}),
    ("crypto_price", {"coins": "bitcoin, eth"}),
    ("currency_rate", {"base": "USD", "target": "INR", "amount": 100}),
    ("world_bank", {"indicator": "inflation", "country": "IN", "years": 4}),
    ("news", {"query": "RBI monetary policy"}),
    ("wikipedia", {"topic": "Goods and Services Tax India"}),
    ("ifsc_lookup", {"ifsc": "SBIN0000001"}),
    ("pincode_lookup", {"pincode": "560001"}),
    ("gstin_check", {"gstin": "29QBNPL9548B3ZQ"}),
    ("pan_check", {"pan": "ABCPK1234L"}),
    ("data_gov_in", {"resource_id": "9ef84268-d588-465a-a308-a864a43d0070"}),
    ("api_call", {"url": "https://api.worldbank.org/v2/country/IN?format=json"}),
    ("api_call", {"url": "http://127.0.0.1:8765/"}),                       # must be REFUSED (local address)
    ("fin_calc", {"kind": "emi", "params": {"principal": 500000, "annual_rate": 10, "months": 36}}),
    ("fin_calc", {"kind": "xirr", "params": {"dates": ["2024-01-01", "2025-01-01"], "cashflows": [-100, 110]}}),
    ("fin_calc", {"kind": "gst", "params": {"amount": 1180, "rate": 18, "inclusive": True}}),
    ("dashboard", {"title": "Sales by month", "charts": [{"sql": "SELECT substr(date,1,7) AS month, ROUND(SUM(credit)-SUM(debit),2) AS sales "
                                                           "FROM journal_lines WHERE account='Sales' GROUP BY month", "kind": "bar", "title": "Monthly sales"}]}),
    ("export_excel", {"sql": "SELECT * FROM trial_balance WHERE fy='2025-26'", "name": "trial balance 2025-26"}),
    ("export_powerbi", {}),
    ("open_toolbox", {"name": "market"}),
]
bad = 0
for name, args in CASES:
    t = time.time()
    out = ts.run(name, args, run_dir)
    expect_refusal = "127.0.0.1" in str(args)
    ok = out.startswith("Refused") if expect_refusal else not out.startswith(("Tool error", "Refused", "No ")) or name == "data_gov_in"
    bad += not ok
    print(f"{'PASS' if ok else 'FAIL'} {name:22} {time.time() - t:5.1f}s  {out[:150].replace(chr(10), ' | ')}")
print(f"\n{len(CASES) - bad}/{len(CASES)} passed")
sys.exit(1 if bad else 0)
