"""Score the documents -> final accounts step against a case's answer key (18 Dec 2026, Godavari Hardware & Paints).

    python scripts/doc_case_eval.py [folder] [answer.json]

Every figure of the answer key is compared with the accounts the workspace made (to the paisa; 'within Rs 1' is reported apart).
"""
import json
import re
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
CASE = SCRIPTS.parent / "data" / "invoice_case_2026" / "godavari_hardware"


def compare(res, m, ans):
    """[(figure, answer, workspace)] for every figure in the Godavari-style answer key."""
    B = res["books"]
    net = lambda *names: round(sum(m.net(a) for a in names if a in m.acc), 2)
    acc = lambda word: [a for a in m.acc if word.lower() in a.lower()]
    adj = lambda t: round(sum(e["amount"] for e in m.entries if e["type"] == t), 2)
    dep = {e["cr"]: 0.0 for e in m.entries if e["type"] == "depreciation"}
    for e in m.entries:
        if e["type"] == "depreciation":
            dep[e["cr"]] += e["amount"]
    exp_map = {"Bad debts": acc("bad debt"), "Bank charges": acc("bank charges"), "Conveyance": acc("conveyance"), "Depreciation": ["Depreciation"],
               "Electricity": ["Electricity"], "Insurance": ["Insurance"], "Interest on van loan": acc("interest on"),
               "Printing and stationery": acc("printing"), "Rent": ["Rent"], "Repairs and maintenance": acc("repairs"), "Round off": ["Round off"],
               "Salaries": ["Salaries"], "Shop cleaning": acc("cleaning"), "Staff tea and refreshments": acc("staff tea"),
               "Telephone and internet": acc("telephone")}
    n = m.numbers()
    out = [("Opening capital", ans["opening_capital"], -round(m.tb_net("Capital"), 2)),
           ("Opening stock", ans["opening_stock"], net("Opening stock")),
           ("Sales (gross)", ans["sales_gross"], -net("Sales")),
           ("Sales returns", ans["sales_returns"], net("Sales returns")),
           ("Net sales", ans["net_sales"], -net("Sales", "Sales returns")),
           ("Purchases (net of goods drawn)", ans["purchases_net_of_goods_drawn"], net("Purchases")),
           ("Goods taken by the owner", ans["goods_drawn_by_owner"], adj("goods_drawn")),
           ("Closing stock", ans["closing_stock"], adj("closing_stock")),
           ("Gross profit", ans["gross_profit"], n["gross_profit"])]
    out += [(f"Expense: {k}", v, round(sum(m.net(a) for a in exp_map[k]), 2)) for k, v in ans["indirect_expenses"].items()]
    out += [("Total indirect expenses", ans["total_indirect_expenses"], round(n["gross_profit"] - n["profit_for_the_year"], 2)),
            ("Net profit", ans["net_profit"], n["profit_for_the_year"]),
            ("Drawings (total)", ans["drawings_total"], net("Drawings")),
            ("Closing capital", ans["closing_capital"], n.get("closing_capital"))]
    fa = {"Furniture and fittings": "Furniture and fittings", "Computers": "Computers", "Goods van": "Goods van"}
    out += [(f"Fixed asset (net): {k}", v, net(fa[k])) for k, v in ans["fixed_assets_net"].items()]
    out += [("Depreciation: furniture", ans["depreciation"]["Furniture and fittings"], round(dep.get("Furniture and fittings", 0), 2)),
            ("Depreciation: computers (old + new)", round(ans["depreciation"]["Computers (old)"] + ans["depreciation"]["Computers (new, Nov-25: 5 months)"], 2),
             round(dep.get("Computers", 0), 2)),
            ("Depreciation: goods van", ans["depreciation"]["Goods van"], round(dep.get("Goods van", 0), 2)),
            ("Rent deposit", ans["rent_deposit"], net(*acc("deposit"))),
            ("Debtors (after bad debt)", ans["debtors_total"], net(*[a for a in m.acc if m.acc[a].get("group") == "Trade receivables"])),
            ("Creditors", ans["creditors_total"], -net(*[a for a in m.acc if m.acc[a].get("group") == "Trade payables"])),
            ("Cash", ans["cash"], net("Cash in hand")),
            ("Bank", ans["bank"], net("Bank")),
            ("Prepaid insurance", ans["prepaid_insurance"], net(*acc("prepaid"))),
            ("Van loan (closing)", ans["van_loan_closing"], -net(*[a for a in acc("loan") if not a.lower().startswith("interest")])),
            ("Salary payable", ans["salary_payable"], -net(*acc("outstanding salar"))),
            ("Electricity payable", ans["electricity_payable"], -net(*acc("outstanding electric"))),
            ("GST credit carried forward", ans["gst"]["credit_carried_forward"], net(*acc("gst input credit"))),
            ("Balance Sheet total", ans["balance_sheet_total"], n["balance_sheet_total"])]
    return out


def compare_partnership(res, m, ans):
    """[(figure, answer, workspace)] for a partnership answer key with trading / indirect_expenses / appropriation / partners / balance_sheet
    blocks (18 Dec 2026, Vaigai Electric Mart - the blind case)."""
    f = lambda v: float(v)
    net = lambda *names: round(sum(m.net(a) for a in names if a in m.acc), 2)
    acc = lambda *words: [a for a in m.acc if any(w.lower() in a.lower() for w in words)]
    grp = lambda g: [a for a in m.acc if m.acc[a].get("group") == g]
    T, n = ans["trading"], m.numbers()
    drawn = round(sum(e["amount"] for e in m.entries if e["type"] in ("goods_drawn", "entry") and e["cr"] == "Purchases"), 2)
    out = [("Sales (gross)", f(T["gross_sales"]), -net("Sales")), ("Sales returns", f(T["sales_returns"]), net("Sales returns")),
           ("Net sales", f(T["net_sales"]), -net("Sales", "Sales returns")), ("Opening stock", f(T["opening_stock"]), net("Opening stock")),
           ("Purchases", f(T["purchases"]), round(net("Purchases") + drawn, 2)), ("Goods taken by a partner (cost)", f(T["goods_withdrawn_by_partner_at_cost"]), drawn),
           ("Closing stock (lower of cost and NRV)", f(T["closing_stock_valued"]), round(sum(e["amount"] for e in m.entries if e["type"] == "closing_stock"), 2)),
           ("Gross profit", f(T["gross_profit"]), n["gross_profit"])]
    emap = {"Round off": ["Round off"], "Wages": acc("wages", "salar"), "Rent": ["Rent"], "Electricity charges": acc("electric"),
            "Telephone & internet": acc("telephone"), "Audit fees": [a for a in acc("audit") if m.acc[a]["group"] not in ("Other current liabilities", "Short-term provisions")
                                                                     and not re.search(r"outstanding|provision|payable", a, re.I)],
            "Courier & freight outward": acc("courier", "freight"), "Insurance": ["Insurance"], "Computer AMC": acc("repairs", "amc"),
            "Printing & stationery": acc("printing", "stationery"), "Shop & office expenses": acc("shop"), "Bank charges": acc("bank charges"),
            "Interest on term loan": [a for a in acc("interest on term loan", "interest on loan") if "accrued" not in a.lower()],
            "Bad debts": [a for a in acc("bad debt") if m.acc[a]["group"] != "Bad debts and provisions" or True],
            "Provision for doubtful debts (P&L)": acc("(charge)"), "Depreciation": ["Depreciation"]}
    out += [(f"Expense: {k}", f(v), net(*[a for a in emap[k] if not re.search(r"prepaid|outstanding", a, re.I)])) for k, v in ans["indirect_expenses"].items()]
    out += [(f"Income: {k}", f(v), -net(*[a for a in acc("interest on fixed", "interest received") if "accrued" not in a.lower()]))
            for k, v in ans["other_income"].items()]
    out += [("Net profit before appropriation", f(ans["net_profit_before_appropriation"]), m.pl_before())]
    rows = {r["name"]: r for r in m.partner_rows()}
    for nm, v in ans["appropriation"]["interest_on_capital"].items():
        out.append((f"Interest on capital: {nm}", f(v), rows.get(nm, {}).get("ioc")))
    for nm, v in ans["appropriation"]["partner_salary"].items():
        out.append((f"Partner's salary: {nm}", f(v), rows.get(nm, {}).get("salary")))
    for nm, v in ans["appropriation"]["share_of_profit"].items():
        out.append((f"Share of profit: {nm}", f(v), rows.get(nm, {}).get("share_profit")))
    for nm, v in ans["partners"].items():
        out.append((f"Fixed capital: {nm}", f(v["fixed_capital"]), rows.get(nm, {}).get("closing_capital")))
        out.append((f"Current account (closing): {nm}", f(v["current_account"]["closing"]), rows.get(nm, {}).get("closing_current")))
    FA = ans["fixed_assets"]
    out += [("Furniture & fixtures (closing)", f(FA["furniture_and_fixtures"]["closing_wdv"]), net(*acc("furniture"))),
            ("Computers & printer (closing)", f(FA["computers_and_printer"]["closing_wdv"]), net(*acc("computer"))),
            ("Goods carrier (net block)", f(FA["goods_carrier"]["net_block"]), net(*acc("goods carrier"))),
            ("Debtors (gross, after the bad debt)", f(ans["debtors"]["gross"]), net(*grp("Trade receivables"))),
            ("Provision for doubtful debts", f(ans["debtors"]["provision_5pct"]), -net(*grp("Provision for doubtful debts"))),
            ("Creditors", f(ans["creditors"]["total"]), -net(*grp("Trade payables"))),
            ("Cash in hand", f(ans["cash_in_hand"]), net("Cash in hand")), ("Bank", f(ans["bank_balance"]), net("Bank")),
            ("Fixed deposit", f(ans["fixed_deposit"]), net(*[a for a in acc("fixed deposit") if "interest" not in a.lower()])),
            ("Interest accrued on FD", f(ans["interest_accrued_on_fd"]), net(*acc("accrued interest"))),
            ("Rent deposit / advance", f(ans["rent_deposit"]), net(*acc("rent advance", "rent deposit"))),
            ("Term loan (closing)", f(ans["term_loan"]["closing"]), -net(*[a for a in acc("loan") if not a.lower().startswith("interest")]))]
    OP = ans["outstanding_and_prepaid"]
    out += [("Outstanding wages", f(OP["outstanding_wages"]), -net(*acc("outstanding wages", "outstanding salar"))),
            ("Outstanding rent", f(OP["outstanding_rent"]), -net(*acc("outstanding rent"))),
            ("Audit fee payable", f(OP["audit_fee_payable"]), -net(*acc("outstanding audit"))),
            ("Prepaid insurance", f(OP["prepaid_insurance"]), net(*acc("prepaid insurance"))),
            ("Prepaid AMC", f(OP["prepaid_amc"]), net(*acc("prepaid repairs", "prepaid amc", "prepaid computer"))),
            ("GST payable", float(str(ans["gst"]["closing_position"]).split()[-1]), -net(*acc("gst payable"))),
            ("Balance Sheet total", f(ans["balance_sheet_total"]), n["balance_sheet_total"])]
    return out


def main(folder=None, answer=None, outdir=None):
    import tempfile
    import books_from_documents as BD
    folder = folder or CASE / "ATTACH_THIS_FOLDER"
    ans = json.load(open(answer or CASE / "_ANSWER_KEY_do_not_attach" / "answer.json", encoding="utf-8"))
    with tempfile.TemporaryDirectory() as d:
        res, m, xl = BD.run_folder(folder, Path(outdir or d))
        rows = compare_partnership(res, m, ans) if "appropriation" in ans else compare(res, m, ans)
        # 18 Dec (user's Vaigai run 3): the engine was right but the CHAT SUMMARY called the partners' divisible profit 'Net profit'.
        # Score the text the user reads, not only the engine.
        res["card"] = card = BD.card_result(res, m, xl)
        key_np = float(ans.get("net_profit_before_appropriation") or ans.get("net_profit"))
        shown = [l for l in card["summary"].splitlines() if re.match(r"^\W*Net profit\b", l)]
        got = re.findall(r"-?[\d,]+\.\d\d", shown[0]) if shown else []
        rows.append(("Chat summary: 'Net profit' line", key_np, float(got[-1].replace(",", "")) if got else None))
        rows.append(("Chat summary: net_profit number", key_np, card["numbers"].get("net_profit")))
    exact = sum(1 for _, a, w in rows if w is not None and abs(a - w) < 0.005)
    near = sum(1 for _, a, w in rows if w is not None and 0.005 <= abs(a - w) < 1)
    for k, a, w in rows:
        mark = "OK " if w is not None and abs(a - w) < 0.005 else ("~1 " if w is not None and abs(a - w) < 1 else "XX ")
        print(f"{mark} {k:42} answer {a:>14,.2f}   workspace {w if w is None else format(w, '>14,.2f')}")
    print(f"\n{exact} of {len(rows)} figures exact to the paisa, {near} within Rs 1. Checks: "
          + ", ".join(("OK " if c["pass"] else "XX ") + c["check"] for c in res["books"].checks))
    return exact, len(rows), rows, res


if __name__ == "__main__":
    main(*(sys.argv[1:3] if len(sys.argv) > 1 else []))
