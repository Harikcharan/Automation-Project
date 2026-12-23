"""Score final accounts built from a trial balance against the official statements (17 Dec 2026; Kerala panchayat FY2025-26).
python scripts/tb_eval.py <trial_balance.pdf> <answer.json>  -> official vs workspace, line by line, with the accounts behind the gaps."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))


def ours(m):
    import final_accounts_general as FG
    inc = exp = dep = 0.0
    for a, v in m.acc.items():
        g = v["group"]
        if not g:
            continue
        part = FG.GROUPS[g][0]
        n = m.net(a)
        if part in ("pl_cr", "trading_cr"):
            inc += -n
        elif part in ("pl_dr", "trading_dr"):
            exp += n
            dep += n if g == "Depreciation" else 0
    L = m.balance_sheet()["lines"]
    return {"Total income": inc, "Total expenditure": exp, "Depreciation": dep, "Surplus / (deficit) after prior period items": m.profit(),
            "Balance Sheet total": m.balance_sheet()["total_assets"], "Fixed assets (net)": L.get("ppe", 0) + L.get("intangibles", 0),
            "Investments": L.get("nc_investments", 0) + L.get("c_investments", 0), "Cash and bank": L.get("cash", 0),
            "Sundry debtors": L.get("receivables", 0), "Loans, advances and deposits": L.get("loans_adv", 0) + L.get("other_ca", 0),
            "Secured loans": L.get("lt_borrowings", 0) + L.get("st_borrowings", 0)}


def compare(m, answer):
    o = ours(m)
    res = []
    for k, off in {**answer["income_expenditure"], **answer["balance_sheet"]}.items():
        w = round(o.get(k, 0), 2)
        d = round(w - off, 2)
        res.append({"line": k, "official": off, "ours": w, "diff": d, "pct": round(100 * d / off, 1) if off else None, "match": abs(d) <= 1})
    return res


def report(res):
    out = [f"{'Official line':<46}{'Official':>16}{'Workspace':>16}{'%':>9}"]
    for r in res:
        out.append(f"{r['line']:<46}{r['official']:>16,.0f}{r['ours']:>16,.0f}{(r['pct'] if r['pct'] is not None else 0):>8.1f}%  {'MATCH' if r['match'] else ''}")
    out.append(f"Exact: {sum(r['match'] for r in res)}/{len(res)}; within 5%: {sum(r['pct'] is not None and abs(r['pct']) <= 5 for r in res)}/{len(res)}")
    return "\n".join(out)


if __name__ == "__main__":
    import raw_books as RB
    import final_accounts_general as FG
    b = RB.build_from_trial_balance(sys.argv[1])
    m = FG.model_from(b["case"])
    print(report(compare(m, json.loads(Path(sys.argv[2]).read_text(encoding="utf-8")))))
    print(f"\nAccounts not placed: {len(m.unknown)}; questions: {len(m.questions)}")
