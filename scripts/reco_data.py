"""
reco_data.py - test data for the reconciliation agents, with problems planted on purpose (and an answer key).

Base: the real FY 2025-26 books of Sri Lakshmi Electricals (S2 answer key). Three "other side" documents are made from the
truth, then problems are planted on our side or their side - the kinds found in the 60-problem research catalogue:

  party  our ledger of each supplier/customer   vs  the statement THEY send (their books)          25 parties
  gst    our purchase register                   vs  GSTR-2B (what suppliers filed on the GST portal)
  bank   our cash book (bank column)             vs  the bank statement

Some problems are linked like in real life (a payment typed wrong in our books appears in the bank AND the party reco).
Output: data/synthetic/sri_lakshmi_electricals/reco/ (CSV/JSON files + answer_key.json + README.txt)

    .venv-rag/Scripts/python scripts/reco_data.py
"""
import copy
import csv
import json
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
S2 = PROJECT / "data" / "synthetic" / "sri_lakshmi_electricals" / "s2"
OUT = PROJECT / "data" / "synthetic" / "sri_lakshmi_electricals" / "reco"
BANK = "HDFC Bank Current A/c"
ME, ME_GSTIN = "Sri Lakshmi Electricals", "29FTRPR1424S2ZH"
CUTOFF = "2026-03-31"
D = lambda x: Decimal(str(x)).quantize(Decimal("0.01"), ROUND_HALF_UP)
PARTY_GROUPS = ("Trade Payables", "Trade Receivables")


def load(f):
    return [json.loads(l) for l in open(S2 / f, encoding="utf-8")]


H, T = load("history.jsonl"), [r for r in load("transactions.jsonl") if r["date"] <= CUTOFF]
CHART = {r["account"]: r["group"] for r in csv.DictReader(open(S2 / "chart_of_accounts.csv", encoding="utf-8-sig"))}


def party_of(r):
    return next(((a, g) for a, g, _, _ in r["gold"] if g in PARTY_GROUPS), (None, None))


def amt(r, acc):
    """Dr - Cr of one account in an entry."""
    return sum(D(dr) - D(cr) for a, _, dr, cr in r["gold"] if a == acc)


def ref_of(r):
    return r["fields"].get("number") or r["fields"].get("narration", "")


def kind_of(r):
    c = r["category"]
    return ("invoice" if r["source"] == "invoice" else "credit_note" if r["source"] == "credit_note" else
            "debit_note" if r["source"] == "debit_note" else "payment" if "supplier" in c else "receipt" if "customer" in c else c)


def transpose(n):
    """Swap two adjacent different digits of the rupee part: 15955 -> 19555 style typing error."""
    s = str(int(n))
    for i in range(len(s) - 2, -1, -1):
        if s[i] != s[i + 1]:
            return D(s[:i] + s[i + 1] + s[i] + s[i + 2:]) + (D(n) - int(n))
    return D(n) + 9


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    plants = []
    # opening balances on 1 Apr 2025 (= closing of FY 2024-25)
    opening = defaultdict(Decimal)
    for r in H:
        for a, g, dr, cr in r["gold"]:
            if g in PARTY_GROUPS or a == BANK:
                opening[a] += D(dr) - D(cr)

    # ---------- the TRUE events of FY 2025-26 per party (both sides agree on these) ----------
    true_events = defaultdict(list)          # party -> [{id, date, kind, ref, amount (our Dr-Cr), gst...}]
    for r in T:
        p, g = party_of(r)
        if p:
            true_events[p].append({"id": r["id"], "date": r["date"], "kind": kind_of(r), "ref": ref_of(r), "amount": amt(r, p), "group": g, "r": r})
    groups = {p: e[0]["group"] for p, e in true_events.items()}
    ours = copy.deepcopy({p: [dict(e, r=None) for e in ev] for p, ev in true_events.items()})
    theirs = copy.deepcopy({p: [dict(e, r=None) for e in ev] for p, ev in true_events.items()})
    for p in ours:                            # their books record our payments 1-2 days later (normal timing, no problem)
        for e in theirs[p]:
            if e["kind"] in ("payment", "receipt"):
                e["date"] = e["date"]  # same day for receipts they make; set below for our payments
    gst_extra_in_2b, register_drop, twob_changes = [], set(), {}
    cash_add, cash_drop, cash_change, cash_dup = [], set(), {}, []

    def pick(p, kind, last=True, month=None):
        ev = [e for e in true_events[p] if e["kind"] == kind and (month is None or e["date"][:7] == month)]
        return ev[-1] if last else ev[0]

    def plant(pid, reco, party, reason, refs, amount, desc, entry=None, side="us", alt_accounts=(), alt_entries=()):
        plants.append({"id": pid, "reco": reco, "party": party, "reason": reason, "refs": refs, "amount": float(amount),
                       "description": desc, "who_corrects": side, "entry": entry, "alt_accounts": list(alt_accounts),
                       "alt_entries": [list(x) for x in alt_entries]})

    # ===================== PARTY plants =====================
    # P1 Kaveri Agencies: their invoice not in our books (also in GSTR-2B: supplier filed it)
    inv = {"date": "2026-03-24", "kind": "invoice", "ref": "KA/889", "taxable": D(10000), "cgst": D(900), "sgst": D(900)}
    tot = inv["taxable"] + inv["cgst"] + inv["sgst"]
    theirs["Kaveri Agencies"].append({"id": "X-KA889", "date": inv["date"], "kind": "invoice", "ref": "KA/889", "amount": -tot, "group": "Trade Payables"})
    gst_extra_in_2b.append({"ctin": "29CLLFO0887V3Z6", "trdnm": "Kaveri Agencies", "inum": "KA/889", "dt": inv["date"], "txval": inv["taxable"],
                            "igst": D(0), "cgst": inv["cgst"], "sgst": inv["sgst"]})
    e1 = [["Purchases", 10000.0, 0], ["Input CGST", 900.0, 0], ["Input SGST", 900.0, 0], ["Kaveri Agencies", 0, 11800.0]]
    plant("P1", "party", "Kaveri Agencies", "missing_in_our_books", ["KA/889"], tot, "Supplier's invoice KA/889 (Rs 11,800) is not in our books.", e1)
    plant("G2a", "gst", "Kaveri Agencies", "not_in_our_books", ["KA/889"], tot, "Invoice KA/889 is in GSTR-2B but not in our purchase register.", e1)

    # P2 Surya Distributors: our payment typed with two digits swapped (also a bank reco item)
    pay = pick("Surya Distributors", "payment")
    wrong = -transpose(-pay["amount"])
    for e in ours["Surya Distributors"]:
        if e["id"] == pay["id"]:
            e["amount"] = wrong
    cash_change[pay["id"]] = abs(wrong)                   # the amount our cash book shows
    diff = float(wrong - pay["amount"])                  # our Dr - true Dr
    e2 = [[BANK, diff, 0], ["Surya Distributors", 0, diff]] if diff > 0 else [["Surya Distributors", -diff, 0], [BANK, 0, -diff]]
    plant("P2", "party", "Surya Distributors", "amount_error_ours", [pay["ref"]], abs(diff),
          f"Our payment of Rs {-pay['amount']:,} was entered as Rs {-wrong:,} (digits swapped).", e2)
    plant("B5", "bank", "Surya Distributors", "amount_error_in_books", [pay["ref"]], abs(diff),
          f"Cash book shows Rs {-wrong:,}; the bank paid Rs {-pay['amount']:,}.", e2)

    # P3 Mahalakshmi Electric Stores: our last payment reached them after 31 March (payment in transit, no entry)
    p3 = pick("Mahalakshmi Electric Stores", "payment")
    p3_new_date = "2026-03-30"
    for book in (ours, ):
        for e in book["Mahalakshmi Electric Stores"]:
            if e["id"] == p3["id"]:
                e["date"] = p3_new_date
    cash_change.setdefault(p3["id"], None)
    theirs["Mahalakshmi Electric Stores"] = [e for e in theirs["Mahalakshmi Electric Stores"] if e["id"] != p3["id"]]
    plant("P3", "party", "Mahalakshmi Electric Stores", "timing_in_transit", [p3["ref"]], abs(p3["amount"]),
          "Our payment on 30 Mar 2026 was received by the supplier only in April: in transit, no entry.", None, "none")

    # P4 Om Electricals: our debit note (goods returned) not accepted / not recorded by the supplier
    dn = pick("Om Electricals", "debit_note")
    theirs["Om Electricals"] = [e for e in theirs["Om Electricals"] if e["id"] != dn["id"]]
    plant("P4", "party", "Om Electricals", "note_missing_in_their_books", [dn["ref"]], dn["amount"],
          f"Our debit note {dn['ref']} is not in the supplier's books: ask them to accept / issue a credit note.", None, "them")

    # P5 Royal Agencies: their credit note (rate difference) not recorded by us
    theirs["Royal Agencies"].append({"id": "X-RACN", "date": "2026-03-15", "kind": "credit_note", "ref": "RA/CN/014", "amount": D(2360),
                                     "group": "Trade Payables"})
    twob_cn = {"ctin": None, "trdnm": "Royal Agencies", "inum": "RA/CN/014", "dt": "2026-03-15", "txval": D(2000), "igst": D(0), "cgst": D(180), "sgst": D(180)}
    e5 = [["Royal Agencies", 2360.0, 0], ["Purchase Returns", 0, 2000.0], ["Input CGST", 0, 180.0], ["Input SGST", 0, 180.0]]
    plant("P5", "party", "Royal Agencies", "note_missing_in_our_books", ["RA/CN/014"], 2360,
          "Supplier's credit note RA/CN/014 (rate difference, Rs 2,360) is not in our books.", e5,
          alt_accounts=["Purchases", "Discount Received"])

    # P6 Prakash Properties: one rent invoice entered twice in our books
    dup = pick("Prakash Properties", "invoice", month="2026-02")
    ours["Prakash Properties"].append(dict(dup, id=dup["id"] + "-DUP"))
    e6 = [[a, float(cr), float(dr)] for a, _, dr, cr in next(r for r in T if r["id"] == dup["id"])["gold"]]
    e6 = [[a, dr, cr] for a, dr, cr in e6 if dr or cr]
    plant("P6", "party", "Prakash Properties", "duplicate_in_our_books", [dup["ref"]], -dup["amount"],
          f"Rent invoice {dup['ref']} is entered twice in our books.", e6)
    register_dup = dup["id"]

    # P7 Vision Print House invoice posted to Quick Fix Services in our books (wrong party)
    vp = pick("Vision Print House", "invoice")
    ours["Vision Print House"] = [e for e in ours["Vision Print House"] if e["id"] != vp["id"]]
    ours["Quick Fix Services"].append(dict(vp, group="Trade Payables"))
    a7 = float(-vp["amount"])
    e7 = [["Quick Fix Services", a7, 0], ["Vision Print House", 0, a7]]
    plant("P7", "party", "Vision Print House / Quick Fix Services", "posted_to_wrong_party", [vp["ref"]], a7,
          f"Invoice {vp['ref']} of Vision Print House was posted to Quick Fix Services' account.", e7)

    # P8 Royal Traders (customer): paid on 31 Mar from their bank, reached our bank on 2 Apr (in transit, no entry)
    theirs["Royal Traders"].append({"id": "X-RT", "date": "2026-03-31", "kind": "receipt", "ref": "NEFT/RT/310326", "amount": D(-25960),
                                    "group": "Trade Receivables"})
    plant("P8", "party", "Royal Traders", "timing_in_transit", ["NEFT/RT/310326", "25960"], 25960,
          "Customer paid Rs 25,960 on 31 Mar; our bank received it on 2 Apr: in transit, no entry.", None, "none")

    # P9 Sai Power Solutions (customer): they returned goods (their debit note) - our credit note not issued/recorded
    theirs["Sai Power Solutions"].append({"id": "X-SAIDN", "date": "2026-03-20", "kind": "debit_note", "ref": "SPS/DN/07", "amount": D(-4720),
                                          "group": "Trade Receivables"})
    e9 = [["Sales Returns", 4000.0, 0], ["Output CGST", 360.0, 0], ["Output SGST", 360.0, 0], ["Sai Power Solutions", 0, 4720.0]]
    plant("P9", "party", "Sai Power Solutions", "note_missing_in_our_books", ["SPS/DN/07"], 4720,
          "Customer returned goods (their debit note SPS/DN/07, Rs 4,720): our credit note is not recorded.", e9)

    # P10 Surya Enterprises (customer): they recorded our invoice with a wrong amount (their error)
    si = pick("Surya Enterprises", "invoice")
    for e in theirs["Surya Enterprises"]:
        if e["id"] == si["id"]:
            e["amount"] = transpose(si["amount"])
    plant("P10", "party", "Surya Enterprises", "amount_error_theirs", [si["ref"]], abs(float(transpose(si["amount"]) - si["amount"])),
          f"Customer recorded our invoice {si['ref']} as Rs {transpose(si['amount']):,} instead of Rs {si['amount']:,}: their error.", None, "them")

    # P11 Om Distributors (customer): our invoice not in their books
    od = pick("Om Distributors", "invoice")
    theirs["Om Distributors"] = [e for e in theirs["Om Distributors"] if e["id"] != od["id"]]
    plant("P11", "party", "Om Distributors", "missing_in_their_books", [od["ref"]], od["amount"],
          f"Our invoice {od['ref']} is not in the customer's books: send them a copy.", None, "them")

    # P12 + B4 National Power Solutions: customer's NEFT reached our bank but is not entered in our books
    nr = pick("National Power Solutions", "receipt")
    ours["National Power Solutions"] = [e for e in ours["National Power Solutions"] if e["id"] != nr["id"]]
    cash_drop.add(nr["id"])
    a12 = float(-nr["amount"])
    e12 = [[BANK, a12, 0], ["National Power Solutions", 0, a12]]
    plant("P12", "party", "National Power Solutions", "missing_in_our_books", [nr["ref"]], a12,
          f"Customer's payment of Rs {a12:,.2f} is in the bank but not in our books.", e12)
    plant("B4", "bank", "National Power Solutions", "direct_credit_not_in_books", [nr["ref"]], a12,
          "Customer's NEFT/UPI credit in the bank statement is not in our cash book.", e12)

    # P13 + B1 Annapurna Caterers: cheque issued 28 Mar, not yet presented / not yet received by them
    ours["Annapurna Caterers"].append({"id": "X-CHQ", "date": "2026-03-28", "kind": "payment", "ref": "CHQ 004512", "amount": D(4720),
                                       "group": "Trade Payables"})
    cash_add.append({"date": "2026-03-28", "particulars": "Cheque 004512 to Annapurna Caterers", "ref": "CHQ 004512", "deposit": D(0), "withdrawal": D(4720)})
    plant("P13", "party", "Annapurna Caterers", "timing_in_transit", ["CHQ 004512", "004512"], 4720,
          "Cheque issued on 28 Mar not yet received/recorded by the caterer: in transit, no entry.", None, "none")
    plant("B1", "bank", "Annapurna Caterers", "cheque_not_presented", ["CHQ 004512", "004512"], 4720,
          "Cheque 004512 issued on 28 Mar is not yet presented in the bank: BRS item, no entry.", None, "none")

    # ===================== GST plants (purchase register vs GSTR-2B) =====================
    pur = [r for r in T if r["source"] == "invoice" and r["fields"]["doc_type"] == "purchase"]
    g1 = [r for r in pur if r["fields"]["seller"] == "Mahalakshmi Electric Stores"][-1]
    twob_changes[g1["id"]] = "drop"
    itc1 = float(D(g1["fields"]["cgst"]) + D(g1["fields"]["sgst"]) + D(g1["fields"]["igst"]))
    plant("G1", "gst", "Mahalakshmi Electric Stores", "supplier_not_filed", [g1["fields"]["number"]], itc1,
          "Invoice in our books but the supplier has not filed it (not in GSTR-2B): ITC at risk - hold and follow up.", None, "them")
    gst_extra_in_2b.append({"ctin": "29AAKFS4471P1ZJ", "trdnm": "Sunrise Trading Co", "inum": "STC/1180", "dt": "2026-02-11", "txval": D(42000),
                            "igst": D(0), "cgst": D(3780), "sgst": D(3780)})
    plant("G2b", "gst", "Sunrise Trading Co", "not_in_our_books", ["STC/1180"], 49560,
          "GSTR-2B shows an invoice from an unknown supplier (never bought from them): verify, possible wrong GSTIN or fake invoice - do not claim ITC.", None, "them")
    g3 = [r for r in pur if r["fields"]["seller"] == "Om Electricals"][-1]
    twob_changes[g3["id"]] = "igst"
    plant("G3", "gst", "Om Electricals", "tax_head_mismatch", [g3["fields"]["number"]], float(D(g3["fields"]["cgst"]) * 2),
          "Supplier reported IGST instead of CGST + SGST (intra-state sale): ask supplier to amend; ITC at risk.", None, "them")
    g4 = [r for r in pur if r["fields"]["seller"] == "Royal Agencies"][-1]
    twob_changes[g4["id"]] = "refformat"
    g5 = [r for r in pur if r["fields"]["seller"] == "Skyline Broadband Pvt Ltd"][-2]
    twob_changes[g5["id"]] = "taxable"
    plant("G5", "gst", "Skyline Broadband Pvt Ltd", "taxable_value_mismatch", [g5["fields"]["number"]], 450.0,
          "Supplier reported a different taxable value than the invoice: ask supplier to amend.", None, "them")
    g6 = [r for r in pur if r["fields"]["seller"] == "K S Rao & Associates"][-1]
    twob_changes[g6["id"]] = "date"
    # P6 duplicate shows in the register too (entered twice) -> claimed ITC twice
    plant("G7", "gst", "Prakash Properties", "duplicate_in_our_books", [dup["ref"]], float(D(next(r for r in T if r["id"] == dup["id"])["fields"]["cgst"]) * 2),
          "Rent invoice entered twice in the purchase register: ITC would be claimed twice.", e6)
    plant("G8", "gst", "Royal Agencies", "not_in_our_books", ["RA/CN/014"], 360.0,
          "Supplier's credit note RA/CN/014 is in GSTR-2B but not in our books: record it and reduce ITC by Rs 360.", e5,
          alt_accounts=["Purchases", "Discount Received"])
    twob_cn["ctin"] = next(r for r in pur if r["fields"]["seller"] == "Royal Agencies")["fields"]["seller_gstin"]

    # ===================== BANK plants =====================
    cash_add.append({"date": "2026-03-31", "particulars": "Cash deposited into bank", "ref": "CASH DEP 31/03", "deposit": D(25000), "withdrawal": D(0)})
    plant("B2", "bank", "", "deposit_not_credited", ["CASH DEP 31/03", "25000"], 25000,
          "Cash deposited on 31 Mar not yet credited by the bank: BRS item, no entry.", None, "none")
    bc = [r for r in T if r["category"] == "bank_charges"][-1]
    cash_drop.add(bc["id"])
    a_bc = float(-amt(bc, BANK))
    bc_base = round(abs(a_bc) / 1.18, 2)                       # bank charges carry 18% GST: claiming ITC on it is equally right
    plant("B3", "bank", "", "charges_not_in_books", [bc["fields"]["narration"]], a_bc, "Bank charges debited by the bank are not in our cash book.",
          [[a, float(dr), float(cr)] for a, _, dr, cr in bc["gold"] if a != "x"],
          alt_entries=[[["Bank Charges", bc_base, 0.0], ["Input CGST", round((abs(a_bc) - bc_base) / 2, 2), 0.0],
                        ["Input SGST", round((abs(a_bc) - bc_base) / 2, 2), 0.0], [BANK, 0.0, abs(a_bc)]]])
    bi = [r for r in T if r["category"] == "bank_interest_received"][-1]
    cash_drop.add(bi["id"])
    a_bi = float(amt(bi, BANK))
    plant("B6", "bank", "", "interest_not_in_books", [bi["fields"]["narration"]], a_bi, "Interest credited by the bank is not in our cash book.",
          [[a, float(dr), float(cr)] for a, _, dr, cr in bi["gold"]])
    sal = [r for r in T if r["category"] == "bank_salary"][-2]
    cash_dup.append(sal["id"])
    plant("B7", "bank", "", "duplicate_in_books", [sal["fields"]["narration"]], float(-amt(sal, BANK)),
          "A salary payment is entered twice in the cash book.", [[a, float(cr), float(dr)] for a, _, dr, cr in sal["gold"]])

    # ===================== write the files =====================
    def w_csv(path, rows, cols):
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", newline="", encoding="utf-8") as f:
            wr = csv.DictWriter(f, fieldnames=cols)
            wr.writeheader()
            for x in rows:
                wr.writerow({c: (f"{x[c]:.2f}" if isinstance(x.get(c), Decimal) else x.get(c, "")) for c in cols})

    # our party ledgers (our books: Dr/Cr as in our ledger)
    rows = []
    for p in sorted(ours):
        ob = opening.get(p, D(0))
        rows.append({"party": p, "group": groups[p], "date": "2025-04-01", "type": "opening", "ref": "Opening balance",
                     "debit": ob if ob > 0 else D(0), "credit": -ob if ob < 0 else D(0)})
        for e in sorted(ours[p], key=lambda e: e["date"]):
            a = D(e["amount"])
            rows.append({"party": p, "group": groups[p], "date": e["date"], "type": e["kind"], "ref": e["ref"],
                         "debit": a if a > 0 else D(0), "credit": -a if a < 0 else D(0)})
    w_csv(OUT / "our_party_ledgers.csv", rows, ["party", "group", "date", "type", "ref", "debit", "credit"])

    # their statements (their books: our account in their ledger; their Dr = our Cr)
    words = {"invoice": "To Sales A/c - Inv", "credit_note": "By Credit Note", "debit_note": "By Debit Note", "payment": "By Bank - received",
             "receipt": "To Bank - paid", "opening": "Opening balance"}
    for p in sorted(theirs):
        ob = -opening.get(p, D(0))
        st = [{"date": "2025-04-01", "particulars": "Opening balance", "doc_no": "", "debit": ob if ob > 0 else D(0), "credit": -ob if ob < 0 else D(0)}]
        for e in sorted(theirs[p], key=lambda e: e["date"]):
            a = -D(e["amount"])                              # their Dr - Cr
            if groups[p] == "Trade Receivables":           # customer's books: our sales = their purchases
                txt = {"invoice": "By Purchase A/c - Bill", "credit_note": "To Credit Note", "debit_note": "To Debit Note (goods returned)",
                       "receipt": "To Bank - paid"}.get(e["kind"], e["kind"])
            else:
                txt = words.get(e["kind"], e["kind"])
            st.append({"date": e["date"], "particulars": txt, "doc_no": e["ref"], "debit": a if a > 0 else D(0), "credit": -a if a < 0 else D(0)})
        w_csv(OUT / "party_statements" / f"{p.replace('&', 'and').replace(' ', '_')}.csv", st, ["date", "particulars", "doc_no", "debit", "credit"])

    # purchase register (our books) and GSTR-2B (portal)
    reg, b2b = [], defaultdict(list)
    for r in pur:
        f = r["fields"]
        row = {"supplier": f["seller"], "gstin": f["seller_gstin"], "inv_no": f["number"], "date": r["date"], "taxable": D(f["taxable"]),
               "igst": D(f["igst"]), "cgst": D(f["cgst"]), "sgst": D(f["sgst"]), "total": D(f["total"])}
        reg.append(row)
        if r["id"] == register_dup:
            reg.append(dict(row))
        ch = twob_changes.get(r["id"])
        if ch == "drop":
            continue
        it = {"inum": f["number"], "dt": r["date"], "val": D(f["total"]), "txval": D(f["taxable"]), "igst": D(f["igst"]), "cgst": D(f["cgst"]), "sgst": D(f["sgst"])}
        if ch == "igst":
            it.update(igst=it["cgst"] + it["sgst"], cgst=D(0), sgst=D(0))
        if ch == "refformat":
            it["inum"] = it["inum"].replace("/", "-")
        if ch == "taxable":
            it["txval"] = it["txval"] + D(450)
        if ch == "date":
            it["dt"] = (r["date"][:8] + f"{min(int(r['date'][8:]) + 2, 28):02d}")
        b2b[(f["seller_gstin"], f["seller"])].append(it)
    for x in gst_extra_in_2b + [twob_cn]:
        b2b[(x["ctin"], x["trdnm"])].append({"inum": x["inum"], "dt": x["dt"], "val": x["txval"] + x["igst"] + x["cgst"] + x["sgst"],
                                             "txval": x["txval"], "igst": x["igst"], "cgst": x["cgst"], "sgst": x["sgst"],
                                             **({"note": "credit note"} if "CN" in x["inum"] else {})})
    w_csv(OUT / "our_purchase_register.csv", reg, ["supplier", "gstin", "inv_no", "date", "taxable", "igst", "cgst", "sgst", "total"])
    j = {"gstin": ME_GSTIN, "rtnprd": "FY 2025-26 (all periods)", "docdata": {"b2b": [
        {"ctin": c, "trdnm": n, "inv": [{k: (float(v) if isinstance(v, Decimal) else v) for k, v in i.items()} for i in invs]} for (c, n), invs in b2b.items()]}}
    (OUT / "gstr2b.json").write_text(json.dumps(j, indent=1), encoding="utf-8")

    # bank statement (truth) and our cash book (with our errors)
    stmt, cb = [], []
    bal = opening[BANK]
    bank_rows = [dict(r, date=p3_new_date) if r["id"] == p3["id"] else r for r in T if any(a == BANK for a, *_ in r["gold"])]
    for r in sorted(bank_rows, key=lambda r: (r["date"], r["id"])):    # P3 payment made on 30 Mar (bank paid it that day)
        a = amt(r, BANK)
        bal += a
        stmt.append({"date": r["date"], "narration": r["fields"].get("narration", ref_of(r)), "withdrawal": -a if a < 0 else D(0),
                     "deposit": a if a > 0 else D(0), "balance": bal})
        if r["id"] in cash_drop:
            continue
        a_cb = D(cash_change[r["id"]]) * (1 if a > 0 else -1) if cash_change.get(r["id"]) is not None else a
        line = {"date": r["date"], "particulars": r["fields"].get("narration", ref_of(r)), "ref": r["id"],
                "deposit": a_cb if a_cb > 0 else D(0), "withdrawal": -a_cb if a_cb < 0 else D(0)}
        cb.append(line)
        if r["id"] in cash_dup:
            cb.append(dict(line))
    cb += [dict(x) for x in cash_add]
    cb.sort(key=lambda x: x["date"])
    w_csv(OUT / "bank_statement.csv", stmt, ["date", "narration", "withdrawal", "deposit", "balance"])
    w_csv(OUT / "our_cash_book.csv", cb, ["date", "particulars", "ref", "deposit", "withdrawal"])
    (OUT / "opening.json").write_text(json.dumps({"bank": float(opening[BANK]), "cutoff": CUTOFF}), encoding="utf-8")
    (OUT / "answer_key.json").write_text(json.dumps(plants, indent=1), encoding="utf-8")
    (OUT / "README.txt").write_text(
        "Reconciliation test data (FY 2025-26, Sri Lakshmi Electricals), made by scripts/reco_data.py.\n"
        f"{len(plants)} problems planted on purpose; the answer key is answer_key.json (hidden from the agents).\n"
        "Party reco: our_party_ledgers.csv vs party_statements/*.csv.  GST reco: our_purchase_register.csv vs gstr2b.json.\n"
        "Bank reco: our_cash_book.csv vs bank_statement.csv.  Also planted: things that look different but are NOT problems\n"
        "(invoice number written RA-123 instead of RA/123, a date 2 days apart, normal payment dates) - flagging them is a false alarm.\n", encoding="utf-8")
    by = defaultdict(int)
    for x in plants:
        by[x["reco"]] += 1
    print(f"{len(plants)} planted problems: {dict(by)} -> {OUT}")
    print(f"party ledgers {len(rows)} lines, statements {len(theirs)}, register {len(reg)}, 2B invoices {sum(len(v) for v in b2b.values())}, "
          f"bank statement {len(stmt)}, cash book {len(cb)}")


if __name__ == "__main__":
    main()
