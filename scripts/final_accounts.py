"""
final_accounts.py - year-end data + the full accounting cycle for Sri Lakshmi Electricals, FY 2025-26.

    .venv-rag/Scripts/python scripts/final_accounts.py          # build year-end inputs, run the engine, write and open the report

Inputs it builds (data/synthetic/sri_lakshmi_electricals/yearend/):
    opening_balances.csv, fixed_asset_register.csv, stock_movements.csv, yearend_facts.json,
    yearend_notes.txt  (the same facts in plain English, as an accountant receives them - input for the AI methods in S5)
Outputs (results/final_accounts/ and reports/final_accounts.html):
    every trial balance, adjustment entries with working, Trading / P&L / Balance Sheet, Schedule III, cash flow, checks.
These outputs are the ANSWER KEY for S5; the researcher (a qualified accountant) reviews them before use.
"""

import json
import math
import re
import sqlite3
import sys
import webbrowser
from datetime import date
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import accounts_engine as E                      # noqa: E402
from accounts_engine import inr, r2              # noqa: E402

PROJECT = Path(__file__).resolve().parents[1]
BIZ = PROJECT / "data" / "synthetic" / "sri_lakshmi_electricals"
YE = BIZ / "yearend"
OUT = PROJECT / "results" / "final_accounts"
REPORT = PROJECT / "reports" / "final_accounts.html"
BOOKS_DB = PROJECT / "results" / "agent" / "books.db"
FY, FY_START, FY_END = "2025-26", date(2025, 4, 1), date(2026, 3, 31)

NEW_ACCOUNTS = {"Outstanding Salaries": "Other Current Liabilities", "Outstanding Expenses": "Other Current Liabilities",
                "Interest Accrued on Loan": "Other Current Liabilities", "Prepaid Expenses": "Other Current Assets",
                "Audit Fees": "Other Expenses"}
RATES = {"Computers": ("WDV", 0.40), "Furniture & Fixtures": ("WDV", 0.10)}


# ---- 1. year-end inputs -------------------------------------------------------------------------------------------
def load_journal():
    c = sqlite3.connect(BOOKS_DB)
    jl = pd.read_sql("select l.entry_id, l.date, l.line_no, l.account, l.account_group, l.debit, l.credit, e.category, e.source, e.document "
                     "from journal_lines l join entries e using(entry_id) where l.fy=? order by l.date, l.entry_id, l.line_no", c, params=(FY,))
    old = pd.read_sql("select l.entry_id, l.date, l.account, l.debit from journal_lines l join entries e using(entry_id) "
                      "where l.fy='2024-25' and e.category='purchase_fixed_asset' and l.account in ('Computers','Furniture & Fixtures')", c)
    return jl, old


def opening_bank(jl):
    first = jl[jl.source == "bank_statement"].sort_values(["date", "entry_id"]).iloc[0]
    t = first.document
    bal = float(re.search(r"Balance:\s*([\d.]+)", t).group(1))
    dep = re.search(r"Deposit \(money in\):\s*([\d.]+)", t)
    wd = re.search(r"Withdrawal \(money out\):\s*([\d.]+)", t)
    return r2(bal - (float(dep.group(1)) if dep else 0) + (float(wd.group(1)) if wd else 0))


def stock_movements():
    h = pd.read_csv(BIZ / "answer_key" / "invoice_headers.csv")
    l = pd.read_csv(BIZ / "answer_key" / "invoice_lines.csv").merge(h[["doc_id", "invoice_date"]], on="doc_id")
    rows = []
    for x in l.itertuples():
        if x.correct_account == "Purchases":
            rows.append({"date": x.invoice_date, "item": x.description, "kind": "purchase", "qty": x.qty, "rate": x.rate, "ref": x.doc_id})
        elif x.correct_account == "Sales":
            rows.append({"date": x.invoice_date, "item": x.description, "kind": "sale", "qty": x.qty, "rate": None, "ref": x.doc_id})
    for t in map(json.loads, open(BIZ / "s2" / "transactions.jsonl", encoding="utf-8")):
        if t["category"] not in ("sales_return", "purchase_return") or not (str(FY_START) <= t["date"] <= str(FY_END)):
            continue
        for item, qty, rate in re.findall(r"^- (.+?) \| HSN/SAC \d+ \| (\d+(?:\.\d+)?) \S+ x ([\d.]+)", t["text"], re.M):
            rows.append({"date": t["date"], "item": item, "kind": t["category"], "qty": float(qty),
                         "rate": float(rate) if t["category"] == "purchase_return" else None, "ref": t["id"]})
    m = pd.DataFrame(rows)
    # goods taken by the owner (a year-end fact)
    m = pd.concat([m, pd.DataFrame([{"date": "2026-03-15", "item": "Ceiling Fan 1200mm", "kind": "drawings", "qty": 5, "rate": None, "ref": "owner"}])])
    # opening stock: enough to cover the lowest point of the year + a 10% buffer of annual sales, at 96% of the first purchase rate
    sign = {"purchase": 1, "sales_return": 1, "sale": -1, "purchase_return": -1, "drawings": -1}
    opening = []
    for item, g in m.sort_values("date").groupby("item"):
        run = (g.kind.map(sign) * g.qty).cumsum()
        deficit = max(0.0, -run.min())
        buffer = 5 * math.ceil(0.10 * g[g.kind == "sale"].qty.sum() / 5)
        first_rate = g[g.kind == "purchase"].sort_values("date").rate.iloc[0]
        opening.append({"date": str(FY_START), "item": item, "kind": "opening", "qty": deficit + buffer, "rate": r2(first_rate * 0.96), "ref": "opening"})
    return pd.concat([pd.DataFrame(opening), m]).reset_index(drop=True)


def build_inputs():
    YE.mkdir(parents=True, exist_ok=True)
    jl, old = load_journal()
    mv = stock_movements()
    reg = []
    for x in old.itertuples():
        reg.append({"asset": f"{x.account} (bought {x.date})", "account": x.account, "date": x.date, "cost": x.debit,
                    "method": RATES[x.account][0], "rate": RATES[x.account][1]})
    for x in jl[(jl.category == "purchase_fixed_asset") & jl.account.isin(list(RATES))].itertuples():
        reg.append({"asset": f"{x.account} (bought {x.date})", "account": x.account, "date": x.date, "cost": x.debit,
                    "method": RATES[x.account][0], "rate": RATES[x.account][1]})
    reg = pd.DataFrame(reg)
    old_reg = reg[reg.date < str(FY_START)]
    prev = E.depreciation(old_reg, date(2024, 4, 1), date(2025, 3, 31)).table      # last year's depreciation gives opening WDV
    wdv = prev.groupby("account").closing_wdv.sum().to_dict()
    open_stock = r2((mv[mv.kind == "opening"].qty * mv[mv.kind == "opening"].rate).sum())
    salary_march_2025 = r2(jl[(jl.category == "bank_salary") & (jl.date == jl[jl.category == "bank_salary"].date.min()) & (jl.debit > 0)].debit.sum())
    elec_first = jl[(jl.category == "bank_electricity") & (jl.debit > 0)].sort_values("date").iloc[0].debit
    gst_first = jl[(jl.category == "bank_gst_payment") & (jl.debit > 0)].sort_values("date").iloc[0].debit
    ob = {"HDFC Bank Current A/c": opening_bank(jl), "Cash": 120000.0, "Opening Stock": open_stock,
          "Computers": wdv.get("Computers", 0.0), "Furniture & Fixtures": wdv.get("Furniture & Fixtures", 0.0),
          "Outstanding Salaries": -salary_march_2025, "Outstanding Expenses": -r2(elec_first), "GST Payable": -r2(gst_first)}
    ob["Capital"] = -r2(sum(ob.values()))                          # balancing figure: owner's capital
    pd.DataFrame([{"account": a, "debit": v if v > 0 else 0, "credit": -v if v < 0 else 0} for a, v in ob.items()]).to_csv(YE / "opening_balances.csv", index=False)
    reg.to_csv(YE / "fixed_asset_register.csv", index=False)
    mv.to_csv(YE / "stock_movements.csv", index=False)
    last_sal = jl[(jl.category == "bank_salary") & (jl.debit > 0)]
    march_sal = r2(last_sal[last_sal.date == last_sal.date.max()].debit.sum())
    loan_bal = -r2(jl[jl.account == "HDFC Term Loan"].debit.sum() - jl[jl.account == "HDFC Term Loan"].credit.sum())
    facts = {
        "entity": "sole_proprietor", "fy_start": str(FY_START), "fy_end": str(FY_END),
        "opening_outstanding": [{"expense": "Salaries", "amount": salary_march_2025, "liability": "Outstanding Salaries",
                                 "note": f"Salary for March 2025 (Rs {salary_march_2025:,.2f}) was paid on {last_sal.date.min()} - it is last year's expense"},
                                {"expense": "Electricity Charges", "amount": r2(elec_first), "liability": "Outstanding Expenses",
                                 "note": f"Electricity bill for March 2025 (Rs {elec_first:,.2f}) was paid in April 2025"}],
        "opening_gst_payable": r2(gst_first),
        "outstanding": [{"expense": "Salaries", "amount": march_sal, "liability": "Outstanding Salaries",
                         "note": f"Salary for March 2026 Rs {march_sal:,.2f} is payable on 3 April 2026"},
                        {"expense": "Electricity Charges", "amount": 2384.60, "liability": "Outstanding Expenses",
                         "note": "Electricity bill for March 2026 Rs 2,384.60 received on 8 April 2026"},
                        {"expense": "Interest on Loan", "amount": r2(loan_bal * 0.105 / 12), "liability": "Interest Accrued on Loan",
                         "note": f"Interest on the HDFC term loan for March 2026 at 10.5% p.a. on Rs {loan_bal:,.2f}, debited on 5 April 2026"},
                        {"expense": "Audit Fees", "amount": 15000.0, "liability": "Outstanding Expenses",
                         "note": "Audit fee for FY 2025-26 Rs 15,000 payable to K S Rao & Associates"}],
        "prepaid": [{"expense": "Insurance", "amount_paid": 7141.56, "period_start": "2025-06-01", "period_end": "2026-05-31",
                     "asset": "Prepaid Expenses", "note": "Shop insurance premium Rs 7,141.56 paid on 25 May 2025 covers 1 June 2025 to 31 May 2026"}],
        "goods_drawn": {"item": "Ceiling Fan 1200mm", "qty": 5, "note": "The owner took 5 ceiling fans for use at home"},
        "stock": {"method": "weighted_average", "nrv": {"Solar Lantern": [6, 250.0]},
                  "note": "Physical stock agrees with the stock register. 6 Solar Lanterns were damaged by water; they can be sold for Rs 250 each"},
        "depreciation": {"Computers": "40% written down value", "Furniture & Fixtures": "10% written down value",
                         "note": "Depreciation on written down value, time-proportionate for assets bought during the year"},
        "bad_debts": [{"debtor": "Royal Traders", "amount": 6478.0, "note": "Rs 6,478 due from Royal Traders is irrecoverable"}],
        "provision_doubtful_rate": 0.02,
        "gst": "Set off input tax credit against output tax as per the CGST Act (s.49); show the balance payable",
        "current_maturities": 108000.0,
        "loan_note": "Term loan repayable Rs 9,000 per month; Rs 1,08,000 falls due within the next 12 months",
    }
    (YE / "yearend_facts.json").write_text(json.dumps(facts, indent=2), encoding="utf-8")
    notes = ["Year-end information for Sri Lakshmi Electricals (sole proprietor), year ended 31 March 2026", ""]
    notes += [f"- {x['note']}" for x in facts["opening_outstanding"]]
    notes += [f"- GST return for March 2025 (Rs {gst_first:,.2f}) was paid in April 2025"]
    notes += [f"- {x['note']}" for x in facts["outstanding"]] + [f"- {x['note']}" for x in facts["prepaid"]]
    notes += [f"- {facts['goods_drawn']['note']}", f"- {facts['stock']['note']}; value stock at weighted average cost",
              f"- {facts['depreciation']['note']}: computers 40%, furniture and fixtures 10%",
              f"- {facts['bad_debts'][0]['note']}; create a provision for doubtful debts at 2% on the remaining debtors",
              f"- {facts['gst']}", f"- {facts['loan_note']}"]
    (YE / "yearend_notes.txt").write_text("\n".join(notes), encoding="utf-8")
    return jl, ob, reg, mv, facts


# ---- 2. run the cycle -------------------------------------------------------------------------------------------------
def run_cycle(jl, ob, reg, mv, facts):
    chart = dict(zip(jl.account, jl.account_group)) | NEW_ACCOUNTS
    bk = E.Books("Sri Lakshmi Electricals", facts["entity"], FY_START, FY_END, chart)
    bk.opening(ob)
    for eid, g in jl.groupby("entry_id", sort=False):
        bk.post(g.date.iloc[0], list(zip(g.account, g.debit, g.credit)), g.category.iloc[0], "journal", entry_id=eid)
    for x in facts["opening_outstanding"]:
        bk.apply(E.reverse_opening_outstanding(x["expense"], x["amount"], x["liability"], x["note"]))
    for x in facts["outstanding"]:
        bk.apply(E.outstanding(x["expense"], x["amount"], x["liability"], x["note"]))
    for x in facts["prepaid"]:
        bk.apply(E.prepaid(x["expense"], x["amount_paid"], x["period_start"], x["period_end"], FY_END, x["asset"]))
    nrv = {k: tuple(v) for k, v in facts["stock"]["nrv"].items()}
    stock = E.closing_stock(mv, bk, nrv)
    gd = facts["goods_drawn"]
    avg = float(stock.table.set_index("item").loc[gd["item"], "avg_cost"])
    bk.apply(E.goods_drawn(gd["item"], gd["qty"], avg))
    dep = E.depreciation(reg, FY_START, FY_END)
    bk.apply(dep)
    bk.meta["dep_schedule"] = dep.table
    for x in facts["bad_debts"]:
        bk.apply(E.bad_debts(x["debtor"], x["amount"], x["note"]))
    bk.apply(E.provision_doubtful(bk, facts["provision_doubtful_rate"]))
    bk.apply(E.gst_setoff(bk, facts["opening_gst_payable"]))
    bk.apply(stock)
    bk.meta["current_maturities"] = facts["current_maturities"]
    tpl = E.trading_pl(bk)
    bsp = E.balance_sheet_proprietor(bk, tpl["net_profit"])
    s3 = E.schedule_iii(bk, tpl["net_profit"])
    cf = E.cash_flow(bk, tpl["net_profit"], noncash_drawings=float([a for a in bk.adjustments if a.key == "goods_drawn"][0].lines[0][1]))
    gp, npf = E.close_books(bk)
    assert abs(npf - tpl["net_profit"]) < E.TOL, (npf, tpl["net_profit"])
    ck = E.checks(bk, tpl, bsp, s3, cf)
    return bk, tpl, bsp, s3, cf, ck


# ---- 3. outputs --------------------------------------------------------------------------------------------------------
def save(bk, tpl, bsp, s3, cf, ck):
    OUT.mkdir(parents=True, exist_ok=True)
    tbs = {st: bk.tb(st) for st in ("unadjusted", "adjusted", "post_closing")}
    adj_rows = [{"entry": a.entry_id, "adjustment": a.title, "rule": a.rule, "account": acc, "debit": dr, "credit": cr}
                for a in bk.adjustments for acc, dr, cr in a.lines]
    stock_t = [a for a in bk.adjustments if a.key == "closing_stock"][0].table
    dep_t = bk.meta["dep_schedule"]
    with pd.ExcelWriter(OUT / "final_accounts_FY2025-26.xlsx") as xw:
        for st, t in tbs.items():
            t.to_excel(xw, sheet_name=f"TB {st}", index=False)
        pd.DataFrame(adj_rows).to_excel(xw, sheet_name="Adjustments", index=False)
        pd.DataFrame(tpl["trading_dr"], columns=["Trading Dr", "Rs"]).to_excel(xw, sheet_name="Trading A-c", index=False)
        pd.DataFrame(tpl["trading_cr"], columns=["Trading Cr", "Rs"]).to_excel(xw, sheet_name="Trading A-c", index=False, startcol=3)
        pd.DataFrame(tpl["pl_dr"], columns=["P&L Dr", "Rs"]).to_excel(xw, sheet_name="P&L A-c", index=False)
        pd.DataFrame(tpl["pl_cr"], columns=["P&L Cr", "Rs"]).to_excel(xw, sheet_name="P&L A-c", index=False, startcol=3)
        pd.DataFrame([(x[0], x[3]) for x in bsp["liabilities"]], columns=["Liabilities", "Rs"]).to_excel(xw, sheet_name="Balance Sheet", index=False)
        pd.DataFrame([(x[0], x[3]) for x in bsp["assets"]], columns=["Assets", "Rs"]).to_excel(xw, sheet_name="Balance Sheet", index=False, startcol=3)
        pd.DataFrame(s3["bs"], columns=["Particulars", "Note", "Rs"]).to_excel(xw, sheet_name="Sch III BS", index=False)
        pd.DataFrame(s3["pl"], columns=["Particulars", "Note", "Rs"]).to_excel(xw, sheet_name="Sch III P&L", index=False)
        pd.DataFrame(cf["rows"], columns=["Cash flow (AS 3, indirect)", "Rs"]).to_excel(xw, sheet_name="Cash flow", index=False)
        stock_t.to_excel(xw, sheet_name="Stock valuation", index=False)
        dep_t.to_excel(xw, sheet_name="Depreciation", index=False)
        pd.DataFrame(ck).to_excel(xw, sheet_name="Checks", index=False)
        bk.frame().to_excel(xw, sheet_name="All entries", index=False)
    key = {"net_sales": tpl["net_sales"], "gross_profit": tpl["gross_profit"], "net_profit": tpl["net_profit"],
           "closing_stock": float(stock_t.value.sum()), "depreciation": float(dep_t.dep_for_year.sum()),
           "capital_closing": bsp["capital_closing"], "total_assets": bsp["total_assets"],
           "adjusted_tb": tbs["adjusted"].to_dict("records"), "schedule_iii_bs": s3["bs"], "schedule_iii_pl": s3["pl"],
           "cash_flow": cf["rows"], "checks": ck}
    (OUT / "answer_key.json").write_text(json.dumps(key, indent=1, default=str), encoding="utf-8")
    return tbs, stock_t, dep_t


def html_report(bk, tpl, bsp, s3, cf, ck, tbs, stock_t, dep_t, facts):
    f = lambda v: "" if v is None else inr(v).replace("₹", "")
    def table(df, cols, money=()):
        h = "".join(f"<th>{c}</th>" for c in cols)
        body = "".join("<tr>" + "".join(f"<td class='n'>{f(r[c])}</td>" if c in money else f"<td>{'' if pd.isna(r[c]) else r[c]}</td>" for c in cols) + "</tr>"
                       for _, r in df.iterrows())
        return f"<div class='tw'><table><tr>{h}</tr>{body}</table></div>"
    def tb_html(t):
        t = t.copy()
        tot = pd.DataFrame([{"account": "TOTAL", "group": "", "debit": t.debit.sum(), "credit": t.credit.sum()}])
        return table(pd.concat([t, tot]), ["account", "group", "debit", "credit"], ("debit", "credit"))
    def t_account(left, right, lt, rt):
        n = max(len(left), len(right))
        left, right = left + [("", None)] * (n - len(left)), right + [("", None)] * (n - len(right))
        rows = "".join(f"<tr><td>{a}</td><td class='n'>{f(x)}</td><td>{b}</td><td class='n'>{f(y)}</td></tr>" for (a, x), (b, y) in zip(left, right))
        tl = sum(v for _, v in left if v is not None); tr = sum(v for _, v in right if v is not None)
        return f"<div class='tw'><table class='tac'><tr><th>{lt}</th><th>₹</th><th>{rt}</th><th>₹</th></tr>{rows}<tr class='tot'><td></td><td class='n'>{f(tl)}</td><td></td><td class='n'>{f(tr)}</td></tr></table></div>"
    def bs_side(items):
        out = []
        for title, _, sub, tot in items:
            if sub:
                out.append((f"<b>{title}</b>", None))
                out += [(f"&nbsp;&nbsp;{a}", v) for a, v in sub]
                out.append((f"&nbsp;&nbsp;<i>Total {title.lower()}</i>", tot))
            else:
                out.append((f"<b>{title}</b>", tot))
        return out
    def bs_total_side(items):
        return [(t, v) for t, v in items]
    def t_bs():
        l, r = bs_side(bsp["liabilities"]), bs_side(bsp["assets"])
        n = max(len(l), len(r)); l += [("", None)] * (n - len(l)); r += [("", None)] * (n - len(r))
        rows = "".join(f"<tr><td>{a}</td><td class='n'>{f(x)}</td><td>{b}</td><td class='n'>{f(y)}</td></tr>" for (a, x), (b, y) in zip(l, r))
        return (f"<div class='tw'><table class='tac'><tr><th>Liabilities</th><th>₹</th><th>Assets</th><th>₹</th></tr>{rows}"
                f"<tr class='tot'><td>Total</td><td class='n'>{f(bsp['total_liabilities'])}</td><td>Total</td><td class='n'>{f(bsp['total_assets'])}</td></tr></table></div>")
    def vertical(rows):
        body = "".join(f"<tr class='{'hd' if v is None else ('tot' if p.strip().startswith(('TOTAL', 'III.', 'V.', 'VII.')) or 'Total' in p else '')}'>"
                       f"<td>{p}</td><td>{'' if n is None else n}</td><td class='n'>{f(v)}</td></tr>" for p, n, v in rows)
        return f"<div class='tw'><table><tr><th>Particulars</th><th>Note</th><th>₹</th></tr>{body}</table></div>"
    adj_html = ""
    for a in bk.adjustments:
        ent = "".join(f"<tr><td>{acc}{' Dr' if dr else ''}</td><td class='n'>{f(dr) if dr else ''}</td><td class='n'>{f(cr) if cr else ''}</td></tr>" for acc, dr, cr in a.lines)
        adj_html += (f"<div class='adj'><div class='ah'><b>{a.entry_id} · {a.title}</b><span>{a.rule}</span></div>"
                     f"<ul>{''.join(f'<li>{w}</li>' for w in a.working)}</ul>"
                     f"<table class='je'><tr><th>Account</th><th>Debit ₹</th><th>Credit ₹</th></tr>{ent}</table></div>")
    notes_html = ""
    for no in sorted(s3["notes"]):
        items = s3["notes"][no]
        if items:
            notes_html += f"<h4>Note {no}</h4>" + "".join(f"<div class='nl'><span>{a}</span><span>{f(v)}</span></div>" for a, v in items)
    passed = sum(c["pass"] for c in ck)
    ck_html = "".join(f"<tr><td>{'✅' if c['pass'] else '❌'}</td><td>{c['check']}</td><td>{c['detail']}</td></tr>" for c in ck)
    steps = [("1", "Source documents", "S1 Marker (benchmark winner)", "done"), ("2", "Journal", "S2 rules + AI (benchmark winner)", "done"),
             ("3", "Ledgers", "posted by code", "done"), ("4", "Balancing incl. opening balances", "code", "done"),
             ("5", "Unadjusted trial balance", "code", "done"), ("6", "Reconciliations (bank, GST, parties)", "next week", "next"),
             ("7", "Rectification of errors", "next week", "next"), ("8", "Year-end adjustments", f"{len(bk.adjustments)} adjustments, code", "done"),
             ("9", "Adjusted trial balance", "code", "done"), ("10", "Closing entries", "code", "done"),
             ("11", "Trading, P&L, Balance Sheet + Schedule III", "code", "done"), ("12", "Cash flow statement (AS 3)", "code", "done"),
             ("13", "Notes to accounts", "Schedule III notes by code; policy text by AI (later)", "part"),
             ("14", "Verification checks", f"{passed}/{len(ck)} passed", "done"), ("15", "Post-closing TB / carry forward", "code", "done")]
    st_html = "".join(f"<tr><td>{a}</td><td>{b}</td><td>{c}</td><td class='{s}'>{ {'done': 'Done', 'next': 'Next', 'part': 'Partly'}[s]}</td></tr>" for a, b, c, s in steps)
    css = """
:root{--ink:#1d2430;--navy:#12324f;--mute:#55616f;--line:#c9d2dc;--bg:#fff;--soft:#f5f8fb;--g:#2f7a3b;--gb:#eaf6ec;--a:#9a6212;--ab:#fbf3e6}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--ink:#e6edf7;--navy:#8cc4ff;--mute:#9aabc2;--line:#2c3c5a;--bg:#0d1526;--soft:#121d33;--gb:#123222;--ab:#33270f;color-scheme:dark}}
body{font-family:"Segoe UI",Arial,sans-serif;color:var(--ink);background:var(--bg);margin:0;font-size:14px;line-height:1.45}
.w{max-width:1100px;margin:0 auto;padding:22px max(16px,env(safe-area-inset-left)) 50px max(16px,env(safe-area-inset-right))}
h1{color:var(--navy);margin:0;font-size:25px} .sub{color:var(--mute);margin:4px 0 14px}
h2{color:var(--navy);border-bottom:2px solid var(--navy);padding-bottom:3px;margin:28px 0 10px;font-size:19px} h4{margin:12px 0 4px;color:var(--navy)}
.kpi{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px} .k{background:var(--soft);border:1px solid var(--line);border-radius:8px;padding:9px 12px}
.k b{display:block;font-size:19px;color:var(--navy)} .k span{color:var(--mute);font-size:12px}
.tw{overflow-x:auto} table{border-collapse:collapse;width:100%;font-size:13px;margin:6px 0 12px} th,td{border:1px solid var(--line);padding:4px 8px;text-align:left;vertical-align:top}
th{background:var(--soft);color:var(--navy)} td.n{text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums} tr.tot td{font-weight:700;border-top:2px solid var(--navy)} tr.hd td{font-weight:700;background:var(--soft)}
.tac td:nth-child(3){border-left:2px solid var(--navy)} .done{background:var(--gb);color:var(--g);font-weight:700} .next,.part{background:var(--ab);color:var(--a);font-weight:700}
.adj{border:1px solid var(--line);border-left:4px solid var(--navy);border-radius:6px;padding:8px 12px;margin:10px 0;background:var(--soft)}
.ah{display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap} .ah span{color:var(--mute);font-size:12px} .adj ul{margin:4px 0 6px 18px;padding:0} .je{width:auto;min-width:60%}
.nl{display:flex;justify-content:space-between;border-bottom:1px dotted var(--line);padding:2px 0;max-width:640px} .nl span:last-child{font-variant-numeric:tabular-nums}
.box{border:1px solid var(--line);border-left:4px solid var(--a);background:var(--ab);padding:9px 12px;border-radius:6px;margin:10px 0}
details summary{cursor:pointer;color:var(--navy);font-weight:600;margin:6px 0}
"""
    html = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Final Accounts — Sri Lakshmi Electricals FY 2025-26</title><style>{css}</style></head><body><div class="w">
<h1>Final Accounts — Sri Lakshmi Electricals</h1>
<div class="sub">Sole proprietor · Bengaluru · year ended 31 March 2026 · prepared by the accounting engine (every figure computed by code) · answer key for S5</div>
<div class="kpi"><div class="k"><span>Net sales</span><b>{inr(tpl['net_sales'])}</b></div><div class="k"><span>Gross profit</span><b>{inr(tpl['gross_profit'])}</b><span>{tpl['gross_profit'] / tpl['net_sales']:.1%} of sales</span></div>
<div class="k"><span>Net profit</span><b>{inr(tpl['net_profit'])}</b><span>{tpl['net_profit'] / tpl['net_sales']:.1%} of sales</span></div><div class="k"><span>Balance sheet total</span><b>{inr(bsp['total_assets'])}</b></div>
<div class="k"><span>Checks passed</span><b>{passed} / {len(ck)}</b></div></div>
<div class="box"><b>For your review (as an accountant):</b> these statements will be the answer key that the AI methods are scored against in S5. Please check the adjustments and the formats; tell me anything you would treat differently.</div>

<h2>The 15 steps of the accounting cycle</h2><div class="tw"><table><tr><th>#</th><th>Step</th><th>How</th><th>Status</th></tr>{st_html}</table></div>

<h2>Year-end information received</h2><pre style="white-space:pre-wrap;font-family:inherit;background:var(--soft);border:1px solid var(--line);padding:10px;border-radius:6px">{(YE / 'yearend_notes.txt').read_text(encoding='utf-8')}</pre>

<h2>1. Opening balances (1 April 2025)</h2>{tb_html(bk.trial_balance(['opening']))}
<p style="color:var(--mute)">Bank from the first bank-statement line; stock from the item-wise stock register; fixed assets at written down value after last year's depreciation; capital is the balancing figure.</p>

<h2>2. Unadjusted trial balance (31 March 2026)</h2><details><summary>Show {len(tbs['unadjusted'])} accounts</summary>{tb_html(tbs['unadjusted'])}</details>

<h2>3. Year-end adjustments ({len(bk.adjustments)})</h2>{adj_html}

<h4>Closing stock working (AS 2, weighted average)</h4>{table(stock_t, list(stock_t.columns), ('avg_cost', 'value'))}
<h4>Depreciation schedule (AS 10)</h4>{table(dep_t, ['asset', 'method', 'rate', 'gross_opening', 'additions', 'acc_dep_opening', 'opening_wdv', 'dep_for_year', 'closing_wdv'], ('gross_opening', 'additions', 'acc_dep_opening', 'opening_wdv', 'dep_for_year', 'closing_wdv'))}

<h2>4. Adjusted trial balance</h2>{tb_html(tbs['adjusted'])}

<h2>5. Trading Account for the year ended 31 March 2026</h2>{t_account(tpl['trading_dr'], tpl['trading_cr'], 'Dr', 'Cr')}
<h2>6. Profit and Loss Account for the year ended 31 March 2026</h2>{t_account(tpl['pl_dr'], tpl['pl_cr'], 'Dr', 'Cr')}
<h2>7. Balance Sheet as at 31 March 2026 (sole proprietor format)</h2>{t_bs()}

<h2>8. Schedule III (Division I) format — vertical</h2>
<p style="color:var(--mute)">Schedule III applies to companies; shown here in the same structure (owner's capital in place of shareholders' funds) to test the S5 methods on both formats. The term loan is split: amounts due within 12 months are current maturities.</p>
<h4>Balance Sheet as at 31 March 2026</h4>{vertical(s3['bs'])}
<h4>Statement of Profit and Loss for the year ended 31 March 2026</h4>{vertical(s3['pl'])}
<details><summary>Notes to accounts (figures)</summary>{notes_html}</details>

<h2>9. Cash Flow Statement (AS 3, indirect method)</h2>{vertical([(a, None, v) for a, v in cf['rows']])}

<h2>10. Verification checks</h2><div class="tw"><table><tr><th></th><th>Check</th><th>Detail</th></tr>{ck_html}</table></div>

<h2>11. Post-closing trial balance (carried to FY 2026-27)</h2>{tb_html(tbs['post_closing'])}
<p style="color:var(--mute)">Excel workbook with every sheet: results/final_accounts/final_accounts_FY2025-26.xlsx · Engine: scripts/accounts_engine.py · Runner: scripts/final_accounts.py</p>
</div></body></html>"""
    REPORT.write_text(html, encoding="utf-8")


def main():
    jl, ob, reg, mv, facts = build_inputs()
    bk, tpl, bsp, s3, cf, ck = run_cycle(jl, ob, reg, mv, facts)
    tbs, stock_t, dep_t = save(bk, tpl, bsp, s3, cf, ck)
    html_report(bk, tpl, bsp, s3, cf, ck, tbs, stock_t, dep_t, facts)
    print(f"Net sales {inr(tpl['net_sales'])} | GP {inr(tpl['gross_profit'])} | NP {inr(tpl['net_profit'])} | BS {inr(bsp['total_assets'])}")
    for c in ck:
        print(("PASS " if c["pass"] else "FAIL ") + c["check"] + " - " + c["detail"])
    if "--no-open" not in sys.argv:
        webbrowser.open(REPORT.as_uri())


if __name__ == "__main__":
    main()
