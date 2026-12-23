"""
connector_samples.py - the SAME books exported the way 11 different systems export them, to test the universal connector.

    .venv-rag/Scripts/python scripts/connector_samples.py

Writes data/synthetic/sri_lakshmi_electricals/connector_tests/:
    01_tally_daybook.xml        Tally Prime XML: vouchers + ledger masters (debit = negative AMOUNT, ISDEEMEDPOSITIVE)
    02_zoho_journal.csv         Zoho Books journal export (dd/MM/yyyy)
    03_odoo_journal_items.xlsx  Odoo journal items, accounts with codes ("1100 HDFC Bank ...")
    04_erpnext_gl.json          ERPNext REST API reply, account names with company suffix (" - SLE")
    05_busy_ledger.xlsx         ledger REPORT: title rows, one section per account, opening / closing rows
    06_trial_balance.xlsx       trial balance with title rows, group headings and a grand total
    07_amount_drcr.csv          one Amount column + a Dr/Cr column, Indian commas
    08_signed_amount.txt        tab separated, one signed amount column (which sign is debit is not said)
    09_accounts.sqlite          a database: gl_lines + ledger_master tables, odd column names
    10_hdfc_bank.csv            bank statement
    11_hindi_journal.csv        journal with Hindi column headings
    answer_key.json             for each file: what it is, the true balance of every account, the true group
"""

import json
import re
import sqlite3
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Font

sys.path.insert(0, str(Path(__file__).resolve().parent))
import final_accounts as F     # noqa: E402

OUT = F.BIZ / "connector_tests"
COMPANY = "Sri Lakshmi Electricals"

TALLY_GROUP = {"Trade Receivables": "Sundry Debtors", "Trade Payables": "Sundry Creditors", "Revenue from Operations": "Sales Accounts",
               "Purchases of Stock-in-Trade": "Purchase Accounts", "Other Expenses": "Indirect Expenses",
               "Employee Benefits Expense": "Indirect Expenses", "Finance Costs": "Indirect Expenses", "Other Income": "Indirect Incomes",
               "Property, Plant and Equipment": "Fixed Assets", "Owner's Capital": "Capital Account", "Long-term Borrowings": "Secured Loans",
               "Other Current Assets": "Duties & Taxes", "Other Current Liabilities": "Duties & Taxes", "Inventories": "Stock-in-Hand",
               "Changes in Inventories": "Stock-in-Hand", "Short-term Provisions": "Provisions"}
CODE_BASE = {"Property, Plant and Equipment": 1000, "Cash and Cash Equivalents": 1100, "Trade Receivables": 1200, "Other Current Assets": 1300,
             "Inventories": 1400, "Owner's Capital": 3000, "Long-term Borrowings": 2500, "Trade Payables": 2000, "Other Current Liabilities": 2100,
             "Revenue from Operations": 4000, "Other Income": 4500, "Purchases of Stock-in-Trade": 5000, "Changes in Inventories": 5100,
             "Employee Benefits Expense": 6000, "Finance Costs": 6500, "Other Expenses": 7000, "Short-term Provisions": 2200}


def tally_group(acc, grp):
    if grp == "Cash and Cash Equivalents":
        return "Cash-in-Hand" if acc == "Cash" else "Bank Accounts"
    if acc in ("Outstanding Salaries", "Outstanding Expenses"):
        return "Current Liabilities"
    return TALLY_GROUP.get(grp, "Current Liabilities")


def vch_type(source, category, lines):
    if category.startswith("sales_return") or category == "credit_note":
        return "Credit Note"
    if category.startswith("purchase_return") or category == "debit_note":
        return "Debit Note"
    if "sale" in category:
        return "Sales"
    if "purchase" in category:
        return "Purchase"
    if source == "bank_statement":
        bank = [l for l in lines if l.account == "HDFC Bank Current A/c"]
        return "Receipt" if bank and bank[0].debit > 0 else "Payment"
    return "Payment" if "cash" in source else "Journal"


def indian(x):
    s = f"{abs(x):.2f}"
    w, f = s.split(".")
    if len(w) > 3:
        head, tail, parts = w[:-3], w[-3:], []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        w = ",".join(([head] if head else []) + parts + [tail])
    return w + "." + f


def build():
    OUT.mkdir(parents=True, exist_ok=True)
    jl, _old = F.load_journal()
    opening = pd.read_csv(F.YE / "opening_balances.csv")
    chart = dict(zip(jl.account, jl.account_group)) | {"Opening Stock": "Changes in Inventories", "Outstanding Salaries": "Other Current Liabilities",
                                                        "Outstanding Expenses": "Other Current Liabilities", "GST Payable": "Other Current Liabilities"}
    jl = jl.copy()
    jl["vtype"] = ""
    for eid, g in jl.groupby("entry_id", sort=False):
        jl.loc[g.index, "vtype"] = vch_type(g.source.iloc[0], g.category.iloc[0], list(g.itertuples()))
    jl["narr"] = jl.document.map(lambda d: (re.search(r"Narration:\s*(.+)", d or "") or re.search(r"^(.+)$", d or "", re.M)).group(1)[:80])
    accounts = sorted(set(jl.account))
    code = {}
    for grp in CODE_BASE:
        for i, a in enumerate(sorted(a for a in chart if chart[a] == grp)):
            code[a] = CODE_BASE[grp] + 10 * (i + 1)
    # true balances
    j_bal = (jl.groupby("account").debit.sum() - jl.groupby("account").credit.sum()).round(2).to_dict()
    o_bal = {r.account: round(r.debit - r.credit, 2) for r in opening.itertuples()}
    closing = {a: round(o_bal.get(a, 0) + j_bal.get(a, 0), 2) for a in set(o_bal) | set(j_bal)}
    key = {}

    def keep(name, kind, balances, name_map=None, groups=None, note="", extra=None):
        nm = name_map or {a: a for a in balances}
        key[name] = {"kind": kind, "note": note, "balances": {k: v for k, v in balances.items() if abs(v) > 0.004},
                     "name_map": {f: o for f, o in nm.items()},
                     "groups": {f: chart.get(o, "") for f, o in nm.items()} if groups is None else groups} | (extra or {})

    # 01 Tally XML ----------------------------------------------------------------------------------------------
    env = ET.Element("ENVELOPE")
    ET.SubElement(ET.SubElement(env, "HEADER"), "TALLYREQUEST").text = "Import Data"
    req = ET.SubElement(ET.SubElement(ET.SubElement(env, "BODY"), "IMPORTDATA"), "REQUESTDATA")
    for a in accounts:
        tm = ET.SubElement(req, "TALLYMESSAGE")
        led = ET.SubElement(tm, "LEDGER", NAME=a, ACTION="Create")
        ET.SubElement(led, "PARENT").text = tally_group(a, chart[a])
        ET.SubElement(led, "OPENINGBALANCE").text = f"{-o_bal.get(a, 0):.2f}"
    for eid, g in jl.groupby("entry_id", sort=False):
        tm = ET.SubElement(req, "TALLYMESSAGE")
        v = ET.SubElement(tm, "VOUCHER", VCHTYPE=g.vtype.iloc[0], ACTION="Create")
        ET.SubElement(v, "DATE").text = g.date.iloc[0].replace("-", "")
        ET.SubElement(v, "VOUCHERTYPENAME").text = g.vtype.iloc[0]
        ET.SubElement(v, "VOUCHERNUMBER").text = eid
        ET.SubElement(v, "NARRATION").text = g.narr.iloc[0]
        for x in g.itertuples():
            le = ET.SubElement(v, "ALLLEDGERENTRIES.LIST")
            ET.SubElement(le, "LEDGERNAME").text = x.account
            ET.SubElement(le, "ISDEEMEDPOSITIVE").text = "Yes" if x.debit > 0 else "No"
            ET.SubElement(le, "AMOUNT").text = f"{-x.debit if x.debit > 0 else x.credit:.2f}"
    ET.ElementTree(env).write(OUT / "01_tally_daybook.xml", encoding="utf-8", xml_declaration=True)
    keep("01_tally_daybook.xml", "journal", j_bal, note="Tally Prime XML day book with ledger masters",
         groups={a: chart[a] for a in accounts})

    # 02 Zoho CSV -------------------------------------------------------------------------------------------------
    z = pd.DataFrame({"Journal Date": pd.to_datetime(jl.date).dt.strftime("%d/%m/%Y"), "Journal Number": jl.entry_id,
                      "Reference Number": jl.vtype, "Account": jl.account, "Notes": jl.narr,
                      "Debit": jl.debit.map(lambda v: f"{v:.2f}" if v else ""), "Credit": jl.credit.map(lambda v: f"{v:.2f}" if v else ""),
                      "Currency Code": "INR"})
    z.to_csv(OUT / "02_zoho_journal.csv", index=False)
    keep("02_zoho_journal.csv", "journal", j_bal, note="Zoho Books journal export")

    # 03 Odoo XLSX --------------------------------------------------------------------------------------------------
    nm = {f"{code.get(a, 9990)} {a}": a for a in accounts}
    inv = {v: k for k, v in nm.items()}
    wb = Workbook(); ws = wb.active; ws.title = "Journal Items"
    ws.append(["Date", "Journal Entry", "Account", "Partner", "Label", "Debit", "Credit"])
    for x in jl.itertuples():
        ws.append([pd.Timestamp(x.date).to_pydatetime(), f"MISC/2025/{x.entry_id}", inv[x.account],
                   x.account if chart[x.account] in ("Trade Receivables", "Trade Payables") else "", x.narr, x.debit, x.credit])
    wb.save(OUT / "03_odoo_journal_items.xlsx")
    keep("03_odoo_journal_items.xlsx", "journal", {inv[a]: v for a, v in j_bal.items()}, nm, note="Odoo journal items, account codes")

    # 04 ERPNext JSON ---------------------------------------------------------------------------------------------
    nm = {f"{a} - SLE": a for a in accounts}
    data = [{"name": f"GLE-{i:05d}", "posting_date": x.date, "voucher_type": x.vtype, "voucher_no": x.entry_id, "account": f"{x.account} - SLE",
             "debit": x.debit, "credit": x.credit, "against": "", "remarks": x.narr, "company": COMPANY, "is_cancelled": 0}
            for i, x in enumerate(jl.itertuples(), 1)]
    (OUT / "04_erpnext_gl.json").write_text(json.dumps({"data": data}, indent=1), encoding="utf-8")
    keep("04_erpnext_gl.json", "journal", {f"{a} - SLE": v for a, v in j_bal.items()}, nm, note="ERPNext GL Entry API reply")

    # 05 Busy-style ledger report -----------------------------------------------------------------------------------
    wb = Workbook(); ws = wb.active; ws.title = "Ledger"
    ws.append([COMPANY.upper()]); ws["A1"].font = Font(bold=True)
    ws.append(["Ledger Report from 01-04-2025 to 31-03-2026"]); ws.append([])
    for a in sorted(closing):
        g = jl[jl.account == a]
        if g.empty and abs(o_bal.get(a, 0)) < 0.005:
            continue
        ws.append([f"Account : {a}"]); ws.cell(ws.max_row, 1).font = Font(bold=True)
        ws.append(["Date", "Particulars", "Vch Type", "Vch No.", "Debit (Rs)", "Credit (Rs)", "Balance"])
        run = o_bal.get(a, 0)
        ws.append(["", "Opening Balance", "", "", run if run > 0 else "", -run if run < 0 else "", f"{indian(run)} {'Dr' if run >= 0 else 'Cr'}"])
        for x in g.itertuples():
            run = round(run + x.debit - x.credit, 2)
            contra = jl[(jl.entry_id == x.entry_id) & (jl.account != a)].account
            ws.append([pd.Timestamp(x.date).strftime("%d-%m-%Y"), contra.iloc[0] if len(contra) == 1 else "As per details", x.vtype, x.entry_id,
                       x.debit or "", x.credit or "", f"{indian(run)} {'Dr' if run >= 0 else 'Cr'}"])
        ws.append(["", "Closing Balance", "", "", "", "", f"{indian(run)} {'Dr' if run >= 0 else 'Cr'}"])
        ws.append([])
    wb.save(OUT / "05_busy_ledger.xlsx")
    keep("05_busy_ledger.xlsx", "ledger", closing, note="ledger report with one section per account")

    # 06 grouped trial balance --------------------------------------------------------------------------------------
    wb = Workbook(); ws = wb.active; ws.title = "TB"
    ws.append([COMPANY]); ws.append(["Trial Balance as at 31-Mar-2026"]); ws.append([])
    ws.append(["Particulars", "Debit", "Credit"])
    by_tg = {}
    for a, v in closing.items():
        if abs(v) > 0.004:
            by_tg.setdefault(tally_group(a, chart[a]), []).append((a, v))
    for tg in sorted(by_tg):
        ws.append([tg]); ws.cell(ws.max_row, 1).font = Font(bold=True)
        for a, v in sorted(by_tg[tg]):
            ws.append([f"   {a}", v if v > 0 else None, -v if v < 0 else None])
    ws.append(["Grand Total", round(sum(v for v in closing.values() if v > 0), 2), round(-sum(v for v in closing.values() if v < 0), 2)])
    wb.save(OUT / "06_trial_balance.xlsx")
    keep("06_trial_balance.xlsx", "trial_balance", closing, note="unadjusted trial balance with Tally group headings",
         groups={a: chart[a] for a in closing if abs(closing[a]) > 0.004})

    # 07 Amount + Dr/Cr ----------------------------------------------------------------------------------------------
    d7 = pd.DataFrame({"Date": pd.to_datetime(jl.date).dt.strftime("%d-%m-%Y"), "Voucher No": jl.entry_id, "Voucher Type": jl.vtype,
                       "Ledger": jl.account, "Amount": [indian(max(x.debit, x.credit)) for x in jl.itertuples()],
                       "Dr/Cr": ["Dr" if x.debit > 0 else "Cr" for x in jl.itertuples()], "Narration": jl.narr})
    d7.to_csv(OUT / "07_amount_drcr.csv", index=False)
    keep("07_amount_drcr.csv", "journal", j_bal, note="single amount column with Dr/Cr flag")

    # 08 signed amount, tab separated ---------------------------------------------------------------------------------
    d8 = pd.DataFrame({"dt": pd.to_datetime(jl.date).dt.strftime("%d/%m/%y"), "ref": jl.entry_id, "ledger": jl.account,
                       "amt": [round(x.debit - x.credit, 2) for x in jl.itertuples()]})
    d8.to_csv(OUT / "08_signed_amount.txt", sep="\t", index=False)
    keep("08_signed_amount.txt", "journal", j_bal, note="one signed amount column; positive = debit (not stated in the file)")

    # 09 SQLite -----------------------------------------------------------------------------------------------------------
    p = OUT / "09_accounts.sqlite"
    p.unlink(missing_ok=True)
    c = sqlite3.connect(p)
    pd.DataFrame({"txn_dt": jl.date, "doc_ref": jl.entry_id, "ledger_nm": jl.account, "dr_amt": jl.debit, "cr_amt": jl.credit,
                  "rmk": jl.narr}).to_sql("gl_lines", c, index=False)
    pd.DataFrame({"ledger_nm": accounts, "under_grp": [tally_group(a, chart[a]) for a in accounts]}).to_sql("ledger_master", c, index=False)
    c.close()
    keep("09_accounts.sqlite", "journal", j_bal, note="database with gl_lines and ledger_master tables", groups={a: chart[a] for a in accounts})

    # 10 bank statement -------------------------------------------------------------------------------------------------------
    rows = []
    for x in jl[(jl.source == "bank_statement") & (jl.account == "HDFC Bank Current A/c")].sort_values(["date", "entry_id"]).itertuples():
        t = x.document
        nar = re.search(r"Narration:\s*(.+?)\s+Ref\s+(\S+)", t) or re.search(r"Narration:\s*(.+)()", t)
        bal = float(re.search(r"Balance:\s*([\d.]+)", t).group(1))
        rows.append({"Date": pd.Timestamp(x.date).strftime("%d/%m/%y"), "Narration": nar.group(1).strip(), "Chq./Ref.No.": nar.group(2),
                     "Value Dt": pd.Timestamp(x.date).strftime("%d/%m/%y"),
                     "Withdrawal Amt.": f"{x.credit:.2f}" if x.credit else "", "Deposit Amt.": f"{x.debit:.2f}" if x.debit else "",
                     "Closing Balance": f"{bal:.2f}"})
    pd.DataFrame(rows).to_csv(OUT / "10_hdfc_bank.csv", index=False)
    keep("10_hdfc_bank.csv", "bank_statement", {}, {}, groups={}, note="HDFC bank statement",
         extra={"lines": len(rows), "closing_balance": float(rows[-1]["Closing Balance"])})

    # 11 Hindi headings ---------------------------------------------------------------------------------------------------------
    d11 = pd.DataFrame({"दिनांक": jl.date, "वाउचर संख्या": jl.entry_id, "खाते का नाम": jl.account,
                        "नामे": jl.debit.map(lambda v: v or ""), "जमा": jl.credit.map(lambda v: v or ""), "विवरण": jl.narr})
    d11.to_csv(OUT / "11_hindi_journal.csv", index=False, encoding="utf-8-sig")
    keep("11_hindi_journal.csv", "journal", j_bal, note="journal with Hindi column headings (नामे = debit, जमा = credit)")

    (OUT / "answer_key.json").write_text(json.dumps(key, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"{len(key)} test files -> {OUT}")


if __name__ == "__main__":
    build()
