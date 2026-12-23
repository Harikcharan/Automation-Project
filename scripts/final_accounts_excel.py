"""
final_accounts_excel.py - the final accounts as a LIVE Excel workbook for an accountant to review.

Every figure that is worked out is an Excel formula (click a cell, read the formula bar, or use
Formulas > Trace Precedents). Only facts from source documents are typed in (blue font):
opening balances, the journal, stock movements, the asset register and the year-end information.

    .venv-rag/Scripts/python scripts/final_accounts_excel.py            # build the workbook
    .venv-rag/Scripts/python scripts/final_accounts_excel.py --verify   # also recalculate every formula in Python
                                                                        # and compare with the accounting engine

Output: results/final_accounts/final_accounts_FY2025-26_formulas.xlsx
"""

import re
import sys
from pathlib import Path

from openpyxl import Workbook
from openpyxl.formatting.rule import CellIsRule, FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter as COL
from openpyxl.workbook.defined_name import DefinedName

sys.path.insert(0, str(Path(__file__).resolve().parent))
import accounts_engine as E     # noqa: E402
import final_accounts as F      # noqa: E402

OUT = F.OUT / "final_accounts_FY2025-26_formulas.xlsx"

# ---- styles --------------------------------------------------------------------------------------------------------
NAVY, TEAL = "12324F", "0B5D63"
F_IN = Font(color="0000FF")                       # typed input (financial-model convention: blue = input)
F_B = Font(bold=True)
F_H = Font(bold=True, color="FFFFFF")
F_T = Font(bold=True, size=14, color=NAVY)
F_NOTE = Font(italic=True, color="5B636B")
FILL_H = PatternFill("solid", fgColor=NAVY)
FILL_IN = PatternFill("solid", fgColor="EEF4FF")
FILL_TOT = PatternFill("solid", fgColor="E6F1F1")
FILL_OK = PatternFill("solid", fgColor="D9F2DF")
FILL_BAD = PatternFill("solid", fgColor="FBD5D5")
THIN = Side(style="thin", color="9AA4AE")
TOP = Border(top=Side(style="thin", color=NAVY), bottom=Side(style="double", color=NAVY))
MONEY = '#,##0.00;(#,##0.00);"-"'
QTY = '#,##0.##;(#,##0.##);"-"'
DATE = "dd-mmm-yyyy"


def q(s):
    """Excel string literal."""
    return '"' + str(s).replace('"', '""') + '"'


def sref(ws, cell, absolute=True):
    c = re.sub(r"([A-Z]+)(\d+)", r"$\1$\2", cell) if absolute else cell
    return f"'{ws.title}'!{c}"


class Book:
    def __init__(self):
        self.wb = Workbook()
        self.wb.remove(self.wb.active)

    def sheet(self, title, heading, sub, widths):
        ws = self.wb.create_sheet(title)
        ws["A1"] = heading
        ws["A1"].font = F_T
        ws["A2"] = sub
        ws["A2"].font = F_NOTE
        for i, w in enumerate(widths, 1):
            ws.column_dimensions[COL(i)].width = w
        ws.sheet_view.showGridLines = False
        return ws

    def name(self, name, ws, rng):
        self.wb.defined_names[name] = DefinedName(name, attr_text=sref(ws, rng))


def header(ws, row, labels):
    for i, h in enumerate(labels, 1):
        c = ws.cell(row, i, h)
        c.font, c.fill = F_H, FILL_H
        c.alignment = Alignment(wrap_text=True, vertical="center")
    ws.row_dimensions[row].height = 32


def put(ws, row, col, value, fmt=None, font=None, fill=None, inp=False):
    c = ws.cell(row, col, value)
    if fmt:
        c.number_format = fmt
    if inp:
        c.font, c.fill = F_IN, FILL_IN
    if font:
        c.font = font
    if fill:
        c.fill = fill
    return c


def total_row(ws, row, cols, first, last, label="Total", label_col=1, fmt=MONEY):
    put(ws, row, label_col, label, font=F_B)
    for c in cols:
        L = COL(c)
        put(ws, row, c, f"=SUM({L}{first}:{L}{last})", fmt, font=F_B).border = TOP
    for c in range(1, max(cols) + 1):
        ws.cell(row, c).fill = FILL_TOT


def check_format(ws, rng):
    ws.conditional_formatting.add(rng, CellIsRule(operator="equal", formula=['"OK"'], fill=FILL_OK))
    ws.conditional_formatting.add(rng, CellIsRule(operator="notEqual", formula=['"OK"'], fill=FILL_BAD))


def narration(doc, category):
    m = re.search(r"Narration:\s*(.+)", doc or "")
    if m:
        return m.group(1).strip()[:90]
    first = (doc or "").strip().splitlines()
    return (first[0][:90] if first else "") or category


# ---- build ------------------------------------------------------------------------------------------------------------
def build():
    jl, ob, reg, mv, facts = F.build_inputs()
    bk, tpl, bsp, s3, cf, ck = F.run_cycle(jl, ob, reg, mv, facts)
    B = Book()
    wb = B.wb
    ADJ_TB = bk.tb("adjusted")

    # =============================== Read me ==================================
    rd = B.sheet("Read me", "Final accounts - Sri Lakshmi Electricals - year ended 31 March 2026",
                 "Live workbook: every worked-out figure is an Excel formula you can trace back to its source.", [4, 110])
    lines = [
        ("How to read this workbook", None),
        ("", "Blue text on a light-blue background = a fact typed in from a source document (bill, bank statement, year-end note). Change it and every statement updates."),
        ("", "Black text = a formula. Click the cell and read the formula bar, or use Formulas > Trace Precedents to see the arrows to where it came from."),
        ("", "Green 'OK' / red cells on the Checks sheet = automatic tests (trial balance agrees, Balance Sheet balances, cash flow ends at the bank balance ...)."),
        ("", "Formulas use readable names such as Journal_Account or TB_Balance. See them under Formulas > Name Manager."),
        ("Order of the sheets (same as the accounting cycle)", None),
        ("", "1. Facts - the year-end information received (outstanding expenses, prepaid insurance, bad debts, rates)."),
        ("", "2. Opening - opening balances on 1 April 2025."),
        ("", "3. Journal - every entry of the year from the day books (filter column C on one account to see its ledger)."),
        ("", "4. Stock moves + Stock - item-wise stock register and the closing stock valuation (AS 2, weighted average, lower of cost and NRV)."),
        ("", "5. Depreciation - asset register and depreciation for the year (AS 10, written down value, time-proportionate)."),
        ("", "6. Debtors - debtors after bad debts, for the provision for doubtful debts."),
        ("", "7. GST - input tax credit set off against output tax in the order of CGST Act s.49 / 49A / 49B."),
        ("", "8. Adjustments - the year-end adjustment entries; every amount points to its working."),
        ("", "9. Trial Balance - opening + journal = unadjusted TB; + adjustments = adjusted TB (all SUMIFS)."),
        ("", "10. Trading & P&L, 11. Balance Sheet (proprietor format), 12. ICAI non-corporate format (vertical; Schedule III is for companies), 13. Cash Flow (AS 3, indirect)."),
        ("", "14. Checks - automatic tests, and a comparison of every key figure with the accounting engine's own answer."),
        ("Please review as an accountant", None),
        ("", "These statements are the answer key the AI methods will be marked against. Tell me any treatment you would do differently (an adjustment, a classification, a format)."),
        ("", "Rounding: each adjustment is rounded to the paisa, as in the engine."),
    ]
    r = 4
    for a, b in lines:
        if b is None:
            put(rd, r, 1, a, font=Font(bold=True, size=12, color=TEAL))
        else:
            rd.cell(r, 2, b).alignment = Alignment(wrap_text=True)
        r += 1
    put(rd, r + 1, 2, "Sample: input", inp=True)
    put(rd, r + 2, 2, "Sample: formula result")

    # =============================== Facts ====================================
    fa = B.sheet("Facts", "Year-end information received", "Typed from the year-end notes (blue). Workings below them are formulas.", [46, 18, 26, 70])
    header(fa, 4, ["Item", "Value", "Name used in formulas", "Source / note"])
    FR = {}

    def fact(label, value, name, note="", fmt=MONEY, inp=True):
        nonlocal frow
        put(fa, frow, 1, label)
        put(fa, frow, 2, value, fmt, inp=inp)
        put(fa, frow, 3, name, font=F_NOTE)
        put(fa, frow, 4, note, font=F_NOTE)
        B.name(name, fa, f"B{frow}")
        FR[name] = f"B{frow}"
        frow += 1
        return name

    frow = 5
    fact("Year starts", F.FY_START, "FY_Start", "Financial year 2025-26", DATE)
    fact("Year ends", F.FY_END, "FY_End", "", DATE)
    fact("Last year starts", "=EDATE(FY_Start,-12)", "Prev_FY_Start", "needed for last year's depreciation", DATE, inp=False)
    fact("Last year ends", "=FY_Start-1", "Prev_FY_End", "", DATE, inp=False)
    frow += 1
    oo = {}
    for i, x in enumerate(facts["opening_outstanding"], 1):
        oo[x["expense"]] = fact(f"Last year's outstanding {x['expense'].lower()} (paid this year)", x["amount"], f"OpenOut_{i}", x["note"])
    fact("Last year's GST payable (paid this year)", facts["opening_gst_payable"], "Open_GST_Payable", "GST return for March 2025 paid in April 2025")
    frow += 1
    out = {}
    for i, x in enumerate(facts["outstanding"], 1):
        if x["expense"] == "Interest on Loan":
            fact("Term loan balance (credits - debits in the journal)", '=SUMIFS(Journal_Credit,Journal_Account,"HDFC Term Loan")-SUMIFS(Journal_Debit,Journal_Account,"HDFC Term Loan")',
                 "Loan_Balance", "from the Journal sheet", inp=False)
            fact("Loan interest rate (per year)", 0.105, "Loan_Rate", "HDFC term loan", "0.0%")
            out[x["expense"]] = fact("Outstanding interest for March 2026", "=ROUND(Loan_Balance*Loan_Rate/12,2)", f"Out_{i}", x["note"], inp=False)
        else:
            out[x["expense"]] = fact(f"Outstanding {x['expense'].lower()}", x["amount"], f"Out_{i}", x["note"])
    frow += 1
    p = facts["prepaid"][0]
    fact("Insurance premium paid", p["amount_paid"], "Ins_Paid", p["note"])
    fact("Policy period from", E.d(p["period_start"]), "Ins_From", "", DATE)
    fact("Policy period to", E.d(p["period_end"]), "Ins_To", "", DATE)
    fact("Months covered by the premium", "=(YEAR(Ins_To)-YEAR(Ins_From))*12+MONTH(Ins_To)-MONTH(Ins_From)+1", "Ins_Months", "", "0", inp=False)
    fact("Months falling after 31 March 2026", "=IF(Ins_To>FY_End,(YEAR(Ins_To)-YEAR(FY_End+1))*12+MONTH(Ins_To)-MONTH(FY_End+1)+1,0)", "Ins_Later", "", "0", inp=False)
    fact("Prepaid insurance", "=ROUND(Ins_Paid*Ins_Later/Ins_Months,2)", "Prepaid_Ins", "premium x later months / months covered", inp=False)
    frow += 1
    g = facts["goods_drawn"]
    fact("Goods taken by the owner - item", g["item"], "Drawn_Item", g["note"], "@")
    fact("Goods taken by the owner - quantity", g["qty"], "Drawn_Qty", "valued at weighted average cost (see Stock sheet)", QTY)
    (nrv_item, (nrv_qty, nrv_rate)), = facts["stock"]["nrv"].items()
    fact("Damaged stock - item", nrv_item, "NRV_Item", facts["stock"]["note"], "@")
    fact("Damaged stock - quantity", nrv_qty, "NRV_Qty", "", QTY)
    fact("Damaged stock - can be sold for (per unit)", nrv_rate, "NRV_Rate", "net realisable value")
    frow += 1
    bd_first = frow
    for i, x in enumerate(facts["bad_debts"], 1):
        put(fa, frow, 1, f"Bad debt {i} - party")
        put(fa, frow, 2, x["debtor"], "@", inp=True)
        put(fa, frow, 4, x["note"], font=F_NOTE)
        put(fa, frow + 1, 1, f"Bad debt {i} - amount")
        put(fa, frow + 1, 2, x["amount"], MONEY, inp=True)
        frow += 2
    # bad-debt list as two parallel ranges (party, amount) on columns F:G for SUMIFS
    put(fa, 4, 6, "Bad debt party", font=F_H, fill=FILL_H)
    put(fa, 4, 7, "Amount", font=F_H, fill=FILL_H)
    for i, x in enumerate(facts["bad_debts"]):
        put(fa, 5 + i, 6, f"=B{bd_first + 2 * i}")
        put(fa, 5 + i, 7, f"=B{bd_first + 2 * i + 1}", MONEY)
    nbd = max(1, len(facts["bad_debts"]))
    B.name("BadDebt_Party", fa, f"F5:F{4 + nbd + 5}")
    B.name("BadDebt_Amount", fa, f"G5:G{4 + nbd + 5}")
    fa.column_dimensions["F"].width, fa.column_dimensions["G"].width = 22, 14
    fact("Provision for doubtful debts (rate)", facts["provision_doubtful_rate"], "Prov_Rate", "on debtors remaining after bad debts", "0.0%")
    fact("Existing provision brought forward", 0, "Prov_Existing", "none last year")
    fact("Term loan due within 12 months", facts["current_maturities"], "Cur_Maturities", facts["loan_note"])
    bank_lines = jl[jl.source == "bank_statement"].sort_values(["date", "entry_id"])
    last_doc = bank_lines.iloc[-1].document
    stmt_close = float(re.search(r"Balance:\s*([\d.]+)", last_doc).group(1))
    fact("Closing balance per bank statement (31 Mar 2026)", stmt_close, "Bank_Stmt_Close", "last line of the March 2026 HDFC statement")
    fa.freeze_panes = "A5"

    # =============================== Opening ==================================
    op = B.sheet("Opening", "Opening balances - 1 April 2025", "Typed from last year's closing balance sheet and registers.", [34, 30, 16, 16])
    header(op, 4, ["Account", "Group", "Debit", "Credit"])
    obr = 5
    for a, v in ob.items():
        put(op, obr, 1, a, inp=True)
        put(op, obr, 2, bk.chart[a], inp=True)
        put(op, obr, 3, v if v > 0 else 0, MONEY, inp=True)
        put(op, obr, 4, -v if v < 0 else 0, MONEY, inp=True)
        obr += 1
    total_row(op, obr, [3, 4], 5, obr - 1)
    B.name("Opening_Account", op, f"A5:A{obr - 1}")
    B.name("Opening_Debit", op, f"C5:C{obr - 1}")
    B.name("Opening_Credit", op, f"D5:D{obr - 1}")
    OPEN_TOT = obr

    # =============================== Journal ==================================
    jo = B.sheet("Journal", "Journal - all entries of the year (from the day books)",
                 "Typed from source documents (classified in Step 2). Filter column C on an account to see its ledger.",
                 [12, 14, 32, 28, 15, 15, 26, 16, 70])
    header(jo, 4, ["Date", "Entry", "Account", "Group", "Debit", "Credit", "Type", "Source", "Narration"])
    jr = 5
    for x in jl.itertuples():
        put(jo, jr, 1, E.d(x.date), DATE, inp=True)
        put(jo, jr, 2, x.entry_id, inp=True)
        put(jo, jr, 3, x.account, inp=True)
        put(jo, jr, 4, x.account_group, inp=True)
        put(jo, jr, 5, float(x.debit), MONEY, inp=True)
        put(jo, jr, 6, float(x.credit), MONEY, inp=True)
        put(jo, jr, 7, x.category, inp=True)
        put(jo, jr, 8, x.source, inp=True)
        put(jo, jr, 9, narration(x.document, x.category), inp=True)
        jr += 1
    JL = jr - 1
    total_row(jo, jr, [5, 6], 5, JL, "Total of all entries")
    jo.auto_filter.ref = f"A4:I{JL}"
    jo.freeze_panes = "A5"
    B.name("Journal_Account", jo, f"C5:C{JL}")
    B.name("Journal_Debit", jo, f"E5:E{JL}")
    B.name("Journal_Credit", jo, f"F5:F{JL}")
    J_TOT = jr

    # =============================== Stock moves + Stock ======================
    sm = B.sheet("Stock moves", "Stock register - every movement of goods", "Typed from invoices, credit/debit notes and the owner's drawings note.",
                 [12, 32, 16, 10, 12, 16, 14])
    header(sm, 4, ["Date", "Item", "Movement", "Qty", "Cost rate", "Cost value", "Reference"])
    mr = 5
    for x in mv.itertuples():
        put(sm, mr, 1, E.d(x.date), DATE, inp=True)
        put(sm, mr, 2, x.item, inp=True)
        put(sm, mr, 3, x.kind, inp=True)
        put(sm, mr, 4, float(x.qty), QTY, inp=True)
        put(sm, mr, 5, None if x.rate is None or x.rate != x.rate else float(x.rate), MONEY, inp=True)
        put(sm, mr, 6, f'=IF(E{mr}="",0,D{mr}*E{mr})', MONEY)
        put(sm, mr, 7, x.ref, inp=True)
        mr += 1
    ML = mr - 1
    sm.auto_filter.ref = f"A4:G{ML}"
    sm.freeze_panes = "A5"
    B.name("Moves_Item", sm, f"B5:B{ML}")
    B.name("Moves_Kind", sm, f"C5:C{ML}")
    B.name("Moves_Qty", sm, f"D5:D{ML}")
    B.name("Moves_Value", sm, f"F5:F{ML}")

    st = B.sheet("Stock", "Closing stock valuation (AS 2)",
                 "Weighted average cost = (opening + purchases - purchase returns) value / quantity. Damaged units at lower of cost and NRV.",
                 [30, 10, 14, 10, 14, 10, 13, 10, 14, 12, 10, 10, 10, 11, 10, 11, 15])
    header(st, 4, ["Item", "Opening qty", "Opening value", "Purchased qty", "Purchased value", "Purch. return qty", "Purch. return value",
                   "Cost qty", "Cost value", "Avg cost", "Sold qty", "Sales return qty", "Taken by owner", "Closing qty",
                   "Damaged qty", "NRV / unit", "Closing value"])
    items = sorted(mv.item.unique())
    sr = 5
    for it in items:
        put(st, sr, 1, it)
        def S(col, kind, what="Moves_Qty", fmt=QTY):
            put(st, sr, col, f'=SUMIFS({what},Moves_Item,$A{sr},Moves_Kind,{q(kind)})', fmt)
        S(2, "opening"); S(3, "opening", "Moves_Value", MONEY)
        S(4, "purchase"); S(5, "purchase", "Moves_Value", MONEY)
        S(6, "purchase_return"); S(7, "purchase_return", "Moves_Value", MONEY)
        put(st, sr, 8, f"=B{sr}+D{sr}-F{sr}", QTY)
        put(st, sr, 9, f"=C{sr}+E{sr}-G{sr}", MONEY)
        put(st, sr, 10, f"=IF(H{sr}=0,0,I{sr}/H{sr})", MONEY)
        S(11, "sale"); S(12, "sales_return"); S(13, "drawings")
        put(st, sr, 14, f"=H{sr}-K{sr}+L{sr}-M{sr}", QTY)
        put(st, sr, 15, f"=IF(A{sr}=NRV_Item,NRV_Qty,0)", QTY)
        put(st, sr, 16, f'=IF(O{sr}>0,NRV_Rate,"")', MONEY)
        put(st, sr, 17, f"=ROUND((N{sr}-O{sr})*J{sr}+IF(O{sr}>0,O{sr}*MIN(J{sr},P{sr}),0),2)", MONEY)
        sr += 1
    SL = sr - 1
    total_row(st, sr, [17], 5, SL, "Closing stock")
    B.name("Closing_Stock_Value", st, f"Q{sr}")
    B.name("Stock_Item", st, f"A5:A{SL}")
    B.name("Stock_AvgCost", st, f"J5:J{SL}")
    B.name("Stock_ClosingQty", st, f"N5:N{SL}")
    sr += 2
    put(st, sr, 1, "Goods taken by the owner", font=F_B)
    put(st, sr + 1, 1, "Average cost of the item (rounded)")
    put(st, sr + 1, 2, "=ROUND(INDEX(Stock_AvgCost,MATCH(Drawn_Item,Stock_Item,0)),2)", MONEY)
    put(st, sr + 2, 1, "Value = quantity x average cost")
    put(st, sr + 2, 2, "=ROUND(Drawn_Qty*B{0},2)".format(sr + 1), MONEY, font=F_B)
    B.name("Goods_Drawn_Value", st, f"B{sr + 2}")
    st.freeze_panes = "B5"

    # =============================== Depreciation =============================
    de = B.sheet("Depreciation", "Depreciation schedule (AS 10)", "Written down value, time-proportionate by days. Last year's depreciation gives the opening WDV.",
                 [36, 20, 12, 13, 8, 7, 12, 13, 13, 13, 13, 9, 9, 13, 13])
    header(de, 4, ["Asset", "Account", "Put to use", "Cost", "Method", "Rate", "Bought before this year?", "Last year's depreciation",
                   "Gross block (opening)", "Additions this year", "Opening WDV", "Days used this year", "Days in year",
                   "Depreciation this year", "Closing WDV"])
    dr_ = 5
    for x in reg.itertuples():
        if E.d(x.date) < E.d("2024-04-01"):
            raise ValueError("asset older than last year: extend the depreciation formulas for more years")
        put(de, dr_, 1, x.asset, inp=True)
        put(de, dr_, 2, x.account, inp=True)
        put(de, dr_, 3, E.d(x.date), DATE, inp=True)
        put(de, dr_, 4, float(x.cost), MONEY, inp=True)
        put(de, dr_, 5, x.method, inp=True)
        put(de, dr_, 6, float(x.rate), "0%", inp=True)
        put(de, dr_, 7, f"=C{dr_}<FY_Start")
        put(de, dr_, 8, f"=IF(G{dr_},ROUND(D{dr_}*F{dr_}*(Prev_FY_End-MAX(C{dr_},Prev_FY_Start)+1)/(Prev_FY_End-Prev_FY_Start+1),2),0)", MONEY)
        put(de, dr_, 9, f"=IF(G{dr_},D{dr_},0)", MONEY)
        put(de, dr_, 10, f"=IF(G{dr_},0,D{dr_})", MONEY)
        put(de, dr_, 11, f"=IF(G{dr_},D{dr_}-H{dr_},0)", MONEY)
        put(de, dr_, 12, f"=FY_End-MAX(C{dr_},FY_Start)+1", "0")
        put(de, dr_, 13, "=FY_End-FY_Start+1", "0")
        put(de, dr_, 14, f'=ROUND(IF(E{dr_}="WDV",D{dr_}-H{dr_},D{dr_})*F{dr_}*L{dr_}/M{dr_},2)', MONEY)
        put(de, dr_, 15, f"=D{dr_}-H{dr_}-N{dr_}", MONEY)
        dr_ += 1
    DL = dr_ - 1
    total_row(de, dr_, [4, 8, 9, 10, 11, 14, 15], 5, DL)
    B.name("Dep_Account", de, f"B5:B{DL}")
    B.name("Dep_Additions", de, f"J5:J{DL}")
    B.name("Dep_ForYear", de, f"N5:N{DL}")
    B.name("Dep_ClosingWDV", de, f"O5:O{DL}")
    B.name("Dep_Total", de, f"N{dr_}")

    # =============================== Debtors ==================================
    db = B.sheet("Debtors", "Debtors after bad debts - for the provision for doubtful debts",
                 "Balance = opening + journal - bad debts written off. Provision is on debtors with a debit balance.", [34, 16, 16, 16, 16])
    header(db, 4, ["Debtor", "Opening + journal", "Bad debt written off", "Balance", "Counted (debit balances)"])
    debtors = [a for a, g_ in bk.chart.items() if g_ == "Trade Receivables" and a != "Provision for Doubtful Debts"]
    rr = 5
    for a in debtors:
        put(db, rr, 1, a)
        put(db, rr, 2, f"=SUMIFS(Opening_Debit,Opening_Account,A{rr})-SUMIFS(Opening_Credit,Opening_Account,A{rr})"
                       f"+SUMIFS(Journal_Debit,Journal_Account,A{rr})-SUMIFS(Journal_Credit,Journal_Account,A{rr})", MONEY)
        put(db, rr, 3, f"=SUMIFS(BadDebt_Amount,BadDebt_Party,A{rr})", MONEY)
        put(db, rr, 4, f"=B{rr}-C{rr}", MONEY)
        put(db, rr, 5, f"=MAX(D{rr},0)", MONEY)
        rr += 1
    total_row(db, rr, [2, 3, 4, 5], 5, rr - 1)
    put(db, rr + 2, 1, "Required provision = debtors x rate")
    put(db, rr + 2, 2, f"=ROUND(E{rr}*Prov_Rate,2)", MONEY)
    put(db, rr + 3, 1, "Less: existing provision")
    put(db, rr + 3, 2, "=Prov_Existing", MONEY)
    put(db, rr + 4, 1, "Charge to Profit & Loss", font=F_B)
    put(db, rr + 4, 2, f"=B{rr + 2}-B{rr + 3}", MONEY, font=F_B)
    B.name("Provision_Charge", db, f"B{rr + 4}")

    # =============================== GST ======================================
    gs = B.sheet("GST", "GST set-off - CGST Act s.49, 49A, 49B",
                 "IGST credit first (IGST, then CGST, then SGST); CGST credit against CGST then IGST; SGST against SGST then IGST; then the cash ledger.",
                 [8, 44, 14, 13, 13, 13, 13, 13, 13, 13, 13])
    heads = ["Input IGST", "Input CGST", "Input SGST", "Output IGST", "Output CGST", "Output SGST", "GST Cash Ledger", "Last year's payable"]
    header(gs, 4, ["Step", "What happens", "Amount used"] + heads)
    put(gs, 5, 2, "Balances at year end (opening + journal)", font=F_B)
    for i, h in enumerate(heads[:7]):
        c = 4 + i
        sign = "-" if h.startswith("Output") else ""
        f_ = (f"SUMIFS(Journal_Debit,Journal_Account,{q(h)})-SUMIFS(Journal_Credit,Journal_Account,{q(h)})"
              f"+SUMIFS(Opening_Debit,Opening_Account,{q(h)})-SUMIFS(Opening_Credit,Opening_Account,{q(h)})")
        put(gs, 5, c, f"={sign}({f_})", MONEY)
    put(gs, 5, 11, "=Open_GST_Payable", MONEY)
    col = {h: 4 + i for i, h in enumerate(heads)}
    steps = [("Input IGST", "Output IGST"), ("Input IGST", "Output CGST"), ("Input IGST", "Output SGST"),
             ("Input CGST", "Output CGST"), ("Input CGST", "Output IGST"), ("Input SGST", "Output SGST"), ("Input SGST", "Output IGST"),
             ("GST Cash Ledger", "Last year's payable"), ("GST Cash Ledger", "Output IGST"), ("GST Cash Ledger", "Output CGST"),
             ("GST Cash Ledger", "Output SGST")]
    gr = 6
    for n, (frm, to) in enumerate(steps, 1):
        put(gs, gr, 1, n)
        put(gs, gr, 2, f"{frm} used against {to.lower() if to.startswith('Last') else to}")
        a, b = COL(col[frm]), COL(col[to])
        put(gs, gr, 3, f"=ROUND(MAX(0,MIN({a}{gr - 1},{b}{gr - 1})),2)", MONEY, font=F_B)
        for h, c in col.items():
            L = COL(c)
            put(gs, gr, c, f"={L}{gr - 1}-C{gr}" if h in (frm, to) else f"={L}{gr - 1}", MONEY)
        gr += 1
    last = gr - 1
    put(gs, gr + 1, 2, "Output tax still payable (to GST Payable)", font=F_B)
    put(gs, gr + 1, 3, f"=G{last}+H{last}+I{last}", MONEY, font=F_B)
    put(gs, gr + 2, 2, "Unused credit carried forward", font=F_B)
    put(gs, gr + 2, 3, f"=D{last}+E{last}+F{last}+J{last}", MONEY, font=F_B)
    B.name("GST_Payable_New", gs, f"C{gr + 1}")
    B.name("GST_Credit_CF", gs, f"C{gr + 2}")
    B.name("GST_Cash_For_LastYear", gs, "C13")
    GST_START = {h: f"'GST'!${COL(c)}$5" for h, c in col.items()}

    # =============================== Adjustments ==============================
    ad = B.sheet("Adjustments", "Year-end adjustment entries", "Every amount points to its working (Facts, Stock, Depreciation, Debtors, GST).",
                 [9, 46, 30, 15, 15, 60])
    header(ad, 4, ["Entry", "Adjustment / account", "", "Debit", "Credit", "Rule and working"])
    ar = 5

    def line(acc, drf, crf):
        nonlocal ar
        put(ad, ar, 2, ("    " if not drf else "") + acc)
        put(ad, ar, 3, acc, font=Font(color="FFFFFF", size=1))       # account key used by SUMIFS (kept, but hidden)
        put(ad, ar, 4, drf or 0, MONEY)
        put(ad, ar, 5, crf or 0, MONEY)
        ar += 1

    for n, a in enumerate(bk.adjustments, 1):
        put(ad, ar, 1, f"ADJ-{n:02d}", font=F_B)
        put(ad, ar, 2, a.title, font=F_B)
        put(ad, ar, 6, a.rule, font=F_NOTE)
        ar += 1
        k = a.key
        if k.startswith("opening_outstanding_"):
            exp = k.split("_", 2)[2]
            (liab, _, _), _ = a.lines
            line(liab, f"={oo[exp]}", None); line(exp, None, f"={oo[exp]}")
        elif k.startswith("outstanding_"):
            exp = k.split("_", 1)[1]
            liab = a.lines[1][0]
            line(exp, f"={out[exp]}", None); line(liab, None, f"={out[exp]}")
        elif k.startswith("prepaid_"):
            line(a.lines[0][0], "=Prepaid_Ins", None); line(a.lines[1][0], None, "=Prepaid_Ins")
        elif k == "goods_drawn":
            line("Drawings", "=Goods_Drawn_Value", None); line("Purchases", None, "=Goods_Drawn_Value")
        elif k == "depreciation":
            line("Depreciation", "=Dep_Total", None)
            for acc in [x[0] for x in a.lines[1:]]:
                line(acc, None, f"=SUMIFS(Dep_ForYear,Dep_Account,{q(acc)})")
        elif k.startswith("bad_debts_"):
            party = k.split("_", 2)[2]
            line("Bad Debts", f"=SUMIFS(BadDebt_Amount,BadDebt_Party,{q(party)})", None)
            line(party, None, f"=SUMIFS(BadDebt_Amount,BadDebt_Party,{q(party)})")
        elif k == "provision_doubtful":
            line("Provision for Doubtful Debts (P&L)", "=Provision_Charge", None); line("Provision for Doubtful Debts", None, "=Provision_Charge")
        elif k == "gst_setoff":
            for h in ("Output IGST", "Output CGST", "Output SGST"):
                line(h, f"=MAX({GST_START[h]},0)", None)
            for h in ("Input IGST", "Input CGST", "Input SGST", "GST Cash Ledger"):
                line(h, None, f"=MAX({GST_START[h]},0)")
            line("GST Payable", "=MAX(GST_Cash_For_LastYear-GST_Payable_New,0)", "=MAX(GST_Payable_New-GST_Cash_For_LastYear,0)")
            line("GST Input Credit c/f", "=GST_Credit_CF", None)
        elif k == "closing_stock":
            line("Closing Stock", "=Closing_Stock_Value", None); line("Closing Stock (Trading)", None, "=Closing_Stock_Value")
        else:
            raise KeyError(f"no Excel formula for adjustment '{k}'")
        for i, w in enumerate(a.working[:6]):                 # the engine's working, as notes under the entry
            put(ad, ar + i, 6, "Working: " + w if i == 0 else w, font=F_NOTE)
        ar += len(a.working[:6]) + 1
    AL = ar - 1
    total_row(ad, ar, [4, 5], 5, AL, "Total of all adjustments")
    B.name("Adj_Account", ad, f"C5:C{AL}")
    B.name("Adj_Debit", ad, f"D5:D{AL}")
    B.name("Adj_Credit", ad, f"E5:E{AL}")
    ADJ_TOT = ar
    ad.column_dimensions["C"].width = 2

    # =============================== Trial Balance ============================
    tb = B.sheet("Trial Balance", "Trial balance - unadjusted and adjusted (31 March 2026)",
                 "Opening + journal = unadjusted; + adjustments = adjusted. Balance: debit is +, credit is -.",
                 [34, 28, 13, 15, 15, 15, 15, 15, 15, 14, 14, 15, 15, 15])
    header(tb, 5, ["Account", "Group", "Goes to", "Opening balance", "Journal debits", "Journal credits", "Unadjusted balance",
                   "Unadjusted Dr", "Unadjusted Cr", "Adjustment Dr", "Adjustment Cr", "Adjusted balance", "Adjusted Dr", "Adjusted Cr"])
    kinds = ["opening", "journal", "adjustment"]
    used = list(dict.fromkeys(bk.frame(kinds).account))
    order_groups = list(E.GROUPS)
    used.sort(key=lambda a: (order_groups.index(bk.chart[a]), a))
    side_name = {"trading": "Trading", "pl": "P&L", "bs": "Balance Sheet", "closing": "Closing"}
    ROW = {}
    tr = 6
    for a in used:
        ROW[a] = tr
        put(tb, tr, 1, a)
        put(tb, tr, 2, bk.chart[a])
        put(tb, tr, 3, side_name[bk.side(a)])
        put(tb, tr, 4, f"=SUMIFS(Opening_Debit,Opening_Account,A{tr})-SUMIFS(Opening_Credit,Opening_Account,A{tr})", MONEY)
        put(tb, tr, 5, f"=SUMIFS(Journal_Debit,Journal_Account,A{tr})", MONEY)
        put(tb, tr, 6, f"=SUMIFS(Journal_Credit,Journal_Account,A{tr})", MONEY)
        put(tb, tr, 7, f"=D{tr}+E{tr}-F{tr}", MONEY)
        put(tb, tr, 8, f"=MAX(G{tr},0)", MONEY)
        put(tb, tr, 9, f"=MAX(-G{tr},0)", MONEY)
        put(tb, tr, 10, f"=SUMIFS(Adj_Debit,Adj_Account,A{tr})", MONEY)
        put(tb, tr, 11, f"=SUMIFS(Adj_Credit,Adj_Account,A{tr})", MONEY)
        put(tb, tr, 12, f"=G{tr}+J{tr}-K{tr}", MONEY)
        put(tb, tr, 13, f"=MAX(L{tr},0)", MONEY)
        put(tb, tr, 14, f"=MAX(-L{tr},0)", MONEY)
        tr += 1
    TL = tr - 1
    total_row(tb, tr, [4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14], 6, TL)
    TB_TOT = tr
    put(tb, 3, 7, "Unadjusted TB agrees?", font=F_B)
    put(tb, 3, 9, f'=IF(ROUND(H{tr}-I{tr},2)=0,"OK","DIFFERENCE")')
    put(tb, 3, 12, "Adjusted TB agrees?", font=F_B)
    put(tb, 3, 14, f'=IF(ROUND(M{tr}-N{tr},2)=0,"OK","DIFFERENCE")')
    check_format(tb, "I3")
    check_format(tb, "N3")
    tb.freeze_panes = "B6"
    tb.auto_filter.ref = f"A5:N{TL}"
    B.name("TB_Account", tb, f"A6:A{TL}")
    B.name("TB_Group", tb, f"B6:B{TL}")
    B.name("TB_GoesTo", tb, f"C6:C{TL}")
    B.name("TB_Opening", tb, f"D6:D{TL}")
    B.name("TB_Balance", tb, f"L6:L{TL}")

    def T(a):            # adjusted balance of an account (Dr +, Cr -)
        return f"'Trial Balance'!$L${ROW[a]}" if a in ROW else "0"

    def TO(a):           # opening balance of an account
        return f"'Trial Balance'!$D${ROW[a]}" if a in ROW else "0"

    def G(grp):
        return f"SUMIFS(TB_Balance,TB_Group,{q(grp)})"

    # =============================== Trading & P&L ============================
    pl = B.sheet("Trading & P&L", "Trading and Profit & Loss Account for the year ended 31 March 2026",
                 "Every amount links to the adjusted trial balance.", [40, 16, 4, 50, 16])
    known = {"Sales", "Sales Returns", "Purchases", "Purchase Returns", "Opening Stock", "Closing Stock (Trading)"}

    def tr_formula(label):
        lab = label.strip()
        fixed = {"To Opening Stock": T("Opening Stock"), "To Purchases": T("Purchases"), "Less: Purchase Returns": T("Purchase Returns"),
                 "By Sales": "-" + T("Sales"), "Less: Sales Returns": "-" + T("Sales Returns"), "By Closing Stock": "-" + T("Closing Stock (Trading)")}
        if lab in fixed:
            return "=" + fixed[lab]
        acc = lab[3:]
        return "=" + (T(acc) if lab.startswith("To ") else "-" + T(acc))

    def two_sides(start, left, right, lt, rt):
        put(pl, start, 1, lt, font=F_H, fill=FILL_H); put(pl, start, 2, "₹", font=F_H, fill=FILL_H)
        put(pl, start, 4, rt, font=F_H, fill=FILL_H); put(pl, start, 5, "₹", font=F_H, fill=FILL_H)
        cells = {}
        for side, items, c in ((0, left, 1), (1, right, 4)):
            r_ = start + 1
            for lab, f_ in items:
                put(pl, r_, c, lab)
                put(pl, r_, c + 1, f_, MONEY)
                cells[lab] = f"{COL(c + 1)}{r_}"
                r_ += 1
        n = max(len(left), len(right))
        return start + 1, start + n, cells

    tdr = [(l, tr_formula(l)) for l, _ in tpl["trading_dr"] if not l.startswith("To Gross")]
    tcr = [(l, tr_formula(l)) for l, _ in tpl["trading_cr"] if not l.startswith("By Gross")]
    tstart = 4
    put(pl, 3, 1, "TRADING ACCOUNT", font=Font(bold=True, color=TEAL))
    first, lastr, cells = two_sides(tstart, tdr + [("To Gross Profit c/d", None)], tcr, "Dr", "Cr")
    gp_cell = cells["To Gross Profit c/d"]
    ncr = len(tcr)
    pl[gp_cell] = f"=SUM(E{first}:E{first + ncr - 1})-SUM(B{first}:B{first + len(tdr) - 1})"
    pl[gp_cell].font = F_B
    tot = lastr + 1
    put(pl, tot, 1, "Total", font=F_B); put(pl, tot, 2, f"=SUM(B{first}:B{lastr})", MONEY, font=F_B).border = TOP
    put(pl, tot, 4, "Total", font=F_B); put(pl, tot, 5, f"=SUM(E{first}:E{lastr})", MONEY, font=F_B).border = TOP
    B.name("Gross_Profit", pl, gp_cell)
    pstart = tot + 3
    put(pl, pstart - 1, 1, "PROFIT AND LOSS ACCOUNT", font=Font(bold=True, color=TEAL))
    pdr = [(l, "=" + T(l[3:])) for l, _ in tpl["pl_dr"] if l.startswith("To ") and not l.startswith(("To Net", "To Gross"))]
    pcr = [("By Gross Profit b/d", "=Gross_Profit")] + [(l, "=-" + T(l[3:])) for l, _ in tpl["pl_cr"] if l.startswith("By ") and not l.startswith(("By Gross", "By Net"))]
    first2, last2, cells2 = two_sides(pstart, pdr + [("To Net Profit (to Capital A/c)", None)], pcr, "Dr", "Cr")
    np_cell = cells2["To Net Profit (to Capital A/c)"]
    pl[np_cell] = f"=SUM(E{first2}:E{first2 + len(pcr) - 1})-SUM(B{first2}:B{first2 + len(pdr) - 1})"
    pl[np_cell].font = F_B
    tot2 = last2 + 1
    put(pl, tot2, 1, "Total", font=F_B); put(pl, tot2, 2, f"=SUM(B{first2}:B{last2})", MONEY, font=F_B).border = TOP
    put(pl, tot2, 4, "Total", font=F_B); put(pl, tot2, 5, f"=SUM(E{first2}:E{last2})", MONEY, font=F_B).border = TOP
    B.name("Net_Profit", pl, np_cell)
    B.name("Net_Sales", pl, f"E{tot2 + 3}")
    put(pl, tot2 + 3, 4, "Net sales (sales - returns)")
    pl[f"E{tot2 + 3}"] = "=-" + T("Sales") + "-" + T("Sales Returns")
    pl[f"E{tot2 + 3}"].number_format = MONEY
    # every Trading / P&L account must appear on the statement
    trade_items = f"(SUM(B{first}:B{first + len(tdr) - 1})-SUM(E{first}:E{first + ncr - 1}))"
    pl_items = f"(SUM(B{first2}:B{first2 + len(pdr) - 1})-SUM(E{first2 + 1}:E{first2 + len(pcr) - 1}))"
    B.name("PL_Coverage_Diff", pl, f"E{tot2 + 4}")
    put(pl, tot2 + 4, 4, "Accounts missing from this statement (should be 0)")
    pl[f"E{tot2 + 4}"] = f'=ROUND(SUMIFS(TB_Balance,TB_GoesTo,"Trading")+SUMIFS(TB_Balance,TB_GoesTo,"P&L")-{trade_items}-{pl_items},2)'
    pl[f"E{tot2 + 4}"].number_format = MONEY

    # =============================== Balance Sheet ============================
    bs = B.sheet("Balance Sheet", "Balance Sheet as at 31 March 2026 (sole proprietor)", "Liabilities on the left, assets on the right.",
                 [44, 15, 16, 3, 44, 15, 16])
    put(bs, 4, 1, "Liabilities", font=F_H, fill=FILL_H); put(bs, 4, 2, "₹", font=F_H, fill=FILL_H); put(bs, 4, 3, "₹", font=F_H, fill=FILL_H)
    put(bs, 4, 5, "Assets", font=F_H, fill=FILL_H); put(bs, 4, 6, "₹", font=F_H, fill=FILL_H); put(bs, 4, 7, "₹", font=F_H, fill=FILL_H)

    def liab_items():
        out_ = []
        cap_open = "(SUMIFS(Opening_Credit,Opening_Account,\"Capital\")-SUMIFS(Opening_Debit,Opening_Account,\"Capital\"))"
        out_.append(("Capital", [("Opening balance", "=" + cap_open), ("Add: Fresh capital introduced", f"=-{T('Capital')}-{cap_open}"),
                                 ("Add: Net profit", "=Net_Profit"), ("Less: Drawings", f"=-{T('Drawings')}")]))
        for title, _, items, _ in bsp["liabilities"][1:]:
            out_.append((title, [(a, f"=-{T(a)}") for a, _ in items]))
        return out_

    def asset_items():
        out_ = []
        for title, _, items, tot_ in bsp["assets"]:
            if title.startswith("Fixed Assets"):
                out_.append((title, [(a, f"=SUMIFS(Dep_ClosingWDV,Dep_Account,{q(a)})") for a, _ in items]))
            elif title == "Closing Stock":
                out_.append((title, None, "=" + T("Closing Stock")))
            elif title == "Sundry Debtors":
                out_.append((title, [(a, "=" + T("Provision for Doubtful Debts")) if a.startswith("Less: Provision") else (a, "=" + T(a)) for a, _ in items]))
            else:
                out_.append((title, [(a, "=" + T(a)) for a, _ in items]))
        return out_

    def write_side(c, groups):
        r_ = 5
        tots = []
        for gdef in groups:
            title, items = gdef[0], gdef[1]
            put(bs, r_, c, title, font=F_B)
            if items is None:
                put(bs, r_, c + 2, gdef[2], MONEY)
                tots.append(f"{COL(c + 2)}{r_}")
                r_ += 1
                continue
            r0 = r_ + 1
            for lab, f_ in items:
                put(bs, r_ + 1, c, "    " + lab)
                put(bs, r_ + 1, c + 1, f_, MONEY)
                r_ += 1
            put(bs, r_, c + 2, f"=SUM({COL(c + 1)}{r0}:{COL(c + 1)}{r_})", MONEY)
            tots.append(f"{COL(c + 2)}{r_}")
            r_ += 1
        return r_, tots

    lr, ltots = write_side(1, liab_items())
    arow, atots = write_side(5, asset_items())
    end = max(lr, arow) + 1
    put(bs, end, 1, "Total", font=F_B); put(bs, end, 3, "=" + "+".join(ltots), MONEY, font=F_B).border = TOP
    put(bs, end, 5, "Total", font=F_B); put(bs, end, 7, "=" + "+".join(atots), MONEY, font=F_B).border = TOP
    for c in range(1, 8):
        bs.cell(end, c).fill = FILL_TOT
    B.name("BS_Total_Liabilities", bs, f"C{end}")
    B.name("BS_Total_Assets", bs, f"G{end}")
    B.name("BS_Capital_Closing", bs, ltots[0].replace("C", "C"))
    put(bs, end + 2, 1, "Balance Sheet balances?", font=F_B)
    put(bs, end + 2, 3, '=IF(ROUND(BS_Total_Assets-BS_Total_Liabilities,2)=0,"OK","DIFFERENCE")')
    check_format(bs, f"C{end + 2}")

    # =============================== Schedule III =============================
    # 17 Dec (user): a sole proprietor is not a company - ICAI's "Formats of Financial Statements for Non-Corporate Entities"
    # (Foundation Paper 1, Annexure-I) applies, not Schedule III. Same structure, owners' fund in place of shareholders' funds.
    s3s = B.sheet("ICAI non-corporate format", "Financial statements - ICAI format for Non-Corporate Entities (sole proprietor)",
                  "Schedule III (Companies Act) is for companies; this business is a sole proprietorship, so ICAI's non-corporate format is used.",
                  [80, 8, 18])
    header(s3s, 4, ["Particulars", "Note", "₹ 31 Mar 2026"])
    rows3 = [("PART I - BALANCE SHEET AS AT 31 MARCH 2026", None, None),
             ("I. OWNERS' FUNDS AND LIABILITIES", None, None), ("(1) Owners' fund", None, None),
             ("    (a) Owner's capital account", 1, f"=-{T('Capital')}+Net_Profit-{T('Drawings')}"),
             ("(2) Non-current liabilities", None, None),
             ("    (a) Long-term borrowings", 2, f"=-{G('Long-term Borrowings')}-Cur_Maturities"),
             ("(3) Current liabilities", None, None),
             ("    (a) Short-term borrowings (current maturities of long-term debt)", 2, f"=Cur_Maturities-{G('Short-term Borrowings')}"),
             ("    (b) Trade payables", 3, f"=-{G('Trade Payables')}"),
             ("    (c) Other current liabilities", 4, f"=-{G('Other Current Liabilities')}"),
             ("    (d) Short-term provisions", None, f"=-{G('Short-term Provisions')}"),
             ("TOTAL", None, "SUM_EL"),
             ("II. ASSETS", None, None), ("(1) Non-current assets", None, None),
             ("    (a) (i) Property, plant and equipment", 5, f"={G('Property, Plant and Equipment')}"),
             ("(2) Current assets", None, None),
             ("    (b) Inventories", 6, f"={G('Inventories')}"), ("    (c) Trade receivables", 7, f"={G('Trade Receivables')}"),
             ("    (d) Cash and bank balances", 8, f"={G('Cash and Cash Equivalents')}"),
             ("    (e) Short-term loans and advances", None, f"={G('Short-term Loans and Advances')}"),
             ("    (f) Other current assets", 9, f"={G('Other Current Assets')}"),
             ("TOTAL", None, "SUM_A"),
             ("", None, None),
             ("PART II - STATEMENT OF PROFIT AND LOSS FOR THE YEAR ENDED 31 MARCH 2026", None, None),
             ("I. Revenue from operations", 10, f"=-{G('Revenue from Operations')}"),
             ("II. Other income", 11, f"=-{G('Other Income')}"),
             ("III. Total income (I + II)", None, "TOTINC"),
             ("IV. Expenses:", None, None),
             ("    (b) Purchases of stock-in-trade", 12, f"={G('Purchases of Stock-in-Trade')}"),
             ("    (c) Changes in inventories of stock-in-trade", 13, f"={G('Changes in Inventories')}"),
             ("    (e) Employee benefits expense", 14, f"={G('Employee Benefits Expense')}"),
             ("    (f) Depreciation and amortisation expense", 5, f"={G('Depreciation and Amortisation Expense')}"),
             ("    (g) Finance costs", 15, f"={G('Finance Costs')}"),
             ("    (h) Other expenses", 16, f"={G('Other Expenses')}"),
             ("    Total expenses", None, "TOTEXP"),
             ("V. Profit before exceptional and extraordinary items, partners' remuneration and tax (III - IV)", None, "PBT"),
             ("VI-VIII. Exceptional and extraordinary items", None, 0),
             ("X. Partners' remuneration (not applicable to a sole proprietor)", None, 0),
             ("XII. Tax expense (proprietor: taxed in the owner's own return)", None, 0),
             ("XVII. Profit / (Loss) for the period", None, "PFY")]
    r3 = 5
    mark = {}
    seg_start = r3
    for lab, note, f_ in rows3:
        put(s3s, r3, 1, lab, font=F_B if (note is None and f_ is None) or lab.startswith(("TOTAL", "III", "V.", "XVII")) else None)
        if note:
            put(s3s, r3, 2, note)
        if f_ == "SUM_EL":
            s3s.cell(r3, 3, f"=SUM(C{seg_start}:C{r3 - 1})")
            mark["EL"] = r3
            seg_start = r3 + 1
        elif f_ == "SUM_A":
            s3s.cell(r3, 3, f"=SUM(C{seg_start}:C{r3 - 1})")
            mark["A"] = r3
        elif f_ == "TOTINC":
            s3s.cell(r3, 3, f"=C{r3 - 2}+C{r3 - 1}")
            mark["INC"] = r3
            exp_start = r3 + 2
        elif f_ == "TOTEXP":
            s3s.cell(r3, 3, f"=SUM(C{exp_start}:C{r3 - 1})")
            mark["EXP"] = r3
        elif f_ == "PBT":
            s3s.cell(r3, 3, f"=C{mark['INC']}-C{mark['EXP']}")
            mark["PBT"] = r3
        elif f_ == "PFY":
            s3s.cell(r3, 3, f"=C{mark['PBT']}-SUM(C{mark['PBT'] + 1}:C{r3 - 1})")
            mark["PFY"] = r3
        elif f_ is not None:
            s3s.cell(r3, 3, f_)
        if f_ is not None:
            s3s.cell(r3, 3).number_format = MONEY
        if lab.startswith(("TOTAL", "XVII")):
            s3s.cell(r3, 3).border = TOP
            s3s.cell(r3, 3).font = F_B
        r3 += 1
    B.name("S3_Total_EL", s3s, f"C{mark['EL']}")
    B.name("S3_Total_Assets", s3s, f"C{mark['A']}")
    B.name("S3_Profit", s3s, f"C{mark['PFY']}")

    # =============================== Cash Flow ================================
    cfs = B.sheet("Cash Flow", "Cash Flow Statement for the year ended 31 March 2026 (AS 3, indirect method)",
                  "Changes in working capital = adjusted closing balance - opening balance, from the Trial Balance sheet.", [70, 18])
    header(cfs, 4, ["Particulars", "₹"])
    cr_ = 5

    def cfl(lab, f_=None, bold=False):
        nonlocal cr_
        put(cfs, cr_, 1, lab, font=F_B if bold else None)
        if f_ is not None:
            put(cfs, cr_, 2, f_, MONEY, font=F_B if bold else None)
        cr_ += 1
        return f"B{cr_ - 1}"

    cfl("A. Cash flow from operating activities", bold=True)
    npc = cfl("Net profit before tax", "=Net_Profit")
    cfl("Adjustments for:")
    a1 = cfl("  Depreciation", "=" + T("Depreciation"))
    a2 = cfl("  Interest expense (finance cost)", "=" + T("Interest on Loan"))
    a3 = cfl("  Interest income", "=" + T("Interest Income"))
    a4 = cfl("  Goods withdrawn by owner (non-cash, already in profit)", "=-Goods_Drawn_Value")
    opb = cfl("Operating profit before working capital changes", f"={npc}+{a1}+{a2}+{a3}+{a4}", True)
    wc_first = cr_
    skip = {"Interest Accrued on Loan"}
    for a in bk.chart:
        grp = bk.chart[a]
        if bk.side(a) != "bs" or E.CF_GROUP.get(grp) or a in skip or grp == "Closing Accounts" or a not in ROW and a != "Closing Stock":
            continue
        if a == "Closing Stock":
            cfl("  (Increase)/decrease in inventories", f"=-({T('Closing Stock')}-{TO('Opening Stock')})")
            continue
        lab = ("(Increase)/decrease in " if bk.nature(a) == "asset" else "Increase/(decrease) in ") + a
        cfl("  " + lab, f"=-({T(a)}-{TO(a)})")
    wc_last = cr_ - 1
    cfo = cfl("Net cash from operating activities (A)", f"={opb}+SUM(B{wc_first}:B{wc_last})", True)
    cfl("B. Cash flow from investing activities", bold=True)
    i1 = cfl("  Purchase of property, plant and equipment", "=-SUM(Dep_Additions)")
    i2 = cfl("  Interest received", "=-" + T("Interest Income"))
    cfi = cfl("Net cash used in investing activities (B)", f"={i1}+{i2}", True)
    cfl("C. Cash flow from financing activities", bold=True)
    f1 = cfl("  Capital introduced", f"=-({T('Capital')}-{TO('Capital')})")
    f2 = cfl("  Drawings in cash", f"=-({T('Drawings')}-Goods_Drawn_Value)")
    f3 = cfl("  Net proceeds from / (repayment of) borrowings",
             f"=-(({G('Long-term Borrowings')}+{G('Short-term Borrowings')})-(SUMIFS(TB_Opening,TB_Group,\"Long-term Borrowings\")+SUMIFS(TB_Opening,TB_Group,\"Short-term Borrowings\")))")
    f4 = cfl("  Interest paid", f"=-({T('Interest on Loan')}+({T('Interest Accrued on Loan')}-{TO('Interest Accrued on Loan')}))")
    cff = cfl("Net cash from financing activities (C)", f"={f1}+{f2}+{f3}+{f4}", True)
    net = cfl("Net increase / (decrease) in cash and cash equivalents (A + B + C)", f"={cfo}+{cfi}+{cff}", True)
    co = cfl("Cash and cash equivalents at the beginning of the year", '=SUMIFS(TB_Opening,TB_Group,"Cash and Cash Equivalents")')
    ce = cfl("Cash and cash equivalents at the end of the year", f"={co}+{net}", True)
    B.name("CF_Cash_End", cfs, ce)

    # =============================== Checks ===================================
    ch = B.sheet("Checks", "Automatic checks", "Each check is a formula. Green OK = passed.", [62, 18, 18, 16, 10])
    header(ch, 4, ["Check", "Figure A", "Figure B", "Difference", "Result"])
    cks = [("Opening balances: debits = credits", f"='Opening'!C{OPEN_TOT}", f"='Opening'!D{OPEN_TOT}"),
           ("Journal: debits = credits", f"='Journal'!E{J_TOT}", f"='Journal'!F{J_TOT}"),
           ("Adjustments: debits = credits", f"='Adjustments'!D{ADJ_TOT}", f"='Adjustments'!E{ADJ_TOT}"),
           ("Unadjusted trial balance agrees", f"='Trial Balance'!H{TB_TOT}", f"='Trial Balance'!I{TB_TOT}"),
           ("Adjusted trial balance agrees", f"='Trial Balance'!M{TB_TOT}", f"='Trial Balance'!N{TB_TOT}"),
           ("Balance Sheet balances (proprietor format)", "=BS_Total_Assets", "=BS_Total_Liabilities"),
           ("Balance Sheet balances (Schedule III)", "=S3_Total_Assets", "=S3_Total_EL"),
           ("Profit is the same in both formats", "=Net_Profit", "=S3_Profit"),
           ("Cash flow ends at the balance-sheet cash and bank", "=CF_Cash_End", '=SUMIFS(TB_Balance,TB_Group,"Cash and Cash Equivalents")'),
           ("Closing bank in books = bank statement", "=" + T("HDFC Bank Current A/c"), "=Bank_Stmt_Close"),
           ("Fixed assets: depreciation schedule = ledger balances", "=SUM(Dep_ClosingWDV)", f"={G('Property, Plant and Equipment')}"),
           ("Every Trading / P&L account is on the statement", "=PL_Coverage_Diff", "=0"),
           ("No item has negative closing stock", "=MIN(Stock_ClosingQty)", "=MAX(0,MIN(Stock_ClosingQty))")]
    r4 = 5
    for lab, a_, b_ in cks:
        put(ch, r4, 1, lab)
        put(ch, r4, 2, a_, MONEY)
        put(ch, r4, 3, b_, MONEY)
        put(ch, r4, 4, f"=ROUND(B{r4}-C{r4},2)", MONEY)
        put(ch, r4, 5, f'=IF(ABS(D{r4})<0.01,"OK","CHECK")')
        r4 += 1
    check_format(ch, f"E5:E{r4 - 1}")
    r4 += 1
    put(ch, r4, 1, "Excel formulas vs the accounting engine (Python)", font=Font(bold=True, size=12, color=TEAL))
    r4 += 1
    header(ch, r4, ["Figure", "This workbook", "Engine", "Difference", "Result"])
    r4 += 1
    stock_eng = float([a for a in bk.adjustments if a.key == "closing_stock"][0].table.value.sum())
    comp = [("Net sales", "=Net_Sales", tpl["net_sales"]), ("Gross profit", "=Gross_Profit", tpl["gross_profit"]),
            ("Net profit", "=Net_Profit", tpl["net_profit"]), ("Closing stock", "=Closing_Stock_Value", stock_eng),
            ("Depreciation", "=Dep_Total", float(bk.meta["dep_schedule"].dep_for_year.sum())),
            ("Closing capital", f"='Balance Sheet'!{ltots[0]}", bsp["capital_closing"]),
            ("Balance Sheet total", "=BS_Total_Assets", bsp["total_assets"]),
            ("Schedule III total", "=S3_Total_Assets", s3["total_assets"]),
            ("Cash at year end (cash flow)", "=CF_Cash_End", cf["cash_close_computed"])]
    eng_first = r4
    for lab, f_, v in comp:
        put(ch, r4, 1, lab)
        put(ch, r4, 2, f_, MONEY)
        put(ch, r4, 3, round(v, 2), MONEY, inp=True)
        put(ch, r4, 4, f"=ROUND(B{r4}-C{r4},2)", MONEY)
        put(ch, r4, 5, f'=IF(ABS(D{r4})<0.05,"OK","CHECK")')
        r4 += 1
    check_format(ch, f"E{eng_first}:E{r4 - 1}")
    r4 += 1
    put(ch, r4, 1, "Every adjusted trial balance figure vs the engine: see column P of the Trial Balance sheet.", font=F_NOTE)
    # engine's adjusted balance next to each TB row
    eng = {x.account: round(x.debit - x.credit, 2) for x in ADJ_TB.itertuples()}
    put(tb, 5, 16, "Engine adjusted balance", font=F_H, fill=FILL_H)
    put(tb, 5, 17, "Same?", font=F_H, fill=FILL_H)
    tb.column_dimensions["P"].width, tb.column_dimensions["Q"].width = 16, 8
    for a, r_ in ROW.items():
        put(tb, r_, 16, eng.get(a, 0.0), MONEY, inp=True)
        put(tb, r_, 17, f'=IF(ABS(L{r_}-P{r_})<0.05,"OK","CHECK")')
    check_format(tb, f"Q6:Q{TL}")

    wb.move_sheet("Checks", offset=-(len(wb.sheetnames) - 2))
    wb.calculation.fullCalcOnLoad = True
    OUT.parent.mkdir(parents=True, exist_ok=True)
    wb.save(OUT)
    return OUT, {"net_profit": tpl["net_profit"], "rows": {"journal": JL - 4, "tb": TL - 5}}


def verify(path):
    """Recalculate every formula in Python (the 'formulas' library) and list any check that is not OK."""
    import formulas
    xl = formulas.ExcelModel().loads(str(path)).finish()
    sol = xl.calculate()
    vals = {}
    for k, v in sol.items():
        try:
            vals[k.upper()] = v.value[0][0] if hasattr(v, "value") else v
        except Exception:
            pass
    def get(sheet, cell):
        for k in vals:
            if k.endswith(f"[{path.name.upper()}]{sheet.upper()}'!{cell}") or k.endswith(f"]{sheet.upper()}'!{cell}") or k.endswith(f"]{sheet.upper()}!{cell}"):
                return vals[k]
        return None
    from openpyxl import load_workbook
    wb = load_workbook(path)
    bad = 0
    for sheet, col in (("Checks", "E"), ("Trial Balance", "Q")):
        ws = wb[sheet]
        for r in range(5, ws.max_row + 1):
            f_ = ws[f"{col}{r}"].value
            if isinstance(f_, str) and f_.startswith("=IF("):
                v = get(sheet, f"{col}{r}")
                label = ws[f"A{r}"].value
                if v != "OK":
                    bad += 1
                    print(f"  NOT OK  {sheet} row {r} {label}: {v}  (A={get(sheet, f'B{r}')}, B={get(sheet, f'C{r}')})")
                elif sheet == "Checks":
                    print(f"  OK      {label}: {get(sheet, f'B{r}')}")
    print("ALL CHECKS OK" if bad == 0 else f"{bad} checks not OK")
    return bad


if __name__ == "__main__":
    path, info = build()
    print(f"-> {path}  (journal lines {info['rows']['journal']}, trial-balance accounts {info['rows']['tb']})")
    if "--verify" in sys.argv:
        sys.exit(1 if verify(path) else 0)
