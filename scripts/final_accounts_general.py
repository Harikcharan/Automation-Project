"""Final accounts for ANY business from an uploaded books file: trial balance (or journal) + year-end adjustments
-> adjusted trial balance -> Trading & P&L -> (partners' appropriation / capital accounts) -> Balance Sheet
-> the statutory format for the type of business:
     Company            : Schedule III Division I (Companies Act 2013) - Balance Sheet (Part I) + Statement of Profit and Loss (Part II) + notes
     Sole proprietor /
     Partnership firm   : ICAI "Formats of Financial Statements for Non-Corporate Entities" (Guidance Note) - Owners' Fund, partners' remuneration line
     LLP                : the same non-corporate layout with partners' contribution (LLP Rules require Form 8 figures; layout follows the ICAI format)

"AI decides WHAT, code decides HOW MUCH": every amount is computed by code, and every figure in the Excel is a live formula.
Each adjustment amount is an Excel formula on the trial balance; adjusted balances add EXPLICIT adjustment cells (no ranges), so a
commission on profit or a tax on profit never makes a circular reference.

Upload template (books_template.xlsx, made by template()):
  Business     : Key | Value      (name, type, year_end, rounding)
  Partners     : Name | Share | Capital | Capital type | Current a/c opening | Interest on capital % | Salary | Commission | Drawings | Interest on drawings
  Trial balance: Account | Debit | Credit | Group (optional: the code groups by name and asks about anything it cannot place)
  Journal      : Date | Account | Debit | Credit | Narration   (optional, instead of or on top of the trial balance)
  Adjustments  : Type | Account | Amount | Rate % | Other account | What the question / accountant says
"""

import re
import sys
from pathlib import Path

if str(Path(__file__).parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).parent))     # sibling modules (incomplete_records)

TYPES = ("Sole proprietor", "Partnership firm", "LLP", "Company", "Non-profit")   # Non-profit (17 Dec): trust / society / association -> Income & Expenditure

# ---- 1. GROUPS: where every account goes ---------------------------------------------------------------------------------------
# group -> (statement part, line in the statutory format)
GROUPS = {
    "Opening stock": ("trading_dr", "inv_change"),
    "Purchases": ("trading_dr", "purchases"),
    "Purchase returns": ("trading_dr", "purchases"),            # credit balance inside the purchases line
    "Direct expenses": ("trading_dr", "other_exp"),
    "Wages (direct)": ("trading_dr", "employee"),                   # Trading account, but Schedule III: employee benefits expense
    "Sales": ("trading_cr", "revenue"),
    "Sales returns": ("trading_cr", "revenue"),                 # debit balance inside revenue
    "Closing stock (Trading)": ("trading_cr", "inv_change"),
    "Employee benefits": ("pl_dr", "employee"),
    "Finance costs": ("pl_dr", "finance"),
    "Depreciation": ("pl_dr", "depreciation"),
    "Other expenses": ("pl_dr", "other_exp"),
    "Bad debts and provisions": ("pl_dr", "other_exp"),
    "Other income": ("pl_cr", "other_income"),
    "Donations received": ("pl_cr", "revenue"),                   # a non-profit's main income
    "Grants and programme payments": ("pl_dr", "other_exp"),      # a non-profit's spending on its purpose (grants, contracts, bounties)
    "Revenue from operations (other)": ("pl_cr", "revenue"),        # e.g. a hotel's room rent: main business, not other income
    "Materials (opening stock)": ("trading_dr", "materials"),
    "Materials (purchases)": ("trading_dr", "materials"),
    "Materials (closing stock, Trading)": ("trading_cr", "materials"),
    "Tax expense": ("tax", "tax"),
    "Capital": ("owners", "owners_capital"),
    "Drawings": ("owners", "owners_capital"),
    "Partners' capital": ("owners", "owners_capital"),
    "Partners' current": ("owners", "owners_current"),
    "Share capital": ("owners", "share_capital"),
    "Reserves and surplus": ("owners", "reserves"),
    "Grants and funds for specific purposes": ("liab", "other_cl"),   # local body / non-profit: grants received for a set purpose, not yet spent
    "Long-term borrowings": ("liab", "lt_borrowings"),
    "Short-term borrowings": ("liab", "st_borrowings"),
    "Trade payables": ("liab", "trade_payables"),
    "Other current liabilities": ("liab", "other_cl"),
    "Short-term provisions": ("liab", "st_provisions"),
    "Long-term provisions": ("liab", "lt_provisions"),
    "Property, plant and equipment": ("asset", "ppe"),
    "Accumulated depreciation": ("asset", "ppe"),               # credit balance, deducted from PPE
    "Intangible assets": ("asset", "intangibles"),
    "Non-current investments": ("asset", "nc_investments"),
    "Current investments": ("asset", "c_investments"),
    "Inventories": ("asset", "inventories"),
    "Trade receivables": ("asset", "receivables"),
    "Provision for doubtful debts": ("asset", "receivables"),   # credit balance, deducted from debtors
    "Cash and bank": ("asset", "cash"),
    "Loans and advances": ("asset", "loans_adv"),
    "Other current assets": ("asset", "other_ca"),
}

# keyword rules, checked in order; "side" decides nominal accounts that can be either (rent paid / rent received)
RULES = [
    (r"authori[sz]ed (share )?capital", "Share capital"),                 # a memo line, nil in the totals
    (r"opening (stock|inventor)|(stock|inventor).*(1st april|1\.4\.|opening|beginning)|^stock\b.*\b(1|01)[./-]0?4", "Opening stock"),
    (r"closing (stock|inventor)|(stock|inventor).*(31(st)? march|31\.3\.|closing)", "Inventories"),
    (r"suspense", "Other current liabilities"),
    (r"return(s)? ?inward|sales? returns?|returns? \(sales\)", "Sales returns"),
    (r"return(s)? ?outward|purchase returns?|returns? \(purchase", "Purchase returns"),
    (r"^purchases?\b|goods purchased", "Purchases"),
    (r"^sales?\b|turnover|revenue from", "Sales"),
    (r"provision for (doubtful|bad)|bad debts? (provision|reserve)|reserve for (doubtful|bad)", "Provision for doubtful debts"),
    (r"(provision|reserve) for depreciation|accumulated depreciation", "Accumulated depreciation"),
    (r"provision for (tax|taxation|income)", "Short-term provisions"),
    (r"provision for (gratuity|leave|warranty)", "Long-term provisions"),
    (r"bad debts?|doubtful", "Bad debts and provisions"),
    (r"depreciation|amorti[sz]ation", "Depreciation"),
    (r"^drawings?|drawings?$|drawings a/?c", "Drawings"),
    (r"current a/?c|current account", "Partners' current"),
    (r"equity share capital|preference share capital|share capital|^(equity|preference) shares?", "Share capital"),
    (r"securities premium|general reserve|capital reserve|revaluation reserve|reserve fund|\breserves?\b|surplus|profit (and|&) loss( a/?c| account)?( \(cr|$| balance)|retained", "Reserves and surplus"),
    (r"capital( a/?c| account)?\b|^capital", "Capital"),
    (r"debentures?|term loan|long[- ]term loan|loan from|mortgage|public deposits?", "Long-term borrowings"),
    (r"overdraft|cash credit|o/d\b", "Short-term borrowings"),
    (r"creditors|trade payables?|bills payable|accounts payable|sundry creditors", "Trade payables"),
    (r"outstanding|unpaid|payable|received in advance|advance from|unclaimed|gst output|output (cgst|sgst|igst|gst)|tds payable", "Other current liabilities"),
    (r"debtors|trade receivables?|bills receivable|accounts receivable", "Trade receivables"),
    (r"goodwill|patent|trade ?marks?|copyright|software|licen[cs]e", "Intangible assets"),
    (r"land|building|premises|machinery|plant|furniture|fixtures|fittings|vehicles?|motor|car\b|van\b|lorry|truck|computers?|equipment|tools|"
     r"lease ?hold|free ?hold|office appliances|loose tools", "Property, plant and equipment"),
    (r"investments?", "Non-current investments"),
    (r"cash|bank|petty", "Cash and bank"),
    (r"prepaid|advance (to|tax|paid)|loans? (to|and advances)|deposit|security deposit|staff advance|advance", "Loans and advances"),
    (r"accrued|insurance claim|receivable|input (cgst|sgst|igst|gst)|gst input|interest due|tds receivable", "Other current assets"),
    (r"income[- ]?tax|tax expense|current tax|deferred tax", "Tax expense"),
    (r"wages|carriage inwards?|freight inwards?|carriage on purchases|cartage inwards?|octroi|customs|import duty|dock|"
     r"manufacturing|factory|power and fuel|fuel and power|coal|gas and water|motive power|royalty on production|direct expenses", "Direct expenses"),
    (r"salar|staff welfare|bonus|provident fund|pf contribution|gratuity|employee", "Employee benefits"),
    (r"interest on (loan|debentures?|overdraft|bank|capital)|bank interest|interest paid|finance charges?", "Finance costs"),
]
NOMINAL_EITHER = r"rent|commission|discount|interest|dividend|royalty|brokerage|fees"   # side decides expense vs income
INCOME_WORDS = r"received|receipts|income|earned|recovered|\(cr\)"


def classify(account, debit=0.0, credit=0.0, given=""):
    """The group for one account: the user's own Group column first, then the rules. None = ask the user."""
    if given:
        g = next((k for k in GROUPS if k.lower() == str(given).strip().lower()), None)
        if g:
            return g
    a = re.sub(r"\s+", " ", str(account).strip().lower())
    if re.search(r"interim dividend|dividend paid|dividend \(interim|proposed dividend", a):
        return "Reserves and surplus"                       # an appropriation of profit, not an expense
    # 17 Dec (ICAI test pack): the main word decides before any object word - "Motor Car Expenses" is an expense, not a car;
    # "Bank Loan" is a loan, not the bank balance; "Profit on sale of machinery" is income, not machinery.
    # 18 Dec (unseen CA Sep 2026 test, Gama Ltd): four treatments the keyword rules got wrong.
    # 18 Dec (Tally sample, user's Test 4): 'Tax - CGST @ 9 %' was Other income. A GST ledger is a liability (output tax payable) or,
    # with a debit balance, an asset (input tax credit) - never income or expense.
    if re.search(r"\b(cgst|sgst|igst|utgst|gst)\b|\bcess\b|input tax credit|output tax", a) and not re.search(r"expense|fees?\b|late fee|penalt|interest", a):
        return "Other current liabilities" if credit > debit else "Other current assets"
    # 18 Dec (Godavari Hardware documents case): a deposit paid is an asset, not an expense; small shop expenses were unknown
    if re.search(r"(rent|security|electricity|telephone|lease|earnest money|caution)\s+(deposit|advance)|deposits? (with|paid to) |advance to (landlord|owner)", a) \
            and debit >= credit and not re.search(r"fixed deposit", a):
        return "Loans and advances"
    if re.search(r"staff (tea|welfare|refreshment)|tea and (snacks|refreshments)|refreshments?\b", a):
        return "Employee benefits"                          # staff welfare is an employee benefit (Schedule III)
    if re.search(r"cleaning|housekeeping|sweeping|conveyance|delivery charges|cartage outward|carriage outward", a) and debit >= credit:
        return "Other expenses"
    if re.search(r"^interest on capital", a):
        return "Finance costs"                              # sole proprietor: charged to P&L, credited to Capital (Karan Kumar)
    if re.search(r"^interest on drawings", a):
        return "Other income"                               # debited to Drawings, credited to P&L
    if re.search(r"calls? in arrears?|unpaid calls|calls unpaid", a):
        return "Share capital"                              # a debit deducted from called-up capital (Schedule III note)
    if re.search(r"^(inventor(y|ies)|stock) of\b|^inventor(y|ies)\b.*\b(raw material|finished goods|work[- ]in[- ]progress|stores|loose tools)", a):
        return "Inventories"                                # "Inventory of loose tools" is stock, not plant (AS 10 / AS 2)
    if re.search(r"interest accrued", a) and re.search(r"\bon (loans?|borrowings?|debentures?|deposits? from)|not due|but not due", a) \
            and not re.search(r"receivable|on investments?|on deposits?\b(?! from)|on fd", a):
        return "Other current liabilities"                  # interest we owe on our loans (Schedule III: other current liabilities)
    if re.search(r"(interest|income) accrued|accrued (interest|income)", a) and debit >= credit:
        return "Other current assets"                       # interest earned, not yet received - not the investment itself
    if re.search(r"\bloans?\b.*\b(from|by) (related part|directors?|promoters?|partners?|relatives?)", a) and credit >= debit:
        return "Short-term borrowings"                      # usually repayable on demand: ICAI shows them as short-term
    if re.search(r"receipts?\b|received\b|earned\b", a) and credit > debit:
        return "Other income"                               # 17 Dec: "Miscellaneous Receipts" was taken as an expense
    if re.search(r"\bwages\b", a):
        return "Wages (direct)"
    if re.search(r"(profit|gain) on (sale|disposal)|profit on sale", a):
        return "Other income"
    if re.search(r"(loss) on (sale|disposal)", a):
        return "Other expenses"
    if re.search(r"(freight|carriage|cartage)\b.*\b(inward|on purchases?)|(freight|carriage) inward", a):
        return "Direct expenses"
    if re.search(r"\bloans?\b|borrowings?", a) and not re.search(r"interest", a):
        return "Long-term borrowings" if credit >= debit else "Loans and advances"
    if re.search(r"\b(expenses?|charges)\b", a) and not re.search(r"outstanding|prepaid|payable|accrued|unpaid|interest|finance", a):
        if re.search(r"factory|manufactur|works|direct|productive|power|fuel", a):
            return "Direct expenses"
        return "Other expenses"
    if re.search(NOMINAL_EITHER, a) and not re.search(r"accrued|outstanding|advance|prepaid|payable|receivable|due|unpaid|on capital|on drawings", a):
        if re.search(INCOME_WORDS, a) or (credit > debit and not re.search(r"paid|allowed|expense", a)):
            return "Other income"
        if re.search(r"interest", a):
            return "Finance costs"
        return "Other expenses"
    for pat, g in RULES:
        if re.search(pat, a):
            if g == "Capital" and debit > credit and "drawing" not in a:
                return "Drawings" if "drawing" in a else ("Capital" if credit else "Capital")
            return g
    if re.search(r"expenses?|charges|repairs|insurance|advertis|printing|stationery|postage|telephone|electricity|lighting|"
                 r"travel|conveyance|audit|legal|general|sundry|trade expenses|office|stable|carriage outwards?|freight outwards?|"
                 r"selling|distribution|packing|donation|loss|samples|entertainment|subscription|maintenance|laundry|coal|firewood|cooliage|"
                 r"rates|taxes|formation|preliminary|misc", a):
        return "Other expenses"
    if re.search(INCOME_WORDS + r"|gain|profit on sale|apprenticeship premium|billiard|transfer fees|rent of rooms", a) or (credit > debit and not debit):
        return "Other income"
    return None


# ---- 2. READ THE UPLOAD ---------------------------------------------------------------------------------------------------------
def _num(v):
    if v in (None, ""):
        return 0.0
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).replace(",", "").replace("₹", "").replace("`", "").strip()
    neg = s.startswith("(") and s.endswith(")")
    try:
        x = float(s.strip("()"))
    except ValueError:
        return 0.0
    return -x if neg else x


def is_template(path):
    """True for a workbook laid out like books_template.xlsx (a 'Trial balance' or 'Journal' sheet)."""
    p = Path(str(path).strip('"'))
    if p.suffix.lower() not in (".xlsx", ".xlsm"):
        return False
    try:
        from openpyxl import load_workbook
        wb = load_workbook(p, read_only=True)
        names = [n.lower() for n in wb.sheetnames]
        wb.close()                                       # 18 Dec: read-only workbooks keep the file locked on Windows until closed
    except Exception:
        return False
    return "trial balance" in names or "journal" in names or ("balances" in names and "cash summary" in names)


def _rows(ws):
    """Rows under the header row as dicts keyed by lower-case header."""
    it = ws.iter_rows(values_only=True)
    head = None
    out = []
    for r in it:
        if head is None:
            if r and sum(1 for x in r if x not in (None, "")) >= 2:
                head = [str(x or "").strip().lower() for x in r]
            continue
        if not r or all(x in (None, "") for x in r):
            continue
        out.append({head[i]: r[i] for i in range(min(len(head), len(r))) if head[i]})
    return out


def _get(d, *names):
    for n in names:
        for k, v in d.items():
            if k.startswith(n):
                return v
    return None


def read_template(path):
    from openpyxl import load_workbook
    wb = load_workbook(Path(str(path).strip('"')), data_only=True)
    sheets = {n.lower(): wb[n] for n in wb.sheetnames}
    case = {"business": {}, "partners": [], "trial_balance": [], "journal": [], "adjustments": []}
    if "business" in sheets:
        for r in sheets["business"].iter_rows(values_only=True):
            if r and r[0] not in (None, "") and len(r) > 1:
                case["business"][str(r[0]).strip().lower().replace(" ", "_")] = r[1]
    if "partners" in sheets:
        for r in _rows(sheets["partners"]):
            if _get(r, "name"):
                case["partners"].append({"name": str(_get(r, "name")).strip(), "share": _num(_get(r, "share", "ratio", "profit")),
                                         "capital": _num(_get(r, "capital")), "capital_type": str(_get(r, "capital type", "capital_type") or "fluctuating").lower(),
                                         "current_opening": _num(_get(r, "current")), "interest_on_capital_pct": _num(_get(r, "interest on capital", "interest_on_capital")),
                                         "salary": _num(_get(r, "salary")), "commission": _num(_get(r, "commission")),
                                         "drawings": _num(_get(r, "drawings")),
                                         "interest_on_drawings": _num(_get(r, "interest on drawings (amount)", "interest_on_drawings")),
                                         "interest_on_drawings_pct": _num(_get(r, "interest on drawings %", "interest_on_drawings_pct"))})
    if "trial balance" in sheets:
        for r in _rows(sheets["trial balance"]):
            a = _get(r, "account", "particulars", "name", "ledger")
            if a in (None, "") or re.match(r"^\s*total", str(a), re.I):
                continue
            case["trial_balance"].append({"account": str(a).strip(), "debit": _num(_get(r, "debit", "dr")), "credit": _num(_get(r, "credit", "cr")),
                                          "group": str(_get(r, "group") or "").strip()})
    if "journal" in sheets:
        for r in _rows(sheets["journal"]):
            a = _get(r, "account", "particulars")
            if a in (None, ""):
                continue
            case["journal"].append({"date": str(_get(r, "date") or ""), "account": str(a).strip(), "debit": _num(_get(r, "debit", "dr")),
                                    "credit": _num(_get(r, "credit", "cr")), "narration": str(_get(r, "narration") or "")})
    if "adjustments" in sheets:
        for r in _rows(sheets["adjustments"]):
            t = _get(r, "type")
            if t in (None, ""):
                continue
            case["adjustments"].append({"type": str(t).strip().lower().replace(" ", "_"), "account": str(_get(r, "account") or "").strip(),
                                        "amount": _get(r, "amount"), "rate_pct": _get(r, "rate"),
                                        "months": _get(r, "months", "month"), "of_months": _get(r, "of months", "out of"),
                                        "other_account": str(_get(r, "other") or "").strip(),
                                        "text": str(_get(r, "what", "text", "note", "description") or "")})
    if "balances" in sheets and "cash summary" in sheets and not case["trial_balance"] and not case["journal"]:
        import incomplete_records as IR                  # 18 Dec: single-entry books (no trial balance) -> a trial balance
        bal = [{"account": _get(r, "account", "particulars"), "opening": _get(r, "opening"), "closing": _get(r, "closing")}
               for r in _rows(sheets["balances"]) if _get(r, "account", "particulars") not in (None, "")]
        items = [{"item": _get(r, "item", "particulars", "transaction"), "amount": _get(r, "amount")}
                 for r in _rows(sheets["cash summary"]) if _get(r, "item", "particulars", "transaction") not in (None, "")]
        out = IR.convert(bal, items, case["adjustments"])
        case.update(trial_balance=out["trial_balance"], adjustments=out["adjustments"], pre_notes=out["notes"],
                    pre_questions=out["questions"], ir_workings=out["workings"])
    return case


# ---- 3. THE MODEL: balances, adjustments, statements (Python twin of the Excel) ---------------------------------------------------
ADJ_ORDER = ["entry", "closing_stock", "goods_drawn", "goods_lost", "free_samples", "outstanding_expense", "prepaid_expense", "accrued_income",
             "income_received_in_advance", "interest_on_loan_outstanding", "depreciation", "bad_debts", "provision_doubtful_debts",
             "provision_discount_debtors", "manager_commission", "tax_provision", "transfer_to_reserve", "dividend"]
ADJ_HELP = {
    "closing_stock": "Closing stock: Account blank, Amount = value at cost or NRV, whichever is lower",
    "depreciation": "Account = the asset; Rate % on its balance (after corrections). For an addition during the year: Amount = its cost, Rate %, Months used",
    "outstanding_expense": "Account = the expense; the Amount unpaid, or Months unpaid (the code divides the balance by the months paid)",
    "prepaid_expense": "Account = the expense; the Amount, or Months prepaid + Of months (the period the payment covers)",
    "accrued_income": "Account = the income; the Amount, or one row per investment: Other account = the investment, Rate %, Months",
    "income_received_in_advance": "Account = the income; Amount received for next year",
    "bad_debts": "Further bad debts written off: Amount",
    "provision_doubtful_debts": "Rate % on debtors (after bad debts); the old provision is read from the trial balance",
    "provision_discount_debtors": "Rate % on good debtors (after the doubtful-debts provision)",
    "goods_drawn": "Goods taken by the owner: Amount at cost",
    "goods_lost": "Goods lost (fire, theft): Amount; Other account = insurance claim amount if admitted",
    "free_samples": "Goods given as free samples: Amount",
    "interest_on_loan_outstanding": "Account = the interest account; Other account = the loan; Rate %; Months the loan ran; Amount = interest already paid on it (blank = the interest account balance)",
    "manager_commission": "Rate %; Other account = 'before' or 'after' (charging the commission)",
    "tax_provision": "Rate % of profit before tax, or the Amount",
    "transfer_to_reserve": "Company: Amount (or Rate % of profit) to General reserve",
    "dividend": "Company: Amount of dividend paid/declared out of profit",
    "entry": "Any other entry: Account = debit, Other account = credit, Amount",
}


class Model:
    """Everything computed in Python, in the same order as the Excel formulas."""

    def __init__(self, case):
        self.case = case
        self.biz = {k: v for k, v in case.get("business", {}).items()}
        kind = str(self.biz.get("type") or "").strip()
        self.kind = next((t for t in TYPES if t.lower() == kind.lower()), "not given")
        self.questions, self.notes = [], []
        self.acc = {}                       # account -> {"group", "tb_dr", "tb_cr", "given"}
        for r in case.get("trial_balance", []):
            self._add(r["account"], r.get("debit", 0), r.get("credit", 0), r.get("group", ""))
        for r in case.get("journal", []):
            self._add(r["account"], r.get("debit", 0), r.get("credit", 0), "")
        if self.kind == "Company":
            for v in self.acc.values():
                if v["group"] == "Capital":
                    v["group"] = "Share capital"
        self.unknown = [a for a, v in self.acc.items() if not v["group"]]
        self.partners = [dict(p) for p in (case.get("partners") or [])]
        for j in case.get("adjustments", []):                 # partners' items written as adjustments
            t = j.get("type")
            if t in ("interest_on_capital", "interest_on_drawings", "partner_salary", "partner_commission"):
                who = [p for p in self.partners if j.get("account") and p["name"].lower() in str(j.get("account")).lower()] or self.partners
                for p in who:
                    if t == "interest_on_capital" and j.get("rate_pct") not in (None, ""):
                        p["interest_on_capital_pct"] = _num(j["rate_pct"])
                    elif t == "interest_on_drawings":
                        if j.get("rate_pct") not in (None, ""):
                            p["interest_on_drawings_pct"] = _num(j["rate_pct"])
                        elif len(who) == 1:
                            p["interest_on_drawings"] = _num(j.get("amount"))
                    elif t == "partner_salary":
                        p["salary"] = _num(j.get("amount"))
                    elif t == "partner_commission":
                        p["commission"] = _num(j.get("amount"))
        self.link_partners()
        self.entries = []                   # adjustment entries: {no, type, text, dr, cr, amount, how}

    def link_partners(self):
        """Each partner's capital, current and drawings accounts in the trial balance (e.g. "Ram's Capital A/c")."""
        for p in self.partners:
            first = p["name"].lower().split()[0]
            mine = [a for a in self.acc if re.search(rf"\b{re.escape(first)}", a.lower())]
            p["cap_acc"] = next((a for a in mine if "capital" in a.lower()), None)
            p["cur_acc"] = next((a for a in mine if "current" in a.lower()), None)
            p["drw_acc"] = next((a for a in mine if "drawing" in a.lower()), None)
            for k in ("cap_acc", "cur_acc", "drw_acc"):
                if p[k]:
                    self.acc[p[k]]["group"] = {"cap_acc": "Partners' capital", "cur_acc": "Partners' current", "drw_acc": "Drawings"}[k]
            if p["cap_acc"]:
                p["capital"] = -self.tb_net(p["cap_acc"])
            if p["cur_acc"]:
                p["current_opening"] = -self.tb_net(p["cur_acc"])
            if p["drw_acc"]:
                p["drawings"] = self.tb_net(p["drw_acc"])
        self.unknown = [a for a, v in self.acc.items() if not v["group"]]

    def drawings(self, p):
        return round(self.net(p["drw_acc"]), 2) if p.get("drw_acc") else round(p.get("drawings", 0), 2)

    def iod(self, p):
        """Interest on drawings: the amount given, else rate x drawings x 6/12 (drawings evenly spread, as ICAI assumes)."""
        if p.get("interest_on_drawings_pct"):
            return round(self.drawings(p) * p["interest_on_drawings_pct"] / 100 * 6 / 12, 2)
        return round(p.get("interest_on_drawings", 0) or 0, 2)

    def partner_rows(self):
        """Appropriation and closing balances per partner."""
        shares = self.shares()
        out = []
        for p, sh in zip(self.partners, shares):
            ioc = self.ioc(p)
            credit = ioc + p.get("salary", 0) + p.get("commission", 0) + sh
            debit = self.drawings(p) + self.iod(p)
            fixed = str(p.get("capital_type", "")).startswith("fixed") or bool(p.get("cur_acc"))
            if fixed:
                out.append(dict(p, ioc=ioc, share_profit=sh, closing_capital=round(p.get("capital", 0), 2),
                                closing_current=round(p.get("current_opening", 0) + credit - debit, 2)))
            else:
                out.append(dict(p, ioc=ioc, share_profit=sh, closing_capital=round(p.get("capital", 0) + p.get("current_opening", 0) + credit - debit, 2),
                                closing_current=0.0))
        return out

    def _add(self, a, dr, cr, given):
        x = self.acc.setdefault(a, {"tb_dr": 0.0, "tb_cr": 0.0, "group": None, "given": given})
        x["tb_dr"] += float(dr or 0)
        x["tb_cr"] += float(cr or 0)
        x["group"] = x["group"] or classify(a, x["tb_dr"], x["tb_cr"], given)

    # balances: debit positive
    def tb_net(self, a):
        x = self.acc.get(a)
        return round(x["tb_dr"] - x["tb_cr"], 2) if x else 0.0

    def net(self, a):
        n = self.tb_net(a)
        for e in self.entries:
            if e["dr"] == a:
                n += e["amount"]
            if e["cr"] == a:
                n -= e["amount"]
        return round(n, 2)

    def accounts_in(self, *groups):
        return [a for a, v in self.acc.items() if v["group"] in groups]

    def find(self, *groups):
        return next(iter(self.accounts_in(*groups)), None)

    def ensure(self, a, group):
        if a not in self.acc:
            self.acc[a] = {"tb_dr": 0.0, "tb_cr": 0.0, "group": group, "given": "", "new": True}
        return a

    def match(self, name):
        """The trial-balance account the adjustment means ('Salary' -> 'Salaries')."""
        if not name:
            return None
        n = name.lower().strip()
        for a in self.acc:
            if a.lower() == n:
                return a
        words = [w for w in re.findall(r"[a-z]+", n) if w not in ("a", "c", "ac", "account", "on", "of", "the", "and", "to", "for")]
        stems = [re.sub(r"(ies|es|s|y)$", "", w)[:5] for w in words if len(w) > 2]
        if not stems:
            return None
        # every word of the adjustment ('salary') must start a word of the account ('Salaries'); prefer TB accounts over new ones
        hits = [a for a in self.acc if all(any(x.startswith(st) for x in re.findall(r"[a-z]+", a.lower())) for st in stems)]
        hits.sort(key=lambda a: (self.acc[a].get("new", False), len(a)))
        return hits[0] if hits else None

    def add_entry(self, typ, text, dr, cr, amount, how, xl=None):
        """xl(ctx) -> the Excel formula; ctx.before(a) is the account's balance before this entry, ctx.tb(a) its trial-balance figure."""
        self.entries.append({"no": len(self.entries) + 1, "type": typ, "text": text, "dr": dr, "cr": cr, "amount": round(amount, 2), "how": how, "xl": xl})

    # ---- profit before the items that depend on profit (manager's commission, tax)
    def trading(self):
        sales = -sum(self.net(a) for a in self.accounts_in("Sales", "Sales returns"))
        cost = sum(self.net(a) for a in self.accounts_in("Opening stock", "Purchases", "Purchase returns", "Direct expenses", "Wages (direct)", "Closing stock (Trading)",
                                                          "Materials (opening stock)", "Materials (purchases)", "Materials (closing stock, Trading)"))
        return round(sales - cost, 2)

    def pl_before(self, exclude=()):
        inc = -sum(self.net(a) for a in self.accounts_in("Other income", "Revenue from operations (other)", "Donations received"))
        exp = sum(self.net(a) for a in self.accounts_in("Employee benefits", "Grants and programme payments", "Finance costs", "Depreciation", "Other expenses",
                                                        "Bad debts and provisions")
                  if a not in exclude)
        return round(self.trading() + inc - exp, 2)

    def apply_adjustments(self):
        adjs = sorted(self.case.get("adjustments", []), key=lambda x: ADJ_ORDER.index(x["type"]) if x["type"] in ADJ_ORDER else 0)
        for j in adjs:
            t, text = j["type"], j.get("text", "")
            amt = None if j.get("amount") in (None, "") else _num(j["amount"])
            rate = None if j.get("rate_pct") in (None, "") else _num(j["rate_pct"])
            acc = self.match(j.get("account")) or j.get("account")
            if t == "closing_stock":
                opening = self.match(j.get("account")) if j.get("account") else None
                if opening and self.acc[opening]["group"] == "Materials (opening stock)":
                    self.add_entry(t, text, self.ensure("Closing stock of materials", "Inventories"),
                                   self.ensure("Closing stock of materials (Trading)", "Materials (closing stock, Trading)"), amt or 0, "given")
                else:
                    self.add_entry(t, text, self.ensure("Closing stock", "Inventories"), self.ensure("Closing stock (Trading)", "Closing stock (Trading)"), amt or 0, "given")
            elif t == "depreciation":
                a = self.match(j.get("account"))
                if not a:
                    self.questions.append(f"Depreciation: which asset is '{j.get('account')}'? I cannot find it in the trial balance.")
                    continue
                mo = _num(j.get("months")) or 12
                acc_dep = self.accounts_in("Accumulated depreciation")
                cr = acc_dep[0] if len(acc_dep) == 1 else a          # a provision-for-depreciation account keeps the asset at cost
                if rate is not None and amt is not None:             # rate on a given base (e.g. an addition during the year) for some months
                    v = amt * rate / 100 * mo / 12
                    self.add_entry(t, text, self.ensure("Depreciation", "Depreciation"), cr, v, f"{rate:g}% of {amt:,.2f} for {mo:g} months",
                                   lambda c, amt=amt, rate=rate, mo=mo: f"=ROUND({amt}*{rate}/100*{mo}/12,2)")
                elif rate is not None:
                    base = self.net(a)
                    v = base * rate / 100 * mo / 12
                    self.add_entry(t, text, self.ensure("Depreciation", "Depreciation"), cr, v, f"{rate:g}% of {a} {base:,.2f}" + (f" for {mo:g} months" if mo != 12 else ""),
                                   lambda c, a=a, rate=rate, mo=mo: f"=ROUND({c.before(a)}*{rate}/100*{mo}/12,2)")
                else:
                    self.add_entry(t, text, self.ensure("Depreciation", "Depreciation"), cr, amt or 0, "given")
            elif t == "interest_on_loan_outstanding":
                loan = self.match(j.get("other_account")) or self.match(j.get("account"))
                ia = self.match(j.get("account")) if j.get("account") and "interest" in str(j.get("account")).lower() else None
                ia = ia or self.ensure(j.get("account") if "interest" in str(j.get("account") or "").lower() else "Interest on loan", "Finance costs")
                mo = _num(j.get("months")) or 12
                if loan is None or rate is None:
                    self.add_entry(t, text, ia, self.ensure("Interest accrued and due", "Other current liabilities"), amt or 0, "given")
                    continue
                paid = amt if amt is not None else max(self.net(ia), 0)
                due = -self.net(loan) * rate / 100 * mo / 12
                self.add_entry(t, text, ia, self.ensure("Interest accrued and due", "Other current liabilities"), due - paid,
                               f"{rate:g}% of {loan} for {mo:g} months, less {paid:,.2f} already paid",
                               lambda c, loan=loan, rate=rate, mo=mo, paid=paid, given=amt is not None, ia=ia:
                               f"=ROUND(-{c.before(loan)}*{rate}/100*{mo}/12-" + (f"{paid}" if given else f"MAX({c.before(ia)},0)") + ",2)")
            elif t == "outstanding_expense":
                a = self.match(j.get("account")) or self.ensure(j.get("account") or "Expenses", classify(j.get("account") or "expenses", 1, 0) or "Other expenses")
                mo = _num(j.get("months"))
                if amt is None and mo:                               # "two months' rent is outstanding": the books hold the months paid
                    paid_m = _num(j.get("of_months")) or 12 - mo
                    v = self.net(a) / paid_m * mo
                    self.add_entry(t, text, a, self.ensure(f"Outstanding {a.lower()}", "Other current liabilities"), v,
                                   f"{a} {self.net(a):,.2f} for {paid_m:g} months, so {mo:g} months unpaid",
                                   lambda c, a=a, mo=mo, pm=paid_m: f"=ROUND({c.before(a)}/{pm}*{mo},2)")
                else:
                    if amt is None:
                        self.questions.append(f"How much is outstanding for '{text[:80]}'? Give the amount, or the months unpaid.")
                    self.add_entry(t, text, a, self.ensure(f"Outstanding {a.lower()}", "Other current liabilities"), amt or 0, "given")
            elif t == "prepaid_expense":
                a = self.match(j.get("account")) or j.get("account")
                mo, of = _num(j.get("months")), _num(j.get("of_months"))
                if amt is None and mo and of:                        # "insurance covers 1.4.X1 to 30.6.X2": 3 of 15 months are next year's
                    v = self.net(a) * mo / of
                    self.add_entry(t, text, self.ensure(f"Prepaid {str(a).lower()}", "Loans and advances"), a, v, f"{mo:g} of {of:g} months of {self.net(a):,.2f}",
                                   lambda c, a=a, mo=mo, of=of: f"=ROUND({c.before(a)}*{mo}/{of},2)")
                else:
                    if amt is None:
                        self.questions.append(f"How much is prepaid for '{text[:80]}'? Give the amount, or the months (prepaid months and months covered).")
                    self.add_entry(t, text, self.ensure(f"Prepaid {str(a).lower()}", "Loans and advances"), a, amt or 0, "given")
            elif t == "accrued_income":
                a = self.match(j.get("account")) or self.ensure(j.get("account") or "Income", "Other income")
                if amt is None and rate is not None:                 # income due on an investment / deposit at a rate, less what was received
                    rows = [x for x in self.case.get("adjustments", []) if x["type"] == "accrued_income" and (self.match(x.get("account")) or x.get("account")) == a
                            and x.get("rate_pct") not in (None, "")]
                    if self.__dict__.setdefault("_accrued_done", set()) & {a}:
                        continue
                    self._accrued_done.add(a)
                    parts = [(self.match(x.get("other_account")), _num(x["rate_pct"]), _num(x.get("months")) or 12) for x in rows]
                    if any(pp[0] is None for pp in parts):
                        self.questions.append(f"Accrued income '{text[:60]}': which investment or deposit earns it? Put its account in 'Other account'.")
                        continue
                    due = sum(self.net(pp[0]) * pp[1] / 100 * pp[2] / 12 for pp in parts)
                    self.add_entry(t, text, self.ensure(f"Accrued {a.lower()}", "Other current assets"), a, due + self.net(a),
                                   "; ".join(f"{pp[1]:g}% of {pp[0]}" for pp in parts) + f", less {-self.net(a):,.2f} received",
                                   lambda c, parts=parts, a=a: "=ROUND(" + "+".join(f"{c.before(pp[0])}*{pp[1]}/100*{pp[2]}/12" for pp in parts) + f"+{c.before(a)},2)")
                else:
                    self.add_entry(t, text, self.ensure(f"Accrued {a.lower()}", "Other current assets"), a, amt or 0, "given")
            elif t == "income_received_in_advance":
                a = self.match(j.get("account")) or j.get("account")
                self.add_entry(t, text, a, self.ensure(f"{a} received in advance", "Other current liabilities"), amt or 0, "given")
            elif t == "bad_debts":
                deb = self.find("Trade receivables")
                bd = self.match("Bad debts") or self.ensure("Bad debts", "Bad debts and provisions")
                self.add_entry(t, text, bd, deb or self.ensure("Trade receivables", "Trade receivables"), amt or 0, "given")
            elif t == "provision_doubtful_debts":
                deb = [a for a in self.accounts_in("Trade receivables") if "bills" not in a.lower()] or self.accounts_in("Trade receivables")
                pdd = self.find("Provision for doubtful debts") or self.ensure("Provision for doubtful debts", "Provision for doubtful debts")
                base = sum(self.net(a) for a in deb)
                need = round(base * (rate or 0) / 100, 2) if amt is None else amt
                old = -self.net(pdd)
                self.add_entry(t, text, self.ensure("Provision for doubtful debts (charge)", "Bad debts and provisions"), pdd, need - old,
                               f"{rate:g}% of debtors {base:,.2f} = {need:,.2f}, less old provision {old:,.2f}" if amt is None else f"new {need:,.2f} less old {old:,.2f}")
            elif t == "provision_discount_debtors":
                deb = [a for a in self.accounts_in("Trade receivables") if "bills" not in a.lower()] or self.accounts_in("Trade receivables")
                pdd = self.find("Provision for doubtful debts")
                base = sum(self.net(a) for a in deb) + (self.net(pdd) if pdd else 0)
                old_acc = self.match("Provision for discount")
                old = -self.net(old_acc) if old_acc else 0
                acc_p = old_acc or self.ensure("Provision for discount on debtors", "Provision for doubtful debts")
                need = round(base * (rate or 0) / 100, 2) if amt is None else amt
                self.add_entry(t, text, self.ensure("Provision for discount (charge)", "Bad debts and provisions"), acc_p, need - old,
                               f"{rate:g}% of good debtors {base:,.2f}")
            elif t == "goods_drawn":
                self.add_entry(t, text, self.find("Drawings") or self.ensure("Drawings", "Drawings"), self.find("Purchases") or self.ensure("Purchases", "Purchases"), amt or 0, "given")
            elif t == "free_samples":
                self.add_entry(t, text, self.ensure("Advertisement (free samples)", "Other expenses"), self.find("Purchases"), amt or 0, "given")
            elif t == "goods_lost":
                claim = _num(j.get("other_account")) if j.get("other_account") else 0
                if claim:
                    self.add_entry(t, text, self.ensure("Insurance claim receivable", "Other current assets"), self.find("Purchases"), claim, "insurance admitted")
                if (amt or 0) - claim:
                    self.add_entry(t, text, self.ensure("Loss of goods", "Other expenses"), self.find("Purchases"), (amt or 0) - claim, "loss not covered")
            elif t == "manager_commission":
                after = "after" in (j.get("other_account") or text).lower()
                base = self.pl_before()
                v = base * (rate or 0) / (100 + rate if after else 100) if amt is None else amt
                self.add_entry(t, text, self.ensure("Manager's commission", "Employee benefits"), self.ensure("Commission payable to manager", "Other current liabilities"),
                               v, f"{rate:g}% of profit {base:,.2f} {'after' if after else 'before'} charging it" if amt is None else "given")
            elif t == "tax_provision":
                pbt = self.pbt()
                v = pbt * (rate or 0) / 100 if amt is None else amt
                self.add_entry(t, text, self.ensure("Current tax", "Tax expense"), self.find("Short-term provisions") or self.ensure("Provision for tax", "Short-term provisions"),
                               v, f"{rate:g}% of profit before tax {pbt:,.2f}" if amt is None else "given")
            elif t == "transfer_to_reserve":
                v = amt if amt is not None else self.profit() * (rate or 0) / 100
                self.add_entry(t, text, self.ensure("Surplus (Statement of P&L)", "Reserves and surplus"),
                               self.match("General reserve") or self.ensure("General reserve", "Reserves and surplus"), v,
                               "given" if amt is not None else f"{rate:g}% of profit")
            elif t == "dividend":
                if amt is None or re.search(r"propos|recommend|declared .*(after|on \d|on 2nd|april)", text, re.I):
                    self.notes.append(f"Proposed dividend {amt or 0:,.2f}: disclosed in the notes, not provided as a liability (AS 4 / Schedule III).")
                else:
                    self.add_entry(t, text, self.ensure("Surplus (Statement of P&L)", "Reserves and surplus"),
                                   self.ensure("Dividend payable", "Other current liabilities"), amt or 0, "given")
            elif t == "entry":
                dr = self.match(j.get("account")) or self.ensure(j.get("account") or "Suspense", classify(j.get("account") or "", 1, 0) or "Other expenses")
                cr = self.match(j.get("other_account")) or self.ensure(j.get("other_account") or "Suspense", classify(j.get("other_account") or "", 0, 1) or "Other current liabilities")
                self.add_entry(t, text, dr, cr, amt or 0, "given")
            elif t == "provision":                  # provision for a liability (e.g. a disputed claim, AS 29)
                name = j.get("account") or "Provision for claims"
                self.add_entry(t, text, self.ensure("Loss on " + re.sub(r"(?i)^provision for\s+", "", name), "Other expenses"),
                               self.ensure(name, "Short-term provisions"), amt or 0, "given")
            elif t in ("interest_on_capital", "interest_on_drawings", "partner_salary", "partner_commission"):
                pass                                    # partners' items: read from the Partners sheet
            else:
                self.questions.append(f"I do not know the adjustment type '{t}' ({text[:80]}). Please write it as an 'entry' (debit account, credit account, amount).")

    # ---- results
    def pbt(self):
        """Profit before tax, after partners' interest on capital and remuneration for a firm (ICAI non-corporate format)."""
        return round(self.pl_before() - (self.partner_charges() if self.kind in ("Partnership firm", "LLP") else 0), 2)

    def partner_charges(self):
        return round(sum(self.ioc(p) + p.get("salary", 0) + p.get("commission", 0) for p in self.partners), 2)

    def ioc(self, p):
        return round(p.get("capital", 0) * p.get("interest_on_capital_pct", 0) / 100, 2)

    def tax(self):
        return round(sum(self.net(a) for a in self.accounts_in("Tax expense")), 2)

    def profit(self):
        return round(self.pbt() - self.tax(), 2)

    def shares(self):
        """Each partner's share of the divisible profit (last partner takes the rounding paise)."""
        div = self.profit() + sum(self.iod(p) for p in self.partners)
        tot = sum(p.get("share", 0) for p in self.partners) or 1
        out, run_ = [], 0.0
        for i, p in enumerate(self.partners):
            v = round(div - run_, 2) if i == len(self.partners) - 1 else round(div * p.get("share", 0) / tot, 2)
            run_ += v
            out.append(v)
        return out

    def numbers(self):
        n = {"gross_profit": self.trading(), "net_profit_before_partners_and_tax": self.pl_before(), "profit_before_tax": self.pbt(),
             "tax": self.tax(), "profit_for_the_year": self.profit()}
        bs = self.balance_sheet()
        n["balance_sheet_total"] = bs["total_assets"]
        if self.kind == "Sole proprietor":
            n["closing_capital"] = bs["owners"]
        return n

    def balance_sheet(self):
        """Totals by statutory line; owners' funds by type of business."""
        lines = {}
        for a, v in self.acc.items():
            g = v["group"]
            if g is None or GROUPS[g][0] not in ("asset", "liab", "owners"):
                continue
            ln = GROUPS[g][1]
            n = self.net(a)
            lines[ln] = round(lines.get(ln, 0) + (n if GROUPS[g][0] == "asset" else -n), 2)
        profit = self.profit()
        if self.kind in ("Partnership firm", "LLP") and self.partners:
            rows = self.partner_rows()                                 # partners' accounts replace the capital / current / drawings lines
            lines.pop("owners_capital", None)
            lines.pop("owners_current", None)
            lines["owners_capital"] = round(sum(r["closing_capital"] for r in rows), 2)
            lines["owners_current"] = round(sum(r["closing_current"] for r in rows), 2)
            lines["owners"] = round(lines["owners_capital"] + lines["owners_current"], 2)
        elif self.kind == "Company":
            lines["reserves"] = round(lines.get("reserves", 0) + profit, 2)
        else:
            lines["owners"] = round(lines.pop("owners_capital", 0) + lines.pop("owners_current", 0) + profit, 2)
        assets = sum(v for k, v in lines.items() if k in ASSET_LINES)
        liab = sum(v for k, v in lines.items() if k not in ASSET_LINES and k not in ("owners_capital", "owners_current"))
        return {"lines": lines, "total_assets": round(assets, 2), "total_liabilities": round(liab, 2), "owners": lines.get("owners", 0)}


ASSET_LINES = ("ppe", "intangibles", "nc_investments", "c_investments", "inventories", "receivables", "cash", "loans_adv", "other_ca")


def model_from(case):
    m = Model(case)
    m.notes += case.get("pre_notes", [])
    m.questions += case.get("pre_questions", [])
    if m.kind == "not given":
        m.questions.insert(0, "What type of business is this? A) Sole proprietor  B) Partnership firm  C) LLP  D) Company  E) Non-profit (trust / society / association). "
                              "The format of the final accounts changes with the type (Schedule III for a company; ICAI non-corporate format for others).")
    if m.unknown:
        m.questions.append("I could not tell where these accounts go: " + ", ".join(m.unknown[:8])
                           + ". Please type the group in the Group column of the trial balance (for example Other expenses, Trade payables, Loans and advances).")
    usual = r"interest|dividend|discount|profit|gain|misc|sundry|transfer fee|commission|rent received|claim|recovered|written back|rebate|scrap"
    odd = [a for a in m.accounts_in("Other income") if not re.search(usual, a.lower())]
    if odd:
        m.questions.append("Is this income from your main business (Revenue from operations) or Other income: " + ", ".join(odd[:6])
                           + "? If main business, type 'Revenue from operations (other)' in its Group column (for example a hotel's room rent).")
    if m.kind == "Company" and len(m.accounts_in("Purchases")) > 1 and not m.accounts_in("Materials (purchases)"):
        m.questions.append("Are any of these purchases materials used up in your own work (for example food cooked in a hotel) rather than goods resold: "
                           + ", ".join(m.accounts_in("Purchases")[:4]) + "? If so, mark them 'Materials (purchases)' and their opening stock "
                           "'Materials (opening stock)' in the Group column: Schedule III shows them as cost of materials consumed.")
    if m.kind in ("Partnership firm", "LLP") and not m.partners:
        m.questions.append("Who are the partners, their profit-sharing ratio and capital? Fill the Partners sheet (or tell me: 'A 3 100000; B 2 50000').")
    m.apply_adjustments()
    return m


# ---- 4. EXCEL: every figure a live formula ----------------------------------------------------------------------------------------
LINE_LABEL = {
    "revenue": "Revenue from operations", "other_income": "Other income", "purchases": "Purchases of stock-in-trade", "materials": "Cost of materials consumed",
    "inv_change": "Changes in inventories of stock-in-trade", "employee": "Employee benefits expense", "finance": "Finance costs",
    "depreciation": "Depreciation and amortisation expense", "other_exp": "Other expenses", "tax": "Current tax",
    "share_capital": "Share capital", "reserves": "Reserves and surplus", "owners_capital": "Owners' / Partners' capital account",
    "owners_current": "Owners' / Partners' current account", "lt_borrowings": "Long-term borrowings", "lt_provisions": "Long-term provisions",
    "st_borrowings": "Short-term borrowings", "trade_payables": "Trade payables", "other_cl": "Other current liabilities",
    "st_provisions": "Short-term provisions", "ppe": "Property, plant and equipment", "intangibles": "Intangible assets",
    "nc_investments": "Non-current investments", "c_investments": "Current investments", "inventories": "Inventories",
    "receivables": "Trade receivables", "cash": "Cash and cash equivalents", "loans_adv": "Short-term loans and advances", "other_ca": "Other current assets",
}


def write_excel(m, path):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    B, BLUE, H = Font(bold=True), Font(color="1F4E9E"), PatternFill("solid", fgColor="E8EEF8")
    YEL, NOTE = PatternFill("solid", fgColor="FFF4C2"), Font(italic=True, color="7A5B00")
    NUM = '#,##0.00;(#,##0.00);"-"'
    wb = Workbook()
    name = str(m.biz.get("name") or "The business")
    kind = m.kind if m.kind in TYPES else "Sole proprietor"
    firm = kind in ("Partnership firm", "LLP") and bool(m.partners)
    npo = kind == "Non-profit"
    CUR = str(m.biz.get("currency") or "₹")

    def header(ws, title, note, cols):
        ws.append([title])
        ws["A1"].font = Font(bold=True, size=12)
        ws.append([note])
        ws["A2"].font = NOTE
        ws.append(cols)
        for c in ws[3]:
            c.font, c.fill = B, H

    # ---- Trial balance (your figures in blue)
    tb = wb.active
    tb.title = "Trial balance"
    header(tb, f"{name} - trial balance as uploaded ({kind})",
           "Blue = your figures. Accounts added by the year-end adjustments are listed at the end with nil balances. Yellow group = please check.",
           ["Account", "Group", "Debit", "Credit"])
    TBR = {}
    for a, v in m.acc.items():
        tb.append([a, v["group"] or "?", round(v["tb_dr"], 2) or None, round(v["tb_cr"], 2) or None])
        r = tb.max_row
        TBR[a] = r
        tb[f"C{r}"].font = tb[f"D{r}"].font = BLUE
        if not v["group"]:
            tb[f"B{r}"].fill = YEL
    e = tb.max_row
    tb.append(["Total", None, f"=ROUND(SUM(C4:C{e}),2)", f"=ROUND(SUM(D4:D{e}),2)"])
    tb.append(["Check: trial balance agrees (debits = credits)", None, f'=IF(ABS(C{e + 1}-D{e + 1})<0.01,"OK","CHECK")'])
    for r in range(4, e + 2):
        tb[f"C{r}"].number_format = tb[f"D{r}"].number_format = NUM
    tb.column_dimensions["A"].width, tb.column_dimensions["B"].width = 40, 28
    tb.column_dimensions["C"].width = tb.column_dimensions["D"].width = 16
    tbnet = lambda a: f"('Trial balance'!$C${TBR[a]}-'Trial balance'!$D${TBR[a]})"

    # ---- Adjustments: each amount is a formula
    ad = wb.create_sheet("Adjustments")
    header(ad, "Year-end adjustments as journal entries", "Each amount is worked out by a formula from the trial balance; blue = a figure given in the question / by you.",
           ["No", "Type", "What it says", "Debit", "Credit", "Working", "Amount"])
    ADJ = {}
    ATB = {a: 4 + i for i, a in enumerate(m.acc)}            # Adjusted TB rows fixed in advance
    G = lambda a: f"'Adjusted TB'!$G${ATB[a]}"
    pending = []

    class ctx:                                         # balances BEFORE entry `no`, as Excel references
        def __init__(self, no):
            self.no = no

        def tb(self, a):
            return tbnet(a) if a in TBR and (m.acc[a]["tb_dr"] or m.acc[a]["tb_cr"]) else "0"

        def before(self, a):
            parts = [self.tb(a)] + [f"+{ADJ[e['no']]}" for e in m.entries if e["no"] < self.no and e["dr"] == a] \
                + [f"-{ADJ[e['no']]}" for e in m.entries if e["no"] < self.no and e["cr"] == a]
            return "(" + "".join(parts) + ")"

    deb_main = [a for a in m.accounts_in("Trade receivables") if "bills" not in a.lower()] or m.accounts_in("Trade receivables")
    for en in m.entries:
        ad.append([en["no"], en["type"].replace("_", " "), en["text"][:250], en["dr"], en["cr"], en["how"], None])
        r = ad.max_row
        ADJ[en["no"]] = f"Adjustments!$G${r}"
        f, how = en["amount"], en["how"]
        if en.get("xl"):
            f = en["xl"](ctx(en["no"]))
        elif how[:1].isdigit():
            rate = float(how.split("%")[0])
            if en["type"] == "provision_doubtful_debts":
                f = f"=ROUND({rate}/100*({'+'.join(G(a) for a in deb_main) or '0'}),2)+{tbnet(en['cr'])}"
            elif en["type"] == "provision_discount_debtors":
                pdd = m.find("Provision for doubtful debts")
                base = "+".join(G(a) for a in deb_main + ([pdd] if pdd and pdd != en["cr"] else []))
                old = tbnet(en["cr"]) if en["cr"] in TBR else "0"
                f = f"=ROUND({rate}/100*({base or '0'}),2)+{old}"
            elif en["type"] in ("manager_commission", "tax_provision", "transfer_to_reserve"):
                pending.append((r, en, rate))
        ad[f"G{r}"] = f
        ad[f"G{r}"].number_format = NUM
        if not str(f).startswith("="):
            ad[f"G{r}"].font = BLUE
    for col, w in zip("ABCDEFG", (5, 22, 60, 30, 30, 44, 16)):
        ad.column_dimensions[col].width = w

    # ---- Adjusted trial balance: explicit adjustment cells per account (no ranges -> no circular references)
    at = wb.create_sheet("Adjusted TB")
    header(at, "Adjusted trial balance", "TB balance + adjustments = adjusted balance (debit positive). Every statement reads column G.",
           ["Account", "Group", "Line in the statements", "TB net (Dr +)", "Adjustment Dr", "Adjustment Cr", "Adjusted net (Dr +)", "Debit", "Credit"])
    for a, v in m.acc.items():
        r = ATB[a]
        drs = [ADJ[en["no"]] for en in m.entries if en["dr"] == a]
        crs = [ADJ[en["no"]] for en in m.entries if en["cr"] == a]
        g = v["group"]
        at.append([a, g or "?", LINE_LABEL.get(GROUPS[g][1], "") if g else "?", f"=ROUND({tbnet(a)},2)",
                   ("=" + "+".join(drs)) if drs else 0, ("=" + "+".join(crs)) if crs else 0, f"=ROUND(D{r}+E{r}-F{r},2)", f"=MAX(G{r},0)", f"=MAX(-G{r},0)"])
    e2 = at.max_row
    at.append(["Total", None, None, None, None, None, None, f"=ROUND(SUM(H4:H{e2}),2)", f"=ROUND(SUM(I4:I{e2}),2)"])
    at.append(["Check: adjusted trial balance agrees", None, None, None, None, None, None, f'=IF(ABS(H{e2 + 1}-I{e2 + 1})<0.01,"OK","CHECK")'])
    for r in range(4, e2 + 2):
        for c in "DEFGHI":
            at[f"{c}{r}"].number_format = NUM
    for col, w in zip("ABCDEFGHI", (34, 26, 34, 15, 14, 14, 16, 15, 15)):
        at.column_dimensions[col].width = w

    # ---- Answer-key style columns (J/K) + reconciliation: the SAME adjusted figures laid out the way
    # textbook / ICAI answers print an adjusted TB (closing stock below the TB, assets at cost with
    # accumulated depreciation, drawings netted into current accounts, goods withdrawn shown separately).
    # Columns A-I stay unchanged because every statement reads column G.
    for c, t in (("J", "Debit (answer-key style)"), ("K", "Credit (answer-key style)")):
        at[f"{c}3"] = t
        at[f"{c}3"].font = B
        at[f"{c}3"].fill = H
    grp = lambda a: (m.acc.get(a) or {}).get("group") or ""
    cs_acc = set()
    for en in m.entries:
        if "losing stock" in grp(en["cr"]) and "(Trading)" in grp(en["cr"]):
            cs_acc.update(x for x in (en["dr"], en["cr"]) if x in ATB)
    cs_dr = [a for a in cs_acc if "(Trading)" not in grp(a)]
    net_pairs = {p["drw_acc"]: p["cur_acc"] for p in m.partners
                 if p.get("drw_acc") and p.get("cur_acc") and p["drw_acc"] in ATB and p["cur_acc"] in ATB}
    cur_of = {c: d for d, c in net_pairs.items()}
    gross, dep_cnt = {}, {}
    for en in m.entries:
        if en["type"] == "depreciation" and en["cr"] in ATB:
            dep_cnt[en["cr"]] = dep_cnt.get(en["cr"], 0) + 1
    for en in m.entries:
        a = en["cr"]
        if en["type"] != "depreciation" or a not in ATB or grp(a) == "Accumulated depreciation" or dep_cnt.get(a) != 1:
            continue
        mm = re.search(r"original cost of .*?([\d,]+(?:\.\d+)?)", en["text"] or "")
        if mm:
            cost = round(float(mm.group(1).replace(",", "")), 2)
            if cost >= m.tb_net(a) - 0.01 and cost > 0:
                gross[a] = cost
    gw = {}
    for en in m.entries:
        if grp(en["cr"]) == "Purchases" and en["cr"] in ATB and re.search(r"goods taken|withdr|own use|personal", en["text"] or "", re.I):
            gw.setdefault(en["cr"], []).append(ADJ[en["no"]])
    for a in m.acc:
        r = ATB[a]
        if a in cs_acc or a in net_pairs:
            j, k = 0, 0
        elif a in cur_of:
            rd = ATB[cur_of[a]]
            j, k = f"=MAX(G{r}+G{rd},0)", f"=MAX(-(G{r}+G{rd}),0)"
        elif a in gross:
            j, k = gross[a], 0
        elif a in gw:
            c = "+".join(gw[a])
            j, k = f"=MAX(G{r}+{c},0)", f"=MAX(-(G{r}+{c}),0)"
        else:
            j, k = f"=H{r}", f"=I{r}"
        at[f"J{r}"], at[f"K{r}"] = j, k
        at[f"J{r}"].number_format = at[f"K{r}"].number_format = NUM
    r0 = e2 + 4
    at[f"A{r0}"] = "Answer-key style: extra lines and total"
    at[f"A{r0}"].font = B
    rr = r0 + 1
    for a, cost in gross.items():
        at[f"A{rr}"] = f"Accumulated depreciation - {a}"
        at[f"K{rr}"] = f"=ROUND({cost}-G{ATB[a]},2)"
        rr += 1
    if gw:
        at[f"A{rr}"] = "Goods withdrawn by partner(s) / proprietor (shown separately)"
        at[f"K{rr}"] = "=ROUND(" + "+".join(c for v in gw.values() for c in v) + ",2)"
        rr += 1
    tot_r = rr
    at[f"A{tot_r}"] = "Total (answer-key style)"
    at[f"A{tot_r}"].font = B
    at[f"J{tot_r}"] = f"=ROUND(SUM(J4:J{tot_r - 1}),2)"
    at[f"K{tot_r}"] = f"=ROUND(SUM(K4:K{tot_r - 1}),2)"
    at[f"A{tot_r + 1}"] = "Check: answer-key style trial balance agrees"
    at[f"J{tot_r + 1}"] = f'=IF(ABS(J{tot_r}-K{tot_r})<0.01,"OK","CHECK")'
    at[f"A{tot_r + 2}"] = "Memo: closing stock (shown below the trial balance, not inside it)"
    at[f"J{tot_r + 2}"] = ("=ROUND(" + "+".join(f"G{ATB[a]}" for a in cs_dr) + ",2)") if cs_dr else 0
    for x in range(r0 + 1, tot_r + 3):
        for c in "JK":
            at[f"{c}{x}"].number_format = NUM
    # Reconciliation: old-style total -> answer-key-style total, line by line
    q = tot_r + 4
    at[f"A{q}"] = "Reconciliation: why the two trial-balance totals differ (layout only - profit and balance sheet are the same)"
    at[f"A{q}"].font = B
    lines = [("Total as per column H (every balance on its own line)", f"=H{e2 + 1}")]
    if cs_acc:
        lines.append(("Less: closing stock moved below the trial balance",
                      "=" + "+".join(f"(J{ATB[a]}-H{ATB[a]})" for a in sorted(cs_acc))))
    for a in gross:
        lines.append((f"Add: {a} shown at cost (accumulated depreciation on the credit side)", f"=J{ATB[a]}-H{ATB[a]}"))
    for d, c in net_pairs.items():
        lines.append((f"Less: drawings netted into {c}",
                      f"=(J{ATB[c]}-H{ATB[c]})+(J{ATB[d]}-H{ATB[d]})"))
    for a in gw:
        lines.append((f"Add: goods withdrawn added back to {a} (shown as a separate credit)", f"=J{ATB[a]}-H{ATB[a]}"))
    x = q + 1
    for t, f in lines:
        at[f"A{x}"], at[f"J{x}"] = t, f
        at[f"J{x}"].number_format = NUM
        x += 1
    at[f"A{x}"] = "Total after re-arrangement"
    at[f"A{x}"].font = B
    at[f"J{x}"] = f"=ROUND(SUM(J{q + 1}:J{x - 1}),2)"
    at[f"J{x}"].number_format = NUM
    at[f"A{x + 1}"] = "Check: equals the answer-key style total"
    at[f"J{x + 1}"] = f'=IF(ABS(J{x}-J{tot_r})<0.01,"OK","CHECK")'
    for col in "JK":
        at.column_dimensions[col].width = 17

    # ---- Trading and Profit & Loss account (the working, as in ICAI solutions)
    pl = wb.create_sheet("Trading & P&L")
    header(pl, ("Income and Expenditure account" if npo else "Trading and Profit & Loss account") + f" for the year ended {m.biz.get('year_end') or '...'}",
           "Every line reads the adjusted trial balance." + (" A non-profit has no owner: the surplus goes to the capital fund." if npo else ""), ["Particulars", CUR, CUR])

    def put(ws, label, f, col="B", bold=False):
        ws.append([label] + ([f, None] if col == "B" else [None, f]))
        r = ws.max_row
        ws[f"{col}{r}"].number_format = NUM
        if bold:
            ws[f"A{r}"].font = ws[f"{col}{r}"].font = B
        return r

    def block(title, accts, sign):
        rows = []
        if accts:
            pl.append([title])
            pl[f"A{pl.max_row}"].font = Font(bold=True, color="555555")
        for a in accts:
            rows.append(put(pl, f"  {a}", f"={sign}{G(a)}"))
        return rows

    plus = lambda rows, col="B": "+".join(f"{col}{r}" for r in rows) or "0"
    rs = block("Revenue", m.accounts_in("Sales", "Sales returns"), "-")
    ns = put(pl, "Net sales", f"=ROUND({plus(rs)},2)", "C", True)
    rc = block("Cost of goods sold", m.accounts_in("Materials (opening stock)", "Materials (purchases)", "Opening stock", "Purchases", "Purchase returns",
                                                  "Direct expenses", "Wages (direct)"), "")
    rcl = [put(pl, f"  Less: {a.replace(' (Trading)', '')}", f"={G(a)}") for a in m.accounts_in("Materials (closing stock, Trading)", "Closing stock (Trading)")]
    cogs = put(pl, "Cost of goods sold", f"=ROUND({plus(rc + rcl)},2)", "C", True)
    gp = put(pl, "Surplus on goods (sales less stock used)" if npo else "Gross profit", f"=ROUND(C{ns}-C{cogs},2)", "C", True)
    roi = block("Add: Donations and grants received" if npo else "Add: Donations received", m.accounts_in("Donations received"), "-") \
        + block("Add: Other operating revenue", m.accounts_in("Revenue from operations (other)"), "-") + block("Add: Other income", m.accounts_in("Other income"), "-")
    commission = [a for a in m.acc if a == "Manager's commission"]
    rex = block("Less: Expenditure" if npo else "Less: Expenses", [a for a in m.accounts_in("Employee benefits", "Grants and programme payments", "Finance costs", "Depreciation",
                                                                           "Other expenses", "Bad debts and provisions")
                                   if a not in commission], "")
    before = put(pl, "Profit before manager's commission" if commission else ("Surplus / (deficit) for the year" if npo else "Net profit"), f"=ROUND(C{gp}+{plus(roi)}-({plus(rex)}),2)", "C", True)
    npr = before
    if commission:
        rcm = put(pl, "  Less: Manager's commission", f"={G(commission[0])}")
        npr = put(pl, "Net profit", f"=ROUND(C{before}-B{rcm},2)", "C", True)
    pbt = npr
    n_p = len(m.partners)
    tot = 6 + n_p
    if firm:
        pl.append(["Partners' interest on capital and remuneration (ICAI non-corporate format: charged before the profit for the period)"])
        pl[f"A{pl.max_row}"].font = NOTE
        rch = []
        for i, p in enumerate(m.partners):
            pr = 6 + i
            if p.get("interest_on_capital_pct"):
                rch.append(put(pl, f"  Interest on capital - {p['name']}", f"=Partners!$E${pr}"))
            if p.get("salary"):
                rch.append(put(pl, f"  Salary - {p['name']}", f"=Partners!$F${pr}"))
            if p.get("commission"):
                rch.append(put(pl, f"  Commission - {p['name']}", f"=Partners!$G${pr}"))
        pbt = put(pl, "Profit before tax", f"=ROUND(C{npr}-({plus(rch)}),2)", "C", True)
    rtx = [put(pl, f"  Less: {a}", f"={G(a)}") for a in m.accounts_in("Tax expense")]
    prof = put(pl, "Profit for the year", f"=ROUND(C{pbt}-({plus(rtx)}),2)", "C", True) if (rtx or pbt != npr) else npr
    pl.column_dimensions["A"].width, pl.column_dimensions["B"].width, pl.column_dimensions["C"].width = 60, 16, 16

    for r, en, rate in pending:                      # commission reads the line BEFORE it; tax reads profit before tax
        if en["type"] == "manager_commission":
            ad[f"G{r}"] = f"=ROUND('Trading & P&L'!$C${before}*{rate}/{100 + rate if 'after' in en['how'] else 100},2)"
        elif en["type"] == "tax_provision":
            ad[f"G{r}"] = f"=ROUND('Trading & P&L'!$C${pbt}*{rate}/100,2)"
        else:
            ad[f"G{r}"] = f"=ROUND('Trading & P&L'!$C${prof}*{rate}/100,2)"

    # ---- Partners: appropriation and capital / current accounts
    if firm:
        pa = wb.create_sheet("Partners")
        pa.append(["Profit and loss appropriation and partners' accounts"])
        pa["A1"].font = Font(bold=True, size=12)
        pa.append(["Profit for the year (after interest on capital and remuneration)", f"='Trading & P&L'!$C${prof}"])
        pa.append(["Add: interest on drawings", f"=SUM(J6:J{tot - 1})"])
        pa.append(["Divisible profit", "=ROUND(B2+B3,2)"])
        pa.append(["Partner", "Profit share (ratio)", "Opening capital", "Interest on capital %", "Interest on capital", "Salary", "Commission",
                   "Opening current a/c", "Drawings", "Interest on drawings", "Share of profit", "Closing capital", "Closing current a/c"])
        for c in pa[5]:
            c.font, c.fill = B, H
        for i, p in enumerate(m.partners):
            r = 6 + i
            cap = f"=-{tbnet(p['cap_acc'])}" if p.get("cap_acc") else p.get("capital", 0)
            cur = f"=-{tbnet(p['cur_acc'])}" if p.get("cur_acc") else p.get("current_opening", 0)
            drw = f"={G(p['drw_acc'])}" if p.get("drw_acc") else p.get("drawings", 0)
            share = f"=ROUND($B$4-SUM(K6:K{r - 1}),2)" if (i == n_p - 1 and n_p > 1) else f"=ROUND($B$4*B{r}/SUM($B$6:$B${tot - 1}),2)"
            fixed = str(p.get("capital_type", "")).startswith("fixed") or bool(p.get("cur_acc"))
            credit = f"E{r}+F{r}+G{r}+K{r}-I{r}-J{r}"
            iod = f"=ROUND(I{r}*{p['interest_on_drawings_pct']}/100*6/12,2)" if p.get("interest_on_drawings_pct") else (p.get("interest_on_drawings", 0) or 0)
            pa.append([p["name"], p.get("share", 0), cap, p.get("interest_on_capital_pct", 0), f"=ROUND(C{r}*D{r}/100,2)", p.get("salary", 0),
                       p.get("commission", 0), cur, drw, iod, share,
                       f"=C{r}" if fixed else f"=ROUND(C{r}+H{r}+{credit},2)", f"=ROUND(H{r}+{credit},2)" if fixed else 0])
            for c in "BDFGJ":
                pa[f"{c}{r}"].font = BLUE
        pa.append(["Total"] + [f"=SUM({c}6:{c}{tot - 1})" for c in "BCDEFGHIJKLM"])
        for c in pa[tot]:
            c.font = B
        for r in range(2, tot + 1):
            for c in "BCEFGHIJKLM":
                if r >= 6 or c == "B":
                    pa[f"{c}{r}"].number_format = NUM
        pa.append(["Check: shares of profit = divisible profit", f'=IF(ABS(K{tot}-B4)<0.01,"OK","CHECK")'])
        for col, w in zip("ABCDEFGHIJKLM", (36, 12, 15, 12, 14, 12, 12, 14, 13, 13, 15, 15, 15)):
            pa.column_dimensions[col].width = w

    # ---- Balance Sheet (as in ICAI solutions; contra accounts shown as deductions)
    bs = wb.create_sheet("Balance Sheet")
    header(bs, f"Balance Sheet as at {m.biz.get('year_end') or '...'}", "Each line reads the adjusted trial balance; the two totals must agree.", ["Particulars", CUR, CUR])
    bs.append(["LIABILITIES AND CAPITAL"])
    bs[f"A{bs.max_row}"].font = B
    L = []
    if firm:
        L.append(put(bs, "Partners' capital accounts", f"=Partners!$L${tot}", "C"))
        if any(str(p.get("capital_type", "")).startswith("fixed") or p.get("cur_acc") for p in m.partners):
            L.append(put(bs, "Partners' current accounts", f"=Partners!$M${tot}", "C"))
    elif kind == "Company":
        for a in m.accounts_in("Share capital"):
            L.append(put(bs, a, f"=-{G(a)}", "C"))
        rr = [put(bs, f"  {a}", f"=-{G(a)}") for a in m.accounts_in("Reserves and surplus")]
        rp = put(bs, "  Add: profit for the year", f"='Trading & P&L'!$C${prof}")
        L.append(put(bs, "Reserves and surplus", f"=ROUND({plus(rr + [rp])},2)", "C"))
    else:
        rcap = [put(bs, f"  {a}", f"=-{G(a)}") for a in m.accounts_in("Capital", "Partners' capital", "Partners' current")]
        rnp = put(bs, "  Add: surplus for the year" if npo else "  Add: net profit", f"='Trading & P&L'!$C${prof}")
        rdr = [put(bs, f"  Less: {a}", f"={G(a)}") for a in m.accounts_in("Drawings")]
        L.append(put(bs, "Capital fund (closing)" if npo else "Capital account (closing)", f"=ROUND({plus(rcap + [rnp])}-({plus(rdr)}),2)", "C"))
    for g in (() if kind == "Company" else ("Reserves and surplus",)) + ("Grants and funds for specific purposes", "Long-term borrowings", "Long-term provisions",
                                                                          "Short-term borrowings", "Trade payables", "Other current liabilities", "Short-term provisions"):
        for a in m.accounts_in(g):
            L.append(put(bs, a, f"=-{G(a)}", "C"))
    lt = put(bs, "Total", f"=ROUND({plus(L, 'C')},2)", "C", True)
    bs.append([])
    bs.append(["ASSETS"])
    bs[f"A{bs.max_row}"].font = B
    A_ = []
    for g in ("Property, plant and equipment", "Intangible assets", "Non-current investments", "Current investments", "Inventories"):
        for a in m.accounts_in(g):
            dep = g == "Property, plant and equipment" and any(en["cr"] == a and en["type"] == "depreciation" for en in m.entries)
            A_.append(put(bs, a + (" (after depreciation)" if dep else ""), f"={G(a)}", "C"))
    for a in m.accounts_in("Accumulated depreciation"):
        A_.append(put(bs, f"Less: {a}", f"={G(a)}", "C"))
    deb, pdd = m.accounts_in("Trade receivables"), m.accounts_in("Provision for doubtful debts")
    if deb:
        rd = [put(bs, f"  {a}", f"={G(a)}") for a in deb]
        rpd = [put(bs, f"  Less: {a}", f"=-{G(a)}") for a in pdd]
        A_.append(put(bs, "Trade receivables (net)", f"=ROUND({plus(rd)}-({plus(rpd)}),2)", "C"))
    for g in ("Cash and bank", "Loans and advances", "Other current assets"):
        for a in m.accounts_in(g):
            A_.append(put(bs, a, f"={G(a)}", "C"))
    ta_ = put(bs, "Total", f"=ROUND({plus(A_, 'C')},2)", "C", True)
    bs.append([])
    put(bs, "Check: Balance Sheet agrees", f'=IF(ABS(C{lt}-C{ta_})<0.01,"OK","CHECK")', "C")
    bs.column_dimensions["A"].width, bs.column_dimensions["B"].width, bs.column_dimensions["C"].width = 50, 16, 18

    # ---- The statutory format for the type of business
    co = kind == "Company"
    st = wb.create_sheet("Schedule III" if co else "Financial statements (ICAI)")
    st.append([name + (" - Schedule III, Division I (Companies Act, 2013)" if co else
                       " - non-profit: ICAI non-corporate layout (Owners' fund = capital fund; profit = surplus)" if npo else
                       " - ICAI Formats of Financial Statements for Non-Corporate Entities"), "Note", "Current year " + CUR])
    st["A1"].font = Font(bold=True, size=12)
    st.append(["Part I - BALANCE SHEET as at " + str(m.biz.get("year_end") or "...")])
    st["A2"].font = B

    def head(t):
        st.append([t])
        st[f"A{st.max_row}"].font = B

    def line(key, label, part=None):
        accts = [a for a, v in m.acc.items() if v["group"] and GROUPS[v["group"]][1] == key and GROUPS[v["group"]][0] in ("asset", "liab", "owners")]
        sign = "" if key in ASSET_LINES else "-"
        st.append([f"      {label}", None, "=ROUND(" + ("+".join(f"{sign}{G(a)}" for a in accts) or "0") + ",2)"])
        return st.max_row

    head("I. EQUITY AND LIABILITIES" if co else "I. OWNERS' FUNDS AND LIABILITIES")
    head("  (1) Shareholders' funds" if co else "  (1) Owners' fund")
    eq = []
    if co:
        eq.append(line("share_capital", "(a) Share capital"))
        r = line("reserves", "(b) Reserves and surplus")
        st[f"C{r}"] = st[f"C{r}"].value[:-3] + f"+'Trading & P&L'!$C${prof},2)"
        eq.append(r)
        head("  (2) Share application money pending allotment")
        head("  (3) Non-current liabilities")
    elif firm:
        st.append(["      (a) (i) Partners' capital account", None, f"=Partners!$L${tot}"])
        eq.append(st.max_row)
        st.append(["      (a) (ii) Partners' current account", None, f"=Partners!$M${tot}"])
        eq.append(st.max_row)
        head("  (2) Non-current liabilities")
    else:
        st.append(["      (a) Capital fund (closing, after the surplus)" if npo else "      (a) Owner's capital account (closing, after profit and drawings)", None, f"='Balance Sheet'!$C${L[0]}"])
        eq.append(st.max_row)
        if m.accounts_in("Reserves and surplus"):
            eq.append(line("reserves", "(b) Reserves and earmarked funds"))
        head("  (2) Non-current liabilities")
    eq += [line("lt_borrowings", "(a) Long-term borrowings"), line("lt_provisions", "(d) Long-term provisions")]
    head("  (4) Current liabilities" if co else "  (3) Current liabilities")
    eq += [line("st_borrowings", "(a) Short-term borrowings"),
           line("trade_payables", "(b) Trade payables" + (" - micro & small / others split needs each supplier's MSME status" if co else "")),
           line("other_cl", "(c) Other current liabilities"), line("st_provisions", "(d) Short-term provisions")]
    st.append(["TOTAL", None, f"=ROUND({plus(eq, 'C')},2)"])
    te = st.max_row
    head("II. ASSETS")
    head("  (1) Non-current assets")
    asl = [line("ppe", "(a) (i) Property, plant and equipment"), line("intangibles", "(a) (ii) Intangible assets"), line("nc_investments", "(b) Non-current investments")]
    head("  (2) Current assets")
    asl += [line("c_investments", "(a) Current investments"), line("inventories", "(b) Inventories"), line("receivables", "(c) Trade receivables"),
            line("cash", "(d) Cash and cash equivalents" if co else "(d) Cash and bank balances"), line("loans_adv", "(e) Short-term loans and advances"),
            line("other_ca", "(f) Other current assets")]
    st.append(["TOTAL", None, f"=ROUND({plus(asl, 'C')},2)"])
    ta = st.max_row
    for r in (te, ta):
        st[f"A{r}"].font = st[f"C{r}"].font = B
    st.append(["Check: Balance Sheet agrees", None, f'=IF(ABS(C{te}-C{ta})<0.01,"OK","CHECK")'])
    st.append([])
    head(f"Part II - STATEMENT OF PROFIT AND LOSS for the year ended {m.biz.get('year_end') or '...'}")

    def pline(label, accts, sign=""):
        st.append([f"      {label}", None, "=ROUND(" + ("+".join(f"{sign}{G(a)}" for a in accts) or "0") + ",2)"])
        return st.max_row

    k = lambda key: [a for a, v in m.acc.items() if v["group"] and GROUPS[v["group"]][1] == key
                     and GROUPS[v["group"]][0] in ("trading_dr", "trading_cr", "pl_dr", "pl_cr")]
    r1 = pline("I. Revenue from operations", k("revenue"), "-")
    r2 = pline("II. Other income", k("other_income"), "-")
    st.append(["III. Total income (I + II)", None, f"=C{r1}+C{r2}"])
    r3 = st.max_row
    head("IV. Expenses")
    ex = [pline("(a) Cost of materials consumed", k("materials")), pline("(b) Purchases of stock-in-trade", k("purchases")),
          pline("(c) Changes in inventories of stock-in-trade", k("inv_change")),
          pline("(d) Employee benefits expense", k("employee")), pline("(e) Finance costs", k("finance")),
          pline("(f) Depreciation and amortisation expense", k("depreciation")), pline("(g) Other expenses", k("other_exp"))]
    st.append(["      Total expenses (IV)", None, f"=ROUND({plus(ex, 'C')},2)"])
    r4 = st.max_row
    if co:
        rows = [("V. Profit before exceptional and extraordinary items and tax (III - IV)", f"=ROUND(C{r3}-C{r4},2)"),
                ("VI. Exceptional items", 0), ("VII. Profit before extraordinary items and tax (V - VI)", "=C{a}-C{b}"),
                ("VIII. Extraordinary items", 0), ("IX. Profit before tax (VII - VIII)", "=C{a}-C{b}")]
    else:
        rows = [("V. Profit before exceptional and extraordinary items, partners' remuneration and tax (III - IV)", f"=ROUND(C{r3}-C{r4},2)"),
                ("VI. Exceptional items", 0), ("VII. Profit before extraordinary items, partners' remuneration and tax (V - VI)", "=C{a}-C{b}"),
                ("VIII. Extraordinary items", 0), ("IX. Profit before partners' remuneration and tax (VII - VIII)", "=C{a}-C{b}")]
    for lab, f in rows:
        st.append([lab, None, f.format(a=st.max_row - 1, b=st.max_row) if isinstance(f, str) else f])
    r9 = st.max_row
    if not co:
        st.append(["X. Partners' remuneration (interest on capital, salary, commission)", None,
                   f"=Partners!$E${tot}+Partners!$F${tot}+Partners!$G${tot}" if firm else 0])
        st.append(["XI. Profit before tax (IX - X)", None, f"=ROUND(C{r9}-C{r9 + 1},2)"])
        r9 = st.max_row
    rt = pline(("X" if co else "XII") + ". Tax expense: (1) Current tax", m.accounts_in("Tax expense"))
    st.append(["      (2) Deferred tax", None, 0])
    st.append([("XI" if co else "XIII") + ". Profit for the period from continuing operations", None, f"=ROUND(C{r9}-C{rt}-C{rt + 1},2)"])
    st.append(["      Profit from discontinuing operations (after tax)", None, 0])
    st.append([("XV" if co else "XVII") + ". Profit / (Loss) for the period", None, f"=C{st.max_row - 1}+C{st.max_row}"])
    rpf = st.max_row
    st[f"A{rpf}"].font = st[f"C{rpf}"].font = B
    if co:
        st.append(["XVI. Earnings per equity share: needs the number of equity shares (not in the trial balance)"])
    else:
        st.append(["ICAI's format shows interest on partners' capital under Finance costs; here it is in line X with the remuneration - the profit is the same."])
        st[f"A{st.max_row}"].font = NOTE
    st.append(["Check: profit agrees with the Trading & P&L account", None, f"=IF(ABS(C{rpf}-'Trading & P&L'!$C${prof})<0.01,\"OK\",\"CHECK\")"])
    for r in range(3, st.max_row + 1):
        st[f"C{r}"].number_format = NUM
    for n_ in m.notes:
        st.append([str(n_)])
        st[f"A{st.max_row}"].font = NOTE
    st.column_dimensions["A"].width, st.column_dimensions["B"].width, st.column_dimensions["C"].width = 96, 7, 18

    nt = wb.create_sheet("Notes")
    header(nt, "Notes to the financial statements", "Each note lists the accounts behind one line of the statements; its total equals that line.", ["Particulars", CUR, CUR])
    order = ["share_capital", "reserves", "lt_borrowings", "lt_provisions", "st_borrowings", "trade_payables", "other_cl", "st_provisions", "ppe", "intangibles",
             "nc_investments", "c_investments", "inventories", "receivables", "cash", "loans_adv", "other_ca", "revenue", "other_income", "materials",
             "purchases", "inv_change", "employee", "finance", "depreciation", "other_exp"]
    no = 0
    for key in order:
        accts = [a for a, v in m.acc.items() if v["group"] and GROUPS[v["group"]][1] == key and (m.net(a) or key == "reserves")]
        if not accts and not (key == "reserves" and co):
            continue
        no += 1
        nt.append([f"Note {no}: {LINE_LABEL[key]}"])
        nt[f"A{nt.max_row}"].font = B
        asset_or_cost = key in ASSET_LINES or key in ("materials", "purchases", "inv_change", "employee", "finance", "depreciation", "other_exp")
        rows = [put(nt, f"  {a}", f"={'' if asset_or_cost else '-'}{G(a)}") for a in accts]
        if key == "reserves" and co:
            rows.append(put(nt, "  Surplus: profit for the year", f"='Trading & P&L'!$C${prof}"))
        put(nt, "  Total", f"=ROUND({plus(rows)},2)", "C", True)
    nt.column_dimensions["A"].width, nt.column_dimensions["B"].width, nt.column_dimensions["C"].width = 60, 16, 16
    if m.case.get("ir_workings"):
        import incomplete_records as IR
        IR.add_sheet(wb, m.case["ir_workings"])
    wb.save(path)


def run_file(path, outdir, extra=None, name="final_accounts.xlsx"):
    """Upload -> model -> Excel. extra: answers from the chat (business type, name) that fill gaps in the file."""
    case = read_template(path)
    for k_, v in (extra or {}).items():
        if v not in (None, "", "not given") and not case["business"].get(k_):
            case["business"][k_] = v
    m = model_from(case)
    out = Path(outdir) / name
    write_excel(m, out)
    return m, out


def template(path):
    """A blank upload template; the 'How to fill' sheet explains every adjustment type."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    wb = Workbook()
    b = wb.active
    b.title = "Business"
    for r in (["Key", "Value"], ["Name", ""], ["Type", "Sole proprietor / Partnership firm / LLP / Company"], ["Year end", "31-03-2026"]):
        b.append(r)
    wb.create_sheet("Partners").append(["Name", "Share", "Capital", "Capital type", "Current a/c opening", "Interest on capital %", "Salary",
                                        "Commission", "Drawings", "Interest on drawings (amount)", "Interest on drawings %"])
    wb.create_sheet("Trial balance").append(["Account", "Debit", "Credit", "Group (optional)"])
    wb.create_sheet("Journal").append(["Date", "Account", "Debit", "Credit", "Narration"])
    wb.create_sheet("Adjustments").append(["Type", "Account", "Amount", "Rate %", "Months", "Of months", "Other account", "What it says"])
    hw = wb.create_sheet("How to fill")
    hw.append(["Adjustment type", "How to fill it"])
    for k_, v in ADJ_HELP.items():
        hw.append([k_, v])
    hw.append(["Groups you may type", ", ".join(GROUPS)])
    for ws in wb.worksheets:
        for c in ws[1]:
            c.font, c.fill = Font(bold=True), PatternFill("solid", fgColor="E8EEF8")
        ws.column_dimensions["A"].width = 30
    hw.column_dimensions["B"].width = 100
    wb.save(path)
    return path
