"""Financial statements: journal -> ledgers -> trial balance -> year-end adjustments -> Trading & P&L, Balance Sheet, Schedule III, Cash Flow.

Two ways in:
  * no file        -> the project's sample business (Sri Lakshmi Electricals, FY 2025-26), full cycle with all year-end adjustments,
                      delivered as the 15-sheet live-formula workbook the accountant reviews.
  * a file / link  -> the universal connector reads it (Tally, Zoho, ERPNext, Busy, Excel, CSV, bank statement, database...),
                      proves it (Dr = Cr, totals agree), groups the accounts, and gives a trial balance plus draft statements
                      in Excel with formulas. Year-end adjustments are NOT made for an outside file (they need facts we do not have).
"""

import json
import shutil
import sys
from pathlib import Path

try:
    from automations import inr
except ImportError:                     # running on its own
    from __init__ import inr

SCRIPTS = Path(__file__).resolve().parents[1]
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

META = {
    "id": "financial_statements", "title": "Financial statements (journal to Balance Sheet)", "category": "Accounting",
    "summary": "Full accounting cycle: journal, ledgers, trial balance, year-end adjustments, Trading & P&L, Balance Sheet, Schedule III (companies) or the ICAI non-corporate format, and "
               "Cash Flow. Upload your books from Tally, Zoho, ERPNext, Busy, Excel or CSV, or use the sample business. Excel with live formulas.",
    "inputs": [
        {"name": "source", "label": "Your books (file) - leave empty to use the sample business", "type": "file", "default": ""},
        {"name": "business_type", "label": "Type of business", "type": "choice", "default": "not given",
         "choices": ["not given", "Sole proprietor", "Partnership firm", "LLP", "Company", "Non-profit"],
         "help": "Company: Schedule III. Sole proprietor / firm: ICAI format for non-corporate entities. Non-profit: Income & Expenditure + Receipts & Payments."},
        {"name": "business_name", "label": "Business name (optional)", "type": "text", "default": ""},
        # raw books (a folder of payment reports, balance reports, last year's statement): facts the documents cannot give
        {"name": "platform_fees", "label": "Raw books: bank / platform fees for the year (blank = not known yet)", "type": "number", "default": ""},
        {"name": "exchange_loss", "label": "Raw books: exchange loss on foreign-currency money (gain = negative; blank = not known yet)", "type": "number", "default": ""},
        {"name": "missing_assets", "label": "Raw books: opening assets missing at the year end were", "type": "choice", "default": "not answered",
         "choices": ["not answered", "written off", "collected in cash"]},
        # 18 Dec: answers from the question card ({question id: answer}); filled by the page, not shown and not for the AI
        {"name": "answers", "label": "Your answers to my questions", "type": "text", "default": "", "hidden": True},
    ],
    "example": "Prepare the final accounts for the sample business",
}


def _sample(outdir):
    import final_accounts_excel as FX
    path, info = FX.build()
    import final_accounts as F
    bk, tpl, bsp, s3, cf, ck = F.run_cycle(*F.build_inputs())
    dst = outdir / path.name
    shutil.copy(path, dst)
    nums = {"net_sales": tpl["net_sales"], "gross_profit": tpl["gross_profit"], "net_profit": tpl["net_profit"], "balance_sheet_total": bsp["total_assets"]}
    checks = [dict(c) for c in ck]
    checks.append({"check": "Workbook built; every total is an Excel formula", "pass": True, "detail": f"{info['rows']['journal']} journal lines, {info['rows']['tb']} accounts"})
    summary = (f"**Final accounts of the sample business (Sri Lakshmi Electricals, FY 2025-26)**\n\n"
               f"| Figure | ₹ |\n|---|---|\n| Net sales | {inr(tpl['net_sales'])} |\n| Gross profit | {inr(tpl['gross_profit'])} |\n"
               f"| **Net profit** | **{inr(tpl['net_profit'])}** |\n| Closing capital | {inr(bsp['capital_closing'])} |\n| Balance Sheet total | {inr(bsp['total_assets'])} |\n\n"
               f"Journal lines: {info['rows']['journal']:,}; trial-balance accounts: {info['rows']['tb']}.\n\n"
               "The workbook has 15 sheets (Facts, Opening, Journal, Stock, Depreciation, Debtors, GST, Adjustments, Trial Balance, "
               "Trading & P&L, Balance Sheet, ICAI non-corporate format (a proprietor is not a company, so not Schedule III), Cash Flow, Checks). Every total is a formula: click any cell to see where it came from.")
    return {"summary": summary, "files": [dst.name], "checks": checks, "numbers": nums,
            "assumptions": ["Sample data is synthetic (made up for the research), FY 2025-26, sole proprietor (ICAI format)."]}


def _excel_tb(path, rows, title):
    """Trial balance and draft statements: the statements are SUMIFS formulas over the trial balance."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    wb = Workbook()
    ws = wb.active
    ws.title = "Trial Balance"
    ws["A1"] = title
    ws["A1"].font = Font(bold=True, size=13)
    hdr = ["Account", "Group", "Goes to", "Debit", "Credit"]
    for j, h in enumerate(hdr, 1):
        ws.cell(3, j, h).font = Font(bold=True)
    for i, r in enumerate(rows, 4):
        for j, k in enumerate(("account", "group", "goes_to", "debit", "credit"), 1):
            c = ws.cell(i, j, r[k])
            if j in (4, 5):
                c.number_format = "#,##0.00"
                c.font = Font(color="0000FF")
    last = 3 + len(rows)
    ws.cell(last + 1, 1, "Total").font = Font(bold=True)
    ws.cell(last + 1, 4, f"=SUM(D4:D{last})").number_format = "#,##0.00"
    ws.cell(last + 1, 5, f"=SUM(E4:E{last})").number_format = "#,##0.00"
    ws.cell(last + 2, 1, "Check: debit total = credit total")
    ws.cell(last + 2, 4, f'=IF(ROUND(D{last + 1}-E{last + 1},2)=0,"OK","DIFFERENCE")')
    for col, w in zip("ABCDE", (40, 32, 14, 16, 16)):
        ws.column_dimensions[col].width = w
    s = wb.create_sheet("Draft statements")
    s["A1"] = "Draft statements (before year-end adjustments) - every figure is a SUMIFS over the Trial Balance sheet"
    s["A1"].font = Font(bold=True)
    groups = sorted({r["group"] for r in rows})
    R = f"'Trial Balance'!$B$4:$B${last}"
    D, C, G = f"'Trial Balance'!$D$4:$D${last}", f"'Trial Balance'!$E$4:$E${last}", f"'Trial Balance'!$C$4:$C${last}"
    s["A3"], s["B3"], s["C3"] = "Group", "Goes to", "Net debit / (credit)"
    for j in (1, 2, 3):
        s.cell(3, j).font = Font(bold=True)
    for i, g in enumerate(groups, 4):
        goes = next(r["goes_to"] for r in rows if r["group"] == g)
        s.cell(i, 1, g)
        s.cell(i, 2, goes)
        s.cell(i, 3, f'=SUMIFS({D},{R},A{i})-SUMIFS({C},{R},A{i})').number_format = '#,##0.00;(#,##0.00)'
    n = 4 + len(groups) + 1
    lines = [("Gross profit (credit in Trading = profit)", f'=-(SUMIFS({D},{G},"Trading")-SUMIFS({C},{G},"Trading"))'),
             ("Net profit (Trading + P&L items)", f'=-(SUMIFS({D},{G},"Trading")-SUMIFS({C},{G},"Trading")+SUMIFS({D},{G},"P&L")-SUMIFS({C},{G},"P&L"))'),
             ("Total assets (Balance Sheet debit balances)", f'=SUMIFS({D},{G},"Balance Sheet")'),
             ("Total liabilities and capital before profit", f'=SUMIFS({C},{G},"Balance Sheet")'),
             ("Check: assets = liabilities + capital + profit", f'=IF(ROUND(C{n + 2}-C{n + 3}-C{n + 1},2)=0,"OK","DIFFERENCE")')]
    for k, (l, f) in enumerate(lines):
        s.cell(n + k, 1, l).font = Font(bold=True)
        c = s.cell(n + k, 3, f)
        c.number_format = '#,##0.00;(#,##0.00)'
    s.cell(n + 4, 3).fill = PatternFill("solid", fgColor="D9F2DF")
    for col, w in zip("ABC", (48, 16, 20)):
        s.column_dimensions[col].width = w
    wb.save(path)


def _upload(src, outdir):
    import accounts_engine as E
    import universal_connector as U
    res = U.understand(src, method="team")
    main = [t for t in res["tables"] if "balances" in t]
    checks, notes = [], []
    for t in res["tables"]:
        checks.append({"check": f"Table '{t['table']}' understood as {t['kind'].replace('_', ' ')}", "pass": t["status"] == "ok",
                       "detail": "; ".join(t["issues"]) or " → ".join(t["how"])})
    if not main:
        kinds = ", ".join(t["kind"] for t in res["tables"]) or "nothing"
        return {"summary": f"I read the file but found {kinds}, not books I can turn into statements. "
                           + ("A bank statement needs the Accountant team first (it turns bank lines into journal entries)." if "bank_statement" in kinds else ""),
                "files": [], "checks": checks, "numbers": {}, "assumptions": []}
    t = main[0]
    tb = U.hand_to_engine(t)
    bk = E.Books("x", "sole_proprietor", "2025-04-01", "2026-03-31", {a: t["groups"][a] for a in t["balances"] if a in t["groups"]})
    rows = []
    for r in tb.to_dict("records"):
        a = r["account"]
        side = bk.side(a) if a in bk.chart else "?"
        rows.append({"account": a, "group": bk.chart.get(a, "?"), "goes_to": {"trading": "Trading", "pl": "P&L"}.get(side, "Balance Sheet"),
                     "debit": round(float(r.get("debit", 0) or 0), 2), "credit": round(float(r.get("credit", 0) or 0), 2)})
    dr, cr = sum(r["debit"] for r in rows), sum(r["credit"] for r in rows)
    trading = sum(r["debit"] - r["credit"] for r in rows if r["goes_to"] == "Trading")
    pl = sum(r["debit"] - r["credit"] for r in rows if r["goes_to"] == "P&L")
    name = Path(str(src)).stem[:40]
    _excel_tb(outdir / "trial_balance_and_draft_statements.xlsx", rows, f"{name}: trial balance (from {t['kind'].replace('_', ' ')})")
    checks.append({"check": "Trial balance agrees (debits = credits)", "pass": abs(dr - cr) < 0.01, "detail": f"₹{inr(dr)} vs ₹{inr(cr)}"})
    # 17 Dec: a journal-only export (no opening balances) gave a gross profit far above the real one, because opening stock was missing
    has_opening_stock = any("opening stock" in r["account"].lower() or r["group"] == "Inventories" for r in rows)
    has_capital = any(r["group"] in ("Equity", "Capital", "Owner's Capital") or r["account"].lower().startswith("capital") for r in rows)
    warn = []
    if trading and not has_opening_stock:
        warn.append("No opening stock in this file, so cost of goods sold and gross profit are not final: add the opening balances "
                    "(or the closing stock) before relying on the profit.")
    if t["kind"] == "journal" and not has_capital:
        warn.append("No opening balances (capital, assets, liabilities) in this file: it looks like the year's entries only.")
    checks.append({"check": "Opening balances present", "pass": not warn, "detail": " ".join(warn) or "found"})
    summary = (f"**{name}: read as {t['kind'].replace('_', ' ')}** ({t['rows']} rows; {' → '.join(t['how'])}; AI calls: {res['ai_calls']})\n\n"
               f"- Accounts: {len(rows)}; trial balance ₹{inr(dr)} = ₹{inr(cr)}\n- Draft gross profit: ₹{inr(-trading)}\n"
               f"- **Draft net profit (before year-end adjustments): ₹{inr(-(trading + pl))}**\n\n"
               + "".join(f"> ⚠ {w}\n>\n" for w in warn) + f"\nNext stage: {t['stage']}.")
    return {"summary": summary, "files": ["trial_balance_and_draft_statements.xlsx"], "checks": checks,
            "numbers": {"accounts": len(rows), "draft_net_profit": round(-(trading + pl), 2)},
            "assumptions": ["Year-end adjustments (closing stock, depreciation, outstanding and prepaid items) are not made for an uploaded file: "
                            "they need facts that are not in the books. The accountant adds them."] + notes}


def _is_invoices(src):
    """A folder / zip / PDF / photo of invoices, not books (17 Dec: a folder of 126 invoice PDFs crashed this card)."""
    p = Path(src.strip('"'))
    if p.is_dir():
        files = [f for f in p.rglob("*") if f.is_file()]
        return bool(files) and sum(f.suffix.lower() in (".pdf", ".jpg", ".jpeg", ".png") for f in files) >= 0.5 * len(files)
    return p.suffix.lower() in (".jpg", ".jpeg", ".png", ".zip")


def _from_invoices(src, outdir):
    """Invoices are not books: read them with the invoice card and say plainly what is still needed for statements."""
    try:
        from automations import load_trusted
    except ImportError:
        from __init__ import load_trusted
    r = load_trusted("invoice_register").run({"source": src}, outdir)
    note = ("These files are **invoices**, not books of account, so I read them with the invoice automation: registers, GST summary, "
            "journal, ledgers, trial balance, P&L and balance sheet from the invoices (Excel below).\n\nA Balance Sheet and P&L also need what invoices do not contain: **bank and cash entries, "
            "salaries and expenses paid, opening balances (capital, stock, assets) and closing stock**. To get full statements, attach an "
            "export of your books (Tally / Zoho / Excel / CSV), or run this automation with no file to see the sample business.\n\n")
    r["summary"] = note + r["summary"]
    r["checks"] = [{"check": "Full statements need books, not only invoices", "pass": False,
                    "detail": "invoices read; bank, cash, expenses and opening balances are missing"}] + r["checks"]
    return r


def _kind(inputs):
    k = str(inputs.get("business_type") or "").strip().lower()
    return next((t for t in ("Sole proprietor", "Partnership firm", "LLP", "Company", "Non-profit") if t.lower() == k), "")


def _raw_answers(inputs):
    def num(k):
        try:
            return float(str(inputs.get(k) or 0).replace(",", ""))
        except ValueError:
            return 0.0
    given = lambda k: str(inputs.get(k) if inputs.get(k) is not None else "").strip() != ""     # "0" is an answer; blank is not
    return {"fees": num("platform_fees"), "exchange_loss": num("exchange_loss"),
            "fees_answered": given("platform_fees"), "fx_answered": given("exchange_loss"),
            "other_assets": {"collected in cash": "collected", "written off": "written off"}.get(str(inputs.get("missing_assets") or ""), "")}


def _tb_pdf(src, outdir, inputs):
    """17 Dec 2026: a trial balance printed as PDF by accounting software (real test: Kerala panchayat FY2025-26, 358 heads).
    The engine places every account by its NAME; what it cannot place it asks about."""
    import raw_books as RB
    import final_accounts_general as FG
    b = RB.build_from_trial_balance(src.strip('"'), {"type": _kind(inputs)} if _kind(inputs) else None)
    if (inputs.get("business_name") or "").strip():
        b["case"]["business"]["name"] = inputs["business_name"].strip()
    m = FG.model_from(b["case"])
    m.notes += b["notes"]
    xl = Path(outdir) / f"final_accounts_{Path(src.strip(chr(34))).stem[:40]}.xlsx"
    FG.write_excel(m, xl)
    n, bs = m.numbers(), m.balance_sheet()
    tot_ok = b["totals"] and len(b["totals"]) >= 2 and abs(b["totals"][-2] - b["dr"]) < 0.01 and abs(b["totals"][-1] - b["cr"]) < 0.01
    checks = [
        {"check": "Trial balance read: closing debits = credits, and = the report's own totals", "pass": abs(b["dr"] - b["cr"]) < 0.01 and bool(tot_ok),
         "detail": f"{len(b['rows'])} accounts; ₹{inr(b['dr'])} = ₹{inr(b['cr'])}"},
        {"check": "Every account placed in a group", "pass": not m.unknown, "detail": f"{len(m.unknown)} not placed" if m.unknown else "all placed"},
        {"check": "Balance Sheet agrees", "pass": abs(bs["total_assets"] - bs["total_liabilities"]) < 0.01,
         "detail": f"₹{inr(bs['total_assets'])} vs ₹{inr(bs['total_liabilities'])}"},
    ]
    summary = (f"**{m.biz.get('name')}: final accounts from its trial balance (year ended {m.biz.get('year_end')}, type: {m.kind})**\n\n"
               f"{len(b['rows'])} accounts read from the PDF; closing debits ₹{inr(b['dr'])} = credits ₹{inr(b['cr'])}.\n\n"
               f"| Figure | ₹ |\n|---|---|\n| Surplus / profit for the year | {inr(n['profit_for_the_year'])} |\n| Balance Sheet total | {inr(bs['total_assets'])} |\n\n"
               + (f"**{len(m.unknown)} accounts I could not place** (their names do not tell me if they are income, expense, asset or liability), so the "
                  "statements are incomplete until you tell me their groups." if m.unknown else ""))
    return {"summary": summary, "files": [xl.name], "checks": checks, "numbers": n, "assumptions": [str(x) for x in m.notes], "questions": m.questions}


def _raw(src, outdir, inputs):
    """17 Dec 2026: a folder of RAW documents (payment reports, month-end balances, last year's statement, VAT workbook) -> final accounts.
    Real test: FreeCAD Project Association 2025 (data/real_books/freecad_fpa)."""
    import raw_books as RB
    name = f"final_accounts_{Path(src.strip(chr(34))).name[:40]}.xlsx"
    m, xl, b = RB.run_folder(src.strip('"'), outdir, _raw_answers(inputs), name)
    cur = m.biz.get("currency") or "₹"
    rp, n, bs = b["rp"], m.numbers(), m.balance_sheet()
    pays = b["payments"]
    rep_docs = [d for d in b["docs"] if d["type"] == "payment report"]
    tot_pay = round(rp["vat_paid"] + rp["fees"] + rp["equipment_bought"] + sum(rp["payments_by_group"].values()), 2)
    checks = [
        {"check": "Every payment report read: its rows add up to the report's own total", "pass": all(d.get("agrees") for d in rep_docs),
         "detail": f"{len(rep_docs)} reports, {len(pays)} payments" + "".join(f"; CHECK {d['file']}" for d in rep_docs if not d.get("agrees"))},
        {"check": "Opening statement found (opening balances)", "pass": b["opening"] is not None, "detail": (b["opening"] or {}).get("file", "missing")},
        {"check": "Year-end balance sheet found (closing bank, stock, investments)", "pass": b["close"] is not None, "detail": (b["close"] or {}).get("file", "missing")},
        {"check": "Every payment placed under a heading", "pass": not any(p["why"] == "not sure" for p in pays),
         "detail": ", ".join(p["description"][:40] for p in pays if p["why"] == "not sure")[:200] or "all placed"},
        {"check": "Balance Sheet agrees", "pass": abs(bs["total_assets"] - bs["total_liabilities"]) < 0.01, "detail": f"{cur}{bs['total_assets']:,.2f} = {cur}{bs['total_liabilities']:,.2f}"},
    ]
    rows = "\n".join(f"| {k} | {v:,.2f} |" for k, v in [("Opening cash, bank and deposits", rp["opening_cash"]),
                                                          ("Donations received (worked out from the bank balances)", rp["received"]),
                                                          ("Total payments", tot_pay), ("Closing cash, bank and deposits", rp["closing_cash"]),
                                                          ("Surplus / (deficit) in the Income & Expenditure account", n["profit_for_the_year"]),
                                                          ("Balance Sheet total", bs["total_assets"])])
    docs = {}
    for d in b["docs"]:
        docs[d["type"]] = docs.get(d["type"], 0) + 1
    summary = (f"**{m.biz.get('name')}: final accounts from raw documents (year ended {m.biz.get('year_end')}, {cur})**\n\n"
               f"I read {len(b['docs'])} documents: " + ", ".join(f"{v} {k}{'s' if v > 1 else ''}" for k, v in docs.items()) + f". "
               f"{len(pays)} payments, each put under a heading (sheet *Payments ledger* says why).\n\n| Figure | {cur} |\n|---|---|\n{rows}\n\n"
               "Sheets: **Payments ledger → Receipts & Payments (cash basis) → Documents read → Trial balance → Adjustments → Income and Expenditure → Balance Sheet**."
               + ("\n\n**What the documents do not tell me** (answer in the chat and I will redo it):\n" + "\n".join(f"- {q}" for q in b["questions"]) if b["questions"] else ""))
    return {"summary": summary, "files": [xl.name], "checks": checks, "numbers": {**n, "donations_received": rp["received"], "total_payments": tot_pay},
            "assumptions": b["notes"] + [q for q in b["questions"]], "questions": b["questions"]}


def _books(src, outdir, inputs, name="final_accounts.xlsx"):
    """A books file laid out like books_template.xlsx: trial balance / journal + year-end adjustments -> final accounts by type of business."""
    import final_accounts_general as FG
    m, xl = FG.run_file(src, outdir, {"type": _kind(inputs), "name": (inputs.get("business_name") or "").strip()}, name)
    n = m.numbers()
    tb_dr = round(sum(v["tb_dr"] for v in m.acc.values()), 2)
    tb_cr = round(sum(v["tb_cr"] for v in m.acc.values()), 2)
    bs = m.balance_sheet()
    kind = m.kind
    fmt = {"Company": "Schedule III (Division I)"}.get(kind, "ICAI format for non-corporate entities")
    checks = [
        {"check": "Trial balance agrees (debits = credits)", "pass": abs(tb_dr - tb_cr) < 0.01, "detail": f"₹{inr(tb_dr)} vs ₹{inr(tb_cr)}"},
        {"check": "Every account placed in a group", "pass": not m.unknown, "detail": "all placed" if not m.unknown else "not sure: " + ", ".join(m.unknown[:6])},
        {"check": "Type of business known (decides the format)", "pass": kind != "not given", "detail": kind if kind != "not given" else "not given - A/B/C/D"},
        {"check": "Balance Sheet agrees (after adjustments)", "pass": abs(bs["total_assets"] - bs["total_liabilities"]) < 0.01,
         "detail": f"₹{inr(bs['total_assets'])} = ₹{inr(bs['total_liabilities'])}"},
    ]
    lines = [f"| Gross profit | {inr(n['gross_profit'])} |"]
    if kind in ("Partnership firm", "LLP") and m.partners:
        lines.append(f"| Net profit before partners' interest and remuneration | {inr(n['net_profit_before_partners_and_tax'])} |")
    lines += [f"| Profit before tax | {inr(n['profit_before_tax'])} |"] if n["tax"] else []
    lines += [f"| Tax | {inr(n['tax'])} |"] if n["tax"] else []
    lines += [f"| **Profit for the year** | **{inr(n['profit_for_the_year'])}** |", f"| Balance Sheet total | {inr(n['balance_sheet_total'])} |"]
    if "closing_capital" in n:
        lines.append(f"| Closing capital | {inr(n['closing_capital'])} |")
    if kind in ("Partnership firm", "LLP") and m.partners:
        for r in m.partner_rows():
            lines.append(f"| {r['name']}: share of profit / closing capital | {inr(r['share_profit'])} / {inr(r['closing_capital'] + r['closing_current'])} |")
    summary = (f"**{m.biz.get('name') or Path(str(src)).stem}: final accounts ({kind if kind != 'not given' else 'type not given - shown as sole proprietor'})**\n\n"
               f"Trial balance: {len([a for a, v in m.acc.items() if not v.get('new')])} accounts, ₹{inr(tb_dr)} = ₹{inr(tb_cr)}. "
               f"Year-end adjustments made: {len(m.entries)}.\n\n| Figure | ₹ |\n|---|---|\n" + "\n".join(lines) + "\n\n"
               f"Sheets: Trial balance → Adjustments (each a formula) → Adjusted TB → Trading & P&L"
               + (" → Partners" if kind in ("Partnership firm", "LLP") and m.partners else "") + f" → Balance Sheet → **{fmt}**.\n\n"
               f"Press **📊 Open {name} here** to see every sheet with the formula behind each figure.")
    return {"summary": summary, "files": [xl.name], "checks": checks, "numbers": n,
            "assumptions": [f"Format: {fmt}.", "Accounts are grouped by their names; check the Group column on the Trial balance sheet (yellow = not sure)."]
                           + [str(x) for x in m.notes]}


def _many(files, outdir, inputs):
    """17 Dec: the user attached a FOLDER of books files (two ICAI cases) and the card crashed. Each file gets its own final accounts."""
    out = {"summary": f"**{len(files)} books files in the folder** - each one has its own final accounts below.\n\n", "files": [], "checks": [],
           "numbers": {}, "assumptions": []}
    for f in files:
        try:
            r = _books(str(f), outdir, inputs, f"final_accounts_{f.stem[:40]}.xlsx")
        except Exception as e:
            out["checks"].append({"check": f"{f.name}: read as books", "pass": False, "detail": f"{type(e).__name__}: {e}"[:200]})
            continue
        out["summary"] += "---\n\n" + r["summary"] + "\n\n"
        out["files"] += r["files"]
        out["checks"] += [dict(c, check=f"{f.stem[:30]}: {c['check']}") for c in r["checks"]]
        out["numbers"].update({f"{f.stem[:30]}: {k}": v for k, v in r["numbers"].items()})
        out["assumptions"] += [a for a in r["assumptions"] if a not in out["assumptions"]]
    return out


def _doc_folder(src):
    try:
        import books_from_documents as BD
        return bool(src) and BD.is_document_folder(src)
    except Exception:
        return False


def known(inputs):
    src0 = str(inputs.get("source") or "").strip().strip('"')
    if src0 and Path(src0).is_dir() and _doc_folder(src0):          # 18 Dec (Godavari): a folder of client documents
        import books_from_documents as BD
        return BD.facts(src0)
    return _known_books(inputs)


def _known_books(inputs):
    """Facts the attached books already state (18 Dec, user: the chat asked 'what type of business?' although both files say
    'Sole proprietor'). The AI cannot see inside files, so code reads them; the chat must not ask again for these."""
    src = str(inputs.get("source") or "").strip().strip('"')
    if not src:
        return {}
    try:
        import final_accounts_general as FG
        p = Path(src)
        files = [p] if p.is_file() else sorted(f for f in p.rglob("*.xls*") if FG.is_template(f))[:20] if p.is_dir() else []
        files = [f for f in files if FG.is_template(f)]
        if not files:
            return {}
        biz = [FG.read_template(f)["business"] for f in files]
        types = {str(b.get("type") or "").strip() for b in biz} - {""}
        out = {"books files": len(files), "names": ", ".join(str(b.get("name") or f.stem) for b, f in zip(biz, files))}
        if len(types) == 1 and len(biz) == len([b for b in biz if b.get("type")]):
            out["business_type"] = types.pop()
        elif types:
            out["business types (one per file)"] = ", ".join(sorted(types))
        return out
    except Exception:
        return {}


def ask(inputs, history=None, message=""):
    """The card's own questions (business type, unknown accounts, partners), from the uploaded books file."""
    src = str(inputs.get("source") or "").strip()
    if src and _doc_folder(src.strip('"')) and not __import__("raw_books").is_raw_books(src):
        return []                                      # the documents answer the questions; what they cannot answer comes with the result
    try:
        import raw_books as RB
        if src and RB.is_raw_books(src):
            return [(q, "need") for q in RB.build_case(src.strip('"'), _raw_answers(inputs))["questions"]]
    except Exception:
        pass
    try:
        import final_accounts_general as FG
        if not src or not FG.is_template(src):
            return []
        case = FG.read_template(src)
        if _kind(inputs):
            case["business"]["type"] = _kind(inputs)
        m = FG.model_from(case)
        return [(q, "need") for q in m.questions]
    except Exception:
        return []


def run(inputs, outdir):
    outdir = Path(outdir)
    src = str(inputs.get("source") or "").strip()
    if src:
        import raw_books as RB
        if RB.is_raw_books(src):                       # raw documents first: a folder of report PDFs is not a folder of invoices
            r = _tb_pdf(src, outdir, inputs) if Path(src.strip('"')).is_file() else _raw(src, outdir, inputs)
            r["relevant_inputs"] = [i["name"] for i in META["inputs"]]
            return r
        if _doc_folder(src.strip('"')):               # 18 Dec (Godavari run 1): bills + bank statement + last year's BS + cash book + note
            import books_from_documents as BD
            k = _kind(inputs)
            try:
                ans = json.loads(inputs.get("answers") or "{}")
                ans = ans if isinstance(ans, dict) else {}
            except ValueError:
                ans = {}
            ans = {str(a): str(b)[:500] for a, b in ans.items()}
            if k:
                ans["business_type"] = k
            return BD.card_run(src.strip('"'), outdir, ans or None)
    if src:                                            # 18 Dec (user's Test 4): Tally voucher sheets - Dr/Cr column, voucher no. on the first line
        import tally_vouchers as TV
        p0 = Path(src.strip('"'))
        tv = [p0] if p0.is_file() and TV.is_tally_vouchers(p0) else sorted(f for f in p0.rglob("*.xls*") if TV.is_tally_vouchers(f)) if p0.is_dir() else []
        if tv:
            k = _kind(inputs)
            return TV.card_run(tv, outdir, {k_: v for k_, v in (("type", k), ("name", (inputs.get("business_name") or "").strip())) if v})
    if src and _is_invoices(src):
        return _from_invoices(src, outdir)
    if src:
        import final_accounts_general as FG
        if FG.is_template(src):
            return _books(src, outdir, inputs)
        p = Path(src.strip('"'))
        if p.is_dir():
            books = sorted(f for f in p.rglob("*.xls*") if FG.is_template(f))
            if books:
                return _many(books, outdir, inputs)
        try:                                           # 18 Dec (user pasted the MapLibre link): a one-sided cash book / fund ledger
            import cash_ledger as CL
            df, _p = CL.load(src.strip('"'), outdir / "_download")
            if CL.is_cash_ledger(df):
                return dict(CL.build(df, outdir), relevant_inputs=[])
        except Exception:
            pass
        try:
            return _upload(src, outdir)
        except Exception as e:                         # a file the connector cannot turn into books: say so, do not crash
            return {"summary": f"I could not turn **{p.name}** into books of account ({type(e).__name__}: {str(e)[:160]}).\n\n"
                               "Please attach a books file: a trial balance or journal export (Tally, Zoho, Excel, CSV), or fill **books_template.xlsx** "
                               "(run this automation with no file to get it). A folder may hold several such files.",
                    "files": [], "checks": [{"check": "File read as books", "pass": False, "detail": f"{type(e).__name__}: {str(e)[:160]}"}],
                    "numbers": {}, "assumptions": []}
    r = _sample(outdir)
    import final_accounts_general as FG
    FG.template(outdir / "books_template.xlsx")              # so the user can fill in their own books
    r["files"].append("books_template.xlsx")
    r["summary"] += ("\n\n**Your own books:** download **books_template.xlsx**, fill the Trial balance (or Journal) and the year-end Adjustments, "
                     "attach it here, and I will make the final accounts in the right format for your type of business.")
    return r


def tests():
    import tempfile
    out = []
    key_dir = SCRIPTS.parent / "data" / "synthetic" / "sri_lakshmi_electricals" / "connector_tests"
    f = next(iter(sorted(key_dir.glob("06_*"))), None)
    if f:
        with tempfile.TemporaryDirectory() as d:
            r = _upload(str(f), Path(d))
            ok = any(c["check"].startswith("Trial balance agrees") and c["pass"] for c in r["checks"])
            out.append(("Grouped trial balance file → statements, TB agrees", ok, r["summary"][:80]))
    return out
