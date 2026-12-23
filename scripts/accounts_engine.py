"""
accounts_engine.py - the accounting cycle in code (Path 1 of the Finance Assistant).

Every number is computed here, never by an AI. The AI's jobs (mapping columns, proposing adjustments, drafting notes)
produce INPUTS for this engine; the engine posts, balances, closes and checks.

Cycle covered:
   opening balances -> journal -> ledgers -> unadjusted trial balance -> year-end adjustments (AS 2 stock, AS 10
   depreciation, outstanding / prepaid / accrued items, bad debts and provision, goods drawn, GST set-off)
   -> adjusted trial balance -> closing entries -> Trading A/c, P&L A/c, Balance Sheet (sole proprietor, ICAI format)
   and Schedule III Division I (vertical) -> cash flow statement (AS 3, indirect) -> checks -> post-closing TB.

It can start from any stage: from_journal(), from_ledgers(), from_trial_balance().
"""

import calendar
import math
from dataclasses import dataclass, field
from datetime import date, timedelta

import pandas as pd

TOL = 0.01


def r2(x):
    return float(round(x + 0.0, 2))


def d(x):
    return x if isinstance(x, date) else date.fromisoformat(str(x)[:10])


# ---- chart of accounts: group -> (nature, side) --------------------------------------------------------------------
# side: trading = goes to Trading A/c, pl = Profit & Loss A/c, bs = Balance Sheet
GROUPS = {
    "Revenue from Operations": ("income", "trading"),
    "Purchases of Stock-in-Trade": ("expense", "trading"),
    "Changes in Inventories": ("expense", "trading"),
    "Direct Expenses": ("expense", "trading"),
    "Other Income": ("income", "pl"),
    "Employee Benefits Expense": ("expense", "pl"),
    "Finance Costs": ("expense", "pl"),
    "Depreciation and Amortisation Expense": ("expense", "pl"),
    "Other Expenses": ("expense", "pl"),
    "Property, Plant and Equipment": ("asset", "bs"),
    "Inventories": ("asset", "bs"),
    "Trade Receivables": ("asset", "bs"),
    "Cash and Cash Equivalents": ("asset", "bs"),
    "Short-term Loans and Advances": ("asset", "bs"),
    "Other Current Assets": ("asset", "bs"),
    "Owner's Capital": ("equity", "bs"),
    "Long-term Borrowings": ("liability", "bs"),
    "Short-term Borrowings": ("liability", "bs"),
    "Trade Payables": ("liability", "bs"),
    "Other Current Liabilities": ("liability", "bs"),
    "Short-term Provisions": ("liability", "bs"),
    "Closing Accounts": ("equity", "closing"),
}

# accounts the engine itself needs (created on demand)
SYSTEM_ACCOUNTS = {
    "Opening Stock": "Changes in Inventories",
    "Closing Stock (Trading)": "Changes in Inventories",
    "Closing Stock": "Inventories",
    "Depreciation": "Depreciation and Amortisation Expense",
    "Bad Debts": "Other Expenses",
    "Provision for Doubtful Debts": "Trade Receivables",
    "Provision for Doubtful Debts (P&L)": "Other Expenses",
    "GST Payable": "Other Current Liabilities",
    "GST Input Credit c/f": "Other Current Assets",
    "Trading Account": "Closing Accounts",
    "Profit and Loss Account": "Closing Accounts",
}


@dataclass
class Adjustment:
    """One year-end adjustment: what, why (rule), how it was computed, and the journal entry."""
    key: str
    title: str
    rule: str
    working: list                       # lines of text showing the calculation
    lines: list                         # [(account, debit, credit)]
    table: pd.DataFrame = None          # optional working table (stock, depreciation)
    noncash: bool = True


class Books:
    def __init__(self, name, entity, fy_start, fy_end, chart=None):
        self.name, self.entity = name, entity
        self.fy_start, self.fy_end = d(fy_start), d(fy_end)
        self.chart = {}
        self.lines = []                # dicts: entry_id, date, account, debit, credit, kind, narration
        self.adjustments = []          # Adjustment objects applied
        self.meta = {}                 # extra facts for presentation (loan current maturities, schedules)
        self._seq = 0
        for a, g in (chart or {}).items():
            self.add_account(a, g)
        for a, g in SYSTEM_ACCOUNTS.items():
            self.add_account(a, g)

    # ---- set-up -----------------------------------------------------------------------------------------------
    def add_account(self, account, group):
        if group not in GROUPS:
            raise ValueError(f"unknown group '{group}' for account '{account}'")
        if account in self.chart and self.chart[account] != group:
            raise ValueError(f"account '{account}' already in group '{self.chart[account]}', not '{group}'")
        self.chart[account] = group

    def nature(self, account):
        return GROUPS[self.chart[account]][0]

    def side(self, account):
        return GROUPS[self.chart[account]][1]

    # ---- posting ----------------------------------------------------------------------------------------------
    def post(self, when, lines, narration="", kind="journal", entry_id=None):
        """Post one balanced entry. lines = [(account, debit, credit)]. Raises if Dr != Cr or the account is unknown."""
        lines = [(a, r2(dr or 0), r2(cr or 0)) for a, dr, cr in lines if r2(dr or 0) or r2(cr or 0)]
        dr, cr = sum(x[1] for x in lines), sum(x[2] for x in lines)
        if abs(dr - cr) > TOL:
            raise ValueError(f"entry not balanced: Dr {dr:.2f} vs Cr {cr:.2f} ({narration})")
        for a, _, _ in lines:
            if a not in self.chart:
                raise KeyError(f"account '{a}' is not in the chart of accounts")
        self._seq += 1
        eid = entry_id or f"{kind[:3].upper()}-{self._seq:05d}"
        for a, x, y in lines:
            self.lines.append({"entry_id": eid, "date": d(when), "account": a, "debit": x, "credit": y,
                               "kind": kind, "narration": narration})
        return eid

    def opening(self, balances, narration="Opening balances"):
        """balances: {account: amount}, positive = debit balance, negative = credit balance."""
        lines = [(a, v if v > 0 else 0, -v if v < 0 else 0) for a, v in balances.items()]
        return self.post(self.fy_start, lines, narration, kind="opening", entry_id="OPENING")

    # ---- reading ----------------------------------------------------------------------------------------------
    def frame(self, kinds=None):
        df = pd.DataFrame(self.lines, columns=["entry_id", "date", "account", "debit", "credit", "kind", "narration"])
        return df if kinds is None else df[df.kind.isin(kinds)]

    def balances(self, kinds=None):
        df = self.frame(kinds)
        b = (df.groupby("account").debit.sum() - df.groupby("account").credit.sum()).round(2)
        return b.reindex(list(self.chart)).fillna(0.0)

    def balance(self, account, kinds=None):
        return float(self.balances(kinds).get(account, 0.0))

    def ledger(self, account, kinds=None):
        df = self.frame(kinds)
        df = df[df.account == account].sort_values(["date", "entry_id"]).copy()
        df["balance"] = (df.debit - df.credit).cumsum().round(2)
        return df

    def trial_balance(self, kinds=None):
        b = self.balances(kinds)
        rows = [{"account": a, "group": self.chart[a], "debit": r2(v) if v > 0 else 0.0, "credit": r2(-v) if v < 0 else 0.0}
                for a, v in b.items() if abs(v) > 0.004]
        tb = pd.DataFrame(rows, columns=["account", "group", "debit", "credit"])
        return tb

    STAGES = {"unadjusted": ["opening", "journal", "import"],
              "adjusted": ["opening", "journal", "import", "adjustment"],
              "post_closing": ["opening", "journal", "import", "adjustment", "closing"]}

    def tb(self, stage):
        return self.trial_balance(self.STAGES[stage])

    # ---- starting from other stages -----------------------------------------------------------------------------
    @classmethod
    def from_journal(cls, name, entity, fy_start, fy_end, chart, journal, opening=None):
        """journal: DataFrame with entry_id, date, account, debit, credit (narration optional)."""
        b = cls(name, entity, fy_start, fy_end, chart)
        if opening:
            b.opening(opening)
        for eid, g in journal.groupby("entry_id", sort=False):
            b.post(g.date.iloc[0], list(zip(g.account, g.debit, g.credit)),
                   str(g.get("narration", pd.Series([""])).iloc[0]), "journal", entry_id=str(eid))
        return b

    @classmethod
    def from_trial_balance(cls, name, entity, fy_start, fy_end, chart, tb):
        """tb: DataFrame account, debit, credit (closing balances BEFORE adjustments). One import entry, no detail."""
        b = cls(name, entity, fy_start, fy_end, chart)
        b.post(b.fy_end, list(zip(tb.account, tb.debit, tb.credit)), "Trial balance imported", "import", "TB-IMPORT")
        return b

    @classmethod
    def from_ledgers(cls, name, entity, fy_start, fy_end, chart, ledgers):
        """ledgers: DataFrame account, closing balance (Dr +, Cr -). Same as a trial balance."""
        tb = pd.DataFrame({"account": ledgers.account, "debit": ledgers.balance.clip(lower=0), "credit": (-ledgers.balance).clip(lower=0)})
        return cls.from_trial_balance(name, entity, fy_start, fy_end, chart, tb)

    # ---- adjustments ------------------------------------------------------------------------------------------
    def apply(self, adj: Adjustment):
        adj.entry_id = self.post(self.fy_end, adj.lines, adj.title, kind="adjustment", entry_id=f"ADJ-{len(self.adjustments) + 1:02d}")
        self.adjustments.append(adj)
        return adj


# ---- adjustment calculators (pure functions; return Adjustment objects) ---------------------------------------------
def closing_stock(movements, books, nrv=None, method="weighted_average"):
    """AS 2: inventories at lower of cost and net realisable value. Cost by the periodic weighted-average formula.
    movements: DataFrame item, kind (opening/purchase/purchase_return/sale/sales_return/drawings), qty (positive), rate (cost
    for opening, purchase and purchase_return rows).
    nrv: {item: (damaged_qty, nrv_per_unit)}"""
    nrv = nrv or {}
    rows = []
    for item, g in movements.groupby("item"):
        q = lambda k: float(g[g.kind == k].qty.sum())
        v = lambda k: float((g[g.kind == k].qty * g[g.kind == k].rate).sum())
        cost_qty = q("opening") + q("purchase") - q("purchase_return")
        cost_val = v("opening") + v("purchase") - v("purchase_return")
        avg = cost_val / cost_qty if cost_qty else 0.0
        closing_qty = cost_qty - q("sale") + q("sales_return") - q("drawings")
        if closing_qty < -1e-9:
            raise ValueError(f"{item}: closing quantity negative ({closing_qty})")
        damaged, nrv_unit = nrv.get(item, (0, None))
        good = closing_qty - damaged
        value = good * avg + damaged * (min(avg, nrv_unit) if damaged else 0)
        rows.append({"item": item, "opening_qty": q("opening"), "purchased_qty": q("purchase"), "purchase_return_qty": q("purchase_return"),
                     "sold_qty": q("sale"), "sales_return_qty": q("sales_return"), "drawings_qty": q("drawings"),
                     "closing_qty": closing_qty, "avg_cost": r2(avg), "damaged_qty": damaged, "nrv_per_unit": nrv_unit,
                     "value": r2(value)})
    t = pd.DataFrame(rows)
    total = r2(t.value.sum())
    working = ["Weighted average cost per item = (opening value + purchases - purchase returns) / (same quantities)",
               "Closing quantity = opening + purchased - purchase returns - sold + sales returns - taken by owner",
               "Damaged units valued at the lower of cost and net realisable value (AS 2, para 5)",
               f"Closing stock = {inr(total)}"]
    return Adjustment("closing_stock", "Closing stock valued", "AS 2 Valuation of Inventories (lower of cost and NRV; weighted average cost)",
                      working, [("Closing Stock", total, 0), ("Closing Stock (Trading)", 0, total)], table=t)


def goods_drawn(item, qty, avg_cost):
    v = r2(qty * avg_cost)
    return Adjustment("goods_drawn", f"Goods taken by the owner for personal use ({qty:g} x {item})",
                      "Drawings in kind are recorded at cost; purchases reduced (ICAI Accounting, final accounts adjustments)",
                      [f"{qty:g} units x weighted average cost {inr(avg_cost)} = {inr(v)}"],
                      [("Drawings", v, 0), ("Purchases", 0, v)])


def depreciation(register, fy_start, fy_end, basis="days"):
    """register: DataFrame asset, account, date, cost, method (WDV/SLM), rate (e.g. 0.40). Time-proportionate by days,
    or by months (basis="months": a month counts if the asset was put to use by the 15th, as in ICAI illustrations).
    Returns an Adjustment whose table is the schedule: gross block, accumulated depreciation, net block."""
    fy_start, fy_end = d(fy_start), d(fy_end)
    rows, lines = [], []
    for _, a in register.iterrows():
        bought, cost, rate = d(a.date), float(a.cost), float(a.rate)
        acc, wdv, y0 = 0.0, cost, _fy_start_of(bought, fy_start)
        dep_now = 0.0
        while y0 <= fy_start:
            y1 = date(y0.year + 1, y0.month, y0.day) - timedelta(days=1)
            start = max(bought, y0)
            if basis == "months":
                first = start if start.day <= 15 else date(start.year + (start.month == 12), start.month % 12 + 1, 1)
                days, ydays = max(0, (y1.year - first.year) * 12 + y1.month - first.month + 1), 12
            else:
                days, ydays = (y1 - start).days + 1, (y1 - y0).days + 1
            base = wdv if a.method.upper() == "WDV" else cost
            dep = r2(base * rate * days / ydays)
            if y0 == fy_start:
                dep_now = dep
            else:
                acc += dep
                wdv = r2(wdv - dep)
            y0 = y1 + timedelta(days=1)
        added = bought >= fy_start
        rows.append({"asset": a.asset, "account": a.account, "date_put_to_use": bought.isoformat(), "method": a.method.upper(),
                     "rate": rate, "gross_opening": 0.0 if added else cost, "additions": cost if added else 0.0,
                     "acc_dep_opening": r2(acc), "opening_wdv": 0.0 if added else r2(cost - acc),
                     "dep_for_year": dep_now, "acc_dep_closing": r2(acc + dep_now), "closing_wdv": r2(cost - acc - dep_now)})
        lines.append((a.account, 0, dep_now))
    s = pd.DataFrame(rows)
    total = r2(s.dep_for_year.sum())
    lines = [("Depreciation", total, 0)] + _merge(lines)
    def period(x):
        if not x.additions:
            return ""
        if basis == "months":
            p = d(x.date_put_to_use)
            first = p if p.day <= 15 else date(p.year + (p.month == 12), p.month % 12 + 1, 1)
            return f" x {(fy_end.year - first.year) * 12 + fy_end.month - first.month + 1}/12 months"
        return f" for {(fy_end - d(x.date_put_to_use)).days + 1} days"
    working = [f"{x.asset}: {x.method} {x.rate:.0%} on {inr(x.opening_wdv or x.additions)}{period(x)} = {inr(x.dep_for_year)}"
               for x in s.itertuples()]
    return Adjustment("depreciation", "Depreciation for the year", "AS 10 Property, Plant and Equipment (time-proportionate; written down value)",
                      working + [f"Total depreciation = {inr(total)}"], lines, table=s)


def outstanding(expense, amount, liability, note=""):
    return Adjustment(f"outstanding_{expense}", f"Outstanding {expense.lower()}", "Accrual basis (AS 1 fundamental assumption; Companies Act s.128)",
                      [note or f"{expense} relating to this year but unpaid at year end = {inr(amount)}"],
                      [(expense, amount, 0), (liability, 0, amount)])


def reverse_opening_outstanding(expense, amount, liability, note=""):
    return Adjustment(f"opening_outstanding_{expense}", f"Last year's outstanding {expense.lower()} paid this year",
                      "Accrual basis: the payment settles last year's liability, it is not this year's expense",
                      [note or f"Paid this year but related to last year = {inr(amount)}"],
                      [(liability, amount, 0), (expense, 0, amount)])


def prepaid(expense, amount_paid, period_start, period_end, fy_end, asset="Prepaid Expenses"):
    ps, pe, fe = d(period_start), d(period_end), d(fy_end)
    total_m = _months(ps, pe)
    later_m = _months(fe + timedelta(days=1), pe) if pe > fe else 0
    amt = r2(amount_paid * later_m / total_m)
    return Adjustment(f"prepaid_{expense}", f"Prepaid {expense.lower()}", "Accrual basis: expense of the next year carried forward as an asset",
                      [f"{inr(amount_paid)} covers {ps:%d %b %Y} - {pe:%d %b %Y} ({total_m} months); {later_m} months fall after {fe:%d %b %Y}",
                       f"Prepaid = {inr(amount_paid)} x {later_m}/{total_m} = {inr(amt)}"],
                      [(asset, amt, 0), (expense, 0, amt)])


def accrued_income(income, amount, asset="Accrued Income", note=""):
    return Adjustment(f"accrued_{income}", f"Accrued {income.lower()}", "Accrual basis: income earned but not received",
                      [note or f"Earned this year, not yet received = {inr(amount)}"], [(asset, amount, 0), (income, 0, amount)])


def income_in_advance(income, amount, liability="Income Received in Advance", note=""):
    return Adjustment(f"advance_{income}", f"{income} received in advance", "Accrual basis: income of the next year is a liability",
                      [note or f"Received this year for next year = {inr(amount)}"], [(income, amount, 0), (liability, 0, amount)])


def bad_debts(debtor, amount, note=""):
    return Adjustment(f"bad_debts_{debtor}", f"Bad debt written off ({debtor})", "Prudence: irrecoverable amounts written off",
                      [note or f"{debtor}: {inr(amount)} irrecoverable"], [("Bad Debts", amount, 0), (debtor, 0, amount)])


def provision_doubtful(books, rate, existing=0.0):
    deb = books.balances(Books.STAGES["adjusted"])
    debtors = sum(v for a, v in deb.items() if books.chart[a] == "Trade Receivables" and v > 0 and a != "Provision for Doubtful Debts")
    new = r2(debtors * rate)
    charge = r2(new - existing)
    return Adjustment("provision_doubtful", f"Provision for doubtful debts @ {rate:.0%}", "Prudence (AS 1): expected losses provided for",
                      [f"Debtors after bad debts = {inr(debtors)}", f"Required provision = {inr(debtors)} x {rate:.0%} = {inr(new)}",
                       f"Existing provision = {inr(existing)}; charge to P&L = {inr(charge)}"],
                      [("Provision for Doubtful Debts (P&L)", charge, 0), ("Provision for Doubtful Debts", 0, charge)])


def gst_setoff(books, opening_payable=0.0):
    """Set off input tax credit against output tax in the order of CGST Act s.49 / 49A / 49B, then the electronic cash ledger.
    Remaining output tax -> GST Payable; unused credit -> GST Input Credit c/f."""
    b = books.balances(Books.STAGES["adjusted"])
    out = {h: r2(-b.get(f"Output {h}", 0.0)) for h in ("IGST", "CGST", "SGST")}
    inp = {h: r2(b.get(f"Input {h}", 0.0)) for h in ("IGST", "CGST", "SGST")}
    cash = r2(b.get("GST Cash Ledger", 0.0))
    lines, work = [], []
    order = {"IGST": ["IGST", "CGST", "SGST"], "CGST": ["CGST", "IGST"], "SGST": ["SGST", "IGST"]}
    for credit in ("IGST", "CGST", "SGST"):
        for liab in order[credit]:
            use = r2(min(inp[credit], out[liab]))
            if use > 0:
                lines += [(f"Output {liab}", use, 0), (f"Input {credit}", 0, use)]
                inp[credit], out[liab] = r2(inp[credit] - use), r2(out[liab] - use)
                work.append(f"Input {credit} used against output {liab}: {inr(use)}")
    pay = r2(opening_payable)
    if pay > 0 and cash > 0:
        use = r2(min(pay, cash))
        lines += [("GST Payable", use, 0), ("GST Cash Ledger", 0, use)]
        cash, pay = r2(cash - use), r2(pay - use)
        work.append(f"Cash ledger first settles last year's GST payable: {inr(use)}")
    for liab in ("IGST", "CGST", "SGST"):
        use = r2(min(cash, out[liab]))
        if use > 0:
            lines += [(f"Output {liab}", use, 0), ("GST Cash Ledger", 0, use)]
            cash, out[liab] = r2(cash - use), r2(out[liab] - use)
            work.append(f"Cash ledger paid output {liab}: {inr(use)}")
    remaining = r2(sum(out.values()))
    if remaining > 0:
        lines += [(f"Output {h}", out[h], 0) for h in out if out[h] > 0] + [("GST Payable", 0, remaining)]
        work.append(f"Output tax still payable for the year (paid next month) = {inr(remaining)}")
    left = r2(sum(inp.values()) + cash)
    if left > 0:
        lines += [(f"Input {h}", 0, inp[h]) for h in inp if inp[h] > 0] + ([("GST Cash Ledger", 0, cash)] if cash > 0 else []) + [("GST Input Credit c/f", left, 0)]
        work.append(f"Unused credit carried forward = {inr(left)}")
    return Adjustment("gst_setoff", "GST input credit set off against output tax", "CGST Act 2017 s.49, 49A, 49B (order of utilisation)",
                      work, _merge(lines))


# ---- closing entries --------------------------------------------------------------------------------------------------
def close_books(books):
    """Transfer trading items to the Trading A/c, P&L items to the P&L A/c, profit and drawings to capital."""
    b = books.balances(Books.STAGES["adjusted"])
    trade = {a: v for a, v in b.items() if books.side(a) == "trading" and abs(v) > 0.004}
    pl = {a: v for a, v in b.items() if books.side(a) == "pl" and abs(v) > 0.004}
    # each nominal account is closed by posting its balance to the opposite side
    books.post(books.fy_end, [(a, -v if v < 0 else 0, v if v > 0 else 0) for a, v in trade.items()]
               + [("Trading Account", r2(sum(trade.values())), 0) if sum(trade.values()) > 0 else ("Trading Account", 0, r2(-sum(trade.values())))],
               "Trading items closed to Trading A/c", "closing", "CLS-1")
    gp = r2(-books.balance("Trading Account"))        # credit balance = gross profit
    books.post(books.fy_end, [("Trading Account", gp, 0), ("Profit and Loss Account", 0, gp)] if gp >= 0
               else [("Profit and Loss Account", -gp, 0), ("Trading Account", 0, -gp)], "Gross profit to P&L A/c", "closing", "CLS-2")
    books.post(books.fy_end, [(a, -v if v < 0 else 0, v if v > 0 else 0) for a, v in pl.items()]
               + [("Profit and Loss Account", r2(sum(pl.values())), 0) if sum(pl.values()) > 0 else ("Profit and Loss Account", 0, r2(-sum(pl.values())))],
               "P&L items closed to P&L A/c", "closing", "CLS-3")
    npf = r2(-books.balance("Profit and Loss Account"))
    books.post(books.fy_end, [("Profit and Loss Account", npf, 0), ("Capital", 0, npf)] if npf >= 0
               else [("Capital", -npf, 0), ("Profit and Loss Account", 0, -npf)], "Net profit to capital", "closing", "CLS-4")
    dr = books.balance("Drawings")
    if abs(dr) > 0.004:
        books.post(books.fy_end, [("Capital", dr, 0), ("Drawings", 0, dr)], "Drawings to capital", "closing", "CLS-5")
    return gp, npf


# ---- statements -------------------------------------------------------------------------------------------------------
def _bal(books, stage="adjusted"):
    return books.balances(Books.STAGES[stage])


def trading_pl(books):
    """Horizontal Trading and P&L A/c (ICAI format for sole proprietors). Returns dict with both sides and profits."""
    b = _bal(books)
    acc = lambda grp: {a: v for a, v in b.items() if books.chart[a] == grp and abs(v) > 0.004}
    sales = -b.get("Sales", 0) ; s_ret = b.get("Sales Returns", 0)
    purch = b.get("Purchases", 0); p_ret = -b.get("Purchase Returns", 0)
    op_stock, cl_stock = b.get("Opening Stock", 0), -b.get("Closing Stock (Trading)", 0)
    known = {"Sales", "Sales Returns", "Purchases", "Purchase Returns", "Opening Stock", "Closing Stock (Trading)"}
    other = {a: v for a, v in b.items() if books.side(a) == "trading" and a not in known and abs(v) > 0.004}
    tr_dr = [("To Opening Stock", op_stock), ("To Purchases", purch), ("   Less: Purchase Returns", -p_ret)] + [(f"To {a}", v) for a, v in other.items() if v > 0]
    tr_cr = [("By Sales", sales), ("   Less: Sales Returns", -s_ret), ("By Closing Stock", cl_stock)] + [(f"By {a}", -v) for a, v in other.items() if v < 0]
    gp = r2(sum(v for _, v in tr_cr) - sum(v for _, v in tr_dr))
    tr_dr.append(("To Gross Profit c/d", gp)) if gp >= 0 else tr_cr.append(("By Gross Loss c/d", -gp))
    pl_dr, pl_cr = [], [("By Gross Profit b/d", gp)] if gp >= 0 else []
    if gp < 0:
        pl_dr.append(("To Gross Loss b/d", -gp))
    for a, v in b.items():
        if books.side(a) != "pl" or abs(v) < 0.005:
            continue
        (pl_dr if v > 0 else pl_cr).append((("To " if v > 0 else "By ") + a, abs(v)))
    npf = r2(sum(v for _, v in pl_cr) - sum(v for _, v in pl_dr))
    pl_dr.append(("To Net Profit (to Capital A/c)", npf)) if npf >= 0 else pl_cr.append(("By Net Loss (to Capital A/c)", -npf))
    return {"trading_dr": tr_dr, "trading_cr": tr_cr, "pl_dr": pl_dr, "pl_cr": pl_cr, "gross_profit": gp, "net_profit": npf,
            "net_sales": r2(sales - s_ret)}


def balance_sheet_proprietor(books, net_profit):
    b = _bal(books)
    liab, assets = [], []
    cap_open = -books.balance("Capital", ["opening"])
    cap_add = -b.get("Capital", 0) - cap_open
    draw = b.get("Drawings", 0)
    cap_close = r2(cap_open + cap_add + net_profit - draw)
    liab.append(("Capital", None, [("Opening balance", cap_open), ("Add: Fresh capital introduced", cap_add),
                                   ("Add: Net profit", net_profit), ("Less: Drawings", -draw)], cap_close))
    def grp(g, sign):
        return [(a, r2(sign * v)) for a, v in b.items() if books.chart[a] == g and abs(v) > 0.004]
    for g, title in (("Long-term Borrowings", "Loans"), ("Short-term Borrowings", "Short-term loans"),
                     ("Trade Payables", "Sundry Creditors"), ("Other Current Liabilities", "Outstanding liabilities & GST"),
                     ("Short-term Provisions", "Provisions")):
        items = [(a, v) for a, v in grp(g, -1) if v > 0]
        if items:
            liab.append((title, None, items, r2(sum(v for _, v in items))))
    sched = books.meta.get("dep_schedule")
    if sched is not None and len(sched):
        items = []
        for acc_name, g in sched.groupby("account"):
            items.append((acc_name, r2(g.closing_wdv.sum())))
        assets.append(("Fixed Assets (at written down value)", None, items, r2(sum(v for _, v in items))))
    else:
        items = grp("Property, Plant and Equipment", 1)
        if items:
            assets.append(("Fixed Assets", None, items, r2(sum(v for _, v in items))))
    if b.get("Closing Stock", 0):
        assets.append(("Closing Stock", None, [], r2(b["Closing Stock"])))
    debt = [(a, v) for a, v in grp("Trade Receivables", 1) if v > 0]
    prov = -b.get("Provision for Doubtful Debts", 0)
    if debt:
        tot = r2(sum(v for _, v in debt))
        assets.append(("Sundry Debtors", None, debt + ([("Less: Provision for doubtful debts", -prov)] if prov else []), r2(tot - prov)))
    for g, title in (("Short-term Loans and Advances", "Loans & advances"), ("Other Current Assets", "Prepaid & other current assets")):
        items = [(a, v) for a, v in grp(g, 1) if v > 0]
        if items:
            assets.append((title, None, items, r2(sum(v for _, v in items))))
    cash = grp("Cash and Cash Equivalents", 1)
    if cash:
        assets.append(("Cash and Bank", None, cash, r2(sum(v for _, v in cash))))
    return {"liabilities": liab, "assets": assets, "total_liabilities": r2(sum(x[3] for x in liab)),
            "total_assets": r2(sum(x[3] for x in assets)), "capital_closing": cap_close}


def schedule_iii(books, net_profit):
    """Schedule III Division I (vertical) Balance Sheet and Statement of Profit and Loss, with note numbers.
    Owner's capital shown in place of shareholders' funds for a non-corporate entity (ICAI guidance)."""
    b = _bal(books)
    g = lambda grp, sign=1: r2(sum(sign * v for a, v in b.items() if books.chart[a] == grp))
    cur_mat = float(books.meta.get("current_maturities", 0.0))
    cap_open = -books.balance("Capital", ["opening"])
    capital = r2(-b.get("Capital", 0) + net_profit - b.get("Drawings", 0))
    ltb = g("Long-term Borrowings", -1)
    bs = [("I. EQUITY AND LIABILITIES", None, None),
          ("(1) Owner's funds", None, None), ("    Owner's capital account", 1, capital),
          ("(2) Non-current liabilities", None, None), ("    Long-term borrowings", 2, r2(ltb - cur_mat)),
          ("(3) Current liabilities", None, None), ("    Short-term borrowings (current maturities of long-term debt)", 2, r2(cur_mat + g("Short-term Borrowings", -1))),
          ("    Trade payables - total outstanding dues of micro and small enterprises", 3, 0.0),
          ("    Trade payables - total outstanding dues of others", 3, g("Trade Payables", -1)),
          ("    Other current liabilities", 4, g("Other Current Liabilities", -1)),
          ("    Short-term provisions", None, g("Short-term Provisions", -1))]
    tot_el = r2(sum(x[2] for x in bs if x[2] is not None))
    bs.append(("TOTAL", None, tot_el))
    ppe = g("Property, Plant and Equipment")
    trade_rec = g("Trade Receivables")
    assets = [("II. ASSETS", None, None), ("(1) Non-current assets", None, None), ("    Property, plant and equipment", 5, ppe),
              ("(2) Current assets", None, None), ("    Inventories", 6, g("Inventories")), ("    Trade receivables", 7, trade_rec),
              ("    Cash and cash equivalents", 8, g("Cash and Cash Equivalents")),
              ("    Short-term loans and advances", None, g("Short-term Loans and Advances")),
              ("    Other current assets", 9, g("Other Current Assets"))]
    tot_a = r2(sum(x[2] for x in assets if x[2] is not None))
    assets.append(("TOTAL", None, tot_a))
    rev = g("Revenue from Operations", -1)
    oth = g("Other Income", -1)
    pl = [("I. Revenue from operations", 10, rev), ("II. Other income", 11, oth), ("III. Total income (I + II)", None, r2(rev + oth)),
          ("IV. Expenses:", None, None),
          ("    Purchases of stock-in-trade", 12, g("Purchases of Stock-in-Trade")),
          ("    Changes in inventories of stock-in-trade", 13, g("Changes in Inventories")),
          ("    Employee benefits expense", 14, g("Employee Benefits Expense")),
          ("    Finance costs", 15, g("Finance Costs")),
          ("    Depreciation and amortisation expense", 5, g("Depreciation and Amortisation Expense")),
          ("    Other expenses", 16, g("Other Expenses"))]
    tot_exp = r2(sum(x[2] for x in pl[4:] if x[2] is not None))
    pl += [("    Total expenses", None, tot_exp), ("V. Profit before tax (III - IV)", None, r2(rev + oth - tot_exp)),
           ("VI. Tax expense (proprietor: taxed in owner's personal return)", None, 0.0),
           ("VII. Profit for the year", None, r2(rev + oth - tot_exp))]
    notes = {}
    for no, grp, sign in ((2, "Long-term Borrowings", -1), (3, "Trade Payables", -1), (4, "Other Current Liabilities", -1), (6, "Inventories", 1),
                          (7, "Trade Receivables", 1), (8, "Cash and Cash Equivalents", 1), (9, "Other Current Assets", 1),
                          (10, "Revenue from Operations", -1), (11, "Other Income", -1), (12, "Purchases of Stock-in-Trade", 1),
                          (13, "Changes in Inventories", 1), (14, "Employee Benefits Expense", 1), (15, "Finance Costs", 1), (16, "Other Expenses", 1)):
        notes[no] = [(a, r2(sign * v)) for a, v in b.items() if books.chart[a] == grp and abs(v) > 0.004]
    notes[1] = [("Opening balance", cap_open), ("Add: Fresh capital introduced", r2(-b.get("Capital", 0) - cap_open)),
                ("Add: Profit for the year", net_profit), ("Less: Drawings", -b.get("Drawings", 0))]
    if cur_mat:
        notes[2] = notes[2] + [("Less: Current maturities shown under short-term borrowings", -cur_mat)]
    return {"bs": bs + assets, "pl": pl, "notes": notes, "total_el": tot_el, "total_assets": tot_a, "profit": r2(rev + oth - tot_exp)}


# cash-flow classification of balance-sheet accounts (by group, with per-account overrides)
CF_GROUP = {"Property, Plant and Equipment": "investing", "Long-term Borrowings": "financing", "Short-term Borrowings": "financing",
            "Owner's Capital": "financing", "Cash and Cash Equivalents": "cash"}


def cash_flow(books, net_profit, interest_expense_accounts=("Interest on Loan",), interest_income_accounts=("Interest Income",),
              interest_payable_accounts=("Interest Accrued on Loan",), noncash_drawings=0.0):
    """AS 3, indirect method. Working-capital changes come from opening vs adjusted closing balances, so the statement
    must end at the balance-sheet cash: that is checked."""
    op = books.balances(["opening"])
    cl = _bal(books)
    dep = cl.get("Depreciation", 0.0)
    int_exp = r2(sum(cl.get(a, 0) for a in interest_expense_accounts))
    int_inc = r2(-sum(cl.get(a, 0) for a in interest_income_accounts))
    rows = [("A. Cash flow from operating activities", None), ("Net profit before tax", net_profit),
            ("Adjustments for:", None), ("  Depreciation", dep), ("  Interest expense (finance cost)", int_exp), ("  Interest income", -int_inc)]
    if noncash_drawings:
        rows.append(("  Goods withdrawn by owner (non-cash, already in profit)", -noncash_drawings))
    op_before = r2(net_profit + dep + int_exp - int_inc - noncash_drawings)
    rows.append(("Operating profit before working capital changes", op_before))
    wc = 0.0
    skip = set(interest_payable_accounts)
    for a in books.chart:
        grp = books.chart[a]
        if books.side(a) != "bs" or CF_GROUP.get(grp) or a in skip or grp == "Closing Accounts":
            continue
        ch = r2(cl.get(a, 0) - op.get(a, 0))           # increase in a debit balance uses cash
        if a == "Closing Stock":                         # stock at the start sits in "Opening Stock" (a trading account)
            ch = r2(cl.get(a, 0) - op.get("Opening Stock", 0))
            a = "inventories"
        if abs(ch) > 0.004:
            label = ("(Increase)/decrease in " if a == "inventories" or books.nature(a) == "asset" else "Increase/(decrease) in ") + a
            rows.append((f"  {label}", -ch))
            wc += -ch
    cfo = r2(op_before + wc)
    rows.append(("Net cash from operating activities (A)", cfo))
    ppe_buy = r2(sum(x.additions for x in books.meta["dep_schedule"].itertuples())) if books.meta.get("dep_schedule") is not None else 0.0
    cfi = r2(-ppe_buy + int_inc)
    rows += [("B. Cash flow from investing activities", None), ("  Purchase of property, plant and equipment", -ppe_buy),
             ("  Interest received", int_inc), ("Net cash used in investing activities (B)", cfi)]
    cap_in = r2(-(cl.get("Capital", 0) - op.get("Capital", 0)))
    draw_cash = r2(cl.get("Drawings", 0) - noncash_drawings)
    loan_ch = r2(-sum(cl.get(a, 0) - op.get(a, 0) for a in books.chart if books.chart[a] in ("Long-term Borrowings", "Short-term Borrowings")))
    int_paid = r2(int_exp - (-sum(cl.get(a, 0) - op.get(a, 0) for a in interest_payable_accounts if a in books.chart)))
    cff = r2(cap_in - draw_cash + loan_ch - int_paid)
    rows += [("C. Cash flow from financing activities", None), ("  Capital introduced", cap_in), ("  Drawings in cash", -draw_cash),
             ("  Net proceeds from / (repayment of) borrowings", loan_ch), ("  Interest paid", -int_paid),
             ("Net cash from financing activities (C)", cff)]
    net = r2(cfo + cfi + cff)
    cash_open = r2(sum(op.get(a, 0) for a in books.chart if books.chart[a] == "Cash and Cash Equivalents"))
    cash_close = r2(sum(cl.get(a, 0) for a in books.chart if books.chart[a] == "Cash and Cash Equivalents"))
    rows += [("Net increase / (decrease) in cash and cash equivalents (A + B + C)", net),
             ("Cash and cash equivalents at the beginning of the year", cash_open),
             ("Cash and cash equivalents at the end of the year", r2(cash_open + net))]
    return {"rows": rows, "net": net, "cash_open": cash_open, "cash_close_computed": r2(cash_open + net), "cash_close_books": cash_close}


# ---- checks -------------------------------------------------------------------------------------------------------------
def checks(books, tpl, bsp, s3, cf):
    out = []
    def add(name, ok, detail):
        out.append({"check": name, "pass": bool(ok), "detail": detail})
    for st in ("unadjusted", "adjusted", "post_closing"):
        t = books.tb(st)
        dr, cr = t.debit.sum(), t.credit.sum()
        add(f"{st.replace('_', '-')} trial balance agrees", abs(dr - cr) < TOL, f"Dr {inr(dr)} = Cr {inr(cr)}")
    add("Balance sheet balances (proprietor format)", abs(bsp["total_assets"] - bsp["total_liabilities"]) < TOL,
        f"Assets {inr(bsp['total_assets'])} vs Liabilities {inr(bsp['total_liabilities'])}")
    add("Balance sheet balances (Schedule III)", abs(s3["total_assets"] - s3["total_el"]) < TOL,
        f"Assets {inr(s3['total_assets'])} vs Equity & liabilities {inr(s3['total_el'])}")
    add("Profit is the same in both formats", abs(tpl["net_profit"] - s3["profit"]) < TOL, f"{inr(tpl['net_profit'])} vs {inr(s3['profit'])}")
    pc = books.tb("post_closing")
    nominal_left = pc[pc.account.map(lambda a: books.side(a) in ("trading", "pl", "closing"))]
    add("All nominal accounts closed", nominal_left.empty, f"{len(nominal_left)} income/expense accounts still open")
    cap = -books.balance("Capital", Books.STAGES["post_closing"])
    add("Closing capital = balance-sheet capital", abs(cap - bsp["capital_closing"]) < TOL, f"{inr(cap)} vs {inr(bsp['capital_closing'])}")
    add("Cash flow ends at balance-sheet cash", abs(cf["cash_close_computed"] - cf["cash_close_books"]) < TOL,
        f"{inr(cf['cash_close_computed'])} vs {inr(cf['cash_close_books'])}")
    neg = [a for a, v in books.balances(Books.STAGES["adjusted"]).items() if books.nature(a) == "asset"
           and books.chart[a] in ("Cash and Cash Equivalents", "Inventories") and v < -TOL]
    add("No negative cash, bank or stock", not neg, ", ".join(neg) or "none")
    return out


# ---- helpers ------------------------------------------------------------------------------------------------------------
def _merge(lines):
    m = {}
    for a, x, y in lines:
        dx, cx = m.get(a, (0.0, 0.0))
        m[a] = (dx + x, cx + y)
    out = []
    for a, (x, y) in m.items():
        net = r2(x - y)
        if abs(net) > 0.004:
            out.append((a, net if net > 0 else 0, -net if net < 0 else 0))
    return out


def _months(a, b):
    """whole months from date a to date b inclusive (a = 1st of a month, b = month end)."""
    return (b.year - a.year) * 12 + b.month - a.month + 1


def _fy_start_of(day, ref):
    y = day.year if (day.month, day.day) >= (ref.month, ref.day) else day.year - 1
    return date(y, ref.month, ref.day)


def inr(x):
    """Indian number format: 12,34,567.89"""
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return ""
    neg = x < 0
    s = f"{abs(x):.2f}"
    whole, frac = s.split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        whole = ",".join(parts + [tail])
    return ("-" if neg else "") + "₹" + whole + "." + frac


def month_end(y, m):
    return date(y, m, calendar.monthrange(y, m)[1])
