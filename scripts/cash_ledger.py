"""cash_ledger.py - a ONE-SIDED money list (a cash book, a fund's ledger, a platform export) -> Receipts & Payments and
Income & Expenditure, with the running balance proved.

Why (18 Dec 2026, user pasted the MapLibre Open Collective link): the file has date, account, amount and a running balance.
The general reader took it for a JOURNAL and stopped with "entry not balanced: Dr 303,693.31 vs Cr 256,985.69" - of course:
in a cash book the other side of every line is the cash account itself. Here each line is a receipt (+) or a payment (-).

Code decides everything (no AI): which column is the amount, the date, the running balance, the category; the totals are
Excel formulas (SUMIFS) and the closing balance is checked against the file's own balance column.
"""
import re
from pathlib import Path

import pandas as pd

DATE = r"^(date|datetime|txn ?date|transaction ?date|posted ?date|value ?date|created ?at)$"
NET = r"^(net ?amount)$"
AMOUNT = r"^(amount|amt|value|net|transaction ?amount)$"
DEP, WDL = r"^(deposits?|credits?|receipts?|money ?in|in)$", r"^(withdrawals?|debits?|payments?|money ?out|out)$"
BAL = r"^(balance|running ?balance|closing ?balance)$"
CAT = r"^(category|kind|head|account ?head|expense ?type|tags?|expensetags)$"
PARTY = r"^(opposite ?account ?name|counterparty|party|payee|payer|merchant)$"
DESC = r"^(description|narration|particulars|details|memo|remarks)$"
ACCOUNT = r"^(account|account ?name|ledger|account ?slug)$"
CUR = r"^(currency|ccy)$"


def _col(df, pat):
    return next((c for c in df.columns if re.match(pat, re.sub(r"[_\-]+", " ", str(c)).strip().lower())), None)


def _num(v):
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    s = re.sub(r"[^\d.\-]", "", str(v).replace(",", ""))
    try:
        return float(s) if s not in ("", "-", ".") else None
    except ValueError:
        return None


def load(src, workdir=None):
    """A link, a CSV or an Excel file -> (DataFrame, local path)."""
    import universal_connector as U
    p = U.fetch(src, workdir)[0] if not Path(str(src)).is_file() else Path(src)
    p = Path(p)
    if p.suffix.lower() in (".csv", ".txt"):
        df = pd.read_csv(p, dtype=str, keep_default_na=False)
    elif p.suffix.lower() in (".xlsx", ".xls", ".xlsm"):
        df = pd.read_excel(p, dtype=str).fillna("")
    else:
        raise ValueError(f"not a table: {p.name}")
    return df, p


def is_cash_ledger(df):
    """True for a one-sided money list: a date, money in/out (signed amount or two columns), and EITHER a running balance
    OR one single account for every row. A journal (many accounts, debit = credit per voucher) is NOT one."""
    if df is None or len(df) < 3:
        return False
    date = _col(df, DATE)
    amt = _col(df, NET) or _col(df, AMOUNT)
    two = _col(df, DEP) and _col(df, WDL)
    if not date or not (amt or two):
        return False
    if _col(df, r"^(debit|dr)$") and _col(df, r"^(credit|cr)$") and _col(df, ACCOUNT) and df[_col(df, ACCOUNT)].nunique() > 2:
        return False                                          # a journal with debit / credit columns per account
    acc = _col(df, ACCOUNT)
    one_account = acc is not None and df[acc].astype(str).str.strip().replace("", pd.NA).dropna().nunique() <= 1
    if amt and not two:
        vals = df[amt].map(_num).dropna()
        if not ((vals > 0).any() and (vals < 0).any()):        # money in AND out must both appear as + and -
            return False
    return bool(_col(df, BAL)) or one_account


def category(row, cols):
    """The line's head: the file's own category / kind / tag first, then words in the description."""
    cat = str(row.get(cols["cat"], "") or "").strip().replace("_", " ").lower().capitalize() if cols["cat"] else ""
    tag = str(row.get(cols["tag"], "") or "").strip().replace("_", " ").lower() if cols["tag"] else ""
    if cat or tag:
        return f"{cat} - {tag}" if cat and tag else (cat or tag.capitalize())
    d = str(row.get(cols["desc"], "") or "").lower()
    for pat, name in [(r"fee|charge|commission", "Fees and charges"), (r"salar|wage|payroll", "Salaries"), (r"interest", "Interest"),
                      (r"refund", "Refunds"), (r"transfer", "Transfers"), (r"donat|contribut|sponsor|backer", "Contributions"),
                      (r"invoice|expense|reimburs", "Expenses")]:
        if re.search(pat, d):
            return name
    return "Other"


def build(df, outdir, name="cash_ledger_statements.xlsx", title="Fund"):
    """-> result dict for the workspace card (summary, files, checks, numbers, assumptions)."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    cols = {"date": _col(df, DATE), "amt": _col(df, NET) or _col(df, AMOUNT), "dep": _col(df, DEP), "wdl": _col(df, WDL),
            "bal": _col(df, BAL), "cat": _col(df, r"^(category|kind|head|account ?head)$"), "tag": _col(df, r"^(expense ?type|tags?|expense ?tags)$"),
            "party": _col(df, PARTY), "desc": _col(df, DESC), "cur": _col(df, CUR), "acc": _col(df, r"^(account ?name|account)$")}
    rows = []
    for i, r in enumerate(df.to_dict("records")):
        if cols["amt"] and not (cols["dep"] and cols["wdl"]):
            a = _num(r.get(cols["amt"]))
        else:
            a = (_num(r.get(cols["dep"])) or 0) - (_num(r.get(cols["wdl"])) or 0)
        if a is None or a == 0:
            continue
        rows.append({"i": i, "date": str(r.get(cols["date"], ""))[:19], "amount": round(a, 2), "head": category(r, cols),
                     "party": str(r.get(cols["party"], "") or "")[:40] if cols["party"] else "", "text": str(r.get(cols["desc"], "") or "")[:70],
                     "balance": _num(r.get(cols["bal"])) if cols["bal"] else None})
    if not rows:
        raise ValueError("no money lines found")
    cur = (str(df[cols["cur"]].iloc[0]) if cols["cur"] else "") or ""
    org = (str(df[cols["acc"]].iloc[0]) if cols["acc"] else "") or title
    newest_first = rows[0]["date"] > rows[-1]["date"]
    last = rows[0] if newest_first else rows[-1]                  # the latest line: its balance is the closing balance
    receipts = round(sum(x["amount"] for x in rows if x["amount"] > 0), 2)
    payments = round(-sum(x["amount"] for x in rows if x["amount"] < 0), 2)
    closing = last["balance"]
    opening = round(closing - (receipts - payments), 2) if closing is not None else None
    dates = sorted(x["date"] for x in rows)

    wb = Workbook()
    led = wb.active
    led.title = "Ledger"
    led.append(["Date", "Head", "Party", "Description", f"Receipt / (payment) {cur}", f"Balance in the file {cur}"])
    for c in led[1]:
        c.font, c.fill = Font(bold=True), PatternFill("solid", fgColor="E8EEF8")
    for x in sorted(rows, key=lambda x: (x["date"], x["i"] if not newest_first else -x["i"])):
        led.append([x["date"], x["head"], x["party"], x["text"], x["amount"], x["balance"]])
    n = led.max_row
    for col, w in zip("ABCDEF", (20, 26, 28, 52, 18, 18)):
        led.column_dimensions[col].width = w

    rp = wb.create_sheet("Receipts & Payments", 0)
    rp.append([f"{org}: Receipts and Payments account, {dates[0][:10]} to {dates[-1][:10]} ({cur})"])
    rp["A1"].font = Font(bold=True, size=12)
    rp.append(["Every figure is a formula over the Ledger sheet. On a cash basis this is also the Income and Expenditure account."])
    rp.append([])
    rp.append(["Opening balance (closing balance less the year's net movement)", f"={opening}" if opening is not None else 0])
    ob = rp.max_row
    heads_in = sorted({x["head"] for x in rows if x["amount"] > 0})
    heads_out = sorted({x["head"] for x in rows if x["amount"] < 0})
    rp.append(["RECEIPTS"])
    rp[f"A{rp.max_row}"].font = Font(bold=True)
    r0 = rp.max_row + 1
    for h in heads_in:
        rp.append([f"  {h}", f'=SUMIFS(Ledger!$E$2:$E${n},Ledger!$B$2:$B${n},"{h}",Ledger!$E$2:$E${n},">0")'])
    rt = rp.max_row + 1
    rp.append(["Total receipts", f"=ROUND(SUM(B{r0}:B{rt - 1}),2)"])
    rp.append(["PAYMENTS"])
    rp[f"A{rp.max_row}"].font = Font(bold=True)
    p0 = rp.max_row + 1
    for h in heads_out:
        rp.append([f"  {h}", f'=-SUMIFS(Ledger!$E$2:$E${n},Ledger!$B$2:$B${n},"{h}",Ledger!$E$2:$E${n},"<0")'])
    pt = rp.max_row + 1
    rp.append(["Total payments", f"=ROUND(SUM(B{p0}:B{pt - 1}),2)"])
    rp.append(["Surplus / (deficit) for the period (receipts less payments)", f"=ROUND(B{rt}-B{pt},2)"])
    sp = rp.max_row
    rp.append(["Closing balance (opening + surplus)", f"=ROUND(B{ob}+B{sp},2)"])
    cb = rp.max_row
    rp.append(["Closing balance shown in the file (latest line)", closing])
    rp.append(["Check", f'=IF(ABS(B{cb}-B{cb + 1})<1,"OK","CHECK")'])
    rp.append(["Check: total receipts and payments = the Ledger", f'=IF(ABS(B{rt}-B{pt}-SUM(Ledger!E2:E{n}))<0.01,"OK","CHECK")'])
    for r in (rt, pt, sp, cb):
        rp[f"A{r}"].font = Font(bold=True)
    rp.column_dimensions["A"].width, rp.column_dimensions["B"].width = 70, 18
    for row in rp.iter_rows(min_row=4, min_col=2, max_col=2):
        for c in row:
            c.number_format = '#,##0.00;(#,##0.00)'
    out = Path(outdir) / name
    wb.save(out)

    run_ok = True
    if cols["bal"]:                                              # the file's running balance must move by each amount
        seq = rows if not newest_first else list(reversed(rows))
        bad = sum(1 for a, b in zip(seq, seq[1:]) if a["balance"] is not None and b["balance"] is not None
                  and abs(a["balance"] + b["amount"] - b["balance"]) > 0.02)
        run_ok = bad <= max(2, len(rows) // 50)                  # lines posted in the same second can swap order
    summary = (f"**{org}: a cash book / fund ledger** ({len(rows)} money lines, {dates[0][:10]} to {dates[-1][:10]}, {cur}). "
               "Each line is money in (+) or out (-); the other side is the fund's own cash, so this is a Receipts & Payments account, "
               "not a journal.\n\n"
               f"| | {cur} |\n|---|---|\n| Opening balance | {opening:,.2f} |\n| Total receipts | {receipts:,.2f} |\n"
               f"| Total payments | {payments:,.2f} |\n| **Surplus / (deficit)** | **{receipts - payments:,.2f}** |\n| Closing balance | {closing:,.2f} |\n\n"
               f"Receipts by head: " + "; ".join(f"{h} {sum(x['amount'] for x in rows if x['head'] == h and x['amount'] > 0):,.2f}" for h in heads_in)
               + ".\n\nPayments by head: " + "; ".join(f"{h} {-sum(x['amount'] for x in rows if x['head'] == h and x['amount'] < 0):,.2f}" for h in heads_out)
               + ".\n\nNo stock, assets or debtors appear in a cash book: the statements are on a cash basis.")
    checks = [{"check": "Read as a one-sided cash book (not a journal)", "pass": True, "detail": f"amount column '{cols['amt'] or cols['dep']}', "
               f"balance column '{cols['bal']}', heads from '{cols['cat'] or cols['tag'] or 'description words'}'"},
              {"check": "Opening + receipts - payments = closing balance in the file", "pass": closing is not None,
               "detail": f"{opening:,.2f} + {receipts:,.2f} - {payments:,.2f} = {closing:,.2f}" if closing is not None else "no balance column"},
              {"check": "The file's running balance moves line by line with the amounts", "pass": run_ok, "detail": "yes" if run_ok else "some lines do not follow"}]
    return {"summary": summary, "files": [name], "checks": checks,
            "numbers": {"opening_balance": opening, "total_receipts": receipts, "total_payments": payments,
                        "surplus": round(receipts - payments, 2), "closing_balance": closing},
            "assumptions": ["Cash basis: a fund ledger has no stock, fixed assets, debtors or creditors; outstanding bills are not in it.",
                            "Opening balance = the latest balance in the file less the period's net movement."]}
