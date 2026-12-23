"""Tally voucher files (TallyPrime 'Accounting Voucher' import / export sheets) -> journal -> trial balance -> final accounts (18 Dec 2026).

Why: the user's Test 4 (Tally's own sample files, REAL_WORLD_TESTS_to_attach/03_Tally_sample_vouchers_INDIA). The workspace read them as a
trial balance, ignored the 'Ledger Amount Dr/Cr' column and failed: 'entry not balanced: Dr 64192.00 vs Cr 0.00'.

The layout: one row per ledger line; 'Voucher Date / Voucher Type Name / Voucher Number' are written only on the FIRST line of each voucher;
'Ledger Amount Dr/Cr' says the side; item rows (Item Name, Qty, Rate) carry no ledger and are stock detail, not entries; amounts may be
Excel formulas ('=0.09*L3' for CGST). A party's group comes from its voucher: the other side of a Sales / Receipt voucher is a customer
(Sundry debtors), of a Purchase / Payment voucher a supplier (Sundry creditors) - the account name alone cannot tell.
"""
import re
import sys
from collections import defaultdict
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
import final_accounts_general as FG     # noqa: E402

GST = re.compile(r"\b(cgst|sgst|igst|utgst|gst|cess)\b", re.I)
BANKCASH = re.compile(r"\bbank\b|\bcash\b|\bhdfc\b|\bicici\b|\bsbi\b|\baxis\b|\bkotak\b|current a/?c|savings a/?c|\bod a/?c", re.I)


def _cols(ws):
    """(header row, {field: column}) when the sheet is a Tally voucher sheet."""
    for r in range(1, 6):
        h = {str(ws.cell(r, c).value or "").replace("\xa0", " ").strip().lower(): c for c in range(1, ws.max_column + 1)}
        name = next((c for k, c in h.items() if k == "ledger name"), None)
        amt = next((c for k, c in h.items() if k == "ledger amount"), None)
        side = next((c for k, c in h.items() if re.fullmatch(r"ledger amount\s*dr/cr", k)), None)
        if name and amt and side:
            return r, {"name": name, "amount": amt, "side": side, "date": h.get("voucher date"), "type": h.get("voucher type name"),
                       "number": h.get("voucher number"), "narration": h.get("voucher narration") or h.get("ledger narration")}
    return None


def is_tally_vouchers(path):
    p = Path(str(path).strip().strip('"'))
    if p.suffix.lower() not in (".xlsx", ".xlsm"):
        return False
    try:
        import openpyxl
        wb = openpyxl.load_workbook(p, read_only=False)
        ok = any(_cols(ws) for ws in wb.worksheets if "read me" not in ws.title.lower())
        wb.close()
        return ok
    except Exception:
        return False


def _value(ws_f, ws_v, ref, depth=0):
    """The cell's value: Excel's stored result, else a simple formula worked out here ('=L3+L5+L6', '=0.09*L3')."""
    v = ws_v[ref].value
    if v is not None or depth > 20:
        return v
    f = ws_f[ref].value
    if isinstance(f, str) and f.startswith("="):
        expr = re.sub(r"\$?([A-Z]{1,3})\$?(\d+)", lambda m: repr(float(_value(ws_f, ws_v, m.group(1) + m.group(2), depth + 1) or 0)), f[1:])
        if re.fullmatch(r"[\d.+\-*/() eE]+", expr):
            return eval(expr)                                   # only numbers and + - * / ( ): checked just above
        return None
    return f


def read(path):
    """[{date, type, number, lines: [(ledger, debit, credit)]}] from every voucher sheet of the file."""
    import openpyxl
    wf = openpyxl.load_workbook(path)
    wv = openpyxl.load_workbook(path, data_only=True)
    vouchers = []
    for ws in wf.worksheets:
        if "read me" in ws.title.lower():
            continue
        hc = _cols(ws)
        if not hc:
            continue
        hr, c = hc
        wsv = wv[ws.title]
        cur = None
        for r in range(hr + 1, ws.max_row + 1):
            get = lambda k: ws.cell(r, c[k]).value if c.get(k) else None
            if get("date") not in (None, "") or get("number") not in (None, ""):
                d = get("date")
                cur = {"date": d.date() if hasattr(d, "date") else d, "type": str(get("type") or "").strip(), "number": str(get("number") or "").strip(),
                       "narration": str(get("narration") or "").strip(), "lines": [], "sheet": ws.title}
                vouchers.append(cur)
            led = get("name")
            if led in (None, "") or cur is None:
                continue                                        # item rows (Item Name / Qty / Rate): stock detail, not an entry
            amt = _value(ws, wsv, f"{openpyxl.utils.get_column_letter(c['amount'])}{r}")
            try:
                amt = abs(float(amt))
            except (TypeError, ValueError):
                cur.setdefault("problems", []).append(f"row {r}: amount of '{led}' not readable")
                continue
            side = str(get("side") or "").strip().lower()
            cur["lines"].append((str(led).strip(), amt if side.startswith("dr") else 0.0, amt if side.startswith("cr") else 0.0))
    wf.close()
    wv.close()
    return vouchers


def group_of(ledger, bal, roles):
    """The group of a ledger: GST ledgers by side; bank / cash; parties by the vouchers they appear in; others by the engine's rules."""
    if GST.search(ledger):
        return "Other current liabilities" if bal < 0 else "Other current assets"
    if BANKCASH.search(ledger):
        return "Cash and bank"
    g = FG.classify(ledger, max(bal, 0), max(-bal, 0))
    if ledger in roles and g not in ("Sales", "Purchases", "Cash and bank"):
        return "Trade receivables" if bal > 0 else "Trade payables"
    return g or ""


def build(path, business=None):
    vs = read(path)
    bal, roles, problems = defaultdict(float), {}, []
    for v in vs:
        dr = round(sum(x[1] for x in v["lines"]), 2)
        cr = round(sum(x[2] for x in v["lines"]), 2)
        if abs(dr - cr) > 0.01:
            problems.append(f"{v['type']} {v['number']} ({v['date']}): debit {dr:,.2f} but credit {cr:,.2f}")
        problems += [f"{v['type']} {v['number']}: {p}" for p in v.get("problems", [])]
        t = v["type"].lower()
        for led, d, c in v["lines"]:
            bal[led] += d - c
            other = not (GST.search(led) or BANKCASH.search(led) or FG.classify(led, d, c) in ("Sales", "Purchases", "Sales returns", "Purchase returns"))
            if other and re.search(r"sales|receipt|credit note|purchase|payment|debit note", t):
                roles[led] = t
    tb = [{"account": a, "debit": round(b, 2) if b > 0 else 0, "credit": round(-b, 2) if b < 0 else 0, "group": group_of(a, b, roles)}
          for a, b in sorted(bal.items()) if abs(b) > 0.004]
    case = {"business": dict(business or {}), "partners": [], "trial_balance": tb, "journal": [], "adjustments": [],
            "pre_notes": [f"{len(vs)} Tally vouchers read from {Path(path).name} (item rows are stock detail and are not entries)."],
            "pre_questions": [f"This Tally voucher does not balance - please check it: {p}" for p in problems]}
    case["business"].setdefault("name", Path(path).stem)
    ds = [v["date"] for v in vs if hasattr(v["date"], "year")]
    if ds:                                             # Indian financial year of the latest voucher (Apr 2023 -> 31-03-2024)
        last = max(ds)
        case["business"].setdefault("year_end", f"31-03-{last.year if last.month <= 3 else last.year + 1}")
    return vs, case, problems


def write(path, vs, case, out):
    m = FG.model_from(case)
    FG.write_excel(m, out)
    from openpyxl import load_workbook
    from openpyxl.styles import Font, PatternFill
    wb = load_workbook(out)
    bold, head = Font(bold=True), PatternFill("solid", fgColor="E8ECF8")
    ws = wb.create_sheet("Tally vouchers")
    ws.append(["Date", "Voucher type", "Voucher no.", "Ledger", "Debit", "Credit"])
    for c in ws[1]:
        c.font, c.fill = bold, head
    for v in vs:
        for led, d, c in v["lines"]:
            ws.append([v["date"], v["type"], v["number"], led, d or None, c or None])
            ws.cell(ws.max_row, 1).number_format = "DD-MM-YYYY"
    last = ws.max_row
    ws.append(["", "", "", "Total", f"=ROUND(SUM(E2:E{last}),2)", f"=ROUND(SUM(F2:F{last}),2)", f'=IF(ABS(E{last + 1}-F{last + 1})<0.01,"OK","CHECK")'])
    for c in ws[ws.max_row]:
        c.font = bold
    tb = wb.create_sheet("TB from vouchers")
    tb.append(["Ledger", "Group", "Balance from the vouchers (+ Dr / - Cr)", "Figure in the trial balance", "Check"])
    for c in tb[1]:
        c.font, c.fill = bold, head
    for r in case["trial_balance"]:
        i = tb.max_row + 1
        tb.append([r["account"], r["group"], f"=ROUND(SUMIFS('Tally vouchers'!$E$2:$E${last},'Tally vouchers'!$D$2:$D${last},A{i})"
                                             f"-SUMIFS('Tally vouchers'!$F$2:$F${last},'Tally vouchers'!$D$2:$D${last},A{i}),2)",
                   round(r["debit"] - r["credit"], 2), f'=IF(ABS(C{i}-D{i})<0.01,"OK","CHECK")'])
    inv = wb.create_sheet("Voucher totals")
    inv.append(["Date", "Voucher type", "Voucher no.", "Party", "Voucher total"])
    for c in inv[1]:
        c.font, c.fill = bold, head
    for v in vs:
        if v["lines"]:
            led, d, c = v["lines"][0]
            inv.append([v["date"], v["type"], v["number"], led, d or c])
            inv.cell(inv.max_row, 1).number_format = "DD-MM-YYYY"
    for col, w in zip("ABCDEF", (12, 14, 12, 30, 14, 14)):
        for s in (ws, tb, inv):
            s.column_dimensions[col].width = w
    wb.save(out)
    return m


def card_run(paths, outdir, business=None):
    """One Excel per Tally file (two sample files are two different sets of books, not one)."""
    from automations import inr
    outdir = Path(outdir)
    files, checks, numbers, qs, parts = [], [], {}, [], []
    for p in paths:
        vs, case, problems = build(p, business)
        out = outdir / f"final_accounts_{re.sub(r'[^A-Za-z0-9]+', '_', Path(p).stem)[:40]}.xlsx"
        m = write(p, vs, case, out)
        files.append(out.name)
        dr = round(sum(r["debit"] for r in case["trial_balance"]), 2)
        cr = round(sum(r["credit"] for r in case["trial_balance"]), 2)
        checks += [{"check": f"{Path(p).name}: every voucher balances (debit = credit)", "pass": not problems, "detail": "; ".join(problems[:3]) or f"{len(vs)} vouchers"},
                   {"check": f"{Path(p).name}: trial balance agrees", "pass": abs(dr - cr) < 0.01, "detail": f"₹{inr(dr)} = ₹{inr(cr)}"}]
        qs += [q for q in list(m.questions) if q not in qs]
        n = m.numbers()
        numbers.update({f"{Path(p).stem[:25]}: gross profit": n["gross_profit"], f"{Path(p).stem[:25]}: net profit": n["profit_for_the_year"]})
        parts.append(f"**{Path(p).name}** - {len(vs)} vouchers ({', '.join(sorted({v['type'] for v in vs}))}). Trial balance ₹{inr(dr)} = ₹{inr(cr)}:\n\n"
                     "| Ledger | Group | Debit | Credit |\n|---|---|---|---|\n"
                     + "\n".join(f"| {r['account']} | {r['group']} | {inr(r['debit']) if r['debit'] else ''} | {inr(r['credit']) if r['credit'] else ''} |"
                                 for r in case["trial_balance"]))
    summary = (f"I read **{len(paths)} Tally voucher file(s)**: each line's ledger, amount and Dr/Cr; the voucher date and number carried down to "
               "its lines; item rows kept as stock detail. Each file is its own set of books.\n\n" + "\n\n".join(parts)
               + "\n\n" + ("**Questions for you:**\n" + "\n".join(f"{i}. {q}" for i, q in enumerate(qs[:8], 1)) if qs else "")
               + "\n\nSheets in each Excel: Tally vouchers → TB from vouchers (a live check) → Voucher totals → trial balance → final accounts. "
                 "No opening balances or closing stock are in these files, so the profit is only what these vouchers show.")
    return {"summary": summary, "files": files, "checks": checks, "numbers": numbers, "questions": qs,
            "assumptions": ["A party's group (debtor / creditor) is taken from its voucher type: Sales / Receipt = customer, Purchase / Payment = supplier.",
                            "Opening balances and closing stock are not in Tally voucher files: give them for full final accounts."],
            "relevant_inputs": ["business_type", "business_name"]}
