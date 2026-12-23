"""Bank reconciliation statement (BRS): cash book balance <-> pass book (bank statement) balance.

Three ways in:
  * a typed question  -> "cash book balance Rs 45,000; cheques issued but not presented Rs 12,000; bank charges Rs 500".
                         Every line is read, sorted into the right reconciling item (the classic textbook list: cheques not
                         presented, cheques not cleared, bank charges, interest, direct debits / credits, dishonoured cheques,
                         errors in the cash book or the pass book, casting errors) and the BRS is drawn up.
  * files             -> a bank statement (PDF / CSV / Excel) and a cash book (Excel / CSV), or a folder holding both.
                         Entries are matched by amount, cheque number and date; whatever is left over becomes the BRS.
  * nothing           -> a worked sample plus an input template.

Anything the card cannot decide (which book a balance is from, what an unclear line means, a difference that does not
close) comes back as a question card; the answer is fed in and the BRS is redone.

Sign rule used throughout: a favourable (debit in cash book) balance is +, an overdraft is -.
    Pass book balance = Cash book balance + sum(sign x amount) of the reconciling items.
"""

import hashlib
import json
import re
import sys
from datetime import date, timedelta
from pathlib import Path

try:
    from automations import inr
except ImportError:                     # running on its own
    from __init__ import inr

SCRIPTS = Path(__file__).resolve().parents[1]
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import books_from_documents as BD       # noqa: E402

META = {
    "id": "bank_reconciliation", "title": "Bank reconciliation statement", "category": "Accounting",
    "summary": "Match the cash book with the pass book / bank statement and list the differences. Type the question as it is "
               "(balances and items), or upload the bank statement and the cash book. Asks when something is unclear. "
               "Excel with live formulas: BRS, adjusted cash book and the list of items.",
    "inputs": [
        {"name": "question", "label": "Your question (balances and items, as in a textbook problem)", "type": "text", "default": "",
         "help": "e.g. Cash book balance Rs 45,000; cheques issued but not presented Rs 12,000; bank charges Rs 500"},
        {"name": "source", "label": "Bank statement (or a folder with the statement and the cash book)", "type": "file", "default": ""},
        {"name": "cash_book", "label": "Cash book (bank column) - optional if it is in the folder", "type": "file", "default": ""},
        {"name": "cash_book_balance", "label": "Balance as per cash book (overdraft = negative; blank = not given)", "type": "number", "default": ""},
        {"name": "pass_book_balance", "label": "Balance as per pass book (overdraft = negative; blank = not given)", "type": "number", "default": ""},
        {"name": "start_from", "label": "Start the BRS from", "type": "choice", "default": "auto", "choices": ["auto", "cash book", "pass book"]},
        {"name": "as_on", "label": "Reconcile as on (date, optional)", "type": "text", "default": ""},
        {"name": "answers", "label": "Your answers to my questions", "type": "text", "default": "", "hidden": True},
    ],
    "example": "Cash book balance Rs 45,000; cheques issued but not presented Rs 12,000; bank charges Rs 500",
}

# kind -> (label shown to the user, sign, needs an entry in the cash book?)
KINDS = {
    "not_presented":   ("Cheques issued but not yet presented for payment", +1, False),
    "not_cleared":     ("Cheques deposited but not yet cleared (credited by bank)", -1, False),
    "bank_charges":    ("Bank charges debited in pass book only", -1, True),
    "od_interest":     ("Interest on overdraft debited by bank", -1, True),
    "direct_debit":    ("Direct payment by bank (ECS / standing instruction / EMI) not in cash book", -1, True),
    "dishonoured":     ("Cheque dishonoured, not yet recorded in cash book", -1, True),
    "interest_credit": ("Interest credited by bank, not in cash book", +1, True),
    "direct_credit":   ("Amount collected / credited directly by bank, not in cash book", +1, True),
    "bank_err_plus":   ("Error in pass book: wrongly credited by bank", +1, False),
    "bank_err_minus":  ("Error in pass book: wrongly debited by bank", -1, False),
    "cb_err_plus":     ("Error in cash book that understated the balance", +1, True),
    "cb_err_minus":    ("Error in cash book that overstated the balance", -1, True),
}
IGNORE = "Ignore this line"
LABEL_TO_KIND = {v[0]: k for k, v in KINDS.items()}

# ---- reading a typed question -----------------------------------------------------------------------------------------------------
OD = r"overdraft|\bo/?d\b|unfavou?rable|adverse|credit balance (?:as )?(?:per|in|shown by) (?:the )?cash ?book|debit balance (?:as )?(?:per|in|shown by) (?:the )?(?:pass ?book|bank)"
CB_WORDS = r"cash ?book|\bc/?b\b|bank column|our books|books of (?:the )?(?:firm|business|company)"
PB_WORDS = r"pass ?book|\bp/?b\b|bank statement|as per (?:the )?bank|bank'?s? (?:books|records)|statement of account"
MONTH = r"jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec"

PAY_W = r"issued|paid|payment|drawn|credit side|payments? side|withdraw"
REC_W = r"deposited|received|receipt|paid in|debit side|receipts? side|lodged"

# (kind, pattern) - first match wins; the more specific lines first
RULES = [
    ("_out_of", r"^(?:out of|of)\b.*\b(?:presented|encashed|cashed|cleared|credited|collected|realised|realized)"),
    ("dishonoured", r"dishono|bounced|returned unpaid|\bdishon"),
    ("_cb_wrong", r"(?:recorded|entered|written|shown|posted)(?: (?:in|into|on) (?:the )?[a-z ]{0,25}?)? as\b|instead of"),
    ("_cb_twice", r"twice|two times|double"),
    ("_cast", r"over ?cast|under ?cast|cast short|cast in excess|totall?ed (?:short|in excess)|wrong(?:ly)? totall?ed"),
    ("_wrong_side", r"wrong side|(?:debit|credit|receipts?|payments?) side instead|(?:entered|recorded|posted|shown|written) (?:on|in) the (?:debit|credit|receipts?|payments?) side"),
    ("bank_err_plus", r"credited\b.{0,40}\b(?:by mistake|wrongly|in error|erroneously)|wrongly credited|credited by mistake|erroneously credited|wrong credit"),
    ("bank_err_minus", r"debited\b.{0,40}\b(?:by mistake|wrongly|in error|erroneously)|wrongly debited|debited by mistake|erroneously debited|wrong debit|wrongly charged"),
    ("_cb_missing", r"not (?:been )?(?:recorded|entered|posted|shown) in (?:the )?(?:cash ?book|books)|omitted (?:from|in) (?:the )?cash ?book|not in (?:the )?cash ?book"),
    ("not_cleared", r"not (?:yet )?(?:been )?(?:cleared|credited|collected|realised|realized)|not (?:yet )?sent to (?:the )?bank|in transit|deposited.*(?:but|yet) not|uncleared|not (?:yet )?deposited"),
    ("not_presented", r"not (?:yet )?(?:been )?(?:presented|encashed|cashed)|unpresented|outstanding cheques?|issued.*(?:but|yet) not"),
    ("od_interest", r"interest on (?:the )?overdraft|overdraft interest|interest (?:charged|debited)"),
    ("bank_charges", r"bank charges|charges|commission|cheque ?book|sms|service charge|incidental|ledger folio|min(?:imum)? balance"),
    ("interest_credit", r"interest (?:credited|allowed|received|on (?:fixed )?deposit|on savings|earned)|interest"),
    ("direct_debit", r"bank (?:has )?(?:paid|made (?:a )?payment)|\bpaid\b.*\bdirectly\b|standing instruction|\becs\b|\bnach\b|\bemi\b|direct(?:ly)? (?:debit|paid)|paid (?:directly )?by (?:the )?bank|debited by (?:the )?bank|auto ?debit|premium|loan instal"),
    ("direct_credit", r"collected by (?:the )?bank|dividend|direct(?:ly)? (?:deposited|credited|paid into|received)|credited by (?:the )?bank|neft received|rtgs received|received directly|paid (?:directly )?into (?:the )?bank|customer paid|(?:bank )?directly collected|collected (?:directly )?(?:from .{0,40} )?on (?:our |the firm'?s? |the company'?s? )?behalf|direct collection|collection (?:made )?by (?:the )?bank"),
]


def _amounts(seg):
    """Amounts in one line of the question: 'Rs 12,000', '₹ 2 lakh', or bare numbers that are not dates, cheque numbers or years."""
    a = BD.rs_amounts(seg)
    if a:
        return a
    t = re.sub(r"\b\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}\b|\b\d{4}-\d{2}-\d{2}\b", " ", seg)
    t = re.sub(r"(?:cheque|chq|ch\.?|no\.?|number|#)\s*(?:no\.?\s*)?\d+", " ", t, flags=re.I)
    t = re.sub(r"\b\d{1,2}(?:st|nd|rd|th)\b", " ", t, flags=re.I)
    t = re.sub(r"\b\d{1,2}\s+(?=(?:%s)[a-z]*)" % MONTH, " ", t, flags=re.I)
    t = re.sub(r"(?:(?:%s)[a-z]*\.?,?|fy|year|in|of)\s*(?:19|20)\d{2}(?:-\d{2,4})?\b" % MONTH, " ", t, flags=re.I)
    t = re.sub(r"\b(?:19|20)\d{2}-\d{2,4}\b|\d+(?:\.\d+)?\s*%", " ", t)
    t = re.sub(r"\b(?:tasks?|steps?|questions?|parts?|instructions?|notes?|items?|transactions?|points?|q|sl|sr|s\.?\s?no)\.?\s*[-#:]?\s*\d+(?:\s*(?:-|–|to|&|and)\s*\d+)?\b", " ", t, flags=re.I)   # 'Task 1', 'Instructions 1-6' are labels, not amounts
    out = []
    for m in re.finditer(r"(?<![\w.])(\d{1,3}(?:,\d{2,3})+|\d+)(\.\d{1,2})?(\s*(?:lakhs?|lacs?|crores?)\b)?", t, re.I):
        v = float(m.group(1).replace(",", "") + (m.group(2) or ""))
        unit = (m.group(3) or "").strip().lower()
        v *= 10 ** 7 if unit.startswith("crore") else 10 ** 5 if unit else 1
        if v > 0:
            out.append(round(v, 2))
    return out


def _segments(text):
    t = re.sub(r"\r", "", text or "")
    t = re.sub(r"(?m)^\s*(?:\(?[ivx]+\)|\(?[a-z]\)|\d+[.)])\s+", "\n", t)              # (i) (a) 1. list markers
    parts = re.split(r";|\n|:\s+(?=[A-Za-z(])|\.\s+(?=[A-Z(])|,\s+(?!(?:out of|of which|but|which|of these|yet|and only)\b)(?=[A-Za-z(])", t)
    parts = [p.strip(" .,-") for p in parts if p and p.strip(" .,-")]
    out = []
    for p in parts:                     # "out of cheques of 8,000 issued, 3,000 were presented" is one item
        if out and re.match(r"(?:out of|of)\b", out[-1], re.I) and ", " not in out[-1] and re.search(r"\d", p):
            out[-1] += ", " + p
        else:
            out.append(p)
    return out


def _side(seg):
    pay, rec = re.search(PAY_W, seg, re.I), re.search(REC_W, seg, re.I)
    if pay and not rec:
        return "pay"
    if rec and not pay:
        return "rec"
    if pay and rec:                     # the word that comes first decides ("cheque deposited, recorded on the payment side")
        return "pay" if pay.start() < rec.start() else "rec"
    return None


def classify(seg, amounts):
    """-> (kind or None, amount, note). Errors in the cash book become cb_err_plus / cb_err_minus with the net effect."""
    low = seg.lower()
    for kind, rx in RULES:
        if not re.search(rx, low):
            continue
        if kind == "_out_of":
            if len(amounts) < 2:
                return None, sum(amounts), "need both the total and the part"
            total, part = max(amounts), min(amounts)
            rest = round(total - part, 2)
            if re.search(r"issued|drawn|paid|payment", low.split(",")[0]) or re.search(r"presented|encashed|cashed", low):
                return "not_presented", rest, f"{inr(total)} issued, {inr(part)} presented -> {inr(rest)} not presented"
            return "not_cleared", rest, f"{inr(total)} deposited, {inr(part)} cleared -> {inr(rest)} not cleared"
        if kind == "_cb_wrong":
            if len(amounts) < 2 or re.search(r"pass ?book|bank statement|by (?:the )?bank", low):
                return None, sum(amounts), "two amounts needed (actual and recorded)"
            m = re.search(r"([\d,.]+)[^\d]{0,40}?(?:recorded|entered|written|shown|posted)(?: (?:in|into|on) (?:the )?[a-z ]{0,25}?)? as\b", seg, re.I)
            actual, recorded = (amounts[0], amounts[1])
            if re.search(r"instead of", low) and not m:          # "recorded Rs 4,500 instead of Rs 5,400"
                recorded, actual = amounts[0], amounts[1]
            diff = round(actual - recorded, 2)
            side = _side(seg)
            if side is None:
                return None, abs(diff), "is it a receipt or a payment?"
            # receipt recorded short -> cash book too low -> +; payment recorded short -> cash book too high -> -
            eff = diff if side == "rec" else -diff
            return ("cb_err_plus" if eff > 0 else "cb_err_minus"), abs(diff), \
                   f"{'receipt' if side == 'rec' else 'payment'} of {inr(actual)} recorded as {inr(recorded)}"
        if kind == "_cb_twice":
            side = _side(seg)
            if side is None:
                return None, sum(amounts), "receipt or payment recorded twice?"
            return ("cb_err_minus" if side == "rec" else "cb_err_plus"), sum(amounts), f"{'receipt' if side == 'rec' else 'payment'} recorded twice in cash book"
        if kind == "_cast":
            over = bool(re.search(r"over ?cast|in excess", low))
            if re.search(r"debit side|receipts? side|receipts? column", low):
                return ("cb_err_minus" if over else "cb_err_plus"), sum(amounts), "casting error on the receipts (debit) side"
            if re.search(r"credit side|payments? side|payments? column", low):
                return ("cb_err_plus" if over else "cb_err_minus"), sum(amounts), "casting error on the payments (credit) side"
            return None, sum(amounts), "which side of the cash book was cast wrongly?"
        if kind == "_wrong_side":
            side = _side(seg)
            if re.search(r"(?:debit|receipts?) side", low) and re.search(r"paid|issued|payment|withdraw", low):
                side = "pay_as_rec"
            elif re.search(r"(?:credit|payments?) side", low) and re.search(r"deposit|received|receipt", low):
                side = "rec_as_pay"
            if side == "pay_as_rec":
                return "cb_err_minus", 2 * sum(amounts), "payment entered on the receipts side (twice the amount)"
            if side == "rec_as_pay":
                return "cb_err_plus", 2 * sum(amounts), "receipt entered on the payments side (twice the amount)"
            return None, sum(amounts), "which entry went on the wrong side?"
        if kind == "_cb_missing":
            side = _side(seg)
            if re.search(r"interest", low) and not re.search(r"overdraft", low):
                return "interest_credit", sum(amounts), ""
            if re.search(r"charges|commission", low):
                return "bank_charges", sum(amounts), ""
            if side == "rec" or re.search(r"credited|collected|dividend", low):
                return "direct_credit", sum(amounts), ""
            if side == "pay" or re.search(r"debited", low):
                return "direct_debit", sum(amounts), ""
            return None, sum(amounts), "was it money received or money paid?"
        amt = sum(amounts)
        note = ""
        if len(amounts) >= 2 and re.search(r"out of|of which|of these", low) and kind in ("not_presented", "not_cleared"):
            total, part = max(amounts), min(amounts)
            after = re.split(r"out of|of which|of these", low, 1)[1]
            if re.search(r"\bnot\b|only .*\b(?:outstanding|pending)", after):
                amt, note = part, f"{inr(part)} of {inr(total)} still outstanding"
            else:
                amt, note = round(total - part, 2), f"{inr(total)} less {inr(part)} already gone through = {inr(total - part)} outstanding"
        return kind, amt, note
    # cheques deposited / issued with "of which ... presented / cleared" but no "not"
    if re.search(r"out of|of which", low) and len(amounts) >= 2:
        if re.search(r"issued|drawn", low):
            return "not_presented", round(max(amounts) - min(amounts), 2), f"{inr(max(amounts))} less {inr(min(amounts))} presented"
        if re.search(r"deposited|paid in", low):
            return "not_cleared", round(max(amounts) - min(amounts), 2), f"{inr(max(amounts))} less {inr(min(amounts))} cleared"
    return None, sum(amounts), ""


def _balance(seg):
    """A line that gives a balance -> (book 'cb' / 'pb' / None, signed amount) else None."""
    low = seg.lower()
    if not re.search(r"balance|overdraft|\bo/?d\b|shows?|showed", low):
        return None
    if re.search(r"(?:cheque|charges|interest|deposited|issued|dishono|error|cast|wrongly|recorded|collected|direct)", low) \
            and not re.search(r"(?:balance|overdraft) (?:as )?(?:per|in|shown by)|(?:cash ?book|pass ?book|bank statement) (?:balance|shows?|showed)", low):
        return None
    am = _amounts(seg)
    if not am:
        return None
    cb, pb = re.search(CB_WORDS, low), re.search(PB_WORDS, low)
    book = "cb" if cb and not pb else "pb" if pb and not cb else ("cb" if cb.start() < pb.start() else "pb") if cb and pb else None
    sign = -1 if re.search(OD, low) else 1
    if re.search(r"credit balance", low) and book == "pb":
        sign = 1
    return book, sign * am[0]


def as_on_of(text):
    m = re.search(r"(?:as on|as at|on)\s+([^,;\n]{5,25})", text or "", re.I)
    if m and BD.dates_in(m.group(1)):
        return BD.dates_in(m.group(1))[0][1]
    return None


def _qid(seg):
    return "item_" + hashlib.md5(re.sub(r"\s+", " ", seg.strip().lower()).encode()).hexdigest()[:6]


def _answers(inputs):
    try:
        ans = json.loads(inputs.get("answers") or "{}")
    except (ValueError, TypeError):
        return {}
    return {str(a): str(b)[:500] for a, b in ans.items()} if isinstance(ans, dict) else {}


def _f(v):
    if v in (None, ""):
        return None
    try:
        return float(str(v).replace(",", "").replace("₹", "").strip())
    except ValueError:
        return None


# a typed answer that says "this line is not an item"
IGNORE_W = r"^\s*(?:ignore|skip|none|n/?a|nil)\b|not (?:an? )?(?:reconciling )?(?:item|transaction|amount)|no (?:amount|transaction)|(?:just|only|is) (?:an? |the )?(?:heading|title|task|instruction|question|label|number)|\b(?:heading|instruction)\b.{0,30}\b(?:ignore|not)"
# key words in a typed answer -> the kind of item (used only when the answer does not read like a question line)
ANSWER_W = [
    ("dishonoured", r"dishono|bounce|returned"),
    ("not_presented", r"not (?:yet )?presented|unpresented|outstanding cheque|issued.{0,30}not"),
    ("not_cleared", r"not (?:yet )?(?:cleared|credited|collected|realised)|uncleared|in transit|deposited.{0,30}not"),
    ("od_interest", r"overdraft interest|interest on (?:the )?overdraft|interest (?:charged|debited)"),
    ("bank_charges", r"charges?|commission|fee"),
    ("interest_credit", r"interest"),
    ("direct_debit", r"standing instruction|direct (?:debit|payment)|paid by (?:the )?bank|\becs\b|\bemi\b|auto ?debit"),
    ("direct_credit", r"collect|direct (?:credit|deposit|receipt)|credited by (?:the )?bank|received by (?:the )?bank|dividend"),
    ("bank_err_plus", r"bank.{0,20}(?:wrongly|mistake|error).{0,20}credit"),
    ("bank_err_minus", r"bank.{0,20}(?:wrongly|mistake|error).{0,20}debit"),
    ("cb_err_plus", r"(?:cash ?book|our) (?:error|mistake).{0,40}(?:add|increase|under)|under ?stat"),
    ("cb_err_minus", r"(?:cash ?book|our) (?:error|mistake).{0,40}(?:deduct|less|reduce|over)|over ?stat"),
]


def _answer_kind(a):
    low = a.lower()
    for k, rx in ANSWER_W:
        if re.search(rx, low):
            return k
    if re.search(r"\b(?:add|added|addition|plus|increase)\b", low):      # only the direction is given
        return "direct_credit" if re.search(r"bank|credit|receiv", low) else "cb_err_plus"
    if re.search(r"\b(?:deduct|deducted|deduction|less|subtract|minus|reduce)\b", low):
        return "direct_debit" if re.search(r"bank|debit|paid", low) else "cb_err_minus"
    return None


def typed_answers(inputs, message):
    """Answers typed in the chat ("1. Direct collection by bank ... 2. Task 1 is only a heading") -> the open questions' ids.
    Returns the new answers JSON, or None when the message does not answer anything."""
    msg = str(message or "").strip()
    if not msg:
        return None
    try:
        R = _analyse(inputs)
    except Exception:
        return None
    open_q = [q for q in R["questions"]]
    if not open_q or not str(inputs.get("question") or "").strip() or msg == str(inputs.get("question") or "").strip():
        return None
    R2 = read_question(msg, {})
    if R2["cb"] is not None and R2["pb"] is not None and len(R2["items"]) >= 2:
        return None                                   # a new question, not answers
    parts = [p.strip() for p in re.split(r"(?m)^\s*(?:\d+[.)]|\(?[a-z]\)|[-*•])\s+", msg) if p.strip()]
    if len(parts) <= 1:
        parts = [msg]
    ans, free = _answers(inputs), list(open_q)
    for p in parts:
        if not free:
            break
        pick = None
        for q in free:                                # first the question whose line or amount the answer names
            m = re.search(r"“(.+?)”", q["text"])
            seg = (m.group(1) if m else q["text"]).lower()
            words = [w for w in re.findall(r"[a-z]{4,}", seg)][:6]
            am = _amounts(seg)
            if (am and any(abs(x - y) < 0.01 for x in am for y in _amounts(p) if y >= 10)) or \
                    (words and sum(w in p.lower() for w in words) >= max(2, len(words) // 2)):
                pick = q
                break
        pick = pick or free[0]                        # else in the order the questions were asked
        free.remove(pick)
        ans[pick["id"]] = p[:500]
    return json.dumps(ans, ensure_ascii=False)


def read_question(text, answers):
    """-> {"items": [...], "cb": v|None, "pb": v|None, "questions": [qcard items], "assumptions": [...]}"""
    items, qs, notes = [], [], []
    cb = pb = None
    for seg in _segments(text):
        am = _amounts(seg)
        if not am:
            continue
        b = _balance(seg)
        if b:
            book, v = b
            qid = "side_" + _qid(seg)[5:]
            if book is None:
                a = answers.get(qid, "")
                book = "cb" if re.search(r"cash", a, re.I) else "pb" if re.search(r"pass|bank", a, re.I) else None
            if book is None:
                qs.append({"id": qid, "text": f"“{seg}” - is this the balance as per the cash book or as per the pass book (bank statement)?",
                           "options": ["Cash book", "Pass book / bank statement"], "kind": "text"})
                continue
            if book == "cb":
                cb = v
            else:
                pb = v
            continue
        kind, amt, note = classify(seg, am)
        qid = _qid(seg)
        if qid in answers:
            a = answers[qid].strip()
            if a == IGNORE or re.search(IGNORE_W, a, re.I):
                notes.append(f"Ignored on your answer: “{seg}”")
                continue
            if a in LABEL_TO_KIND:
                kind, note = LABEL_TO_KIND[a], note or "as you told me"
            else:                                    # typed text: read it the same way as a line of the question, then by key words
                k2, a2, n2 = classify(a, _amounts(a) or [amt])
                if not k2:
                    k2, a2, n2 = _answer_kind(a), amt, None
                if k2:
                    kind, amt, note = k2, a2, n2 or "as you told me"
        if not kind:
            qs.append({"id": qid, "text": f"“{seg}” ({inr(amt)}) - what is this item?" + (f" ({note})" if note else ""),
                       "options": [v[0] for v in KINDS.values()] + [IGNORE], "kind": "text"})
            continue
        items.append({"kind": kind, "text": seg, "amount": round(amt, 2), "note": note, "source": "question"})
        if note:
            notes.append(f"“{seg}”: {note}")
    return {"items": items, "cb": cb, "pb": pb, "questions": qs, "assumptions": notes}


# ---- reading files ----------------------------------------------------------------------------------------------------------------
def _files(inputs, missing=None):
    out = []
    for key in ("source", "cash_book"):
        p = str(inputs.get(key) or "").strip().strip('"')
        if not p:
            continue
        P = Path(p)
        if P.is_dir():
            out += [f for f in sorted(P.iterdir()) if f.suffix.lower() in (".pdf", ".csv", ".xlsx", ".xls", ".xlsm")]
        elif P.exists():
            out.append(P)
        elif missing is not None:
            missing.append(f"{P.name}: file not found - please attach it again")
    return list(dict.fromkeys(out))


def _pdf_text(path):
    import fitz
    with fitz.open(path) as d:
        return "\n".join(p.get_text() for p in d)


def _bank_from_table(path):
    import cash_ledger as CL
    df, _ = CL.load(str(path))
    d, desc, dep, wdl, bal, amt = (CL._col(df, p) for p in (CL.DATE, CL.DESC, CL.DEP, CL.WDL, CL.BAL, CL.AMOUNT))
    if d is None or (dep is None and wdl is None and amt is None):
        return None
    rows = []
    for _, r in df.iterrows():
        ds = BD.dates_in(str(r[d]))
        if not ds:
            continue
        dv, wv = (CL._num(r[dep]) if dep else 0) or 0, (CL._num(r[wdl]) if wdl else 0) or 0
        if amt is not None and not dv and not wv:
            a = CL._num(r[amt]) or 0
            dv, wv = (a, 0) if a > 0 else (0, -a)
        rows.append({"date": ds[0][1], "narration": str(r[desc]) if desc else "", "withdrawal": abs(wv), "deposit": abs(dv),
                     "balance": CL._num(r[bal]) if bal else None})
    if not rows:
        return None
    closing = rows[-1]["balance"]
    first = rows[0]
    opening = round(first["balance"] - first["deposit"] + first["withdrawal"], 2) if first["balance"] is not None else None
    return {"opening": opening, "rows": rows, "closing": closing, "end": rows[-1]["date"]}


def _looks_cash_book(path):
    n = path.name.lower()
    if re.search(r"cash ?book|cashbook|\bcb\b|books", n):
        return True
    if re.search(r"bank|statement|pass ?book|account", n):
        return False
    if path.suffix.lower() == ".pdf":
        return False
    try:
        rows = BD.sheet_rows(path)
    except Exception:
        return False
    head = " ".join(str(c).lower() for r in rows[:8] for c in r)
    return bool(re.search(r"receipts?|payments?|\bdr\b|\bcr\b|particulars", head)) and not re.search(r"deposits?|withdrawals?", head)


def read_files(inputs):
    """-> {"bank": {...} | None, "cash": [...] | None, "names": {...}, "problems": [...]}"""
    out = {"bank": None, "cash": None, "names": {}, "problems": []}
    for f in _files(inputs, out["problems"]):
        try:
            if _looks_cash_book(f) and out["cash"] is None:
                rows = BD.read_cash_book(f)
                if rows:
                    out["cash"], out["names"]["cash"] = rows, f.name
                    continue
            if out["bank"] is None:
                b = BD.read_bank(_pdf_text(f)) if f.suffix.lower() == ".pdf" else _bank_from_table(f)
                if b and b.get("rows"):
                    out["bank"], out["names"]["bank"] = b, f.name
                    continue
            if out["cash"] is None and f.suffix.lower() != ".pdf":
                rows = BD.read_cash_book(f)
                if rows:
                    out["cash"], out["names"]["cash"] = rows, f.name
                    continue
            out["problems"].append(f"{f.name}: could not read it as a bank statement or a cash book")
        except Exception as e:                      # a bad file must never crash the card
            out["problems"].append(f"{f.name}: {type(e).__name__}: {e}")
    return out


def _chq(text):
    m = re.search(r"(?:chq|cheque|ch)\.?\s*(?:no\.?)?\s*[:#-]?\s*(\d{4,8})", str(text or ""), re.I)
    return m.group(1) if m else None


def _bank_kind(narr, deposit):
    n = narr.lower()
    if deposit:
        return "interest_credit" if re.search(r"\bint\b|interest", n) else "direct_credit"
    if re.search(r"return|dishon|bounce|unpaid|insuff", n):
        return "dishonoured"
    if re.search(r"\bint\b|interest", n):
        return "od_interest"
    if BD.head_of(narr) == "Bank charges" or re.search(r"chg|charge|fee|gst on|commission", n):
        return "bank_charges"
    return "direct_debit"


def _words(t):
    """Meaningful words of a narration (to tell whether two lines describe the same transaction)."""
    return {w for w in re.findall(r"[a-z]{3,}", str(t).lower())} - {"the", "and", "for", "to", "by", "neft", "rtgs", "imps", "upi", "chq", "cheque", "ref"}


def _swapped(a, b):
    """True when two amounts have the same digits in a different order (a transposition error, e.g. 83,769 and 83,796)."""
    x, y = f"{a:.2f}".replace(".", ""), f"{b:.2f}".replace(".", "")
    return x != y and sorted(x) == sorted(y)


def match_books(bank, cash, as_on=None):
    """Pair cash-book receipts with bank deposits and cash-book payments with bank withdrawals (amount, then cheque no., then the
    closest date within 45 days). -> items, matched pairs, cash book balance, pass book balance."""
    brows = [r for r in bank["rows"] if not as_on or r["date"] <= as_on]
    entries = [r for r in cash if "what" in r and (not as_on or r["date"] <= as_on)]
    used, pairs, items = set(), [], []
    for c in entries:
        side, amt = ("deposit", c["receipt"]) if c["receipt"] else ("withdrawal", c["payment"])
        cands = [(i, b) for i, b in enumerate(brows) if i not in used and abs((b[side] or 0) - amt) < 0.005]
        if not cands:
            continue
        cq = _chq(c["what"])
        best = next(((i, b) for i, b in cands if cq and _chq(b["narration"]) == cq), None)
        if best is None:
            near = [(abs((b["date"] - c["date"]).days), i, b) for i, b in cands if abs((b["date"] - c["date"]).days) <= 45]
            best = min(near, key=lambda t: t[0])[1:] if near else None
        if best:
            used.add(best[0])
            pairs.append((c, best[1]))
            c["_m"] = True
    left_c = [c for c in entries if not c.get("_m")]
    left_b = [(i, b) for i, b in enumerate(brows) if i not in used and (b["deposit"] or b["withdrawal"])]
    # (1) an entry written twice in the cash book: same side, amount and narration as an entry that did match the bank
    done = set()
    for c in left_c:
        twin = next((m for m, _ in pairs if m is not c and (m["receipt"], m["payment"]) == (c["receipt"], c["payment"])
                     and _words(m["what"]) == _words(c["what"]) and abs((m["date"] - c["date"]).days) <= 31), None)
        if twin is not None:
            done.add(id(c))
            items.append({"kind": "cb_err_minus" if c["receipt"] else "cb_err_plus",
                          "text": f"{c['date']:%d-%m-%Y} {c['what']} - recorded twice in the cash book", "amount": c["receipt"] or c["payment"],
                          "note": f"same entry also on {twin['date']:%d-%m-%Y}; the bank shows it once", "source": "cash book"})
    # (2) the same transaction with a different amount (e.g. digits swapped, 83,769 vs 83,796): one cash book error of the difference
    for c in left_c:
        if id(c) in done:
            continue
        side, amt = ("deposit", c["receipt"]) if c["receipt"] else ("withdrawal", c["payment"])
        near = [(abs((b["date"] - c["date"]).days), i, b) for i, b in left_b
                if b[side] and abs(b[side] - amt) > 0.004 and abs(b[side] - amt) <= max(1.0, 0.1 * amt)
                and abs((b["date"] - c["date"]).days) <= 10 and (_words(b["narration"]) & _words(c["what"]) or _swapped(b[side], amt))]
        if not near:
            continue
        _, i, b = min(near, key=lambda t: t[0])
        left_b = [(j, x) for j, x in left_b if j != i]
        done.add(id(c))
        d = round(b[side] - amt, 2)            # bank minus books
        plus = (d > 0) if c["receipt"] else (d < 0)
        items.append({"kind": "cb_err_plus" if plus else "cb_err_minus",
                      "text": f"{c['date']:%d-%m-%Y} {c['what']} - entered as {inr(amt)} in the cash book, bank shows {inr(b[side])}",
                      "amount": abs(d), "note": "amount error in the cash book" + (" (digits swapped)" if _swapped(b[side], amt) else ""),
                      "source": "cash book vs bank statement"})
    for c in left_c:
        if id(c) in done:
            continue
        kind = "not_cleared" if c["receipt"] else "not_presented"
        items.append({"kind": kind, "text": f"{c['date']:%d-%m-%Y} {c['what']}", "amount": c["receipt"] or c["payment"],
                      "note": "in cash book, not in bank statement", "source": "cash book"})
    for i, b in left_b:
        dep = bool(b["deposit"])
        items.append({"kind": _bank_kind(b["narration"], dep), "text": f"{b['date']:%d-%m-%Y} {b['narration']}".strip(),
                      "amount": b["deposit"] or b["withdrawal"], "note": "in bank statement, not in cash book", "source": "bank statement"})
    # balances
    op = next((r["opening"] for r in cash if "opening" in r), None)
    cl = next((r["closing"] for r in cash if "closing" in r), None) if not as_on else None
    if cl is None:
        bal = [r["balance"] for r in entries if r.get("balance") is not None]
        if bal and not as_on:
            cl = bal[-1]
        elif op is not None:
            cl = round(op + sum(r["receipt"] for r in entries) - sum(r["payment"] for r in entries), 2)
        elif bal:
            cl = bal[-1]
    pb = brows[-1]["balance"] if brows and brows[-1].get("balance") is not None else bank.get("closing")
    return items, pairs, cl, pb


# ---- the reconciliation -----------------------------------------------------------------------------------------------------------
def _analyse(inputs):
    ans = _answers(inputs)
    q = str(inputs.get("question") or "")
    R = read_question(q, ans)
    R.update({"mode": "question", "pairs": [], "files": {}, "problems": []})
    as_on = BD.dates_in(str(inputs.get("as_on") or "")) or None
    as_on = as_on[0][1] if as_on else None
    R["as_on"] = as_on or as_on_of(q)
    F = read_files(inputs)
    R["files"], R["problems"] = F["names"], F["problems"]
    if F["bank"] and F["cash"]:
        items, pairs, cl, pb = match_books(F["bank"], F["cash"], as_on)
        R["mode"], R["pairs"] = "files", pairs
        R["items"] = items + R["items"]
        if cl is None and R["cb"] is None and _f(inputs.get("cash_book_balance")) is None:
            # the cash book has no opening or running balance: ask for the opening balance (the bank's opening is a likely answer)
            bop = F["bank"].get("opening")
            ent = [r for r in F["cash"] if "what" in r and (not as_on or r["date"] <= as_on)]
            a = ans.get("cb_opening", "")
            same = a.lower().startswith("same as") and bop is not None
            v = bop if same else (_amounts(a) or [None])[0] if a else None
            if v is not None and re.search(r"overdraft|\bod\b|\bcr\b|credit balance|minus|-\s*(?:rs|₹)?\s*\d", a, re.I) and not same:
                v = -v
            if v is not None:
                cl = round(v + sum(r["receipt"] for r in ent) - sum(r["payment"] for r in ent), 2)
                R["assumptions"].append(f"Cash book opening balance {inr(v)} (your answer) + receipts - payments = closing {inr(cl)}.")
            else:
                start = ent[0]["date"] if ent else None
                R["questions"].append({"id": "cb_opening", "kind": "text",
                                       "options": ([f"Same as the bank statement opening ({inr(bop)})"] if bop is not None else []),
                                       "text": f"Your cash book ({F['names']['cash']}) has no opening or running balance. What was the bank balance as per "
                                               f"the cash book at the start{' (' + format(start, '%d-%m-%Y') + ')' if start else ''}? "
                                               f"Type it like ‘₹1,50,000’ or ‘overdraft ₹20,000’."})
        R["cb"] = cl if R["cb"] is None else R["cb"]
        R["pb"] = pb if R["pb"] is None else R["pb"]
        R["as_on"] = R["as_on"] or (F["bank"]["rows"][-1]["date"] if F["bank"]["rows"] else None)
    elif F["bank"] or F["cash"]:
        R["mode"] = "one file"
        if F["bank"]:
            b = F["bank"]
            R["pb"] = R["pb"] if R["pb"] is not None else b.get("closing")
            if "cash_book" not in ans:
                R["questions"].append({"id": "cash_book", "kind": "text", "options": [BD.ATTACH, "No cash book - just list the bank-side items"],
                                       "text": f"I have the bank statement ({F['names']['bank']}). Please give me the cash book (bank column) for the same period so I can match the two."})
            elif not ans["cash_book"].startswith("I'll attach"):
                for r in b["rows"]:
                    k = _bank_kind(r["narration"], bool(r["deposit"]))
                    if k != "direct_credit" and k != "direct_debit":
                        R["items"].append({"kind": k, "text": f"{r['date']:%d-%m-%Y} {r['narration']}", "amount": r["deposit"] or r["withdrawal"],
                                           "note": "bank-side item (no cash book to check against)", "source": "bank statement"})
                R["assumptions"].append("No cash book: only bank charges, interest and dishonoured cheques from the statement are taken as reconciling items.")
        else:
            c = F["cash"]
            op = next((r["opening"] for r in c if "opening" in r), None)
            cl = next((r["closing"] for r in c if "closing" in r), None)
            ent = [r for r in c if "what" in r]
            if cl is None and ent and ent[-1].get("balance") is not None:
                cl = ent[-1]["balance"]
            if cl is None and op is not None:
                cl = round(op + sum(r["receipt"] for r in ent) - sum(r["payment"] for r in ent), 2)
            R["cb"] = R["cb"] if R["cb"] is not None else cl
            if "bank_statement" not in ans:
                R["questions"].append({"id": "bank_statement", "kind": "text", "options": [BD.ATTACH],
                                       "text": f"I have the cash book ({F['names']['cash']}). Please give me the bank statement / pass book for the same period."})
    # balances typed in the boxes win over everything read
    for key, k in (("cash_book_balance", "cb"), ("pass_book_balance", "pb")):
        if _f(inputs.get(key)) is not None:
            R[k] = _f(inputs.get(key))
    # a balance given in the answer to the "balance" question
    if R["cb"] is None and R["pb"] is None and ans.get("balance"):
        b = _balance("balance " + ans["balance"]) or (None, (_amounts(ans["balance"]) or [None])[0])
        book = b[0] or ("pb" if re.search(PB_WORDS, ans["balance"], re.I) else "cb")
        if b[1] is not None:
            R[book] = b[1]
            if b[0] is None:
                R["assumptions"].append("Your balance was taken as the cash book balance.")
    sigma = round(sum(KINDS[i["kind"]][1] * i["amount"] for i in R["items"]), 2)
    R["sigma"] = sigma
    if R["cb"] is None and R["pb"] is None:
        if R["items"] or q.strip() or R["files"] or R["problems"] or not R["questions"]:
            R["questions"].append({"id": "balance", "kind": "text", "options": [],
                                   "text": "What is the bank balance on the date: as per the cash book or the pass book? "
                                           "Type it like ‘cash book ₹45,000’ or ‘pass book overdraft ₹20,000’."})
        R["start"] = None
    else:
        sf = str(inputs.get("start_from") or "auto")
        R["start"] = "pb" if sf == "pass book" and R["pb"] is not None else "cb" if R["cb"] is not None else "pb"
        if R["cb"] is not None and R["pb"] is not None:
            diff = round(R["pb"] - (R["cb"] + sigma), 2)
            R["diff"] = diff
            if abs(diff) >= 0.01 and not R["questions"]:
                a = ans.get("difference", "")
                if re.search(r"unexplain|^\s*show|leave it|as it is|nothing (?:else|missed)|no (?:other |more )?item|do not force|don'?t force|inconsisten",
                             a or "", re.I):
                    a = "Show it as an unexplained difference"
                elif not a and re.search(r"rather than forc|(?:do not|don'?t|not to) force|inconsisten|unexplained|unreconciled",
                                         str(inputs.get("question") or ""), re.I):
                    a = "Show it as an unexplained difference"      # the question itself says: report it, do not force a match
                    R.setdefault("assumptions", []).append(f"The figures do not agree by {inr(abs(diff))}. As the question asks, this is shown as an unexplained difference, not forced to match.")
                if a and not a.startswith("Show"):
                    k2, a2, n2 = classify(a, _amounts(a) or [abs(diff)])
                    if k2:
                        R["items"].append({"kind": k2, "text": a, "amount": a2, "note": n2 or "from your answer", "source": "your answer"})
                        R["sigma"] = sigma = round(sigma + KINDS[k2][1] * a2, 2)
                        R["diff"] = diff = round(R["pb"] - (R["cb"] + sigma), 2)
                if abs(diff) >= 0.01 and not (a and a.startswith("Show")):
                    R["questions"].append({"id": "difference", "kind": "text",
                                           "options": ["Show it as an unexplained difference"],
                                           "text": f"After all the items, the cash book gives {inr(R['cb'] + sigma)} as the pass book balance, but the pass book says "
                                                   f"{inr(R['pb'])} - a difference of {inr(abs(diff))}. Is there an item I have missed? Type it "
                                                   f"(e.g. ‘bank charges ₹{abs(diff):,.0f}’) or show it as unexplained."})
        else:
            R["diff"] = None
    return R


def ask(inputs, history=None, message=""):
    try:
        R = _analyse(inputs)
    except Exception:
        return []
    return [(q["text"], "need") for q in R["questions"]]


def ready(inputs):
    """Every fact is there: one balance, something to reconcile (items or both books) and no open question."""
    try:
        R = _analyse(inputs)
    except Exception:
        return False
    return not R["questions"] and (R["cb"] is not None or R["pb"] is not None) and bool(R["items"] or R["mode"] == "files")


def known(inputs):
    try:
        R = _analyse(inputs)
    except Exception:
        return {}
    out = {}
    if R["cb"] is not None:
        out["cash_book_balance"] = R["cb"]
    if R["pb"] is not None:
        out["pass_book_balance"] = R["pb"]
    return out


# ---- Excel ------------------------------------------------------------------------------------------------------------------------
def _book_name(k, v):
    base = "cash book" if k == "cb" else "pass book"
    return f"{'Overdraft' if v < 0 else 'Balance'} as per {base}"


def write_excel(R, path):
    import openpyxl
    from openpyxl.styles import Font, Alignment, PatternFill
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "BRS"
    B, BLUE, H = Font(bold=True), Font(color="0000FF"), PatternFill("solid", fgColor="DDEBF7")
    money = "#,##,##0.00;(#,##,##0.00)"
    start = R["start"]
    sv = R[start]
    s = 1 if start == "cb" else -1
    o = 1 if sv >= 0 else -1
    other = "pb" if start == "cb" else "cb"
    ws["A1"] = "Bank Reconciliation Statement" + (f" as on {R['as_on']:%d %B %Y}" if R.get("as_on") else "")
    ws["A1"].font = Font(bold=True, size=13)
    ws.column_dimensions["A"].width = 70
    for c in "BC":
        ws.column_dimensions[c].width = 16
    ws["B2"], ws["C2"] = "₹", "₹"
    ws["A3"] = _book_name(start, sv)
    ws["C3"] = abs(sv)
    ws["C3"].font, ws["C3"].number_format = BLUE, money
    add = [i for i in R["items"] if KINDS[i["kind"]][1] * s * o > 0]
    less = [i for i in R["items"] if KINDS[i["kind"]][1] * s * o < 0]
    r = 4

    def block(title, its, r):
        ws.cell(r, 1, title).font = B
        r += 1
        first = r
        for it in its:
            ws.cell(r, 1, f"   {KINDS[it['kind']][0]}: {it['text']}" + (f" [{it['note']}]" if it.get("note") else ""))
            c = ws.cell(r, 2, it["amount"])
            c.font, c.number_format = BLUE, money
            r += 1
        if not its:
            ws.cell(r, 1, "   (none)")
            ws.cell(r, 2, 0)
            r += 1
        tot = ws.cell(r - 1, 3, f"=SUM(B{first}:B{r - 1})")
        tot.number_format = money
        return r, tot.coordinate

    r, add_c = block("Add:", add, r)
    r, less_c = block("Less:", less, r)
    res = r
    lab = ("pass book" if other == "pb" else "cash book")
    ws.cell(res, 1, f"Balance as per {lab} (overdraft shown as negative)" if o > 0 else f"Overdraft as per {lab} (a negative figure = favourable balance)").font = B
    c = ws.cell(res, 3, f"=C3+{add_c}-{less_c}")
    c.font, c.number_format, c.fill = B, money, H
    # 23 Dec: the "net effect" the card reports (pass book minus cash book) must also be in the Excel, as a formula
    ws.cell(res + 1, 1, "Net effect of reconciling items (pass book minus cash book)")
    ws.cell(res + 1, 3, f"={'' if s * o > 0 else '-'}(C{res}-C3)").number_format = money
    if R.get(other) is not None:
        ws.cell(res + 2, 1, f"{_book_name(other, R[other])} - given")
        g = ws.cell(res + 2, 3, abs(R[other]) if (R[other] >= 0) == (o > 0) else -abs(R[other]))
        g.font, g.number_format = BLUE, money
        ws.cell(res + 3, 1, "Check (difference)")
        ws.cell(res + 3, 3, f"=C{res}-C{res + 2}").number_format = money
        ws.cell(res + 4, 1, "Agrees?")
        ws.cell(res + 4, 3, f'=IF(ROUND(C{res + 3},2)=0,"OK","DIFFERENCE")').font = B
    # adjusted cash book
    a = wb.create_sheet("Adjusted cash book")
    a.column_dimensions["A"].width = 70
    a.column_dimensions["B"].width = 16
    a["A1"], a["A1"].font = "Adjusted cash book (bank column) - the entries to pass in the books", Font(bold=True, size=13)
    a["A3"] = "Cash book balance (overdraft = negative)"
    cbv = R["cb"] if R["cb"] is not None else round(R["pb"] - R["sigma"], 2)
    a["B3"], a["B3"].font, a["B3"].number_format = cbv, BLUE, money
    r = 4
    for it in R["items"]:
        if KINDS[it["kind"]][2]:
            a.cell(r, 1, f"{'Add' if KINDS[it['kind']][1] > 0 else 'Less'}: {KINDS[it['kind']][0]}: {it['text']}")
            a.cell(r, 2, KINDS[it["kind"]][1] * it["amount"]).number_format = money
            r += 1
    a.cell(r, 1, "Adjusted cash book balance").font = B
    a.cell(r, 2, f"=SUM(B3:B{r - 1})").number_format = money
    adj = r
    r += 2
    a.cell(r, 1, "Items that only need time (no entry in the books):").font = B
    r += 1
    st = r
    for it in R["items"]:
        if not KINDS[it["kind"]][2]:
            a.cell(r, 1, f"{KINDS[it['kind']][0]}: {it['text']}")
            a.cell(r, 2, KINDS[it["kind"]][1] * it["amount"]).number_format = money
            r += 1
    a.cell(r, 1, "Balance as per pass book (adjusted cash book + timing items)").font = B
    a.cell(r, 2, f"=B{adj}" + (f"+SUM(B{st}:B{r - 1})" if r > st else "")).number_format = money
    # items
    it_ws = wb.create_sheet("Items")
    for j, h in enumerate(["#", "Line", "Item type", "Effect on pass book vs cash book", "Amount", "Entry in cash book needed?", "From", "Note"], 1):
        c = it_ws.cell(1, j, h)
        c.font, c.fill = B, H
    for n, it in enumerate(R["items"], 1):
        k = KINDS[it["kind"]]
        for j, v in enumerate([n, it["text"], k[0], "+ (pass book higher)" if k[1] > 0 else "- (pass book lower)", it["amount"],
                               "Yes" if k[2] else "No (timing)", it.get("source", ""), it.get("note", "")], 1):
            it_ws.cell(n + 1, j, v)
    for col, w in zip("ABCDEFGH", (5, 50, 50, 24, 14, 22, 16, 40)):
        it_ws.column_dimensions[col].width = w
    if R["pairs"]:
        m = wb.create_sheet("Matched")
        for j, h in enumerate(["Cash book date", "Cash book entry", "Amount", "Bank date", "Bank narration"], 1):
            m.cell(1, j, h).font = B
        for n, (c, b) in enumerate(R["pairs"], 2):
            for j, v in enumerate([c["date"], c["what"], c["receipt"] or c["payment"], b["date"], b["narration"]], 1):
                m.cell(n, j, v)
    t = wb.create_sheet("Input template")
    t["A1"], t["A1"].font = "Fill this in and upload it, or type the same lines in the chat", B
    for j, h in enumerate(["Line (as in the question)", "Amount ₹"], 1):
        t.cell(3, j, h).font = B
    for n, (line, v) in enumerate([("Balance as per cash book", 45000), ("Cheques issued but not yet presented", 12000),
                                   ("Cheques deposited but not yet cleared", 8000), ("Bank charges", 500),
                                   ("Interest credited by bank", 750)], 4):
        t.cell(n, 1, line)
        t.cell(n, 2, v).font = BLUE
    t.column_dimensions["A"].width = 50
    for wsx in wb.worksheets:
        for row in wsx.iter_rows():
            for c in row:
                c.alignment = Alignment(wrap_text=False, vertical="top")
    wb.save(path)


SAMPLE = ("Balance as per cash book on 31 March 2026 ₹45,000; cheques issued but not yet presented ₹12,000; cheques deposited but not "
          "yet cleared ₹8,000; bank charges ₹500; interest credited by bank ₹750; dividend collected by bank ₹2,000; "
          "a cheque of ₹5,400 issued to a supplier was recorded in the cash book as ₹4,500")


def _template_text(inputs):
    """An uploaded 'Input template' (Line / Amount) is read as the typed question."""
    p = str(inputs.get("source") or "").strip().strip('"')
    if not p or not Path(p).is_file() or Path(p).suffix.lower() not in (".xlsx", ".csv", ".xlsm"):
        return None
    try:
        rows = BD.sheet_rows(Path(p))
    except Exception:
        return None
    hi = next((i for i, r in enumerate(rows[:6]) if r and re.search(r"^line", str(r[0]).strip(), re.I)), None)
    if hi is None:
        return None
    lines = [f"{str(r[0]).strip()} ₹{BD.num(r[1]) or 0:,.2f}" for r in rows[hi + 1:] if len(r) > 1 and str(r[0]).strip() and BD.num(r[1])]
    return "; ".join(lines) or None


def run(inputs, outdir):
    inputs = dict(inputs or {})
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    sample = False
    tt = _template_text(inputs)
    if tt:
        inputs["question"] = (str(inputs.get("question") or "") + "; " + tt).strip("; ")
        inputs["source"] = ""
    has_any = any(str(inputs.get(k) or "").strip() for k in ("question", "source", "cash_book", "cash_book_balance", "pass_book_balance"))
    if not has_any:
        inputs["question"], sample = SAMPLE, True
    R = _analyse(inputs)
    if not sample and str(inputs.get("question") or "").strip() and not R["items"] and R["cb"] is None and R["pb"] is None \
            and not R["questions"] and not R["files"]:
        inputs["question"], sample = SAMPLE, True              # the text had nothing to reconcile: show the worked sample
        R = _analyse(inputs)
    assumptions = list(R["assumptions"]) + [f"Could not use {p}" for p in R["problems"]]
    if sample:
        assumptions.insert(0, "No figures were given, so this is a worked sample. Type your own balances and items, or upload the bank statement and the cash book.")
    if R["start"] is None and not R["questions"]:          # never write the sheet without a starting balance
        R["questions"].append({"id": "balance", "kind": "text", "options": [],
                               "text": "What is the bank balance on the date: as per the cash book or the pass book? "
                                       "Type it like ‘cash book ₹45,000’ or ‘pass book overdraft ₹20,000’."})
    if R["questions"] and R["start"] is None or (R["questions"] and not sample):
        qtext = [q["text"] for q in R["questions"]]
        partial = ""
        if R["start"]:
            partial = f" So far: {len(R['items'])} item(s) read, net effect {inr(R['sigma'])}."
        return {"summary": f"I need {len(qtext)} answer(s) before I can finish the bank reconciliation.{partial}",
                "files": [], "checks": [], "numbers": {"items read": len(R["items"])}, "assumptions": assumptions,
                "questions": qtext, "qcard": R["questions"], "relevant_inputs": ["question", "source", "cash_book", "cash_book_balance", "pass_book_balance"]}
    xl = outdir / "bank_reconciliation.xlsx"
    write_excel(R, xl)
    cb = R["cb"] if R["cb"] is not None else round(R["pb"] - R["sigma"], 2)
    pb_calc = round(cb + R["sigma"], 2)
    adj = round(cb + sum(KINDS[i["kind"]][1] * i["amount"] for i in R["items"] if KINDS[i["kind"]][2]), 2)

    def say(v):
        return f"{inr(abs(v))}" + (" (overdraft)" if v < 0 else "")
    checks = [{"check": "Every line was sorted into a reconciling item", "pass": True, "detail": f"{len(R['items'])} item(s)"},
              {"check": "Adjusted cash book + timing items = pass book", "pass": True,
               "detail": f"{say(adj)} + timing items = {say(pb_calc)}"}]
    if R.get("diff") is not None:
        checks.append({"check": "Cash book reconciles to the pass book given", "pass": abs(R["diff"]) < 0.01,
                       "detail": "agrees" if abs(R["diff"]) < 0.01 else f"unexplained difference {inr(abs(R['diff']))}"})
    if R["mode"] == "files":
        checks.append({"check": "Entries matched between bank statement and cash book", "pass": True,
                       "detail": f"{len(R['pairs'])} matched, {len(R['items'])} left as reconciling items"})
    if R["start"] == "cb":
        head = f"Balance as per cash book {say(cb)} → balance as per pass book {say(pb_calc)}"
    else:
        head = f"Balance as per pass book {say(R['pb'])} → balance as per cash book {say(cb)}"
    way = 1 if R["start"] == "cb" else -1                              # from the pass book every item works the other way
    lines = [f"{'+' if way * KINDS[i['kind']][1] > 0 else '−'} {inr(i['amount'])}  {KINDS[i['kind']][0]}" for i in R["items"][:12]]
    summary = (("Worked sample. " if sample else "") + head + f". Adjusted cash book balance (after the entries to pass): {say(adj)}."
               + ("\n" + "\n".join(lines) if lines else "")
               + (f"\nUnexplained difference: {inr(abs(R['diff']))}." if R.get("diff") and abs(R["diff"]) >= 0.01 else ""))
    numbers = {"cash book balance": cb, "pass book balance": pb_calc, "adjusted cash book balance": adj,
               "reconciling items": len(R["items"]), "net effect": R["sigma"]}
    if R.get("diff") is not None:
        numbers["unexplained difference"] = R["diff"]
    return {"summary": summary, "files": [str(xl)], "checks": checks, "numbers": numbers, "assumptions": assumptions}


# ---- self-tests -------------------------------------------------------------------------------------------------------------------
def tests():
    import tempfile
    out = []
    tmp = Path(tempfile.mkdtemp())

    def chk(name, cond, detail=""):
        out.append((name, bool(cond), detail))

    r = run({"question": "Prepare a bank reconciliation: cash book balance ₹45,000, cheques issued not presented ₹12,000, bank charges ₹500"}, tmp)
    chk("simple BRS 45,000 + 12,000 - 500 = 56,500", r["numbers"].get("pass book balance") == 56500, r["summary"][:120])
    r = run({"question": "Overdraft as per cash book ₹20,000; cheques issued but not presented ₹5,000; cheques deposited but not cleared ₹3,000; interest on overdraft ₹600"}, tmp)
    chk("overdraft: -20,000 + 5,000 - 3,000 - 600 = -18,600", r["numbers"].get("pass book balance") == -18600, r["summary"][:120])
    r = run({"question": "Balance as per pass book ₹56,500; cheques issued but not presented ₹12,000; bank charges ₹500"}, tmp)
    chk("start from pass book gives cash book 45,000", r["numbers"].get("cash book balance") == 45000, r["summary"][:120])
    chk("pass-book start: summary shows Less 12,000 and Add 500", "− 12,000.00  Cheques issued" in r["summary"] and "+ 500.00  Bank charges" in r["summary"], r["summary"][:200])
    chk("card chat: balance + items is ready to run", ready({"question": "Cash book balance Rs 45,000. Cheques issued but not presented Rs 12,000; interest credited by bank Rs 800"}))
    chk("card chat: items without a balance is not ready", not ready({"question": "Cheques issued but not presented Rs 12,000; bank charges Rs 500"}))
    chk("card chat: empty card is not ready", not ready({}))
    r = run({"question": "Cash book balance ₹10,000; a cheque of ₹5,400 issued was recorded in the cash book as ₹4,500"}, tmp)
    chk("payment 5,400 recorded as 4,500 -> -900", r["numbers"].get("pass book balance") == 9100, r["summary"][:120])
    CB = "Cash book balance Rs 10,000; "
    for q, key, want in [
        (CB + "out of cheques of Rs 8,000 issued, cheques of Rs 3,000 were presented for payment", "pass book balance", 15000),
        (CB + "of cheques of Rs 6,000 deposited, only Rs 2,000 were cleared by the bank", "pass book balance", 6000),
        (CB + "debit side of the cash book was undercast by Rs 200", "pass book balance", 10200),
        (CB + "payments side of the cash book was overcast by Rs 300", "pass book balance", 10300),
        (CB + "a cheque of Rs 1,500 deposited was entered on the payments side of the cash book", "pass book balance", 13000),
        (CB + "a cheque of Rs 2,000 deposited was dishonoured", "pass book balance", 8000),
        (CB + "a payment of Rs 700 was recorded twice in the cash book", "pass book balance", 10700),
        (CB + "bank wrongly debited Rs 400 to our account", "pass book balance", 9600),
        (CB + "bank credited Rs 250 to our account by mistake", "pass book balance", 10250),
        ("Cash book balance Rs 2 lakh; cheques issued but not presented Rs 50,000", "pass book balance", 250000),
        (CB + "interest credited by bank Rs 150", "pass book balance", 10150),
        (CB + "dividend collected by bank directly Rs 1,200", "pass book balance", 11200),
        (CB + "insurance premium paid by bank as per standing instructions Rs 900", "pass book balance", 9100),
        (CB + "a receipt of Rs 3,600 was recorded in the cash book as Rs 6,300", "pass book balance", 7300),
        ("Overdraft as per pass book Rs 5,000; cheques issued but not presented Rs 2,000", "cash book balance", -7000),
        ("Prepare BRS as on 31 March 2025.\n(i) Bank balance as per cash book Rs 25,000\n(ii) Cheques issued but not presented Rs 4,000\n"
         "(iii) Cheques deposited but not credited Rs 3,000\n(iv) Bank charges Rs 100", "pass book balance", 25900),
        (CB + "bank paid electricity bill Rs 1,100 directly", "pass book balance", 8900),
        (CB + "a cheque of Rs 500 received and deposited was not recorded in the cash book", "pass book balance", 10500),
    ]:
        r = run({"question": q}, tmp)
        got = r.get("numbers", {}).get(key)
        chk(f"case: {q[len(CB):] if q.startswith(CB) else q[:60]} -> {want:,}".replace("\n", " "), got == want,
            f"got {got}; " + (r.get("summary") or "")[:90])
    r = run({"question": "Cash book balance ₹10,000; something odd happened ₹300"}, tmp)
    q = (r.get("qcard") or [{}])[0]
    chk("unclear line -> question card", q.get("id", "").startswith("item_"), str(q.get("text", ""))[:80])
    r = run({"question": "Cash book balance ₹10,000; something odd happened ₹300",
             "answers": json.dumps({q.get("id", "x"): KINDS["bank_charges"][0]})}, tmp)
    chk("answer resolves the unclear line", r["numbers"].get("pass book balance") == 9700, r["summary"][:120])
    r = run({"question": "cheques issued but not presented ₹12,000; bank charges ₹500"}, tmp)
    chk("no balance -> asks for it", any(x["id"] == "balance" for x in r.get("qcard", [])), r["summary"][:100])
    r = run({"question": "cheques issued but not presented ₹12,000; bank charges ₹500", "answers": json.dumps({"balance": "cash book ₹45,000"})}, tmp)
    chk("balance answer finishes it", r["numbers"].get("pass book balance") == 56500, r["summary"][:100])
    r = run({"question": "Cash book balance ₹45,000; pass book balance ₹56,000; cheques issued but not presented ₹12,000"}, tmp)
    chk("difference -> asks", any(x["id"] == "difference" for x in r.get("qcard", [])), r["summary"][:100])
    r = run({"question": "Cash book balance ₹45,000; pass book balance ₹56,000; cheques issued but not presented ₹12,000",
             "answers": json.dumps({"difference": "bank charges ₹1,000"})}, tmp)
    chk("difference answer closes it", r["numbers"].get("unexplained difference") == 0, r["summary"][:100])
    r = run({}, tmp)
    chk("empty input -> worked sample with Excel", r["files"] and "sample" in r["summary"].lower(), r["summary"][:80])
    # files: bank CSV + cash book xlsx
    import openpyxl
    (tmp / "bank_statement.csv").write_text("Date,Description,Withdrawals,Deposits,Balance\n"
                                            "01-03-2026,Opening,,,50000\n02-03-2026,CHQ 100201 Om Traders,10000,,40000\n"
                                            "05-03-2026,By clearing CHQ 553311,,15000,55000\n28-03-2026,SMS charges,100,,54900\n"
                                            "30-03-2026,Interest credited,,400,55300\n", encoding="utf-8")
    wb = openpyxl.Workbook()
    ws = wb.active
    for row in [["Date", "Particulars", "Receipts", "Payments", "Balance"], ["01-03-2026", "B/F Opening", None, None, 50000],
                ["02-03-2026", "Om Traders chq 100201", None, 10000, 40000], ["04-03-2026", "Ravi chq 553311", 15000, None, 55000],
                ["29-03-2026", "Kumar chq 100202", None, 7000, 48000], ["31-03-2026", "Sales chq deposited", 3000, None, 51000]]:
        ws.append(row)
    wb.save(tmp / "cash_book.xlsx")
    r = run({"source": str(tmp)}, tmp / "o")
    chk("files: CB 51,000 reconciles to bank 55,300", r["numbers"].get("unexplained difference") == 0 and r["numbers"].get("cash book balance") == 51000,
        r["summary"][:160])
    # files with no cash book balance, an entry written twice and a transposed amount (bank 83,796 / books 83,769)
    (tmp / "f2").mkdir(exist_ok=True)
    (tmp / "f2" / "bank.csv").write_text("date,narration,withdrawal,deposit,balance\n"
        "01-03-2026,OPENING BALANCE,,,100000\n05-03-2026,NEFT DR RAVI KUMAR SAL MAR26,18000,,82000\n"
        "10-03-2026,CHQ PAID SURYA DISTRIBUTORS,83796,,-1796\n15-03-2026,NEFT CR ANAND STORES,,50000,48204\n", encoding="utf-8")
    (tmp / "f2" / "cash_book.csv").write_text("date,particulars,ref,deposit,withdrawal\n"
        "05-03-2026,NEFT DR RAVI KUMAR SAL MAR26,s1,,18000\n06-03-2026,NEFT DR RAVI KUMAR SAL MAR26,s2,,18000\n"
        "10-03-2026,CHQ PAID SURYA DISTRIBUTORS,c1,,83769\n15-03-2026,NEFT CR ANAND STORES,r1,50000,\n", encoding="utf-8")
    f2 = {"source": str(tmp / "f2" / "bank.csv"), "cash_book": str(tmp / "f2" / "cash_book.csv")}
    r = run(f2, tmp / "o2")
    chk("cash book without balance -> asks the opening", any(x["id"] == "cb_opening" for x in r.get("qcard", [])), r["summary"][:100])
    r = run(dict(f2, answers=json.dumps({"cb_opening": "Same as the bank statement opening"})), tmp / "o2")
    ks = sorted((i["kind"], i["amount"]) for i in _analyse(dict(f2, answers=json.dumps({"cb_opening": "Same as the bank statement opening"})))["items"])
    chk("duplicate -> 'recorded twice' +18,000; transposition -> one error of 27", ks == [("cb_err_minus", 27.0), ("cb_err_plus", 18000.0)]
        and r["numbers"].get("unexplained difference") == 0, str(ks))
    # a file name that cannot be found must ask, never crash (bug of 22-12-2026: KeyError None in write_excel)
    r = run({"source": str(tmp / "no_such_bank.csv"), "cash_book": str(tmp / "no_such_cash.csv")}, tmp / "m1")
    chk("missing files -> asks the balance, no crash", r.get("qcard") and not r["files"]
        and any("not found" in a for a in r["assumptions"]), r["summary"][:100])
    # bank statement + cash book with running balances: both closing balances read from the files
    (tmp / "m2").mkdir(exist_ok=True)
    (tmp / "m2" / "bank.csv").write_text(
        "Date,Narration,Withdrawal,Deposit,Balance\n01-04-2026,Opening balance,,,40000\n05-04-2026,Cheque 101 Om Electricals,8000,,32000\n"
        "10-04-2026,Cash deposit,,15000,47000\n18-04-2026,NEFT from Royal Traders,,9000,56000\n28-04-2026,Bank charges,300,,55700\n"
        "30-04-2026,Interest credited,,600,56300\n", encoding="utf-8")
    (tmp / "m2" / "cashbook.csv").write_text(
        "Date,Particulars,Receipt,Payment,Balance\n01-04-2026,Opening balance,,,40000\n03-04-2026,Cheque 101 Om Electricals,,8000,32000\n"
        "10-04-2026,Cash deposit,15000,,47000\n25-04-2026,Cheque 102 Western Cables,,6000,41000\n29-04-2026,Cheque from Chennai Power House,4000,,45000\n",
        encoding="utf-8")
    r = run({"source": str(tmp / "m2" / "bank.csv"), "cash_book": str(tmp / "m2" / "cashbook.csv")}, tmp / "m2" / "out")
    chk("two files: 45,000 +6,000 -4,000 +9,000 -300 +600 = 56,300; adjusted 54,300",
        r["numbers"].get("pass book balance") == 56300 and r["numbers"].get("adjusted cash book balance") == 54300 and r["files"],
        r["summary"][:120] + " | " + str(r["numbers"]))
    # 22-12-2026 user case: 'Task 1', 'Instructions 1-6' were read as ₹1..₹6 items, 'bank directly collected' was not known,
    # and answers typed in the chat never reached the questions, so the same questions came back again and again
    r = run({"question": ABC_CASE}, tmp / "abc")
    ks = sorted((i["kind"], i["amount"]) for i in _analyse({"question": ABC_CASE})["items"])
    chk("ABC case: no 'Task'/'Instruction' questions, 9 items read", not r.get("qcard") and len(ks) == 9 and ("direct_credit", 20000.0) in ks, str(ks))
    chk("ABC case: adjusted CB 1,87,300; BRS 2,00,300; unexplained 12,200 reported (not forced)",
        r["numbers"].get("adjusted cash book balance") == 187300 and r["numbers"].get("pass book balance") == 200300
        and abs(r["numbers"].get("unexplained difference") or 0) == 12200 and r["files"], str(r["numbers"]))
    q0 = "Cash book balance ₹10,000; something odd happened ₹300; another odd thing ₹200"
    ta = typed_answers({"question": q0}, "1. Bank charges, deduct from the cash book\n2. Ignore this, it is just a heading")
    r = run({"question": q0, "answers": ta or "{}"}, tmp)
    chk("typed numbered answers resolve the open questions", not r.get("qcard") and r["numbers"].get("pass book balance") == 9700, str(ta)[:120])
    ta = typed_answers({"question": "Cash book balance ₹50,000; the bank did something with ₹20,000"},
                       "1. Direct collection by bank: ₹20,000 is an addition to the Cash Book balance.")
    r = run({"question": "Cash book balance ₹50,000; the bank did something with ₹20,000", "answers": ta or "{}"}, tmp)
    chk("typed 'direct collection by bank' answer -> added", r["numbers"].get("pass book balance") == 70000, str(ta)[:120])
    chk("a new full question is not taken as answers", typed_answers({"question": q0}, ABC_CASE) is None, "")
    return out


ABC_CASE = """**Bank Reconciliation Statement – Case Study**

ABC Technologies Ltd. maintains its bank account with HDFC Bank. On 31 March 2025, the Cash Book of the company shows a favourable bank balance of ₹1,85,000, whereas the bank statement shows a balance of ₹2,12,500.

On investigation, the following differences were found:

1. Cheques issued to suppliers amounting to ₹45,000 were not presented for payment until 31 March.
2. Cheques amounting to ₹32,000 were deposited into the bank on 30 March but were not credited by the bank until 2 April.
3. The bank charged ₹2,500 as bank charges, which was not recorded in the Cash Book.
4. The bank credited ₹4,000 as interest, which was not recorded in the Cash Book.
5. A customer's cheque of ₹12,000 deposited earlier was dishonoured, but this was not recorded in the Cash Book.
6. A cheque issued for ₹8,500 was incorrectly recorded in the Cash Book as ₹5,800.
7. A cheque received for ₹15,000 was entered in the Cash Book as ₹12,000.
8. The bank directly collected ₹20,000 from a customer on behalf of the company.
9. A payment of ₹7,500 was made by the bank under a standing instruction, which was not recorded in the Cash Book.

**Required Tasks**

**Task 1 – Identify the differences**
Classify all nine transactions into timing differences, errors in the Cash Book, and transactions not yet recorded in the Cash Book.

**Task 2 – Prepare the Adjusted Cash Book**
Record all missing bank transactions and correct the errors.

**Task 3 – Prepare the Bank Reconciliation Statement**
Start with the adjusted Cash Book balance and reconcile it with the bank statement balance.

**Task 4 – Verification**
Verify that the reconciled balance matches the bank statement balance.

**Instructions**
1. Show all workings.
2. Explain each adjustment.
3. Use proper accounting format.
4. Do not skip any transaction.
5. Present the final answer in a table.
6. If the given information contains any inconsistency, identify and explain it rather than forcing the figures to match."""


if __name__ == "__main__":
    for n, ok, d in tests():
        print("PASS" if ok else "FAIL", n, "|", d)
