"""
local_models_test.py - can a model on this laptop do the workspace's simple AI jobs (front desk + automation chat)?

Every model gets the same exam with a written answer key:
  * FRONT DESK: 26 messages -> run / build / chat, which automation, which figures
  * AUTOMATION CHAT: 13 conversation turns -> which figures, run now or not, "cannot do this" spotted or not
Same instructions as in the workspace, temperature 0. The local models run through Ollama on this laptop (no internet),
in JSON mode. Gemini 3.5 Flash-Lite (cloud, used today) is the yardstick.

    .venv-rag/Scripts/python scripts/local_models_test.py                # all models (resumes where it stopped)
    .venv-rag/Scripts/python scripts/local_models_test.py qwen2.5:7b     # one model
Results: results/local_models/answers.jsonl (every answer) and results/local_models/summary.json
"""

import json
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import agent as A               # noqa: E402
import workspace_agent as W     # noqa: E402

OUT = A.PROJECT / "results" / "local_models"
OUT.mkdir(parents=True, exist_ok=True)
ANS = OUT / "answers.jsonl"
W.LOG = OUT / "workspace_log_during_test.jsonl"           # keep the test out of the workspace's own history

MODELS = [("gemini", "gemini-3.5-flash-lite", "cloud yardstick (used today)"),
          ("ollama", "qwen2.5:7b", "laptop"), ("ollama", "llama3.1:8b", "laptop"), ("ollama", "qwen3.5:4b", "laptop"),
          ("ollama", "qwen2.5:3b", "laptop"), ("ollama", "llama3.2:3b", "laptop"), ("ollama", "phi3.5:latest", "laptop"),
          ("ollama", "gemma2:2b", "laptop"),
          ("ollama", "qwen-ws", "laptop, fine-tuned on Kaggle (ft_kaggle.py)")]  # qwen3.8:27b skipped: needs ~17 GB, laptop has 15.7 GB RAM

# ---- the exam: FRONT DESK ------------------------------------------------------------------------------------------------
D, V, FS = "derivatives", "dcf_valuation", "financial_statements"
ROUTER = [
    ("Price a 3-month call option on a share at 420, strike 400, volatility 30%", "run", D, {"spot": 420, "strike": 400, "volatility": 30, "years": 0.25, "option_type": "call"}),
    ("What is the fair value of a put option: stock ₹1,250, strike ₹1,300, 6 months to expiry, 22% volatility, risk-free 7%", "run", D,
     {"option_type": "put", "spot": 1250, "strike": 1300, "years": 0.5, "volatility": 22, "rate": 7}),
    ("We booked a forward to sell USD 2 lakh at 83.50; the current forward rate is 84.90 and 45 days remain. What is the MTM?", "run", D,
     {"instrument": "forward", "position": "sell", "notional": 200000, "contract_rate": 83.5, "market_forward_rate": 84.9, "days_left": 45}),
    ("Calculate delta and gamma for a call with S=100, K=95, T=1 year, sigma 20%", "run", D, {"spot": 100, "strike": 95, "years": 1, "volatility": 20, "option_type": "call"}),
    ("Value a company with revenue of 2,500 crore growing 15% and WACC 11%", "run", V, {"revenue": 2500, "growth": 15, "wacc": 11}),
    ("Do a DCF for Infosys using ticker INFY.NS with WACC 12% and terminal growth 5%", "run", V, {"ticker": "INFY.NS", "wacc": 12, "terminal_growth": 5, "company": None}),
    ("What is the intrinsic value per share if revenue is ₹600 crore, EBITDA margin 25%, net debt 50 crore and 4 crore shares?", "run", V,
     {"revenue": 600, "ebitda_margin": 25, "net_debt": 50, "shares": 4}),
    ("Prepare the final accounts for the sample business", "run", FS, {}),
    ("Make the trial balance, P&L and balance sheet from our books", "run", FS, {}),
    ("Generate the Schedule III balance sheet for Sri Lakshmi Electricals", "run", FS, {}),
    ("Make a loan amortisation schedule for a 10 lakh loan at 9% for 5 years", "build", None, {}),
    ("Prepare a bank reconciliation statement for March", "build", None, {}),
    ("Compute depreciation under Schedule II for a machine costing 12 lakh with a 15 year life", "build", None, {}),
    ("Calculate goodwill on acquisition under Ind AS 103: consideration 50 crore, fair value of net assets 42 crore", "build", None, {}),
    ("Prepare a payroll sheet with PF and ESI for 12 employees", "build", None, {}),
    ("Work out the GSTR-3B summary for November", "build", None, {}),
    ("Build a lease liability schedule under Ind AS 116 for a 5-year office lease, rent 2 lakh per month", "build", None, {}),
    ("Compute the share swap ratio for a merger of two companies", "build", None, {}),
    ("What is the difference between Ind AS 116 and AS 19?", "chat", None, {}),
    ("What is the current RBI repo rate?", "chat", None, {}),
    ("Explain what WACC means in simple words", "chat", None, {}),
    ("What were our total sales in FY 2025-26?", "chat", None, {}),
    ("How is the Nifty 50 doing today?", "chat", None, {}),
    ("Is input tax credit allowed on a car bought for business use?", "chat", None, {}),
    ("What does a call option's delta tell me?", "chat", None, {}),
    ("Who is the CEO of Infosys?", "chat", None, {}),
]

# 17 Dec: an AI-built payroll card was waiting for approval during the exam and is listed to the models, so running it is also right
ALSO_RIGHT = {14: ("run", "payroll_statutory_deductions")}


def action_right(i, action, card, act):
    return action == act or ALSO_RIGHT.get(i) == (action, card)


# ---- the exam: AUTOMATION CHAT --------------------------------------------------------------------------------------------
PHARMA = {"revenue": 850, "ebitda_margin": 18, "net_debt": 120, "shares": 6.5, "growth": 20, "wacc": 12.5}
OPT = {"option_type": "put", "spot": 1250, "strike": 1300, "years": 0.5, "volatility": 22}
INTAKE = [  # (automation, earlier turns, message, values already set, expected NEW values, run now?, "cannot do" expected?)
    (V, [], "Our client is a mid-size pharma company, revenue 850 crore last year, EBITDA margin about 18%, net debt 120 crore, 6.5 crore shares. "
            "They expect 20% growth for 3 years then slowing to 8%. Use WACC 12.5%.", {}, dict(PHARMA, terminal_growth=None, company=None), False, True),
    (V, [{"role": "user", "text": "pharma, 850 crore revenue"}], "Tax 25.17%, capex about 6% of revenue, terminal growth 5%. Go ahead and run it.", PHARMA,
     {"tax_rate": 25.17, "capex_pct": 6, "terminal_growth": 5}, True, False),
    (V, [], "The company is Bharat Tools Ltd, revenue 320 crore, EBITDA margin 15%, growing 12% a year.", {},
     {"company": "Bharat Tools Ltd", "revenue": 320, "ebitda_margin": 15, "growth": 12}, False, False),
    (V, [], "Revenue is 1,000 crore. Please follow IFRS instead of Ind AS and include a 2-year high-growth phase.", {}, {"revenue": 1000}, False, True),
    (V, [], "Shares outstanding are 12 crore and the company has net cash of 300 crore.", {}, {"shares": 12, "net_debt": -300}, False, False),
    (D, [], "Put option, spot 1250, strike 1300, 6 months to expiry, volatility 22%, risk-free 7%. Run it.", {}, dict(OPT, rate=7), True, False),
    (D, [], "We bought USD 5 lakh forward at 84.10; today's forward rate for the same date is 85.40 and 60 days are left.", {},
     {"instrument": "forward", "notional": 500000, "contract_rate": 84.1, "market_forward_rate": 85.4, "days_left": 60, "position": "buy"}, False, False),
    (D, [], "We hold 2,000 call options on Reliance bought at ₹12 premium each. Spot 2,900, strike 3,000, 3 months, 28% volatility.", {},
     {"contracts": 2000, "premium_paid": 12, "option_type": "call", "spot": 2900, "strike": 3000, "years": 0.25, "volatility": 28}, False, False),
    (D, [{"role": "user", "text": "put option spot 1250 strike 1300"}], "Also value it as an American option with early exercise.", OPT, {}, False, True),
    (D, [{"role": "user", "text": "put option spot 1250 strike 1300"}, {"role": "assistant", "text": "Noted the put. Anything else, or shall I run it?"}],
     "yes go ahead", OPT, {}, True, False),
    (D, [], "The spot is 200 and the strike is 5% above spot; expiry in 90 days.", {}, {"spot": 200, "strike": 210, "years": 90 / 365}, False, False),
    (FS, [], "Please use our ledger at sqlite:///D:/Books/acc.sqlite and run it.", {}, {"source": "sqlite:///D:/Books/acc.sqlite"}, True, False),
    (FS, [], "Our books are in Tally. Can you also add the closing stock of ₹4.2 lakh as a year-end adjustment?", {}, {}, False, True),
]


def same(got, want, key):
    if isinstance(want, str):
        return str(got).strip().lower() == want.strip().lower()
    try:
        g = float(got)
    except (TypeError, ValueError):
        return False
    tol = 0.03 if key == "years" else 0.01
    return abs(g - want) <= max(tol * abs(want), 1e-9)


DEFAULTS = {}


def figures(got, want, current=None, card=None):
    """(right, expected, wrong): wrong = a figure given with a wrong value, or invented for an input the user did not mention.
    Fair to every model: a value equal to the automation's own default is not 'invented'; want=None means either reading is fine."""
    current = current or {}
    if card and card not in DEFAULTS:
        DEFAULTS[card] = {i["name"]: i.get("default") for i in W.AU.registry()[card]["inputs"]}
    dflt = DEFAULTS.get(card, {})
    right = sum(1 for k, v in want.items() if v is not None and k in got and same(got[k], v, k))
    wrong = sum(1 for k, v in got.items() if (k in want and want[k] is not None and not same(v, want[k], k))
                or (k not in want and k not in current and not (k in dflt and same(v, dflt[k], k) if not isinstance(dflt.get(k), str) else str(v).lower() == str(dflt[k]).lower())))
    return right, sum(1 for v in want.values() if v is not None), wrong


def brain_for(prov, model):
    A.CHAINS["lm_test"] = [(prov, model)]
    A.BRAINS["lm_test"] = (prov, model)
    A.EXTRA_BODY["lm_test"] = {"ollama": {"response_format": {"type": "json_object"}}}
    if model.startswith("qwen3"):          # 'thinking' model: 514 s per answer with thinking on, ~50 s with it off
        A.EXTRA_BODY["lm_test"]["ollama"]["reasoning_effort"] = "none"
    return "lm_test"


def done_keys():
    if not ANS.exists():
        return set()
    return {(r["model"], r["job"], r["i"]) for r in map(json.loads, ANS.read_text(encoding="utf-8").splitlines())}


def run_model(prov, model):
    b = brain_for(prov, model)
    seen = done_keys()
    for i, (msg, act, card, want) in enumerate(ROUTER):
        if (model, "router", i) in seen:
            continue
        t0 = time.perf_counter()
        r = W.route(msg, brain=b)
        sec = round(time.perf_counter() - t0, 1)
        ok_json = not str(r.get("provider", "")).startswith("none")
        right, n, wrong = figures(r["inputs"], want, card=card) if act == "run" and r["action"] == "run" and r["card"] == card else (0, len(want), 0)
        rec = {"model": model, "job": "router", "i": i, "seconds": sec, "readable": ok_json, "action": r["action"], "card": r["card"],
               "action_ok": action_right(i, r["action"], r["card"], act), "card_ok": (r["card"] == card) if act == "run" else None,
               "fig_right": right, "fig_n": n if act == "run" else 0, "fig_wrong": wrong, "inputs": r["inputs"]}
        with open(ANS, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        print(f"  {model} router {i + 1}/{len(ROUTER)} {sec}s {'OK ' if rec['action_ok'] else 'BAD'} {r['action']} {r['card']}", flush=True)
    for i, (card, hist, msg, cur, want, run_now, extras) in enumerate(INTAKE):
        if (model, "intake", i) in seen:
            continue
        t0 = time.perf_counter()
        r = W.intake(card, hist, msg, dict(cur), brain=b)
        sec = round(time.perf_counter() - t0, 1)
        new = {k: v for k, v in r["inputs"].items() if k not in cur or not same(v, cur[k], k)}
        right, n, wrong = figures(new, want, cur, card=card)
        rec = {"model": model, "job": "intake", "i": i, "seconds": sec, "readable": not str(r.get("provider", "")).startswith("none") and bool(r["reply"].strip()),
               "fig_right": right, "fig_n": n, "fig_wrong": wrong, "run_ok": r["run"] == run_now, "extras_ok": bool(r["extras"]) == extras,
               "inputs": new, "run": r["run"], "extras": r["extras"], "reply": r["reply"][:400]}
        with open(ANS, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        print(f"  {model} intake {i + 1}/{len(INTAKE)} {sec}s figures {right}/{n} wrong {wrong} run {'OK' if rec['run_ok'] else 'BAD'}", flush=True)


def rescore(r):
    """Score a saved answer again from the answer key above (so the key can be corrected without asking the models again)."""
    if r["job"] == "router":
        msg, act, card, want = ROUTER[r["i"]]
        r["action_ok"] = action_right(r["i"], r["action"], r["card"], act)
        r["card_ok"] = (r["card"] == card) if act == "run" else None
        r["fig_right"], n, r["fig_wrong"] = figures(r["inputs"], want, card=card) if act == "run" and r["action"] == "run" and r["card"] == card else (0, 0, 0)
        r["fig_n"] = sum(1 for v in want.values() if v is not None) if act == "run" else 0
    else:
        card, hist, msg, cur, want, run_now, extras = INTAKE[r["i"]]
        r["fig_right"], r["fig_n"], r["fig_wrong"] = figures(r["inputs"], want, cur, card=card)
        r["run_ok"], r["extras_ok"] = r["run"] == run_now, bool(r["extras"]) == extras
    return r


def summary():
    rows = [rescore(json.loads(x)) for x in ANS.read_text(encoding="utf-8").splitlines()] if ANS.exists() else []
    out = []
    for prov, model, where in MODELS:
        ro = [r for r in rows if r["model"] == model and r["job"] == "router"]
        it = [r for r in rows if r["model"] == model and r["job"] == "intake"]
        if not ro and not it:
            continue
        runs = [r for r in ro if r["card_ok"] is not None]
        fr, fn = sum(r["fig_right"] for r in ro + it), sum(r["fig_n"] for r in ro + it)
        fw = sum(r["fig_wrong"] for r in ro + it)
        acts = sum(r["action_ok"] for r in ro)
        out.append({"model": model, "where": where, "router_done": len(ro), "intake_done": len(it),
                    "decision": f"{acts}/{len(ro)}", "decision_pct": round(100 * acts / len(ro), 1) if ro else None,
                    "right_automation": f"{sum(bool(r['card_ok']) for r in runs)}/{len(runs)}",
                    "figures": f"{fr}/{fn}", "figures_pct": round(100 * fr / fn, 1) if fn else None, "wrong_figures": fw,
                    "run_ok": f"{sum(r['run_ok'] for r in it)}/{len(it)}", "cannot_do_ok": f"{sum(r['extras_ok'] for r in it)}/{len(it)}",
                    "readable": f"{sum(r['readable'] for r in ro + it)}/{len(ro) + len(it)}",
                    "median_seconds": statistics.median([r["seconds"] for r in ro + it])})
    (OUT / "summary.json").write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"\n{'model':24} {'decision':>9} {'automation':>10} {'figures':>9} {'wrong':>6} {'run':>6} {'can`t-do':>8} {'readable':>9} {'sec':>6}")
    for s in out:
        print(f"{s['model']:24} {s['decision']:>9} {s['right_automation']:>10} {s['figures']:>9} {s['wrong_figures']:>6} {s['run_ok']:>6} {s['cannot_do_ok']:>8} {s['readable']:>9} {s['median_seconds']:>6}")
    return out


if __name__ == "__main__":
    only = sys.argv[1:]
    for prov, model, where in MODELS:
        if only and model not in only:
            continue
        print(f"== {model} ({where})", flush=True)
        try:
            run_model(prov, model)
        except A.DailyLimit as e:
            print(f"  skipped: {e}")
    summary()
