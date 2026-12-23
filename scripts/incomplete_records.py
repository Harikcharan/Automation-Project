"""Incomplete records (single entry) -> a trial balance the final-accounts engine can use.

The user gives two things instead of a trial balance:
  Balances     : Account | Opening | Closing          (cash, bank, debtors, creditors, stock, assets, loans)
  Cash summary : Item | Amount                         (receipts and payments in the year, in words)

The accountant's method, done by code (18 Dec, unseen CA Sep 2026 test, Monu Singh):
  1. Opening statement of affairs: capital = opening assets - opening liabilities (balancing figure).
  2. Cash account and Bank account: every item is read as Dr / Cr Cash or Bank; an item paid partly "through bank" and
     partly "in cash" is split by the balancing figure of each account.
  3. Total debtors account: credit sales = closing + received - opening.  Total creditors account: credit purchases = closing + paid - opening.
  4. Trial balance at the year end: real accounts at closing, stock at opening (closing stock is an adjustment), capital at opening.
Every balancing figure is shown in the 'Incomplete records' sheet so the user can check it. Anything the code cannot place is asked.
"""
import re

CASH = r"^cash( in hand| on hand)?$|^cash$|petty cash"
BANK = r"\bbank\b"
DEBTORS = r"debtors|receivables?|customers"
CREDITORS = r"creditors|payables?|suppliers"
STOCK = r"inventor|stock"
LIAB = r"creditors|payables?|loans? (taken|from)|borrow|outstanding|overdraft|due to"
BR = r"bills? receivable|\bB/?R\b"
BP = r"bills? payable|\bB/?P\b"
BRA, BPA = "Bills receivable", "Bills payable"          # internal names of the bill accounts in the flows
PAY = (r"\b(paid|payments?|pay|cash|cheques?|bank|by|through|deposit(ed)?|withdrawn|received|receipts?|purchased|bought|"
       r"collected|accepted|returned|discount|endorsed|dishonou?red|sales?|sold)\b")


def _n(v):
    try:
        return float(str(v).replace(",", "")) if v not in (None, "", "??", "?") else None
    except ValueError:
        return None


def _expense_name(item):
    m = re.match(r"^(.+?)\s+(purchased|bought)\b", item.strip(), re.I)      # 'Building purchased by cheque ...' -> Building
    if m:
        item = m.group(1)
    s = re.sub(r"\(.*?\)", " ", item)
    s = re.sub(r"\b(paid|payment (for|of)|payments? for)\b", " ", s, flags=re.I)
    s = re.sub(r"\b(in cash|by cheque|through bank|from bank|by bank|from the bank|in bank)\b", " ", s, flags=re.I)
    s = re.sub(r"\s+", " ", s).strip(" -:,")
    s = re.sub(r"^cash\s+", "", s, flags=re.I)
    s = re.sub(r"^(for|to)\s+", "", s, flags=re.I).strip(" -:,")
    return s[:1].upper() + s[1:] if s else "Expenses"


def read_item(item, wordy=False):
    """One cash-summary line -> (debit account, credit account, kind). Kinds: cash/bank flows, 'mixed', 'adjustment', 'skip'.
    wordy: the summary describes each line in words (paid / received / by cheque ...), so a bare name such as 'Legal expenses'
    with no payment word is an expense of the year that was not paid (an outstanding expense), not a cash payment."""
    t = item.lower()
    if re.search(r"depreciation", t):
        return None, None, "adjustment:depreciation"
    if re.search(r"(stock|goods) (taken|withdrawn|used).*(personal|private|own|domestic)", t):
        return None, None, "adjustment:goods_drawn"
    if re.search(r"personal (saving|account)|private (account|funds)|own (pocket|saving)", t) and not re.search(r"\bpersonal use\b", t):
        return None, None, "adjustment:capital_paid_asset"                 # bought for the business with the owner's own money
    if re.search(r"claim|dispute|\bsuit\b|litigation", t) and not re.search(r"received|receipt", t):
        return None, None, "adjustment:provision"                          # a liability that may arise: provide for it (AS 29)
    if re.search(r"outstanding|\bdue\b|unpaid|accrued", t) and not re.search(r"\b(paid|payment|received|receipt)\b", t):
        return None, None, "adjustment:accrual"                            # expense of the year not yet paid
    m = re.search(r"(.+?)\s+through bank and (.+?) in cash", t)
    if m:
        return m.group(1), m.group(2), "mixed"
    src = "Bank" if re.search(r"from bank|through bank|by cheque|bank account|from the bank", t) else "Cash"
    if re.search(r"(cash )?deposit(ed)? into bank|deposit(ed)? (in)?to (the )?bank|cash paid into bank|cash deposited", t) and not re.search(r"capital", t):
        return "Bank", "Cash", "contra"
    if re.search(r"withdrawn from bank for (office|business)|cash withdrawn", t) and not re.search(r"personal", t):
        return "Cash", "Bank", "contra"
    to = "Bank" if re.search(r"into bank|in bank|to bank", t) else "Cash"
    if re.search(r"capital", t) and re.search(r"additional|introduc|brought|payment into|paid in", t):
        return to, "Additional capital introduced", "flow"
    if re.search(r"(lic|insurance) policy|proprietor'?s? (own|personal|private)|owner'?s? own", t) and re.search(r"received|matured|receipt", t):
        return ("Bank" if re.search(r"cheque|bank", t) else to), "Additional capital introduced", "flow"   # owner's private money put into the business
    if re.search(r"(returned|returns?).*(customer|debtor)|sales returns?|returns? inward", t):
        return "Sales returns", "Debtors", "flow"
    if re.search(r"(returned|returns?).*(supplier|creditor)|purchase returns?|returns? outward", t):
        return "Creditors", "Purchase returns", "flow"
    if re.search(r"discount allowed", t):
        return "Discount allowed", "Debtors", "flow"
    if re.search(r"discount (received|from)", t):
        return "Creditors", "Discount received", "flow"
    if re.search(r"personal|private|drawings|domestic|household", t):
        return "Drawings", src, "flow"
    if re.search(r"(receipt|received|collect).*(debtors|customers)|(debtors|customers).*(paid|receipt)", t):
        return to, "Debtors", "flow"
    if re.search(r"cash sales", t):
        return to, "Cash sales", "flow"
    if re.search(r"(payment|paid).*(creditors|suppliers)|(creditors|suppliers).*paid", t):
        return "Creditors", src, "flow"
    if re.search(r"cash purchases", t):
        return "Cash purchases", src, "flow"
    if re.search(r"(sale|sold) of (old )?(furniture|machinery|asset)|received", t):
        return to, _expense_name(item), "flow"
    if wordy and not re.search(PAY, t):
        return None, None, "adjustment:unpaid"
    return _expense_name(item), src, "flow"


def bill_flows(name, amt, disc_set):
    """Bills receivable / payable and dishonoured cheques -> list of (dr, cr, amount, text, kind); None if not a bill line; [] to skip."""
    t = name.lower()
    src = "Bank" if re.search(r"cheque|bank", t) else "Cash"
    is_br = re.search(r"bills? receivable|\bb/?r\b|accepted by (customers|debtors)", t)
    is_bp = re.search(r"bills? payable|\bb/?p\b", t)
    if re.search(r"discount on bills", t):
        return [] if any(abs(amt - d) < 1 for d in disc_set) else [("Discount allowed", "Bank", amt, name, "flow")]
    if is_br and re.search(r"discount", t):
        m = re.search(r"discount\s*(?:of\s*)?([\d,]+)", t)
        d = _n(m.group(1)) if m else 0
        return [("Bank", BRA, round(amt - d, 2), name + " (bank)", "bill"), ("Discount allowed", BRA, d, name + " (discount)", "bill")] if d else \
               [("Bank", BRA, amt, name, "bill")]
    if is_br and re.search(r"accepted by (customers|debtors)|received|drawn|drew", t) and not re.search(r"\bhonou?red|matured|collected|realised", t):
        return [(BRA, "Debtors", amt, name, "bill")]
    if is_br and re.search(r"dishonou?r", t):
        return [("Debtors", BRA, amt, name, "bill")]
    if is_br and re.search(r"matured|collected|\bhonou?red|realised|met", t):
        return [(src if re.search(r"cash", t) else "Bank", BRA, amt, name, "bill")]
    if is_br and re.search(r"endorsed", t):
        return [("Creditors", BRA, amt, name, "bill")]
    if is_bp and re.search(r"accepted|issued|given", t):
        return [("Creditors", BPA, amt, name, "bill")]
    if is_bp and re.search(r"paid|met|\bhonou?red|matured", t):
        return [(BPA, src, amt, name, "bill")]
    if re.search(r"cheques?.*dishonou?r", t):        # deposited (shown in the bank) and returned: both sides, debtor revived
        return [("Bank", "Debtors", amt, name + " (deposited)", "dishonour"), ("Debtors", "Bank", amt, name + " (returned)", "dishonour")]
    return None


def convert(balances, items, adjustments=None):
    """balances: [{account, opening, closing}], items: [{item, amount}] -> dict(trial_balance, adjustments, notes, questions, workings)."""
    adjustments = list(adjustments or [])
    notes, questions, work = [], [], []
    bal = [{"account": str(b["account"]).strip(), "opening": _n(b.get("opening")), "closing": _n(b.get("closing"))} for b in balances]
    find = lambda pat, excl=None: next((b for b in bal if re.search(pat, b["account"], re.I) and not (excl and re.search(excl, b["account"], re.I))), None)
    cash, bank, deb, cred = find(CASH), find(BANK), find(DEBTORS, BR), find(CREDITORS, BP)
    br, bp = find(BR), find(BP)
    stock = find(STOCK)
    is_liab = lambda b: bool(re.search(LIAB, b["account"], re.I))

    # 1. opening statement of affairs
    assets = [(b["account"], b["opening"] or 0) for b in bal if not is_liab(b)]
    liabs = [(b["account"], b["opening"] or 0) for b in bal if is_liab(b)]
    capital = round(sum(v for _, v in assets) - sum(v for _, v in liabs), 2)
    work.append(("Opening statement of affairs", [("Assets: " + a, v) for a, v in assets] + [("Less liabilities: " + a, -v) for a, v in liabs],
                 ("Opening capital (balancing figure)", capital)))
    notes.append(f"Incomplete records: opening capital {capital:,.2f} = opening assets {sum(v for _, v in assets):,.2f} - liabilities {sum(v for _, v in liabs):,.2f} (statement of affairs).")

    # 2. cash and bank accounts
    flows, mixed, done_adj = [], [], set()
    have = lambda typ, txt=None: any(a.get("type") == typ and (txt is None or txt.lower()[:30] in str(a.get("text", "")).lower()) for a in adjustments)
    names = [str(it.get("item", "")).strip() for it in items]
    wordy = bool(names) and sum(bool(re.search(PAY, n.lower())) for n in names) * 2 >= len(names)
    disc_set = [_n(m.group(1)) for n in names if re.search(BR, n, re.I) and re.search("discount", n, re.I)
                for m in [re.search(r"discount\s*(?:of\s*)?([\d,]+)", n.lower())] if m]
    for it in items:
        amt, name = _n(it.get("amount")), str(it.get("item", "")).strip()
        bf = bill_flows(name, amt, disc_set) if amt is not None else None
        if bf is not None:
            flows += bf
            continue
        dr, cr, kind = read_item(name, wordy)
        if kind.startswith("adjustment"):
            what = kind.split(":")[1]
            if what == "goods_drawn" and amt and not have("goods_drawn"):
                adjustments.append({"type": "goods_drawn", "amount": amt, "text": name})
            elif what == "capital_paid_asset" and amt and not any(name.lower()[:30] in str(a.get("text", "")).lower() for a in adjustments):
                asset = next((b["account"] for b in bal if b["account"].lower() in name.lower()), None)
                if asset:
                    adjustments.append({"type": "entry", "account": asset, "amount": amt, "other_account": "Capital", "text": name})
                else:
                    questions.append(f"'{name}' ({amt:,.2f}): which asset was bought with the owner's own money? It is added to that asset and to capital.")
            elif what in ("accrual", "unpaid") and amt:
                acct = re.sub(r"\b(due|unpaid|outstanding|accrued|not paid)\b", " ", _expense_name(name), flags=re.I)
                acct = re.sub(r"\s+", " ", acct).strip(" -:,") or "Expenses"
                acct = acct[:1].upper() + acct[1:]
                given = [a for a in adjustments if a.get("type") == "outstanding_expense"]
                if not any(abs((_n(a.get("amount")) or 0) - amt) <= 1 or (a.get("account") and str(a["account"]).lower() in name.lower()) for a in given):
                    adjustments.append({"type": "outstanding_expense", "account": acct, "amount": amt, "text": name})
                    if what == "unpaid":
                        questions.append(f"'{name}' {amt:,.2f} has no payment word, so I took it as an expense of the year still unpaid "
                                         "(outstanding). If it was paid in cash or by bank, say so.")
            elif what == "provision" and amt:
                if not any(a.get("type") == "provision" for a in adjustments):
                    adjustments.append({"type": "provision", "account": "Provision for claims", "amount": amt, "text": name})
                    questions.append(f"'{name}' {amt:,.2f}: I made a provision for it (loss expected). If the business is likely to win, remove it.")
            elif what == "depreciation" and not have("depreciation"):
                questions.append(f"'{name}': what rate and method? Add a 'depreciation' row in the Adjustments sheet (Account, Rate %, months if bought in the year).")
            done_adj.add(name)
            continue
        if amt is None:
            questions.append(f"'{name}' has no amount: what is it?")
            continue
        (mixed if kind == "mixed" else flows).append((dr, cr, amt, name, kind))
        if kind == "contra":                        # 'deposited after shop expenses 600 p.m., salary 9,200 p.m. paid in cash'
            for m in re.finditer(r"([a-z ]+?)\s+([\d,]+)\s*p\.?\s*m\.?", name.lower()):
                what = re.sub(r"^(after|less|net of|and)\s+", "", m.group(1).strip()).strip()
                if not what or not _n(m.group(2)):
                    continue
                acct = "Drawings" if re.search(r"personal|private|drawings|domestic|household", what) else what[:1].upper() + what[1:]
                flows.append((acct, "Cash", round(_n(m.group(2)) * 12, 2), f"{acct} {_n(m.group(2)):,.0f} p.m. x 12", "flow"))

    def side(acct, who):                          # net effect on Cash or Bank from the known flows
        return sum(a for dr, cr, a, _, _ in flows if dr == who) - sum(a for dr, cr, a, _, _ in flows if cr == who)

    split = {}
    for dr_part, cr_part, total, name, _ in mixed:
        need_cash = (cash["opening"] or 0) + side(None, "Cash") - (cash["closing"] or 0) if cash and cash["closing"] is not None else None
        need_bank = (bank["opening"] or 0) + side(None, "Bank") - (bank["closing"] or 0) if bank and bank["closing"] is not None else None
        if need_cash is None and need_bank is None:
            questions.append(f"'{name}' {total:,.2f}: how much was paid by bank and how much in cash?")
            continue
        b_amt = round(need_bank if need_bank is not None else total - need_cash, 2)
        c_amt = round(total - b_amt, 2)
        if need_cash is not None and need_bank is not None and abs(need_cash + need_bank - total) > 1:
            questions.append(f"Are you sure about '{name}' {total:,.2f}? The cash account needs {need_cash:,.2f} and the bank account {need_bank:,.2f} "
                             f"to balance - together {need_cash + need_bank:,.2f}. Please check the cash and bank balances.")
        bank_acc = "Creditors" if re.search(r"creditor|supplier", dr_part) else _expense_name(dr_part)
        cash_acc = _expense_name(cr_part) if not re.search(r"creditor|supplier", cr_part) else "Creditors"
        flows += [(bank_acc, "Bank", b_amt, name + " (bank part)", "flow"), (cash_acc, "Cash", c_amt, name + " (cash part)", "flow")]
        split[name] = (b_amt, c_amt)
        notes.append(f"'{name}' {total:,.2f} split by the balancing figures: bank {b_amt:,.2f} (to {bank_acc}), cash {c_amt:,.2f} ({cash_acc}).")

    # bills receivable / payable accounts: the missing figure is the balancing figure
    for who, acc, title in ((BRA, br, "Bills receivable account"), (BPA, bp, "Bills payable account")):
        dr_sum = sum(a for d, c, a, _, _ in flows if d == who)
        cr_sum = sum(a for d, c, a, _, _ in flows if c == who)
        if not (dr_sum or cr_sum):
            continue
        if not acc:
            questions.append(f"The cash summary has {who.lower()} but the Balances sheet has no '{who}' row: I took opening and closing as 0.")
            acc = {"opening": 0, "closing": 0}
        o, c = acc["opening"] or 0, acc["closing"] or 0
        if who == BRA:
            gap = round(o + dr_sum - cr_sum - c, 2)
            if gap > 1:
                flows.append(("Debtors", BRA, gap, "Bills receivable dishonoured (balancing figure)", "bill"))
            label = "Dishonoured (balancing figure)"
            rows = [("Opening", o), ("Bills received", dr_sum), ("Less bills discounted / collected / endorsed", -cr_sum), ("Less closing", -c)]
        else:
            gap = round(o + cr_sum - dr_sum - c, 2)
            if gap > 1:
                flows.append((BPA, "Bank", gap, "Bills payable paid (balancing figure)", "bill"))
            label = "Paid (balancing figure)"
            rows = [("Opening", o), ("Bills accepted", cr_sum), ("Less bills paid", -dr_sum), ("Less closing", -c)]
        if gap < -1:
            questions.append(f"The {who.lower()} account does not balance ({gap:,.2f}): please check its opening and closing balances.")
        if abs(gap) > 1:
            notes.append(f"{title}: {label.lower()} {gap:,.2f}.")
        work.append((title, rows, (label, gap)))

    # receipts / payments missing from the summary: the usual balancing figures
    if cash and cash["closing"] is not None and deb:
        gap = round(cash["closing"] - ((cash["opening"] or 0) + side(None, "Cash")), 2)
        known = any(c == "Debtors" and d in ("Cash", "Bank") and k == "flow" for d, c, _, _, k in flows)
        if gap > 1 and not known:
            flows.append(("Cash", "Debtors", gap, "Cash received from debtors (balancing figure)", "flow"))
            notes.append(f"Cash received from debtors {gap:,.2f} is the balancing figure of the cash account (not given in the summary).")
    if bank and bank["closing"] is not None:
        gap = round((bank["opening"] or 0) + side(None, "Bank") - bank["closing"], 2)
        hint = next((f for f in flows if f[1] == "Bank" and re.search(r"not recorded|unrecorded|not maintained", f[3], re.I)), None)
        if gap > 1 and hint:
            flows.append((hint[0], "Bank", gap, f"{hint[0]}: payment not recorded (balancing figure)", "flow"))
            questions.append(f"The bank account needs a further payment of {gap:,.2f}. The summary says '{hint[3]}', so I added it to {hint[0]}. Is that right?")

    for who, acc in (("Cash", cash), ("Bank", bank)):
        if not acc:
            continue
        rows = [(f"To {name}", a) for dr, cr, a, name, _ in flows if dr == who]
        rows += [(f"By {name}", -a) for dr, cr, a, name, _ in flows if cr == who]
        end = round((acc["opening"] or 0) + side(None, who), 2)
        work.append((f"{who} account", [("Opening balance", acc["opening"] or 0)] + rows, ("Closing balance (worked out)", end)))
        if acc["closing"] is not None and abs(end - acc["closing"]) > 1:
            questions.append(f"The {who.lower()} account ends at {end:,.2f} but the closing {who.lower()} given is {acc['closing']:,.2f} "
                             f"(difference {end - acc['closing']:,.2f}). Is a receipt or payment missing? I have put the difference in Suspense.")
            flows.append(("Suspense", who, round(end - acc["closing"], 2), "unexplained difference", "flow"))
        acc["closing"] = acc["closing"] if acc["closing"] is not None else end

    # 3. debtors and creditors -> credit sales and credit purchases
    tb = {}

    def post(a, amount):
        tb[a] = round(tb.get(a, 0) + amount, 2)

    got = sum(a for dr, cr, a, _, _ in flows if cr == "Debtors")          # received, returns, discount, bills accepted
    deb_dr = sum(a for dr, cr, a, _, _ in flows if dr == "Debtors")       # dishonoured cheques / bills
    paid = sum(a for dr, cr, a, _, _ in flows if dr == "Creditors")       # paid, returns, discount, bills given
    cred_cr = sum(a for dr, cr, a, _, _ in flows if cr == "Creditors")
    if deb and deb["closing"] is not None:
        sales = round(deb["closing"] + got - (deb["opening"] or 0) - deb_dr, 2)
        post("Credit sales", -sales)
        rows = [("Closing debtors", deb["closing"]), ("Add received / returns / discount / bills from debtors", got), ("Less opening debtors", -(deb["opening"] or 0))]
        work.append(("Total debtors account", rows + ([("Less cheques / bills dishonoured", -deb_dr)] if deb_dr else []), ("Credit sales (balancing figure)", sales)))
        notes.append(f"Credit sales {sales:,.2f} = closing debtors {deb['closing']:,.2f} + credits {got:,.2f} - opening {deb['opening'] or 0:,.2f}"
                     + (f" - dishonoured {deb_dr:,.2f}." if deb_dr else "."))
    if cred and cred["closing"] is not None:
        purch = round(cred["closing"] + paid - (cred["opening"] or 0) - cred_cr, 2)
        post("Credit purchases", purch)
        rows = [("Paid / returns / discount / bills to creditors", paid), ("Closing creditors", cred["closing"]), ("Less opening creditors", -(cred["opening"] or 0))]
        work.append(("Total creditors account", rows + ([("Less other credits", -cred_cr)] if cred_cr else []), ("Credit purchases (balancing figure)", purch)))
        notes.append(f"Credit purchases {purch:,.2f} = closing creditors {cred['closing']:,.2f} + debits {paid:,.2f} - opening {cred['opening'] or 0:,.2f}"
                     + (f" - other credits {cred_cr:,.2f}." if cred_cr else "."))

    # 4. trial balance at the year end
    post("Capital", -capital)
    for b in bal:
        if b is stock:
            post("Opening inventory", b["opening"] or 0)
            if b["closing"] is not None and not have("closing_stock"):
                adjustments.append({"type": "closing_stock", "amount": b["closing"], "text": f"{b['account']} at the year end: {b['closing']:,.2f}"})
        elif any(b is x for x in (cash, bank, deb, cred, br, bp)):
            v = b["closing"] if b["closing"] is not None else 0
            post(b["account"], -v if is_liab(b) else v)
        else:                                       # other assets / loans: opening value (changes come from the adjustments)
            post(b["account"], -(b["opening"] or 0) if is_liab(b) else (b["opening"] or 0))
            if b["closing"] is not None and b["opening"] is not None and abs(b["closing"] - b["opening"]) > 1:
                questions.append(f"{b['account']} went from {b['opening']:,.2f} to {b['closing']:,.2f}: was something bought, sold or written off? "
                                 "Add it to the Adjustments sheet, or the difference is treated as depreciation.")
    for dr, cr, a, name, _ in flows:
        for acct, sign in ((dr, 1), (cr, -1)):
            if acct in ("Cash", "Bank", "Debtors", "Creditors", BRA, BPA):
                continue                            # already at closing balance
            post(acct, sign * a)
    fixed = {"Credit sales": "Sales", "Cash sales": "Sales", "Credit purchases": "Purchases", "Cash purchases": "Purchases",
             "Opening inventory": "Opening stock", "Additional capital introduced": "Capital", "Capital": "Capital", "Drawings": "Drawings",
             "Sales returns": "Sales returns", "Purchase returns": "Purchase returns"}
    rows = [{"account": a, "debit": v if v > 0 else 0, "credit": -v if v < 0 else 0, "group": fixed.get(a, "")} for a, v in tb.items() if abs(v) > 0.004]
    diff = round(sum(r["debit"] - r["credit"] for r in rows), 2)
    if abs(diff) > 1:
        questions.append(f"The trial balance built from the incomplete records does not agree by {diff:,.2f}. Please check the balances and the cash summary.")
    notes.append("No trial balance was given: it was built from the opening and closing balances and the cash summary (single-entry / incomplete records). "
                 "See the 'Incomplete records' sheet for every balancing figure.")
    return {"trial_balance": rows, "adjustments": adjustments, "notes": notes, "questions": questions, "workings": work, "split": split}


def add_sheet(wb, work):
    """The workings, each with a live total (balancing figure = opening + rows)."""
    from openpyxl.styles import Font
    ws = wb.create_sheet("Incomplete records", 1)
    ws.append(["How the trial balance was built from incomplete records (single entry)"])
    ws["A1"].font = Font(bold=True, size=12)
    ws.append(["Each block ends with the balancing figure the accountant would find; the total is a live formula."])
    for title, rows, (label, value) in work:
        ws.append([])
        ws.append([title])
        ws[f"A{ws.max_row}"].font = Font(bold=True)
        first = ws.max_row + 1
        for a, v in rows:
            ws.append([f"  {a}", round(v, 2)])
        last = ws.max_row
        ws.append([label, f"=ROUND(SUM(B{first}:B{last}),2)" if rows else value])
        ws[f"A{ws.max_row}"].font = Font(bold=True)
        r = ws.max_row                                  # the label row; the Python figure goes in the next row
        ws.append(["  (worked out in Python)", round(value, 2), f'=IF(ABS(B{r}-B{r + 1})<1,"OK","CHECK")'])
    ws.column_dimensions["A"].width, ws.column_dimensions["B"].width = 70, 16
    return ws
