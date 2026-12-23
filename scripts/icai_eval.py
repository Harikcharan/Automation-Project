"""ICAI test pack: real textbook questions with ICAI's own answers, used to test the Finance Workspace's final accounts.

    python scripts/icai_eval.py --make                 # cases/*.json -> upload/<case>.xlsx (NO answers inside: that is what you attach)
    python scripts/icai_eval.py --check <file.xlsx>    # a workbook downloaded from the workspace -> compared with ICAI's answer
    python scripts/icai_eval.py --all                  # runs the engine on every case and compares (regression test)

The answer key stays in data/icai_test_pack/cases/*.json; the workspace never sees it.
A figure "matches" when the workbook (recalculated, as Excel would) contains the same amount within ₹1 (ICAI rounds to rupees).
"""

import argparse
import json
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "data" / "icai_test_pack"
sys.path.insert(0, str(ROOT / "scripts"))

HEADLINE_LABEL = {"gross_profit": "Gross profit", "net_profit": "Net profit", "balance_sheet_total": "Balance Sheet total",
                  "closing_capital": "Closing capital", "profit_before_tax": "Profit before tax", "tax": "Tax", "profit_after_tax": "Profit after tax"}


def cases():
    return {json.loads(p.read_text(encoding="utf-8"))["id"]: json.loads(p.read_text(encoding="utf-8")) for p in sorted((PACK / "cases").glob("*.json"))}


def make_upload(case, path):
    """The file a user would attach: business, partners, trial balance / journal, adjustments. No answers."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    wb = Workbook()
    b = wb.active
    b.title = "Business"
    biz = case.get("business", {})
    for r in (["Key", "Value"], ["Name", biz.get("name", "")], ["Type", biz.get("type", "")], ["Year end", biz.get("year_end", "")],
              ["Source", f"ICAI {case['source'].get('item', '')}, {case['source'].get('pdf', '')} p.{case['source'].get('pages', '')} (research use)"]):
        b.append(r)
    if case.get("partners"):
        ps = wb.create_sheet("Partners")
        ps.append(["Name", "Share", "Capital", "Capital type", "Current a/c opening", "Interest on capital %", "Salary", "Commission", "Drawings", "Interest on drawings (amount)", "Interest on drawings %"])
        for p in case["partners"]:
            ps.append([p.get("name"), p.get("share"), p.get("capital"), p.get("capital_type"), p.get("current_opening"), p.get("interest_on_capital_pct"),
                       p.get("salary"), p.get("commission"), p.get("drawings"), p.get("interest_on_drawings"), p.get("interest_on_drawings_pct")])
    if case.get("trial_balance"):
        t = wb.create_sheet("Trial balance")
        t.append(["Account", "Debit", "Credit", "Group"])
        for r in case["trial_balance"]:
            t.append([r["account"], r.get("debit") or None, r.get("credit") or None, r.get("group") or None])
    ir = case.get("incomplete_records")
    if ir and not case.get("trial_balance"):                   # single-entry books: balances + cash summary, no trial balance
        bs = wb.create_sheet("Balances")
        bs.append(["Account", "Opening", "Closing"])
        for r in ir.get("balances", []):
            vals = [v for k, v in r.items() if k != "account"]
            bs.append([r["account"], vals[0] if vals else None, vals[1] if len(vals) > 1 else None])
        cs = wb.create_sheet("Cash summary")
        cs.append(["Item", "Amount"])
        for r in ir.get("transactions_2025_26") or next((v for k, v in ir.items() if k.startswith("transactions")), []):
            cs.append([r["item"], r.get("amount")])
    if case.get("journal"):
        j = wb.create_sheet("Journal")
        j.append(["Date", "Account", "Debit", "Credit", "Narration"])
        for r in case["journal"]:
            j.append([r.get("date"), r["account"], r.get("debit") or None, r.get("credit") or None, r.get("narration")])
    a = wb.create_sheet("Adjustments")
    a.append(["Type", "Account", "Amount", "Rate %", "Months", "Of months", "Other account", "What it says"])
    for r in case.get("adjustments", []):
        a.append([r.get("type"), r.get("account"), r.get("amount"), r.get("rate_pct"), r.get("months"), r.get("of_months"), r.get("other_account"), r.get("text")])
    q = wb.create_sheet("Question")
    q.append(["The question as set by ICAI (for reference)"])
    for para in str(case.get("question_text", "")).split("\n"):
        q.append([para])
    q.column_dimensions["A"].width = 140
    for ws in wb.worksheets:
        for c in ws[1]:
            c.font, c.fill = Font(bold=True), PatternFill("solid", fgColor="E8EEF8")
        ws.column_dimensions["A"].width = max(ws.column_dimensions["A"].width or 0, 34)
    wb.save(path)


def workbook_numbers(path):
    """Every number in the workbook after recalculation (as Excel shows it), with where it is."""
    import workspace_agent as W
    v = W.sheet_view(Path(path))
    out = []
    for sh in v["sheets"]:
        for i, row in enumerate(sh["rows"]):
            label = ""
            for j, c in enumerate(row):
                val = c[0] if isinstance(c, list) else c
                if isinstance(val, str) and j == 0:
                    label = val.strip()
                if isinstance(val, (int, float)) and not isinstance(val, bool):
                    out.append((float(val), sh["name"], i + 1, label))
    return out


def compare(case, nums, tol=1.0):
    """ICAI's answer lines vs the workbook's numbers. Returns (rows, matched, total)."""
    rows = []
    vals = [n[0] for n in nums]
    def where(x):
        hit = next((n for n in nums if abs(abs(n[0]) - abs(x)) <= tol), None)
        return f"{hit[1]}!{hit[2]} {hit[3][:40]}" if hit else ""
    head = {}
    for k, x in (case["answer"].get("headline") or {}).items():
        if isinstance(x, dict):                       # e.g. each partner's closing current account
            head.update({f"{k} {n}": v for n, v in x.items()})
        else:
            head[k] = x
    for k, x in head.items():
        if x in (None, ""):
            continue
        w = where(float(x))
        rows.append({"kind": "headline", "item": HEADLINE_LABEL.get(k, k), "icai": float(x), "found": bool(w), "where": w})
    seen = set()
    for ln in case["answer"].get("lines", []):
        x = ln.get("amount")
        if not isinstance(x, (int, float)) or x == 0:
            continue
        key = (ln.get("statement"), ln.get("item"), x)
        if key in seen:
            continue
        seen.add(key)
        w = where(float(x))
        rows.append({"kind": ln.get("statement", ""), "item": ln.get("item", ""), "icai": float(x), "found": bool(w), "where": w})
    return rows


def report(case, rows):
    h = [r for r in rows if r["kind"] == "headline"]
    ln = [r for r in rows if r["kind"] != "headline"]
    out = [f"\n=== {case['id']}  ({case['business'].get('type')}, ICAI {case['source'].get('item')}, {case['source'].get('pdf', '')[:60]} p.{case['source'].get('pages')})",
           f"Headline figures matched: {sum(r['found'] for r in h)}/{len(h)};  every answer line matched: {sum(r['found'] for r in ln)}/{len(ln)}"]
    for r in h:
        out.append(f"  {'OK  ' if r['found'] else 'MISS'} {r['item']:<28} ICAI {r['icai']:>16,.2f}   {r['where']}")
    miss = [r for r in ln if not r["found"]]
    if miss:
        out.append("  Answer lines not found in the workbook:")
        for r in miss[:25]:
            out.append(f"    MISS [{r['kind'][:22]}] {r['item'][:60]:<60} {r['icai']:>14,.2f}")
    return "\n".join(out), (sum(r["found"] for r in h), len(h), sum(r["found"] for r in ln), len(ln))


def guess_case(path, all_cases):
    """Which case a downloaded workbook belongs to: by the name in the Trial balance title, else by the most matches."""
    nums = workbook_numbers(path)
    best = max(all_cases.values(), key=lambda c: sum(r["found"] for r in compare(c, nums)))
    return best, nums


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--make", action="store_true")
    ap.add_argument("--check")
    ap.add_argument("--case")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--pack", help="another pack folder with cases/*.json (e.g. data/unseen_test_pack/ca_sep2026: questions set AFTER the AI was trained)")
    a = ap.parse_args()
    global PACK
    if a.pack:
        PACK = (ROOT / a.pack) if not Path(a.pack).is_absolute() else Path(a.pack)
    cs = cases()
    if a.make:
        up = PACK / "upload"
        up.mkdir(parents=True, exist_ok=True)
        for cid, c in cs.items():
            make_upload(c, up / f"{cid}.xlsx")
            print("made", up / f"{cid}.xlsx")
    if a.check:
        if a.case:
            c, nums = cs[a.case], workbook_numbers(a.check)
        else:
            c, nums = guess_case(a.check, cs)
        text, _ = report(c, compare(c, nums))
        print(text)
    if a.all:
        import final_accounts_general as FG
        tot = [0, 0, 0, 0]
        lines = []
        for cid, c in cs.items():
            with tempfile.TemporaryDirectory() as d:
                make_upload(c, Path(d) / "in.xlsx")
                m, xl = FG.run_file(Path(d) / "in.xlsx", d)
                text, s = report(c, compare(c, workbook_numbers(xl)))
                lines.append(text + (f"\n  Workspace questions: {m.questions}" if m.questions else ""))
                tot = [x + y for x, y in zip(tot, s)]
        print("\n".join(lines))
        print(f"\nALL CASES: headline {tot[0]}/{tot[1]}, answer lines {tot[2]}/{tot[3]}")
        (PACK / "last_eval.txt").write_text("\n".join(lines) + f"\n\nALL CASES: headline {tot[0]}/{tot[1]}, answer lines {tot[2]}/{tot[3]}\n", encoding="utf-8")


if __name__ == "__main__":
    main()
