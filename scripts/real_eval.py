"""Compare a raw-books workbook with a real organisation's filed accounts (17 Dec 2026).
python scripts/real_eval.py <final_accounts.xlsx> <answer.json>

Each official figure is matched to the workbook line that means the same thing (by label), and the difference is shown in money and %.
Differences are expected where the raw documents do not contain the fact (fees kept by donation platforms, exchange differences) and where the
organisation's own grouping is a convention (which payments it calls 'services' vs 'other'). The report says which."""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

# official line -> (sheet, label pattern(s) whose values are added up, what explains a difference)
MAP = {
    "Donations received (Dons et legs)": ("Receipts & Payments", [r"^Donations received"], "donations are worked out from bank balances: NET of platform fees and exchange differences (not in the documents)"),
    "Remuneration (Remunerations)": ("Receipts & Payments", [r"Remuneration"], ""),
    "Services and supplies (Services et biens divers)": ("Receipts & Payments", [r"Services and supplies"], "the organisation's own grouping (it puts event costs and reimbursements under 'other')"),
    "Other payments (Autres depenses)": ("Receipts & Payments", [r"Grants and programme", r"VAT paid", r"fees", r"Equipment bought"], "mirror of the services line + payments not in the documents (fees)"),
    "Total payments": ("Receipts & Payments", [r"^Total payments"], "payments not in the documents (bank / platform fees)"),
    "Surplus (receipts - payments)": ("Receipts & Payments", [r"^Surplus"], "follows from donations (fees, exchange differences)"),
    "Equipment (Machines, installations et outillage)": ("Balance Sheet", [r"^Equipment"], ""),
    "Stock": ("Balance Sheet", [r"^Closing stock"], ""),
    "Short-term investments (Placements de tresorerie)": ("Balance Sheet", [r"^Short-term investments"], ""),
    "Cash and bank (Fonds de roulement)": ("Balance Sheet", [r"^Cash and bank"], ""),
    "Taxes payable (Dettes fiscales)": ("Balance Sheet", [r"^Taxes payable"], "the VAT workbook's last quarter vs the figure filed"),
}


def lines(xlsx):
    import workspace_agent as W
    v = W.sheet_view(Path(xlsx))
    out = {}
    for sh in v["sheets"]:
        rows = []
        for row in sh["rows"]:
            vals = [(c[0] if isinstance(c, list) else c) for c in row]
            lab = str(vals[0] or "").strip() if vals else ""
            nums = [x for x in vals[1:] if isinstance(x, (int, float)) and not isinstance(x, bool)]
            if lab and nums:
                rows.append((lab, nums[-1]))
        out[sh["name"]] = rows
    return out


def compare(xlsx, answer):
    L = lines(xlsx)
    flat = {**answer.get("receipts_and_payments", {}), **answer.get("closing_statement", {})}
    res = []
    for k, official in flat.items():
        if k not in MAP:
            continue
        sheet, pats, why = MAP[k]
        hits = [(lab, v) for lab, v in L.get(sheet, []) if any(re.search(p, lab.strip(), re.I) for p in pats)]
        ours = round(sum(v for _, v in hits), 2) if hits else None
        diff = None if ours is None else round(ours - official, 2)
        pct = None if ours is None or not official else round(100 * diff / official, 2)
        ok = ours is not None and abs(diff) <= 1.0
        res.append({"line": k, "official": official, "ours": ours, "diff": diff, "pct": pct, "match": ok, "why": "" if ok else why})
    return res


def report(res):
    out = [f"{'Official line':<52}{'Official':>14}{'Workspace':>14}{'Diff':>12}{'%':>8}  "]
    for r in res:
        out.append(f"{r['line'][:51]:<52}{r['official']:>14,.2f}{(r['ours'] if r['ours'] is not None else float('nan')):>14,.2f}"
                   f"{(r['diff'] or 0):>12,.2f}{(r['pct'] or 0):>7.1f}%  {'MATCH' if r['match'] else ''} {r['why']}")
    m = sum(r["match"] for r in res)
    w1 = sum(r["ours"] is not None and abs(r["pct"] or 0) <= 1 for r in res)
    w5 = sum(r["ours"] is not None and abs(r["pct"] or 0) <= 5 for r in res)
    out.append(f"\nExact (within 1): {m}/{len(res)};  within 1%: {w1}/{len(res)};  within 5%: {w5}/{len(res)}")
    return "\n".join(out), (m, w1, w5, len(res))


if __name__ == "__main__":
    res = compare(sys.argv[1], json.loads(Path(sys.argv[2]).read_text(encoding="utf-8")))
    print(report(res)[0])
