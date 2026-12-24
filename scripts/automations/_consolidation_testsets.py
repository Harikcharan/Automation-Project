"""Test sets for the consolidation card (24 Dec): 10 problems in different formats with hand-worked answers.
build(outdir) writes them and returns the expected answers; consolidation.tests() runs all of them.
Formats: plain English with revaluation, Excel with the two balance sheets side by side, CSV in the card's lines,
half-finished student work, messy lakhs with a debit balance, a markdown table, invoices for the stock profit,
a balance sheet that does not tally, 40% with board control, Excel in the card's lines."""
import csv
import json
import sys
from pathlib import Path


def build(OUT):
    OUT = Path(OUT)
    OUT.mkdir(parents=True, exist_ok=True)
    EXP = {}

    # ---------------------------------------------------------------- 01 plain English, mid-year, revaluation with depreciation
    (OUT / "01_plain_english_revaluation.txt").write_text("""Prepare the Consolidated Balance Sheet of Hari Ltd. (holding company) and Shiv Ltd. (subsidiary) as at 31st March 20X2.

    Hari Ltd. acquired 45,000 equity shares of Shiv Ltd. on 1st October 20X1 for ₹6,20,000. Shares of both companies are of ₹10 each.

    Balance Sheet of Hari Ltd. as at 31st March 20X2
    - Equity Share Capital: ₹10,00,000
    - General Reserve: ₹3,00,000
    - Profit and Loss Account: ₹2,50,000
    - Trade Payables: ₹2,00,000
    - Property, Plant and Equipment: ₹9,00,000
    - Investment in Shiv Ltd.: ₹6,20,000
    - Inventory: ₹1,50,000
    - Trade Receivables: ₹60,000
    - Cash and Bank: ₹20,000

    Balance Sheet of Shiv Ltd. as at 31st March 20X2
    - Equity Share Capital: ₹5,00,000
    - General Reserve: ₹1,00,000
    - Profit and Loss Account (Closing): ₹1,60,000
    - Profit and Loss Account (Opening, 1st April 20X1): ₹1,00,000
    - Trade Payables: ₹1,40,000
    - Building: ₹4,00,000
    - Machinery: ₹2,00,000
    - Inventory: ₹1,20,000
    - Trade Receivables: ₹1,30,000
    - Cash and Bank: ₹50,000

    Additional information:
    1. The General Reserve of Shiv Ltd. has not changed during the year.
    2. Profits accrue evenly over the year.
    3. On the date of acquisition the Building of Shiv Ltd. (book value ₹4,10,000) was revalued at ₹5,10,000. Depreciation on building is 10% p.a.
    """, encoding="utf-8")
    EXP["01_plain_english_revaluation.txt"] = {"capital_reserve": 127000, "minority_interest": 85500, "reserves_and_surplus": 699500, "consolidated_total": 2125000,
        "why": "pre P&L 1,00,000 + 6/12 x 60,000 = 1,30,000; GR pre 1,00,000; revaluation gain 1,00,000, extra dep 5,000 (half year); CoC 6,20,000 - 90% x 8,30,000 = -1,27,000"}

    # ---------------------------------------------------------------- 02 Excel, balance sheets side by side + info sheet (mutual owing, upstream stock)
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "Balance Sheets"
    rows = [("Particulars", "Mehta Ltd", "Nair Ltd"),
            ("Equity share capital (Rs 10 each)", 800000, 500000), ("Profit and loss account - closing", 300000, 140000),
            ("Profit and loss account - opening (1-4-20X1)", None, 80000), ("Trade payables", 160000, 120000),
            ("Total", 1260000, 760000), (None, None, None),
            ("Property, plant and equipment", 600000, 450000), ("Investment in Nair Ltd (37,500 shares)", 420000, None),
            ("Inventory", 100000, 140000), ("Trade receivables", 110000, 120000), ("Cash and bank", 30000, 50000), ("Total", 1260000, 760000)]
    for r in rows:
        ws.append(r)
    ws2 = wb.create_sheet("Information")
    for r in [("Item", "Detail"), ("Holding company", "Mehta Ltd"), ("Subsidiary", "Nair Ltd"), ("Shares acquired", "37,500 equity shares of Nair Ltd on 1-4-20X1"),
              ("Balance sheet date", "31-3-20X2"), ("Inter-company", "Trade receivables of Mehta Ltd include Rs 30,000 due from Nair Ltd"),
              ("Stock", "Inventory of Mehta Ltd includes goods bought from Nair Ltd for Rs 24,000. Nair Ltd sells at cost plus 20%.")]:
        ws2.append(r)
    wb.save(OUT / "02_excel_side_by_side.xlsx")
    EXP["02_excel_side_by_side.xlsx"] = {"capital_reserve": 15000, "minority_interest": 159000, "reserves_and_surplus": 357000, "consolidated_total": 1566000,
        "why": "75%; pre 80,000 (bought at start of year); unrealised profit 24,000 x 20/120 = 4,000 upstream; mutual owing 30,000"}

    # ---------------------------------------------------------------- 03 CSV in the card's line format: preference shares, loss after acquisition
    lines = [("holding", "Arun Ltd"), ("subsidiary", "Bala Ltd"), ("balance sheet date", "31-3-20X2"), ("acquisition date", "1-1-20X2"),
             ("h capital", "6,00,000", "10"), ("h reserve", "Profit and loss", "1,50,000"), ("h liability", "Trade payables", "1,00,000"),
             ("h asset", "PPE", "3,00,000"), ("h asset", "Inventory", "1,20,000"), ("h asset", "Cash", "80,000"),
             ("investment in s", "3,50,000", "30,000 shares"), ("s capital", "4,00,000", "10"), ("s pref capital", "10% Preference share capital", "1,00,000"),
             ("s reserve", "Profit and loss", "20,000", "opening 60,000"), ("s liability", "Trade payables", "80,000"),
             ("s asset", "PPE", "4,00,000"), ("s asset", "Inventory", "1,50,000"), ("s asset", "Cash", "50,000")]
    with open(OUT / "03_csv_line_format_pref_and_loss.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["Line", "Value"])
        for l in lines:
            w.writerow(l)
    EXP["03_csv_line_format_pref_and_loss.csv"] = {"goodwill": 27500, "minority_interest": 205000, "reserves_and_surplus": 142500, "consolidated_total": 1127500,
        "why": "loss of 40,000 in the year; pre = 60,000 - 9/12 x 40,000 = 30,000; post -10,000; MI includes preference 1,00,000"}

    # ---------------------------------------------------------------- 04 half-finished student work (acquisition date missing, a wrong goodwill)
    (OUT / "04_half_finished_working.txt").write_text("""My working so far (not finished) - please complete the consolidated balance sheet of H Ltd. (holding company) and S Ltd. (subsidiary) as at 31 March 20X2.

    H Ltd bought 8,000 equity shares of S Ltd (face value ₹10) for ₹1,26,000.

    Balance Sheet of H Ltd.
    - Equity Share Capital: ₹1,50,000
    - Profit and Loss: ₹50,000
    - Trade Payables: ₹1,00,000
    - PPE: ₹1,00,000
    - Current Assets: ₹74,000
    - Investment in S Ltd.: ₹1,26,000

    Balance Sheet of S Ltd.
    - Equity Share Capital: ₹1,00,000
    - Profit and Loss (Closing): ₹40,000
    - Profit and Loss (Opening): ₹30,000
    - Trade Payables: ₹60,000
    - PPE: ₹1,30,000
    - Current Assets: ₹70,000

    Working notes:
    Holding = 8,000 / 10,000 = 80%
    Goodwill = 1,26,000 - 80,000 - 20,000 = 26,000   (I am not sure about the pre-acquisition profit)
    Minority interest = ?
    I forgot to note the date of acquisition.
    """, encoding="utf-8")
    EXP["04_half_finished_working.txt"] = {"expect_question": "acquisition date", "after_answer": "1-7-20X1", "goodwill": 20000, "minority_interest": 28000,
        "consolidated_total": 394000, "why": "the date is missing, so the card must ask, and must NOT use the student's wrong goodwill of 26,000"}

    # ---------------------------------------------------------------- 05 messy text: lakhs, Dr balances, loss at acquisition
    (OUT / "05_messy_lakhs_debit_balance.txt").write_text("""consolidate these pls. all figures Rs in lakhs. Kiran Ltd (holding co.) & Lata Ltd (subsidiary), 31.03.20X3

    Kiran Ltd balance sheet:
    Equity share capital = 50
    General reserve = 20
    P&L a/c = 10
    Creditors = 15
    Fixed assets = 40
    Investment in Lata Ltd (2,40,000 shares) = 30
    Current assets = 25

    Lata Ltd balance sheet:
    Equity share capital (4,00,000 shares of Rs 10) = 40
    P&L a/c (Dr.) = (5)
    Creditors = 10
    Fixed assets = 30
    Current assets = 15

    Kiran bought the shares on 1.4.20X1, when Lata's P&L a/c showed a debit balance of Rs 8 lakhs.
    """, encoding="utf-8")
    EXP["05_messy_lakhs_debit_balance.txt"] = {"goodwill": 10.8, "minority_interest": 14, "reserves_and_surplus": 31.8, "consolidated_total": 120.8,
        "why": "60%; pre P&L -8, post +3; CoC 30 - 60% x 32 = 10.8; MI 40% x 35 = 14"}

    # ---------------------------------------------------------------- 06 markdown table (chat style): since incorporation, downstream stock, bills
    (OUT / "06_markdown_table_downstream_bills.md").write_text("""## Consolidation - Prakash Ltd and Rani Ltd (31 March 20X2)

    Prakash Ltd holds 32,000 equity shares of Rani Ltd since its incorporation (shares of ₹10 each).

    | Particulars | Prakash Ltd (₹) | Rani Ltd (₹) |
    |---|---:|---:|
    | Equity share capital | 6,00,000 | 4,00,000 |
    | General reserve | 1,00,000 | 60,000 |
    | Profit and loss | 50,000 | 40,000 |
    | Trade payables | 1,50,000 | 70,000 |
    | Bills payable | - | 30,000 |
    | **Total** | **9,00,000** | **6,00,000** |
    | Property, plant and equipment | 4,00,000 | 3,50,000 |
    | Investment in Rani Ltd | 3,20,000 | - |
    | Inventory | 80,000 | 1,20,000 |
    | Trade receivables | 70,000 | 90,000 |
    | Bills receivable | 10,000 | - |
    | Cash | 20,000 | 40,000 |
    | **Total** | **9,00,000** | **6,00,000** |

    Notes:
    - Rani Ltd owes Prakash Ltd ₹25,000 for goods (in trade receivables / trade payables).
    - All bills receivable of Prakash Ltd (₹10,000) are accepted by Rani Ltd.
    - Rani Ltd's inventory includes goods of ₹40,000 bought from Prakash Ltd, which earns 25% profit on sales.
    """, encoding="utf-8")
    EXP["06_markdown_table_downstream_bills.md"] = {"goodwill": 0, "minority_interest": 100000, "reserves_and_surplus": 220000, "consolidated_total": 1135000,
        "why": "80% since incorporation; downstream unrealised profit 40,000 x 25% = 10,000 fully from group P&L; mutual 25,000 + bills 10,000"}

    # ---------------------------------------------------------------- 07 invoices between the companies (stock profit must be worked out from them)
    inv = OUT / "07_invoices"
    inv.mkdir(exist_ok=True)
    for no, d, amt in (("NL/101", "12-01-20X2", 36000), ("NL/117", "20-02-20X2", 24000)):
        (inv / f"invoice_{no.replace('/', '-')}.txt").write_text(f"""TAX INVOICE
    Seller: Nair Ltd            Buyer: Mehta Ltd
    Invoice no: {no}            Date: {d}
    Goods: Steel fittings       Price basis: cost plus 20%
    Amount: Rs {amt:,}
    """, encoding="utf-8")
    (inv / "closing_stock_mehta.txt").write_text("""Closing stock of Mehta Ltd at 31-3-20X2 (at invoice price)
    - Fittings bought from Nair Ltd under invoice NL/117: Rs 24,000 (unsold)
    - Own goods: Rs 76,000
    Total: Rs 1,00,000
    """, encoding="utf-8")
    (inv / "balance_sheets.txt").write_text((OUT / "02_excel_side_by_side.xlsx").name + " has the same balance sheets. In words:\n" + """Mehta Ltd (holding company) bought 37,500 equity shares of Nair Ltd (subsidiary) on 1-4-20X1 for Rs 4,20,000. Shares of Rs 10 each. Balance sheet date 31-3-20X2.
    Balance Sheet of Mehta Ltd
    - Equity share capital: 8,00,000
    - Profit and loss account: 3,00,000
    - Trade payables: 1,60,000
    - Property, plant and equipment: 6,00,000
    - Investment in Nair Ltd: 4,20,000
    - Inventory: 1,00,000
    - Trade receivables: 1,10,000
    - Cash and bank: 30,000
    Balance Sheet of Nair Ltd
    - Equity share capital: 5,00,000
    - Profit and loss account (closing): 1,40,000
    - Profit and loss account (opening): 80,000
    - Trade payables: 1,20,000
    - Property, plant and equipment: 4,50,000
    - Inventory: 1,40,000
    - Trade receivables: 1,20,000
    - Cash and bank: 50,000
    Trade receivables of Mehta Ltd include Rs 30,000 due from Nair Ltd.
    """, encoding="utf-8")
    EXP["07_invoices/balance_sheets.txt"] = {"capital_reserve": 15000, "minority_interest": 159000, "reserves_and_surplus": 357000, "consolidated_total": 1566000,
        "why": "same as case 02; the 4,000 unrealised profit has to come from invoice NL/117 (24,000 unsold, cost plus 20%)"}

    # ---------------------------------------------------------------- 08 a balance sheet that does not tally (typing mistake)
    (OUT / "08_does_not_tally.txt").write_text((OUT / "04_half_finished_working.txt").read_text(encoding="utf-8")
        .replace("My working so far (not finished) - please complete", "Please prepare").replace("- PPE: ₹1,30,000", "- PPE: ₹1,39,000")
        .split("Working notes:")[0] + "H Ltd acquired the shares on 1 July 20X1.\n", encoding="utf-8")
    EXP["08_does_not_tally.txt"] = {"expect_question": "does not tally", "why": "S Ltd's PPE typed as 1,39,000 instead of 1,30,000: difference 9,000 must be asked, not forced"}

    # ---------------------------------------------------------------- 09 only 40% held, but controls the board
    (OUT / "09_forty_percent_board_control.txt").write_text((OUT / "04_half_finished_working.txt").read_text(encoding="utf-8")
        .replace("My working so far (not finished) - please complete", "Please prepare").replace("8,000 equity shares", "4,000 equity shares")
        .replace("for ₹1,26,000", "for ₹63,000 and controls the composition of its board of directors").replace("- Investment in S Ltd.: ₹1,26,000", "- Investment in S Ltd.: ₹63,000\n- Bank deposit: ₹63,000")
        .split("Working notes:")[0] + "H Ltd acquired the shares on 1 July 20X1.\n", encoding="utf-8")
    EXP["09_forty_percent_board_control.txt"] = {"goodwill": 10000, "minority_interest": 84000, "consolidated_total": 447000, "expect_warning": "control",
        "why": "40%: CoC 63,000 - 40% x 1,32,500 = 10,000; MI 60% x 1,40,000 = 84,000; runs with a control note"}

    # ---------------------------------------------------------------- 10 Excel in the card's line format (same case as 06)
    wb = Workbook()
    ws = wb.active
    ws.append(["Line", "Value", "Value 2", "Value 3"])
    for r in [("holding", "Prakash Ltd"), ("subsidiary", "Rani Ltd"), ("balance sheet date", "31-3-20X2"), ("acquisition date", "since incorporation"),
              ("h capital", 600000, 10), ("h reserve", "General reserve", 100000), ("h reserve", "Profit and loss", 50000), ("h liability", "Trade payables", 150000),
              ("h asset", "PPE", 400000), ("h asset", "Inventory", 80000), ("h asset", "Trade receivables", 70000), ("h asset", "Bills receivable", 10000),
              ("h asset", "Cash", 20000), ("investment in s", 320000, "32,000 shares"), ("s capital", 400000, 10), ("s reserve", "General reserve", 60000),
              ("s reserve", "Profit and loss", 40000), ("s liability", "Trade payables", 70000), ("s liability", "Bills payable", 30000), ("s asset", "PPE", 350000),
              ("s asset", "Inventory", 120000), ("s asset", "Trade receivables", 90000), ("s asset", "Cash", 40000),
              ("mutual owing", 25000, "Trade receivables", "Trade payables"), ("mutual owing", 10000, "Bills receivable", "Bills payable"),
              ("unrealised profit", 10000, "sold by h", "Inventory")]:
        ws.append(list(r))
    wb.save(OUT / "10_excel_line_format.xlsx")
    EXP["10_excel_line_format.xlsx"] = dict(EXP["06_markdown_table_downstream_bills.md"], why="same case as 06, in the card's own line format")

    (OUT / "expected.json").write_text(json.dumps(EXP, indent=1, ensure_ascii=False), encoding="utf-8")
    return EXP


if __name__ == "__main__":
    print(len(build(sys.argv[1])), "cases written")
