"""
ft_data.py - practice questions WITH correct answers for fine-tuning Qwen 2.5 7B (Kaggle) on the workspace's two simple AI jobs:
  * FRONT DESK (router): message -> run / build / chat, which automation, which figures
  * AUTOMATION CHAT (intake): conversation -> figures, questions, "cannot do" notes, run now?, reply

Every answer is written by CODE from the figures it put into the question, so the answers are right by construction.
The prompts are the workspace's own (W.ROUTER_SYS, W.intake_prompt), so the model learns exactly the job it will do.
The 39 exam questions (local_models_test.py) are NOT used: any practice question too similar to one of them is dropped,
so the exam stays a fair test of what the model learned.

    .venv-rag/Scripts/python scripts/ft_data.py          ->  data/finetune/train.jsonl, valid.jsonl, stats.json
"""

import difflib
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import workspace_agent as W        # noqa: E402
import local_models_test as T      # noqa: E402

PROJECT = Path(__file__).resolve().parents[1]
OUT = PROJECT / "data" / "finetune"
rnd = random.Random(2026)
REG = W.AU.registry()
READY = {k: v for k, v in REG.items() if k in ("derivatives", "dcf_valuation", "financial_statements")}
PAYROLL = REG.get("payroll_statutory_deductions")
D, V, FS, PR = "derivatives", "dcf_valuation", "financial_statements", "payroll_statutory_deductions"
EXAM = [m for m, *_ in T.ROUTER] + [m for _, _, m, *_ in T.INTAKE]


def pick(*xs):
    return rnd.choice(xs)


def num(x):
    """412.0 -> 412, 0.25 stays 0.25 (answers look the way a person writes them)."""
    x = round(float(x), 4)
    return int(x) if x == int(x) else x


def money(x):
    """A figure written the many ways Indian users write it."""
    s = W.AU.inr(x, 0) if x == int(x) else W.AU.inr(x, 2)
    return pick(s, s, f"₹{s}", f"Rs {s}", f"Rs. {s}", str(num(x)))


def pct(x):
    return pick(f"{num(x)}%", f"{num(x)}%", f"{num(x)} %", f"{num(x)} percent", f"{num(x)} per cent")


# ---- time to expiry: months / days / years, written in words; the answer is in years -----------------------------------------
def expiry():
    kind = pick("m", "m", "d", "y")
    if kind == "m":
        m = pick(1, 2, 3, 3, 6, 6, 9, 12, 18)
        return pick(f"{m} months", f"{m}-month", f"{m} month") if m != 1 else pick("1 month", "one month"), m / 12
    if kind == "d":
        d = pick(30, 45, 60, 90, 120, 180, 270)
        return f"{d} days", d / 365
    y = pick(1, 1, 2, 0.5)
    return pick(f"{num(y)} year" + ("s" if y > 1 else ""), f"T={num(y)}"), y


# =================================================================================================================================
# FRONT DESK: run (with figures) / build / chat
# =================================================================================================================================
def option_case():
    spot = pick(45, 98, 120, 250, 380, 515, 760, 1180, 1640, 2240, 3150, 4425, 87.5, 640)
    ot = pick("call", "put")
    st = num(round(spot * pick(0.9, 0.95, 1, 1.05, 1.1, 1.2) / 5) * 5 or spot)
    ex, yrs = expiry()
    vol = pick(15, 18, 20, 22, 24, 26, 30, 35, 40, 45)
    want = {"option_type": ot, "spot": num(spot), "strike": st, "years": num(yrs), "volatility": vol}
    extra = []
    if rnd.random() < 0.4:
        r = pick(6, 6.5, 7, 7.25, 7.5, 8)
        want["rate"] = r
        extra.append(pick(f"risk-free rate {pct(r)}", f"r = {pct(r)}", f"interest rate {pct(r)}"))
    if rnd.random() < 0.2:
        q = pick(1, 1.5, 2, 3)
        want["dividend_yield"] = q
        extra.append(f"dividend yield {pct(q)}")
    if rnd.random() < 0.25:
        c = pick(100, 250, 500, 750, 1000, 2500, 5000)
        want["contracts"] = c
        extra.append(pick(f"we hold {W.AU.inr(c, 0)} of them", f"for {W.AU.inr(c, 0)} options", f"position of {c} options"))
    if rnd.random() < 0.2:
        pr = pick(4, 8.5, 12, 15, 22, 35)
        want["premium_paid"] = pr
        extra.append(pick(f"premium paid {money(pr)} each", f"bought at a premium of {money(pr)}"))
    tail = (", " + ", ".join(extra)) if extra else ""
    s, k = money(spot), money(st)
    msg = pick(
        f"Price a {ex} {ot} option: spot {s}, strike {k}, volatility {pct(vol)}{tail}",
        f"What is the Black-Scholes value of a {ot} with S={num(spot)}, K={st}, {ex}, sigma {pct(vol)}{tail}?",
        f"Value a European {ot} on a stock trading at {s}. Strike {k}, expiry {ex}, vol {pct(vol)}{tail}.",
        f"Find the fair value and Greeks of a {ot} option - share price {s}, exercise price {k}, {ex} to maturity, {pct(vol)} volatility{tail}",
        f"{ot} option, spot {s}, strike {k}, {ex}, implied volatility {pct(vol)}{tail}. What's it worth?",
        f"Need the premium for a {ex} {ot}: underlying at {s}, strike {k}, annual volatility {pct(vol)}{tail}",
        f"Calculate delta, gamma and vega for a {ot} - S {num(spot)}, K {st}, time {ex}, volatility {pct(vol)}{tail}",
    )
    return msg, "run", D, want, "An option to value: the derivatives card prices options."


def forward_case():
    cur = pick("USD", "USD", "EUR", "GBP", "JPY", "AED")
    amt_l = pick(1, 2, 2.5, 5, 7.5, 10, 12, 20, 25, 50)
    if rnd.random() < 0.6:
        amt_txt, amt = f"{cur} {num(amt_l)} lakh", amt_l * 1e5
    else:
        m = pick(0.5, 1, 1.5, 2, 3)
        amt_txt, amt = pick(f"{cur} {num(m)} million", f"{num(m)} million {cur}"), m * 1e6
    base = {"USD": 84, "EUR": 91, "GBP": 107, "JPY": 0.56, "AED": 22.9}[cur]
    k = round(base * pick(0.98, 0.99, 1.0, 1.01), 2)
    mk = round(k * pick(0.985, 0.99, 1.006, 1.012, 1.02), 2)
    days = pick(15, 30, 45, 60, 75, 90, 120, 180)
    pos = pick("buy", "sell")
    verb = {"buy": pick("buy", "purchase"), "sell": pick("sell", "deliver")}[pos]
    want = {"instrument": "forward", "position": pos, "notional": num(amt), "contract_rate": num(k), "market_forward_rate": num(mk), "days_left": days}
    msg = pick(
        f"We booked a forward contract to {verb} {amt_txt} at {num(k)}. Today's forward rate for that date is {num(mk)} with {days} days left. MTM please.",
        f"Mark to market our {cur} forward: we agreed to {verb} {amt_txt} at ₹{num(k)}, market forward now {num(mk)}, {days} days to settlement",
        f"Fair value of an FX forward - {pos} {amt_txt}, contracted rate {num(k)}, current forward {num(mk)}, settles in {days} days",
        f"Our exporter client has a forward to {verb} {amt_txt} @ {num(k)}; the {days}-day forward is now {num(mk)}. What's the gain or loss?",
        f"Revalue the forward cover: {amt_txt}, booked at {num(k)} to {verb}, today's rate for the same maturity {num(mk)}, {days} days remaining",
    )
    return msg, "run", D, want, "An FX forward to revalue: the derivatives card does forwards."


COMPANIES = ["Shree Cement Works", "Apex Auto Parts", "Kaveri Foods", "Navratna Textiles", "Ganga Logistics", "Deccan Pharma Labs",
             "Sahyadri Solar", "Vasudha Agro", "Meridian Software", "Orion Chemicals", "Patel Engineering Works", "Mahalakshmi Jewellers",
             "Coastal Seafoods", "Indus Polymers", "Trident Hospitals"]
TICKERS = ["TCS.NS", "HDFCBANK.NS", "RELIANCE.NS", "ITC.NS", "ASIANPAINT.NS", "SUNPHARMA.NS", "WIPRO.NS", "LT.NS", "MARUTI.NS", "TITAN.NS"]


def dcf_case():
    want, parts = {}, []
    if rnd.random() < 0.25:
        t = pick(*TICKERS)
        want["ticker"] = t
        parts.append(pick(f"ticker {t}", f"using {t} figures", f"NSE ticker {t}"))
    else:
        rev = pick(45, 120, 320, 480, 750, 1200, 1850, 2600, 4200, 9800)
        want["revenue"] = rev
        parts.append(pick(f"revenue of {W.AU.inr(rev, 0)} crore", f"₹{W.AU.inr(rev, 0)} crore revenue", f"sales {W.AU.inr(rev, 0)} cr",
                          f"turnover Rs {W.AU.inr(rev, 0)} crore"))
        if rnd.random() < 0.3:
            c = pick(*COMPANIES)
            want["company"] = c
            parts.insert(0, pick(f"for {c}", f"of {c}"))
    opts = [("growth", pick(6, 8, 10, 12, 14, 15, 18, 20, 25), lambda v: pick(f"growing {pct(v)}", f"growth {pct(v)} a year", f"{pct(v)} sales growth")),
            ("ebitda_margin", pick(10, 12, 15, 18, 20, 22, 25, 30), lambda v: pick(f"EBITDA margin {pct(v)}", f"{pct(v)} EBITDA margin")),
            ("wacc", pick(10, 10.5, 11, 11.5, 12, 12.5, 13, 14), lambda v: pick(f"WACC {pct(v)}", f"discount rate {pct(v)}", f"cost of capital {pct(v)}")),
            ("terminal_growth", pick(3, 4, 4.5, 5, 5.5, 6), lambda v: pick(f"terminal growth {pct(v)}", f"long-term growth {pct(v)}")),
            ("tax_rate", pick(25.17, 25.17, 22, 30), lambda v: f"tax rate {pct(v)}"),
            ("capex_pct", pick(3, 4, 5, 6, 8), lambda v: pick(f"capex {pct(v)} of revenue", f"capital expenditure {pct(v)} of sales")),
            ("dep_pct", pick(2, 3, 4, 5), lambda v: f"depreciation {pct(v)} of revenue"),
            ("nwc_pct", pick(5, 8, 10, 12, 15), lambda v: f"working capital {pct(v)} of incremental revenue"),
            ("years", pick(3, 5, 7, 10), lambda v: pick(f"{v}-year forecast", f"forecast for {v} years")),
            ("shares", pick(2, 4.5, 6, 8, 10, 12, 25), lambda v: pick(f"{num(v)} crore shares", f"shares outstanding {num(v)} crore"))]
    for k, v, say in rnd.sample(opts, rnd.randint(1, 5)):
        want[k] = v
        parts.append(say(v))
    if rnd.random() < 0.4:
        nd = pick(-400, -150, -60, 30, 80, 150, 250, 600)
        want["net_debt"] = nd
        parts.append(f"net cash of {abs(nd)} crore" if nd < 0 else pick(f"net debt {nd} crore", f"net borrowings of ₹{nd} crore"))

    body = ", ".join(parts)
    msg = pick(f"Do a DCF valuation {body}", f"Value the company: {body}", f"What is the equity value per share {body}?",
               f"Run a discounted cash flow model {body}", f"Estimate the intrinsic value - {body}", f"Can you value this business? {body}")
    return msg, "run", V, want, "A company valuation: the DCF card does it."


def fs_case(with_link=False):
    want = {}
    msg = pick("Prepare the final accounts", "Make the balance sheet and profit and loss account", "Draw up the financial statements for the year",
               "I need Schedule III statements", "Prepare the trial balance and final accounts", "Generate P&L and balance sheet",
               "Close the books and give me the year-end statements", "Make the statement of profit and loss for FY 2025-26",
               "Build the balance sheet from the journal", "Can you prepare financial statements from the ledger?")
    msg += pick("", " for the sample company", " from our books", " please", " for the demo business", " for my client")
    if with_link:
        link = pick("sqlite:///D:/Accounts/ledger.sqlite", "D:\\Client Files\\FY26\\daybook.xlsx", "C:/Users/Office/Documents/trial balance.csv",
                    "https://example.com/exports/journal_2026.csv", "E:\\Tally Export\\DayBook.xml", "sqlite:///C:/data/books 2026/acc.db")
        want["source"] = link
        msg += pick(f" - the data is at {link}", f". File: {link}", f" using {link}")
    return msg, "run", FS, want, "Financial statements from books: the statements card does it."


def payroll_case():
    n = pick(5, 8, 15, 22, 40, 65, 120)
    want = {"num_employees": n}
    msg = pick(f"Make the salary sheet with PF and ESI for {n} employees", f"Payroll for {n} staff with statutory deductions",
               f"Compute PF, ESI and professional tax for our {n} workers")
    if rnd.random() < 0.5:
        b = pick(12000, 15000, 18000, 21000)
        want["basic_salary"] = b
        msg += f", basic {money(b)}"
    return msg, "run", PR, want, "Payroll with statutory deductions: the payroll card does it."


BUILD = [
    "Make an EMI schedule for a home loan of {L} lakh at {r}% for {y} years", "Prepare a loan repayment table: {L} lakh, {r}% interest, {y} years",
    "Prepare a bank reconciliation statement for {mon}", "Reconcile our bank book with the bank statement for {mon}",
    "Compute depreciation on the WDV method for assets worth {L} lakh", "Prepare a fixed asset register with depreciation under the Companies Act",
    "Build a cash flow statement using the indirect method", "Prepare a cash budget for the next 6 months",
    "Calculate the deferred tax liability for this year", "Compute the advance tax instalments for a company with profit of {L} lakh",
    "Make a GST reconciliation between GSTR-2B and our purchase register", "Prepare the TDS computation on rent and professional fees for {mon}",
    "Do a ratio analysis of our last 3 years' accounts", "Prepare an ageing analysis of debtors", "Make an inventory valuation using FIFO and weighted average",
    "Compute provision for doubtful debts at 5% of debtors above 180 days", "Prepare a budget vs actual variance report",
    "Calculate break-even point and margin of safety for our product", "Prepare a standard costing variance analysis",
    "Build an NPV and IRR analysis for a project costing {L} lakh", "Make a capital budgeting model with payback period",
    "Value a bond with face value 1,000, coupon {r}% and {y} years to maturity", "Calculate yield to maturity of a corporate bond",
    "Value an interest rate swap: notional {C} crore, fixed {r}%, {y} years", "Compute 1-day 99% Value at Risk for our equity portfolio",
    "Prepare a hedge effectiveness test for our forex hedges", "Build an LBO model for a target with EBITDA of {C} crore",
    "Do a merger accretion/dilution analysis", "Compute the swap ratio based on EPS and market price", "Estimate merger synergies and their NPV",
    "Prepare consolidated financial statements for a parent and its subsidiary", "Calculate goodwill on acquiring 80% of a company for {C} crore",
    "Compute the purchase price allocation for an acquisition", "Prepare a lease schedule under Ind AS 116 for a {y}-year lease",
    "Calculate the right-of-use asset and lease liability for rent of {L} lakh a year", "Prepare an ESOP expense schedule under Ind AS 102",
    "Make a working capital requirement estimate", "Prepare a cost sheet for a manufacturing unit", "Compute income tax for an individual earning {L} lakh",
    "Make a monthly MIS report from our sales data", "Prepare a petty cash book template", "Build a 3-statement financial model",
    "Calculate the EBITDA bridge between two years", "Prepare a sensitivity table for our project NPV", "Compute the cost of equity using CAPM",
    "Prepare a statement of changes in equity", "Make a sales commission calculator", "Compute the gratuity liability for our employees",
    "Prepare a schedule of related party transactions", "Compute interest on delayed payment to MSME suppliers",
]
CHAT = [
    "What is the difference between {a} and {b}?", "Explain {c} in simple words", "What does {c} mean?", "Why is {c} important for a CFO?",
    "Is {c} the same as {d}?", "Give me an example of {c}",
]
CONCEPTS = ["deferred tax", "goodwill", "working capital", "EBITDA", "free cash flow", "terminal value", "beta", "implied volatility",
            "vega", "theta", "a forward premium", "hedge accounting", "Ind AS 109", "Ind AS 115", "revenue recognition", "materiality",
            "going concern", "contingent liability", "provision", "the matching principle", "accrual accounting", "a trial balance",
            "a suspense account", "the reverse charge mechanism", "input tax credit", "TDS", "the CARO report", "a qualified audit opinion",
            "the current ratio", "ROCE", "EV/EBITDA", "an option's gamma", "put-call parity", "a swap", "the cost of capital"]
CHAT_FIXED = ["What is today's USD to INR rate?", "How did Sensex close yesterday?", "What is the GST rate on restaurant services?",
              "When is the due date for filing GSTR-1?", "Which customer owes us the most?", "What was our gross profit last year?",
              "How much cash did we have at the end of March?", "What is the latest CPI inflation in India?", "Who regulates mutual funds in India?",
              "Should a small company adopt Ind AS?", "Is it better to lease or buy a car for the business?", "What is the TDS rate on contractor payments?",
              "What did the RBI announce in its last policy?", "How many days of credit do our suppliers give us?", "What are our top 5 expenses?",
              "Can you summarise Ind AS 116 for me?", "What's the share price of TCS right now?", "Is depreciation a cash expense?",
              "Why does a call option lose value as expiry approaches?", "How should I treat an advance from a customer?",
              "What happened to gold prices this week?", "Which accounting standard covers inventories?", "Hi, what can you do?",
              "Thanks, that was helpful", "Which is better for valuation, DCF or multiples?", "How do I read a balance sheet?"]


def build_case():
    t = pick(*BUILD).format(L=pick(5, 8, 12, 25, 40, 60), r=pick(8, 8.5, 9, 9.5, 10.5, 11), y=pick(3, 5, 7, 10, 15, 20),
                            mon=pick("April", "June", "September", "December", "January", "March"), C=pick(5, 20, 50, 120, 300))
    t = pick("", "", "Please ", "Can you ", "I need you to ", "Could you ", "Help me ") + (t[0].lower() + t[1:] if rnd.random() < 0.5 else t)
    t += pick("", "", " in Excel", " for FY 2025-26", ".", " with formulas", " for our client")
    return t, "build", None, {}, "No existing card does this, so it needs a new automation."


def chat_case():
    if rnd.random() < 0.5:
        a, b = rnd.sample(CONCEPTS, 2)
        t = pick(*CHAT).format(a=a, b=b, c=a, d=b)
    else:
        t = pick(*CHAT_FIXED)
    t = pick("", "", "Quick question: ", "Hey, ", "Tell me, ") + t
    return t, "chat", None, {}, "A question to answer, not a calculation to run."


def cards_for(with_payroll):
    reg = dict(READY)
    if with_payroll and PAYROLL:
        reg[PR] = PAYROLL
    return reg


ROUTER_QUOTA = {"opt": 360, "fwd": 200, "dcf": 380, "fs": 60, "fsl": 100, "pay": 70, "build": 380, "chat": 450}


def router_example(kind=None):
    with_payroll = rnd.random() < 0.4
    kind = kind or rnd.choice(list(ROUTER_QUOTA))
    msg, act, card, want, why = {"opt": option_case, "fwd": forward_case, "dcf": dcf_case, "fs": fs_case, "fsl": lambda: fs_case(True),
                                 "pay": payroll_case, "build": build_case, "chat": chat_case}[kind]()
    if card == PR and not with_payroll:            # no payroll card on the list -> it has to be built
        act, card, want, why = "build", None, {}, "No card on the list does payroll, so it needs a new automation."
    if rnd.random() < 0.15:
        msg = msg.lower()
    ans = {"action": act, "card": card, "inputs": want, "why": why}
    return {"job": "router", "kind": kind, "system": W.ROUTER_SYS.format(cards=W.cards_text(cards_for(with_payroll))), "user": msg, "answer": ans}


# =================================================================================================================================
# AUTOMATION CHAT
# =================================================================================================================================
GO = ["Run it.", "Go ahead.", "Please run.", "Proceed.", "Yes, run it now.", "Do it.", "Go.", "Run the numbers please.", "OK, go ahead and calculate."]
EXTRAS = {
    V: ["use IFRS instead of Ind AS", "add a two-stage growth model", "add a Monte Carlo simulation", "show a comparable companies valuation too",
        "use US GAAP", "do quarterly forecasts", "add a scenario analysis with bull and bear cases", "include an APV valuation"],
    D: ["value it as an American option with early exercise", "price it with a Monte Carlo simulation", "treat it as a barrier option",
        "price an Asian option on the average price", "prepare the hedge accounting documentation", "value an interest rate swap too"],
    FS: ["add the closing stock of ₹{x} lakh as a year-end adjustment", "post a depreciation entry of ₹{x} lakh", "prepare consolidated statements with our subsidiary",
         "make the cash flow statement by the direct method", "write the notes to accounts", "prepare the statements in IFRS format"],
}
IMPORTANT = {V: ["revenue", "wacc", "growth", "ebitda_margin", "shares"], "opt": ["spot", "strike", "years", "volatility"],
             "fwd": ["notional", "contract_rate", "market_forward_rate", "days_left"]}
QUESTION = {"revenue": "What is the latest annual revenue (in ₹ crore)?", "wacc": "What discount rate (WACC) should I use?",
            "growth": "What revenue growth do you expect each year?", "ebitda_margin": "What is the EBITDA margin?",
            "shares": "How many shares are outstanding (in crore)?", "spot": "What is the share price today?", "strike": "What is the strike price?",
            "years": "When does the option expire?", "volatility": "What volatility should I use?", "notional": "What is the foreign currency amount?",
            "contract_rate": "At what rate was the forward booked?", "market_forward_rate": "What is today's forward rate for the same date?",
            "days_left": "How many days are left to settlement?"}
LABEL = {i["name"]: i["label"].split(" (")[0] for m in READY.values() for i in m["inputs"]}


def say_value(k, v):
    if k in ("revenue", "net_debt"):
        return f"{LABEL[k].lower()} ₹{W.AU.inr(abs(v) if k == 'net_debt' and v < 0 else v, 0)} crore" if not (k == "net_debt" and v < 0) else f"net cash ₹{W.AU.inr(-v, 0)} crore"
    if k == "notional":
        return f"amount {W.AU.inr(v, 0)}"
    if k == "years" and isinstance(v, (int, float)):
        return f"expiry {num(v)} years"
    if k in ("source",):
        return f"your books at {v}"
    meta_t = next((i["type"] for m in READY.values() for i in m["inputs"] if i["name"] == k), "")
    return f"{LABEL.get(k, k).lower()} {num(v)}%" if meta_t == "percent" else f"{LABEL.get(k, k).lower()} {v if isinstance(v, str) else W.AU.inr(v, 2).rstrip('0').rstrip('.')}"


def reply_for(new, questions, extras, run, card):
    got = ", ".join(say_value(k, v) for k, v in new.items()) if new else ""
    if run:
        r = (f"Running it now with {got}." if got else "Running it now with the figures we have.") + " Defaults cover anything not given."
    else:
        r = (f"Noted: {got}." if got else "Thanks, noted.") + " I'll use the standard defaults for anything else."
    if extras:
        r += " This automation can't yet " + extras[0].rstrip(".") + "; you can ask for a custom version to be built."
    if questions:
        r += " " + questions[0]
    if not run:
        r += " " + pick("Add any more details, files or links, or press Run.", "Tell me more if you like, or press Run.",
                        "Share any extra facts, files or links, or press Run.")
    return r


def intake_example():
    kind = rnd.choices(["dcf", "opt", "fwd", "fs", "followgo", "extra"], [26, 22, 14, 12, 12, 14])[0]
    history, current = [], {}
    run, extras = False, []
    if kind in ("dcf", "opt", "fwd") or (kind == "extra" and rnd.random() < 0.7):
        gen = {"dcf": dcf_case, "opt": option_case, "fwd": forward_case}.get(kind) or pick(dcf_case, option_case, forward_case)
        msg, _, card, want, _ = gen()
        msg = rnd.choice(["", "Hi. ", "For a client: ", "Okay - "]) + msg.split("? ")[0].rstrip("?.") + "."
        if rnd.random() < 0.35:                    # some figures were given in an earlier message
            keys = list(want)
            early = dict(rnd.sample(list(want.items()), max(1, len(keys) // 2))) if len(keys) > 1 else {}
            if early:
                current = dict(early)
                history = [{"role": "user", "text": "Earlier figures: " + ", ".join(say_value(k, v) for k, v in early.items())},
                           {"role": "assistant", "text": "Noted. Anything else, or shall I run it?"}]
                rest = {k: v for k, v in want.items() if k not in early}
                if rest:                           # the new message only repeats the remaining figures
                    msg = "Also: " + ", ".join(say_value(k, v) for k, v in rest.items()) + "."
                    want = rest
                else:
                    want = {}
                    msg = "That's all I have."
        if kind == "extra":
            ex = pick(*EXTRAS[card]).format(x=pick(2, 3.5, 4.2, 6))
            msg += " " + pick(f"Also, please {ex}.", f"Can you {ex}?", f"And {ex}.")
            extras = [ex]
        elif rnd.random() < 0.35:
            msg += " " + pick(*GO)
            run = True
    elif kind == "fs" or kind == "extra":
        card = FS
        if rnd.random() < 0.5:
            msg, _, _, want, _ = fs_case(True)
            if rnd.random() < 0.5:
                msg += " " + pick(*GO)
                run = True
        else:
            want = {}
            msg = pick("Our books are in Tally.", "We use Zoho Books for accounting.", "The ledger is with our CA.", "Our data is in Busy.")
            if kind == "extra" or rnd.random() < 0.5:
                ex = pick(*EXTRAS[FS]).format(x=pick(2, 3.5, 4.2, 6))
                msg += " " + pick(f"Please {ex}.", f"Can you {ex}?")
                extras = [ex]
    else:                                          # follow-up: the user only says go
        msg0, _, card, current, _ = pick(dcf_case, option_case, forward_case)()
        history = [{"role": "user", "text": msg0}, {"role": "assistant", "text": "Noted those figures. Add anything else, or shall I run it?"}]
        msg, want, run = pick("yes go ahead", "Yes please", "run it", "ok proceed", "go", "Looks good, run it", "that's all, calculate"), {}, True
    meta = REG[card]
    if card == D and want.get("instrument") == "forward":
        sub = "fwd"
    elif card == D:
        sub = "opt" if current.get("instrument") != "forward" else "fwd"
    else:
        sub = card
    have = set(current) | set(want)
    if card == V and "ticker" in have:
        have |= {"revenue", "ebitda_margin", "shares"}
    missing = [k for k in IMPORTANT.get(sub, []) if k not in have]
    questions = [QUESTION[k] for k in missing[:3]] if not run else []
    if card == FS and "source" not in have and not run:
        questions = [pick("Can you upload the books (Tally export, Excel, CSV) or share a file path or database link?",
                          "Please attach an export of the books, or give me the file path or link.")]
    ans = {"inputs": want, "questions": questions, "extras": extras, "run": run,
           "reply": reply_for(want, questions, extras, run, card)}
    system, user = W.intake_prompt(meta, history, msg, current)
    return {"job": "intake", "kind": kind, "card": card, "system": system, "user": user, "answer": ans}


def too_close(text):
    t = text.lower()
    return any(difflib.SequenceMatcher(None, t, e.lower()).ratio() > 0.75 for e in EXAM)


def main(n_intake=1100):
    OUT.mkdir(parents=True, exist_ok=True)
    rows, seen, dropped = [], set(), 0
    plan = [(lambda k=k: router_example(k), n) for k, n in ROUTER_QUOTA.items()] + [(intake_example, n_intake)]
    for make, n in plan:
        made = tries = 0
        while made < n and tries < n * 30:
            tries += 1
            ex = make()
            last = ex["user"].split("\nUser: ")[-1]
            key = (ex["job"], ex["user"])
            if key in seen:
                continue
            if too_close(last):
                dropped += 1
                continue
            seen.add(key)
            rows.append(ex)
            made += 1
    rnd.shuffle(rows)
    cut = int(len(rows) * 0.95)

    def to_chat(ex):
        return {"messages": [{"role": "system", "content": ex["system"]}, {"role": "user", "content": ex["user"]},
                             {"role": "assistant", "content": json.dumps(ex["answer"], ensure_ascii=False)}], "job": ex["job"], "kind": ex["kind"]}
    for name, part in (("train.jsonl", rows[:cut]), ("valid.jsonl", rows[cut:])):
        with open(OUT / name, "w", encoding="utf-8") as f:
            for ex in part:
                f.write(json.dumps(to_chat(ex), ensure_ascii=False) + "\n")
    stats = {"train": cut, "valid": len(rows) - cut, "dropped_too_close_to_exam": dropped,
             "kinds": {f"{j}:{k}": sum(1 for r in rows if r["job"] == j and r["kind"] == k) for j, k in sorted({(r["job"], r["kind"]) for r in rows})}}
    (OUT / "stats.json").write_text(json.dumps(stats, indent=1), encoding="utf-8")
    print(json.dumps(stats, indent=1))


if __name__ == "__main__":
    main()
