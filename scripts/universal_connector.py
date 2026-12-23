"""
universal_connector.py - read accounting data from (almost) any source and continue the accounting cycle.

The idea: we cannot write one connector per software (there are thousands). Every system can EXPORT, and every export is
one of a few shapes: a grid (CSV / Excel / text / PDF table), a tree (XML / JSON / API reply) or a database table.
So the connector has four layers:

    1. FETCH   where the data lives  -> local file or folder, web link, Google Sheets link, database URL, Tally (port 9000)
    2. READ    any format            -> tables (csv, tsv, txt, xlsx, json, xml, sqlite, pdf tables)
    3. UNDERSTAND (the team pattern)
         code:  find the header row, sections, group headings, total rows; match column names; read Dr/Cr, ₹, commas, (negatives)
         AI:    only for what code could not work out (e.g. Hindi headings, unknown parties' groups)
         code:  PROVES it: every voucher Dr = Cr, trial balance agrees, bank running balance adds up, ledger opening + entries = closing
         human: anything that still fails
    4. REMEMBER the mapping per source (profiles.json): the next file from the same system needs no AI at all

Then it detects the STAGE (journal, ledgers, trial balance, bank statement, chart of accounts) and hands the data to the
accounting engine from that stage.

    .venv-rag/Scripts/python scripts/universal_connector.py <file | folder | URL | sqlite:///db | tally://localhost:9000>
    .venv-rag/Scripts/python scripts/universal_connector.py --test [--fresh]     # the 11-format benchmark
"""

import csv
import hashlib
import io
import json
import re
import sqlite3
import sys
import time
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import accounts_engine as E     # noqa: E402

PROJECT = Path(__file__).resolve().parents[1]
RES = PROJECT / "results" / "connector"
CACHE = RES / "cache"
PROFILES = RES / "profiles.json"
GROUP_MEMORY = RES / "account_groups.json"          # account groups proved right before (so the AI is not asked twice)
TESTS = PROJECT / "data" / "synthetic" / "sri_lakshmi_electricals" / "connector_tests"
GROUPS = [g for g in E.GROUPS if g != "Closing Accounts"]
FIELDS = ["date", "voucher", "vtype", "account", "debit", "credit", "amount", "drcr", "narration", "group", "balance",
          "withdrawal", "deposit", "opening", "party", "cancelled"]

# ---- 1. FETCH -------------------------------------------------------------------------------------------------------
TALLY_DAYBOOK = """<ENVELOPE><HEADER><VERSION>1</VERSION><TALLYREQUEST>Export</TALLYREQUEST><TYPE>Data</TYPE><ID>Day Book</ID></HEADER>
<BODY><DESC><STATICVARIABLES><SVEXPORTFORMAT>$$SysName:XML</SVEXPORTFORMAT><SVFROMDATE>{f}</SVFROMDATE><SVTODATE>{t}</SVTODATE>
</STATICVARIABLES></DESC></BODY></ENVELOPE>"""


def fetch(source, workdir=None):
    """Return a list of local files for any source."""
    workdir = Path(workdir or RES / "downloads")
    s = str(source)
    if s.startswith(("http://", "https://")):
        import requests
        workdir.mkdir(parents=True, exist_ok=True)
        m = re.search(r"docs\.google\.com/spreadsheets/d/([\w-]+)", s)
        url = f"https://docs.google.com/spreadsheets/d/{m.group(1)}/export?format=xlsx" if m else s
        r = requests.get(url, timeout=60, headers={"User-Agent": "finance-research-client"})
        r.raise_for_status()
        ext = ".xlsx" if m else (Path(url.split("?")[0]).suffix or {"application/json": ".json", "text/csv": ".csv"}.get(
            r.headers.get("content-type", "").split(";")[0], ".txt"))
        p = workdir / (hashlib.md5(s.encode()).hexdigest()[:10] + ext)
        p.write_bytes(r.content)
        return [p]
    if s.startswith("tally://"):                          # Tally Prime / ERP 9 with the XML server switched on (F1 > Settings > Connectivity)
        import requests
        host = s[len("tally://"):] or "localhost:9000"
        body = TALLY_DAYBOOK.format(f="1-Apr-2025", t="31-Mar-2026")
        r = requests.post(f"http://{host}", data=body.encode("utf-8"), timeout=120)
        workdir.mkdir(parents=True, exist_ok=True)
        p = workdir / "tally_daybook.xml"
        p.write_bytes(r.content)
        return [p]
    if s.startswith("sqlite:///"):
        return [Path(s[len("sqlite:///"):])]
    if re.match(r"^(postgresql|mysql|mssql|oracle)(\+\w+)?://", s):
        return [s]                                          # read by SQLAlchemy in read_any
    p = Path(s)
    if p.is_dir():
        return sorted(x for x in p.rglob("*") if x.is_file() and x.suffix.lower() in READERS and x.name != "answer_key.json")
    return [p]


# ---- 2. READ ----------------------------------------------------------------------------------------------------------
def _grid_csv(p):
    raw = Path(p).read_bytes()
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    try:
        dialect = csv.Sniffer().sniff(text[:5000], delimiters=",\t;|")
        sep = dialect.delimiter
    except csv.Error:
        sep = ","
    rows = list(csv.reader(io.StringIO(text), delimiter=sep))
    return [{"name": Path(p).name, "grid": rows, "structured": False}]


def _grid_xlsx(p):
    from openpyxl import load_workbook
    wb = load_workbook(p, data_only=True, read_only=True)
    out = []
    for ws in wb.worksheets:
        rows = [["" if v is None else (v.date().isoformat() if isinstance(v, datetime) else v) for v in r] for r in ws.iter_rows(values_only=True)]
        if any(any(str(c).strip() for c in r) for r in rows):
            out.append({"name": f"{Path(p).name}:{ws.title}", "grid": rows, "structured": False})
    return out


def _leaves(el):
    d = {k: v for k, v in el.attrib.items()}
    for c in el:
        if len(c) == 0 and (c.text or "").strip():
            d[c.tag] = c.text.strip()
    return d


def _tables_xml(p):
    root = ET.parse(p).getroot()
    count = Counter()
    for el in root.iter():
        if len(_leaves(el)) >= 2:
            count[el.tag] += 1
    rec = {t for t, n in count.items() if n >= 2}
    tables = defaultdict(list)

    def walk(el, inside):
        if el.tag in rec and not inside:
            base = _leaves(el)
            kids = [c for c in el.iter() if c is not el and c.tag in rec]
            if kids:
                for k in kids:
                    tables[el.tag].append(base | _leaves(k))
            else:
                tables[el.tag].append(base)
            return
        for c in el:
            walk(c, inside)
    walk(root, False)
    return [{"name": f"{Path(p).name}:{t}", "frame": pd.DataFrame(rows), "structured": True} for t, rows in tables.items()]


def _tables_json(p):
    data = json.loads(Path(p).read_text(encoding="utf-8-sig"))
    found = []

    def walk(x, name):
        if isinstance(x, list) and x and all(isinstance(i, dict) for i in x):
            rows = []
            for i in x:
                base = {k: v for k, v in i.items() if not isinstance(v, (list, dict))}
                kids = [v for v in i.values() if isinstance(v, list) and v and all(isinstance(j, dict) for j in v)]
                if kids:
                    rows += [base | {k: v for k, v in j.items() if not isinstance(v, (list, dict))} for j in kids[0]]
                else:
                    rows.append(base)
            found.append({"name": f"{Path(p).name}:{name}", "frame": pd.DataFrame(rows), "structured": True})
        elif isinstance(x, dict):
            for k, v in x.items():
                walk(v, k)
    walk(data, "root")
    return found


def _tables_sqlite(p):
    c = sqlite3.connect(p)
    names = [r[0] for r in c.execute("select name from sqlite_master where type='table'")]
    out = [{"name": f"{Path(p).name}:{n}", "frame": pd.read_sql(f'select * from "{n}"', c), "structured": True} for n in names]
    c.close()
    return out


def _tables_pdf(p):
    import fitz
    out = []
    for i, page in enumerate(fitz.open(p)):
        for j, t in enumerate(page.find_tables().tables):
            out.append({"name": f"{Path(p).name}:p{i + 1}t{j + 1}", "grid": [[c or "" for c in r] for r in t.extract()], "structured": False})
    return out


READERS = {".csv": _grid_csv, ".tsv": _grid_csv, ".txt": _grid_csv, ".xlsx": _grid_xlsx, ".xlsm": _grid_xlsx, ".xml": _tables_xml,
           ".json": _tables_json, ".sqlite": _tables_sqlite, ".db": _tables_sqlite, ".pdf": _tables_pdf}


def read_any(p):
    if isinstance(p, str) and "://" in p:
        import sqlalchemy
        eng = sqlalchemy.create_engine(p)
        names = sqlalchemy.inspect(eng).get_table_names()
        return [{"name": n, "frame": pd.read_sql_table(n, eng), "structured": True} for n in names]
    fn = READERS.get(Path(p).suffix.lower())
    if not fn:
        raise ValueError(f"no reader for {p}")
    return fn(p)


# ---- 3a. grid -> table (code) -------------------------------------------------------------------------------------------
def s(x):
    return "" if x is None or (isinstance(x, float) and x != x) else str(x).strip()


def is_num(x):
    return bool(re.fullmatch(r"\(?-?[₹]?\s*[\d,]+(\.\d+)?\)?(\s*(dr|cr))?", s(x).lower().replace("rs.", "").replace("rs", "").strip())) if s(x) else False


def is_dateish(x):
    v = s(x)
    return bool(re.fullmatch(r"\d{1,4}[-/.]\d{1,2}[-/.]\d{2,4}|\d{8}", v))


def grid_to_frame(grid):
    """Find the header row, split repeated-header sections (ledger reports), lift group-heading rows into a column."""
    rows = [[s(c) for c in r] for r in grid]
    width = max((len(r) for r in rows), default=0)
    rows = [r + [""] * (width - len(r)) for r in rows]
    norm = [tuple(c.lower() for c in r) for r in rows]

    def header_score(i):
        r = rows[i]
        text = [c for c in r if c and not is_num(c) and not is_dateish(c)]
        if len(text) < 2:
            return -1
        nxt = rows[i + 1: i + 6]
        data_like = sum(1 for n in nxt for c in n if is_num(c) or is_dateish(c))
        return len(text) * 2 + min(data_like, 10)
    cand = [(header_score(i), -i, i) for i in range(min(len(rows) - 1, 30))]
    best = max(cand)[2] if cand else 0
    head = rows[best]
    repeats = [i for i, n in enumerate(norm) if n == norm[best]]
    info = {"header_row": best + 1, "sections": len(repeats) > 1}
    records = []
    if len(repeats) > 1:                                    # ledger report: one section per account
        for k, h in enumerate(repeats):
            title = ""
            for j in range(h - 1, -1, -1):
                filled = [c for c in rows[j] if c]
                if len(filled) == 1:
                    title = re.sub(r"^(account|ledger|a/c|name)\s*[:\-]\s*", "", filled[0], flags=re.I).strip()
                    break
            end = repeats[k + 1] if k + 1 < len(repeats) else len(rows)
            for r in rows[h + 1: end]:
                if any(r) and not (sum(1 for c in r if c) == 1 and r[0] and r is not rows[end - 1] and re.match(r"(account|ledger|a/c)\s*[:\-]", r[0], re.I)):
                    records.append(r + [title, ""])
    else:
        heading = ""
        for r in rows[best + 1:]:
            filled = [c for c in r if c]
            if not filled:
                continue
            if len(filled) == 1 and r[0] and not is_num(r[0]):
                heading = r[0]                               # a group heading such as "Sundry Debtors"
                continue
            records.append(r + ["", heading])
    cols, seen = [], Counter()
    for c in head + ["__section", "__heading"]:
        c = c or f"col{len(cols) + 1}"
        seen[c] += 1
        cols.append(c if seen[c] == 1 else f"{c}_{seen[c]}")
    df = pd.DataFrame(records, columns=cols)
    for c in ("__section", "__heading"):
        if c in df and not df[c].astype(str).str.strip().any():
            df = df.drop(columns=c)
    return df, info


# ---- 3b. column mapping by code ------------------------------------------------------------------------------------------
FULL = {
    "date": ["date", "postingdate", "journaldate", "voucherdate", "txndate", "transactiondate", "vchdate", "entrydate", "dated", "invoicedate"],
    "voucher": ["vouchernumber", "voucherno", "vchno", "journalnumber", "journalentry", "journalno", "entryno", "entrynumber", "docno",
                "documentno", "documentnumber", "transactionid", "jvno"],
    "vtype": ["vouchertypename", "vouchertype", "vchtype", "journaltype", "transactiontype"],
    "account": ["ledgername", "account", "accountname", "ledger", "glaccount", "accounthead", "ledgeraccount", "particulars", "name"],
    "debit": ["debit", "debitamount", "dramount", "dramt", "debitrs", "debitinr", "dr"],
    "credit": ["credit", "creditamount", "cramount", "cramt", "creditrs", "creditinr", "cr"],
    "amount": ["amount", "amt", "value", "amountrs", "amountinr", "transactionamount"],
    "drcr": ["drcr", "isdeemedpositive", "debitcredit", "dc", "side", "drorcr"],
    "narration": ["narration", "notes", "description", "remarks", "label", "memo", "details", "remark", "particulars"],
    "group": ["parent", "group", "under", "accountgroup", "parentgroup", "undergroup", "grp", "accounttype", "__heading"],
    "balance": ["balance", "closingbalance", "runningbalance", "netbalance"],
    "withdrawal": ["withdrawalamt", "withdrawal", "withdrawals", "withdrawalamount", "paidout", "debitamt"],
    "deposit": ["depositamt", "deposit", "deposits", "depositamount", "paidin", "creditamt"],
    "opening": ["openingbalance", "opening"],
    "party": ["partner", "party", "partyname", "customer", "supplier", "vendor"],
    "cancelled": ["iscancelled", "cancelled", "isdeleted", "void"],
}
TOK = {"date": {"date", "dt", "dated"}, "voucher": {"voucher", "vch", "ref", "doc", "jv", "entry"}, "account": {"account", "ledger", "acct", "head"},
       "debit": {"debit", "dr"}, "credit": {"credit", "cr"}, "amount": {"amount", "amt"}, "narration": {"narration", "remarks", "memo", "description"},
       "group": {"group", "grp", "parent", "under"}, "balance": {"balance", "bal"}, "withdrawal": {"withdrawal"}, "deposit": {"deposit"}}
ORDER = ["date", "voucher", "vtype", "account", "withdrawal", "deposit", "debit", "credit", "balance", "drcr", "amount", "narration", "group",
         "opening", "party", "cancelled"]


def nkey(c):
    return re.sub(r"[^a-z0-9_]", "", str(c).lower()).replace("_", "")


def code_mapping(df, info):
    cols = list(df.columns)
    m = {}
    if "__section" in cols:
        m["account"] = "__section"
    if "__heading" in cols:
        m["group"] = "__heading"
    for f in ORDER:                                    # pass 1: whole-name matches, in priority order of synonyms
        if f in m:
            continue
        for syn in FULL.get(f, []):
            hit = [c for c in cols if c not in m.values() and nkey(c) == syn]
            if hit:
                m[f] = hit[0]
                break
    for f in ORDER:                                    # pass 2: word matches ("ledger_nm", "txn_dt", "dr_amt")
        if f in m or f not in TOK:
            continue
        for c in cols:
            if c in m.values():
                continue
            toks = set(re.findall(r"[a-z]+", re.sub(r"([a-z])([A-Z])", r"\1 \2", str(c)).lower()))
            if toks & TOK[f]:
                m[f] = c
                break
    if m.get("account") == "__section" and "narration" not in m:
        part = [c for c in cols if nkey(c) == "particulars"]
        if part:
            m["narration"] = part[0]
    # value checks: a date column must look like dates, amount columns like numbers
    for f in ("date",):
        if f in m and m[f] in df and df[m[f]].astype(str).head(50).map(lambda v: bool(parse_date(v))).mean() < 0.5:
            m.pop(f)
    for f in ("debit", "credit", "amount", "withdrawal", "deposit"):
        if f in m and m[f] in df:
            vals = df[m[f]].astype(str).str.strip()
            vals = vals[vals != ""].head(80)
            if len(vals) and vals.map(lambda v: num(v) is not None).mean() < 0.8:
                m.pop(f)
    return m


def kind_of(m, info, df):
    has = lambda *f: all(x in m for x in f)
    amounts = any(x in m for x in ("debit", "credit", "amount"))
    if info.get("sections") and (amounts or "balance" in m):
        return "ledger"
    if has("date", "balance") and ("withdrawal" in m or "deposit" in m):
        return "bank_statement"
    if has("account", "group") and not amounts and "balance" not in m:
        return "chart_of_accounts"
    if has("date", "account") and (has("debit", "credit") or "amount" in m):
        return "journal"
    if "account" in m and (has("debit", "credit") or "balance" in m or "amount" in m) and "date" not in m:
        return "trial_balance"
    return "unknown"


# ---- value parsing ------------------------------------------------------------------------------------------------------
def num(x):
    v = s(x)
    if v in ("", "-", "--", "nil", "Nil"):
        return 0.0
    if isinstance(x, (int, float)) and not isinstance(x, bool):
        return float(x)
    t = v.lower().replace("₹", "").replace("inr", "").replace("rs.", "").replace("rs", "").replace(",", "").replace(" ", "")
    sign = 1
    if t.endswith("dr"):
        t = t[:-2]
    elif t.endswith("cr"):
        t, sign = t[:-2], -1
    if t.startswith("(") and t.endswith(")"):
        t, sign = t[1:-1], -sign
    try:
        return sign * float(t)
    except ValueError:
        return None


def parse_date(x):
    if isinstance(x, (datetime, date)):
        return x if isinstance(x, date) and not isinstance(x, datetime) else x.date()
    v = s(x)
    if not v:
        return None
    try:
        if re.fullmatch(r"\d{8}", v):
            return date(int(v[:4]), int(v[4:6]), int(v[6:]))
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}.*", v):
            return date.fromisoformat(v[:10])
        if re.fullmatch(r"\d{5}(\.0+)?", v) and 30000 < float(v) < 60000:
            return date(1899, 12, 30) + timedelta(days=int(float(v)))
        m = re.fullmatch(r"(\d{1,2})[-/.](\d{1,2}|[A-Za-z]{3})[-/.](\d{2,4})", v)
        if m:
            d_, mo, y = m.groups()
            mo = int(mo) if mo.isdigit() else datetime.strptime(mo.title(), "%b").month
            y = int(y) + (2000 if len(y) == 2 else 0)
            return date(y, mo, int(d_))
    except (ValueError, OverflowError):
        return None
    return None


def side_flag(x):
    v = s(x).lower()
    if v in ("dr", "d", "debit", "yes", "y", "true", "1", "नामे"):
        return 1
    if v in ("cr", "c", "credit", "no", "n", "false", "0", "जमा"):
        return -1
    return 0


# ---- 3c. AI (only where code could not decide) --------------------------------------------------------------------------
_A = None


def brain():
    global _A
    if _A is None:
        import agent as A
        A.BRAINS["connector"] = ("gemini", "gemini-3.5-flash-lite")      # agent.py looks this up even when a chain exists
        A.CHAINS["connector"] = [("gemini", "gemini-3.5-flash-lite"), ("groq", "openai/gpt-oss-20b"), ("gemini", "gemini-3-flash-preview")]
        _A = A
    return _A


def ask_json(system, user, tag, fresh=False):
    CACHE.mkdir(parents=True, exist_ok=True)
    cf = CACHE / f"{tag}-{hashlib.md5((system + user).encode()).hexdigest()[:16]}.json"
    if cf.exists() and not fresh:
        rec = json.loads(cf.read_text(encoding="utf-8"))
        return _parse(rec["raw"]), rec, True
    A = brain()
    t0 = time.perf_counter()
    try:
        msg, usage = A.call_brain("connector", [{"role": "system", "content": system}, {"role": "user", "content": user}], tools=False)
        raw, err = re.sub(r"<think>.*?</think>", "", A.clean(msg.get("content")), flags=re.S), ""
    except Exception as e:
        raw, usage, err = "", {}, f"{type(e).__name__}: {str(e)[:200]}"
    rec = {"raw": raw[:8000], "error": err, "provider": A.LAST_PROVIDER.get("connector", ""), "seconds": round(time.perf_counter() - t0, 1)}
    if not err:
        cf.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
    return _parse(raw), rec, False


def _parse(raw):
    m = re.search(r"\{.*\}|\[.*\]", raw or "", re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return None


MAP_SYS = """You read one table exported from an accounting system (any software, any language) and say what each column is.
Standard fields: date, voucher (voucher/entry/document number), vtype (voucher type), account (ledger / account name), debit, credit,
amount (one amount column), drcr (column saying Dr/Cr or debit/credit), narration, group (account group / parent), balance,
withdrawal, deposit (bank statements), opening (opening balance), party, cancelled.
Table kinds: journal (one row per debit or credit line, with dates), ledger (account-wise report with running balance),
trial_balance (one row per account, no dates), bank_statement, chart_of_accounts (accounts with their groups), other.
Answer ONLY JSON: {"kind": "...", "mapping": {"field": "exact column name", ...}, "positive_amount_means": "debit" | "credit" | null}
Use only column names that are given. Leave out fields that are not there."""

GROUP_SYS = """You classify ledger accounts of an Indian business into Schedule III groups.
Allowed groups: """ + "; ".join(GROUPS) + """.
Parties: a customer is Trade Receivables, a supplier is Trade Payables. Input GST is Other Current Assets, output GST is Other Current Liabilities.
Answer ONLY a JSON array: [{"account": "exact name", "group": "one allowed group"}, ...]"""


def ai_mapping(table, df, fresh=False):
    sample = df.head(8).astype(str).to_dict("records")
    user = f"Table name: {table}\nColumns: {json.dumps(list(df.columns), ensure_ascii=False)}\nFirst rows: {json.dumps(sample, ensure_ascii=False)[:3500]}"
    data, rec, cached = ask_json(MAP_SYS, user, "map", fresh)
    if not isinstance(data, dict):
        return None, rec, cached
    m = {f: c for f, c in (data.get("mapping") or {}).items() if f in FIELDS and c in df.columns}
    return {"kind": data.get("kind"), "mapping": m, "positive": data.get("positive_amount_means")}, rec, cached


# ---- 3d. convert + PROVE (code) -------------------------------------------------------------------------------------------
TOTAL_ROW = re.compile(r"^\s*(grand\s+)?total\b|^\s*closing balance\b|^\s*opening balance\b", re.I)


def to_journal(df, m, positive="debit"):
    rows = []
    for r in df.to_dict("records"):
        if "cancelled" in m and side_flag(r.get(m["cancelled"])) == 1:
            continue
        acc = s(r.get(m.get("account")))
        if not acc or TOTAL_ROW.match(acc):
            continue
        if "debit" in m and "credit" in m:
            dr, cr = num(r.get(m["debit"])) or 0.0, num(r.get(m["credit"])) or 0.0
        elif "amount" in m:
            a = num(r.get(m["amount"])) or 0.0
            f = side_flag(r.get(m["drcr"])) if "drcr" in m else 0
            if f:
                a = abs(a) * f
            elif positive == "credit":
                a = -a
            dr, cr = (a, 0.0) if a > 0 else (0.0, -a)
        else:
            continue
        if not dr and not cr:
            continue
        rows.append({"entry_id": s(r.get(m.get("voucher"))) or "ALL", "date": parse_date(r.get(m.get("date"))), "account": acc,
                     "debit": round(abs(dr), 2) if dr >= 0 else 0.0, "credit": round(cr if dr >= 0 else cr - dr, 2),
                     "narration": s(r.get(m.get("narration")))[:80], "group_src": s(r.get(m.get("group")))})
    return pd.DataFrame(rows, columns=["entry_id", "date", "account", "debit", "credit", "narration", "group_src"])


def prove_journal(j):
    if j.empty:
        return ["no lines"]
    bad = j.groupby("entry_id").apply(lambda g: round(g.debit.sum() - g.credit.sum(), 2), include_groups=False)
    bad = bad[bad.abs() > 0.01]
    issues = [f"{len(bad)} vouchers where debit is not equal to credit (e.g. {', '.join(map(str, bad.index[:3]))})"] if len(bad) else []
    if j.date.isna().mean() > 0.05:
        issues.append(f"{int(j.date.isna().sum())} lines without a readable date")
    return issues


def to_balances(df, m, kind):
    """trial balance or ledger -> {account: balance (Dr +)} and source group per account."""
    bal, grp = {}, {}
    if kind == "ledger":
        for acc, g in df.groupby(m["account"], sort=False):
            acc = s(acc)
            if not acc:
                continue
            nar = g[m["narration"]].astype(str) if "narration" in m else pd.Series([""] * len(g), index=g.index)
            close = g[nar.str.match(r"\s*closing balance", case=False)]
            open_ = g[nar.str.match(r"\s*opening balance", case=False)]
            body = g[~nar.str.match(r"\s*(closing|opening) balance", case=False)]
            o = 0.0
            if len(open_):
                r = open_.iloc[0]
                o = (num(r.get(m.get("debit"))) or 0) - (num(r.get(m.get("credit"))) or 0) if "debit" in m else (num(r.get(m.get("balance"))) or 0)
            moves = sum((num(r.get(m.get("debit"))) or 0) - (num(r.get(m.get("credit"))) or 0) for r in body.to_dict("records")) if "debit" in m else 0
            computed = round(o + moves, 2)
            stated = num(close.iloc[0].get(m["balance"])) if len(close) and "balance" in m else None
            bal[acc] = {"computed": computed, "stated": stated}
        return bal, grp
    for r in df.to_dict("records"):
        acc = s(r.get(m.get("account")))
        if not acc or TOTAL_ROW.match(acc):
            continue
        if "debit" in m and "credit" in m:
            v = (num(r.get(m["debit"])) or 0) - (num(r.get(m["credit"])) or 0)
        elif "balance" in m:
            v = num(r.get(m["balance"])) or 0
        else:
            v = num(r.get(m["amount"])) or 0
            f = side_flag(r.get(m["drcr"])) if "drcr" in m else 0
            v = abs(v) * f if f else v
        bal[acc] = round(bal.get(acc, 0) + v, 2)
        if "group" in m and s(r.get(m["group"])):
            grp[acc] = s(r.get(m["group"]))
    return bal, grp


def prove_balances(bal, kind, df=None, m=None):
    issues = []
    if kind == "ledger":
        diff = {a: v for a, v in bal.items() if v["stated"] is not None and abs(v["stated"] - v["computed"]) > 0.01}
        if diff:
            issues.append(f"{len(diff)} ledgers where opening + entries does not equal the closing balance shown")
        return issues
    tot = round(sum(bal.values()), 2)
    if abs(tot) > 0.01:
        issues.append(f"trial balance does not agree: difference {tot:,.2f}")
    if df is not None and m and "debit" in m:
        tr = df[df[m["account"]].astype(str).str.match(TOTAL_ROW)]
        if len(tr):
            st = num(tr.iloc[-1][m["debit"]]) or 0
            mine = round(sum(v for v in bal.values() if v > 0), 2)
            if abs(st - mine) > 0.01:
                issues.append(f"debit total {mine:,.2f} differs from the total shown in the file {st:,.2f}")
    return issues


def prove_bank(df, m):
    prev, bad, n = None, 0, 0
    for r in df.to_dict("records"):
        b = num(r.get(m["balance"]))
        if b is None or s(r.get(m["balance"])) == "":
            continue
        dep = num(r.get(m.get("deposit"))) or 0 if "deposit" in m else 0
        wd = num(r.get(m.get("withdrawal"))) or 0 if "withdrawal" in m else 0
        if prev is not None and abs(prev + dep - wd - b) > 0.01:
            bad += 1
        prev, n = b, n + 1
    return ([f"{bad} lines where the running balance does not add up"] if bad else []), n, prev


# ---- 3e. account groups (code facts first, AI for the rest) -----------------------------------------------------------------
SRC_GROUP = {"sundry debtors": ["Trade Receivables"], "sundry creditors": ["Trade Payables"], "sales accounts": ["Revenue from Operations"],
             "purchase accounts": ["Purchases of Stock-in-Trade"], "direct expenses": ["Direct Expenses"], "direct incomes": ["Revenue from Operations"],
             "indirect expenses": ["Other Expenses", "Employee Benefits Expense", "Finance Costs", "Depreciation and Amortisation Expense"],
             "indirect incomes": ["Other Income"], "fixed assets": ["Property, Plant and Equipment"], "capital account": ["Owner's Capital"],
             "reserves & surplus": ["Owner's Capital"], "secured loans": ["Long-term Borrowings"], "unsecured loans": ["Long-term Borrowings"],
             "loans (liability)": ["Long-term Borrowings"], "bank od a/c": ["Short-term Borrowings"], "bank occ a/c": ["Short-term Borrowings"],
             "duties & taxes": ["Other Current Assets", "Other Current Liabilities"], "current liabilities": ["Other Current Liabilities"],
             "provisions": ["Short-term Provisions"], "bank accounts": ["Cash and Cash Equivalents"], "cash-in-hand": ["Cash and Cash Equivalents"],
             "stock-in-hand": ["Inventories", "Changes in Inventories"], "loans & advances (asset)": ["Short-term Loans and Advances"],
             "current assets": ["Other Current Assets"], "deposits (asset)": ["Other Current Assets"]}
NAME_RULES = [(r"input\s*(c|s|i)?gst|gst input|gst cash ledger|tds receivable|prepaid", "Other Current Assets"),
              (r"output\s*(c|s|i)?gst|gst payable|tds payable|outstanding|accrued|payable", "Other Current Liabilities"),
              (r"bank charge|interest on|interest paid|loan interest|processing fee", "Finance Costs"),
              (r"\bbank\b|\bcash\b", "Cash and Cash Equivalents"), (r"sales? return|^sales\b|revenue|turnover", "Revenue from Operations"),
              (r"purchase", "Purchases of Stock-in-Trade"), (r"opening stock", "Changes in Inventories"), (r"closing stock|stock", "Inventories"),
              (r"capital|drawings", "Owner's Capital"), (r"term loan|loan from|secured loan", "Long-term Borrowings"),
              (r"salar|wage|bonus|staff|provident|\besi\b", "Employee Benefits Expense"), (r"interest income|discount received|commission received", "Other Income"),
              (r"interest|bank charge", "Finance Costs"), (r"depreciation", "Depreciation and Amortisation Expense"),
              (r"computer|furniture|machinery|vehicle|building|equipment|fixtures", "Property, Plant and Equipment"),
              (r"rent|electric|telephone|internet|advertis|repair|postage|courier|insurance|carriage|professional|travel|printing|stationery|audit|round off|fees|welfare", "Other Expenses")]
NATURE = {g: E.GROUPS[g][0] for g in GROUPS}


def bare(a):
    return re.sub(r"^\s*[\d.]+[\s.\-:]+", "", re.sub(r"\s+-\s+[A-Z]{2,6}$", "", a))      # "4010 Sales" / "Sales - SLE" -> "Sales"


def pairs_from_journal(j):
    out = []
    for _, g in j.groupby("entry_id"):
        accs = set(g.account)
        for x in g.itertuples():
            out.append((x.account, accs - {x.account}, x.debit > 0))
    return out


def pairs_from_ledger(df, m):
    if "narration" not in m:
        return []
    out = []
    for r in df.to_dict("records"):
        other = s(r.get(m["narration"]))
        if other and not re.match(r"\s*(opening|closing) balance|as per details", other, re.I):
            out.append((s(r.get(m["account"])), {other}, (num(r.get(m.get("debit"))) or 0) > 0))
    return out


def code_groups(accounts, balances, src_group, pairs=None):
    """Return {account: group} for what code can decide, plus the facts it found for the rest."""
    out, facts = {}, {}
    for a in accounts:
        sg = src_group.get(a, "").strip().lower()
        if sg:
            cands = [g for g in GROUPS if g.lower() == sg] or SRC_GROUP.get(sg, [])
            if len(cands) == 1:
                out[a] = cands[0]
                continue
            if set(cands) == {"Other Current Assets", "Other Current Liabilities"}:
                out[a] = "Other Current Assets" if balances.get(a, 0) > 0 else "Other Current Liabilities"   # Duties & Taxes: debit balance = credit receivable
                continue
            if "Inventories" in cands:
                out[a] = "Changes in Inventories" if "opening" in a.lower() else "Inventories"
                continue
            if cands:
                hit = next((g for rx, g in NAME_RULES if re.search(rx, a, re.I) and g in cands), None)
                out[a] = hit or cands[0]
                continue
        hit = next((g for rx, g in NAME_RULES if re.search(rx, bare(a), re.I)), None)
        if hit:
            out[a] = hit
    if pairs:                                                # parties: what are they billed with? (sales -> customer, purchases/expenses -> supplier)
        known = dict(out)
        by_acc = defaultdict(list)
        for a, others, is_dr in pairs:
            by_acc[a].append((others, is_dr))
        for a in [x for x in accounts if x not in out]:
            score, seen = Counter(), Counter()
            for others, is_dr in by_acc.get(a, [])[:200]:
                og = {known.get(x) for x in others}
                seen.update(o for o in og if o)
                if "Revenue from Operations" in og:
                    score["Trade Receivables" if is_dr else "Trade Payables"] += 1
                elif {"Purchases of Stock-in-Trade", "Other Expenses", "Property, Plant and Equipment"} & og and not is_dr:
                    score["Trade Payables"] += 1
            if score:
                out[a] = score.most_common(1)[0][0]
            else:
                facts[a] = f"balance {balances.get(a, 0):,.2f} ({'Dr' if balances.get(a, 0) >= 0 else 'Cr'}); appears with: {', '.join(sorted(seen)) or 'nothing known'}"
    for a in accounts:
        if a not in out and a not in facts:
            facts[a] = f"balance {balances.get(a, 0):,.2f} ({'Dr' if balances.get(a, 0) >= 0 else 'Cr'})"
    return out, facts


def ai_groups(accounts, facts=None, src_group=None, fresh=False):
    if not accounts:
        return {}, 0
    out, calls = {}, 0
    for i in range(0, len(accounts), 60):
        part = accounts[i:i + 60]
        items = [{"account": a, "source_group": (src_group or {}).get(a, ""), "facts": (facts or {}).get(a, "")} for a in part]
        data, rec, cached = ask_json(GROUP_SYS, json.dumps(items, ensure_ascii=False), "groups", fresh)
        calls += 1
        for x in data if isinstance(data, list) else []:
            if isinstance(x, dict) and x.get("account") in part and x.get("group") in GROUPS:
                out[x["account"]] = x["group"]
    return out, calls


def nature_fit(bal, groups):
    """How many accounts sit on their natural side (assets/expenses Dr, liabilities/income Cr)."""
    ok = 0
    for a, v in bal.items():
        n = NATURE.get(groups.get(a, ""))
        if n in ("asset", "expense") and v > 0 or n in ("liability", "income", "equity") and v < 0:
            ok += 1
    return ok


# ---- 4. REMEMBER ----------------------------------------------------------------------------------------------------------
def signature(df):
    return hashlib.md5("|".join(nkey(c) for c in df.columns).encode()).hexdigest()[:12]


def load_profiles():
    return json.loads(PROFILES.read_text(encoding="utf-8")) if PROFILES.exists() else {}


def save_profile(sig, prof):
    p = load_profiles()
    p[sig] = prof
    RES.mkdir(parents=True, exist_ok=True)
    PROFILES.write_text(json.dumps(p, indent=1, ensure_ascii=False), encoding="utf-8")


# ---- the pipeline ------------------------------------------------------------------------------------------------------------
def understand(src, method="team", fresh=False, use_profiles=True):
    """method: 'code' (no AI), 'ai' (AI decides, no proof), 'team' (code -> AI for gaps -> code proves -> human)."""
    files = fetch(src)
    tables = []
    for f in files:
        for t in read_any(f):
            if t["structured"]:
                df, info = t["frame"].copy(), {"header_row": None, "sections": False}
                df.columns = [str(c) for c in df.columns]
            else:
                df, info = grid_to_frame(t["grid"])
            tables.append((t["name"], df, info))
    result = {"source": str(src), "tables": [], "ai_calls": 0, "issues": [], "method": method}
    masters = {}                                             # account -> source group from chart-of-accounts tables
    parsed = []
    for name, df, info in tables:
        sig = signature(df)
        prof = load_profiles().get(sig) if use_profiles and method == "team" else None
        how = []
        if prof:
            m, kind, positive = prof["mapping"], prof["kind"], prof.get("positive", "debit")
            how.append("remembered mapping (no AI)")
        elif method == "ai":
            a, rec, cached = ai_mapping(name, df, fresh)
            result["ai_calls"] += 1
            m, kind, positive = (a or {}).get("mapping", {}), (a or {}).get("kind", "unknown"), (a or {}).get("positive") or "debit"
            how.append("AI mapping")
        else:
            m = code_mapping(df, info)
            kind, positive = kind_of(m, info, df), None
            how.append("code mapping")
            if method == "team" and kind == "unknown":
                a, rec, cached = ai_mapping(name, df, fresh)
                result["ai_calls"] += 1
                if a:
                    m2 = dict(m) | a["mapping"]
                    k2 = kind_of(m2, info, df)
                    m, kind, positive = m2, (k2 if k2 != "unknown" else a.get("kind") or "unknown"), a.get("positive")
                    how.append("AI filled the gaps")
        parsed.append({"name": name, "df": df, "info": info, "m": m, "kind": kind, "positive": positive, "sig": sig, "how": how})
        if kind == "chart_of_accounts":
            for r in df.to_dict("records"):
                masters[s(r.get(m.get("account")))] = s(r.get(m.get("group")))
    for p in parsed:
        t = {"table": p["name"], "kind": p["kind"], "mapping": p["m"], "how": p["how"], "issues": [], "rows": len(p["df"])}
        m, df, kind = p["m"], p["df"], p["kind"]
        if kind == "journal":
            j = to_journal(df, m, p["positive"] or "debit")
            bal = (j.groupby("account").debit.sum() - j.groupby("account").credit.sum()).round(2).to_dict()
            src_group = masters | {a: g for a, g in zip(j.account, j.group_src) if g}
            t["issues"] = prove_journal(j)
            t["journal"], t["balances"], t["src_group"], t["pairs"] = j, bal, src_group, pairs_from_journal(j)
        elif kind in ("trial_balance", "ledger"):
            bal, grp = to_balances(df, m, kind)
            t["issues"] = prove_balances(bal, kind, df, m)
            if kind == "ledger":
                bal = {a: (v["stated"] if v["stated"] is not None else v["computed"]) for a, v in bal.items()}
            t["balances"], t["src_group"] = bal, masters | grp
            t["pairs"] = pairs_from_ledger(df, m) if kind == "ledger" else []
        elif kind == "bank_statement":
            iss, n, close = prove_bank(df, m)
            t["issues"], t["lines"], t["closing_balance"] = iss, n, close
        elif kind == "chart_of_accounts":
            t["accounts"] = len(df)
        else:
            t["issues"] = ["could not tell what this table is"]
        result["tables"].append(t)
    # groups + sign choice for the main table(s)
    for t in result["tables"]:
        if "balances" not in t:
            continue
        accounts = sorted(t["balances"])
        if method == "ai":
            g, calls = ai_groups(accounts, None, t.get("src_group"), fresh)
            result["ai_calls"] += calls
        else:
            mem = json.loads(GROUP_MEMORY.read_text(encoding="utf-8")) if use_profiles and method == "team" and GROUP_MEMORY.exists() else {}
            g, facts = code_groups(accounts, t["balances"], t.get("src_group", {}), t.get("pairs"))
            for a in accounts:
                if a not in g and a in mem:
                    g[a] = mem[a]
                    facts.pop(a, None)
            left = [a for a in accounts if a not in g]
            if method == "team" and left:
                g2, calls = ai_groups(left, facts, t.get("src_group"), fresh)
                g |= g2
                result["ai_calls"] += calls
                if g2:
                    t["how"].append(f"AI grouped {len(g2)} accounts code could not")
        t["groups"] = g
        if t["kind"] == "journal" and "debit" not in t["mapping"] and "drcr" not in t["mapping"] and method != "ai":
            flipped = {a: -v for a, v in t["balances"].items()}
            if nature_fit(flipped, g) > nature_fit(t["balances"], g):       # code decides which sign is debit
                parsed_t = next(p for p in parsed if p["name"] == t["table"])
                j = to_journal(parsed_t["df"], t["mapping"], "credit")
                t["journal"], t["balances"] = j, {a: -v for a, v in t["balances"].items()}
                t["how"].append("code chose: positive amount = credit")
            else:
                t["how"].append("code chose: positive amount = debit")
        missing = [a for a in accounts if a not in g]
        if missing:
            t["issues"].append(f"{len(missing)} accounts without a group: {', '.join(missing[:4])}")
    # human queue + engine hand-over + memory
    for t, p in zip(result["tables"], parsed):
        t["status"] = "ok" if not t["issues"] else ("to human" if method == "team" else "unchecked" if method == "ai" else "failed")
        if method == "ai":
            t["status"] = "accepted without proof"
        if method == "team" and not t["issues"] and t["kind"] != "unknown" and not any("remembered" in h for h in t["how"]):
            if t.get("groups"):
                mem = json.loads(GROUP_MEMORY.read_text(encoding="utf-8")) if GROUP_MEMORY.exists() else {}
                GROUP_MEMORY.write_text(json.dumps(mem | t["groups"], indent=1, ensure_ascii=False), encoding="utf-8")
            save_profile(p["sig"], {"mapping": t["mapping"], "kind": t["kind"], "positive": "credit" if any("= credit" in h for h in t["how"]) else "debit",
                                    "table": t["table"], "saved": datetime.now().isoformat(timespec="seconds")})
        t["stage"] = {"journal": "journal entries -> post to ledgers -> trial balance -> adjustments -> statements",
                      "ledger": "ledger closing balances -> trial balance -> adjustments -> statements",
                      "trial_balance": "trial balance -> adjustments -> statements",
                      "bank_statement": "bank lines -> Accountant team (Step 2) makes the journal entries",
                      "chart_of_accounts": "account groups (used to place each account in the statements)"}.get(t["kind"], "unknown")
    return result


def hand_to_engine(t):
    """Continue the accounting cycle from the detected stage. Returns the engine's unadjusted trial balance."""
    chart = {a: t["groups"][a] for a in t["balances"] if a in t["groups"]}
    if t["kind"] == "journal":
        j = t["journal"]
        j = j[j.account.isin(chart)]
        bk = E.Books.from_journal("Imported", "sole_proprietor", "2025-04-01", "2026-03-31", chart, j.fillna({"date": date(2026, 3, 31)}))
    else:
        tb = pd.DataFrame([{"account": a, "debit": max(v, 0), "credit": max(-v, 0)} for a, v in t["balances"].items() if a in chart and abs(v) > 0.004])
        bk = E.Books.from_trial_balance("Imported", "sole_proprietor", "2025-04-01", "2026-03-31", chart, tb)
    return bk.tb("unadjusted")


# ---- the benchmark -------------------------------------------------------------------------------------------------------------
def score(name, res, key):
    k = key[name]
    main = [t for t in res["tables"] if t["kind"] == k["kind"]]
    kind_ok = bool(main)
    out = {"file": name, "true_kind": k["kind"], "found_kind": ", ".join(t["kind"] for t in res["tables"]), "kind_ok": kind_ok,
           "ai_calls": res["ai_calls"], "status": ", ".join(t["status"] for t in res["tables"]),
           "how": " | ".join("; ".join(t["how"]) for t in res["tables"]), "issues": " | ".join("; ".join(t["issues"]) for t in res["tables"] if t["issues"])}
    if k["kind"] == "bank_statement":
        t = main[0] if main else {}
        out["balances_ok"] = bool(main) and t.get("lines") == k["lines"] and abs((t.get("closing_balance") or 0) - k["closing_balance"]) < 0.01
        out["accounts_right"], out["groups_right"], out["engine_ok"] = "", "", ""
        out["fully_right"] = out["balances_ok"] and kind_ok
        return out
    t = main[0] if main else {"balances": {}, "groups": {}}
    truth = k["balances"]
    got = {a: v for a, v in t.get("balances", {}).items() if abs(v) > 0.004}
    right = sum(1 for a, v in truth.items() if abs(got.get(a, 1e18) - v) < 0.01)
    extra = [a for a in got if a not in truth]
    out["accounts_right"] = f"{right}/{len(truth)}" + (f" (+{len(extra)} extra)" if extra else "")
    out["balances_ok"] = right == len(truth) and not extra
    tg = {a: g for a, g in k["groups"].items() if a in truth}
    gr = sum(1 for a, g in tg.items() if t.get("groups", {}).get(a) == g)
    out["groups_right"] = f"{gr}/{len(tg)}"
    out["groups_ok"] = gr == len(tg)
    try:
        tb = hand_to_engine(t) if t.get("groups") else None
        eng = {r.account: round(r.debit - r.credit, 2) for r in tb.itertuples()} if tb is not None else {}
        out["engine_ok"] = bool(eng) and all(abs(eng.get(a, 0) - v) < 0.01 for a, v in truth.items())
    except Exception as e:
        out["engine_ok"] = False
        out["issues"] += f" | engine: {type(e).__name__}: {str(e)[:120]}"
    # would the statements come out right? group totals vs truth
    def gtot(bal, grp):
        d = defaultdict(float)
        for a, v in bal.items():
            d[grp.get(a, "?")] += v
        return {g: round(v, 2) for g, v in d.items() if abs(v) > 0.004}
    out["statements_ok"] = gtot(got, t.get("groups", {})) == gtot(truth, tg)
    out["fully_right"] = kind_ok and out["balances_ok"] and out["statements_ok"] and out["engine_ok"]
    return out


def test(fresh=False):
    key = json.loads((TESTS / "answer_key.json").read_text(encoding="utf-8"))
    RES.mkdir(parents=True, exist_ok=True)
    for f in (PROFILES, GROUP_MEMORY):
        if f.exists():
            f.unlink()                                      # start with an empty memory, so the first pass is honest
    rows = []
    for method in ("code", "ai", "team"):
        for name in key:
            t0 = time.perf_counter()
            try:
                res = understand(TESTS / name, method, fresh, use_profiles=False)
                r = score(name, res, key)
            except Exception as e:
                r = {"file": name, "true_kind": key[name]["kind"], "found_kind": "error", "kind_ok": False, "fully_right": False,
                     "issues": f"{type(e).__name__}: {str(e)[:200]}", "ai_calls": 0}
            r["method"], r["seconds"] = method, round(time.perf_counter() - t0, 1)
            rows.append(r)
            print(f"{method:5} {name:28} kind={r.get('found_kind', '')[:20]:20} fully_right={r.get('fully_right')} "
                  f"accts={r.get('accounts_right', '')} groups={r.get('groups_right', '')} ai={r.get('ai_calls')} {r.get('issues', '')[:90]}")
    # second pass for the team: the same sources again, now from memory
    again = []
    for name in key:
        res = understand(TESTS / name, "team", fresh, use_profiles=True)
        r = score(name, res, key)
        r["method"] = "team (2nd time)"
        again.append(r)
    rows += again
    summary = {}
    for mth in ("code", "ai", "team", "team (2nd time)"):
        rs = [r for r in rows if r["method"] == mth]
        summary[mth] = {"files": len(rs), "kind_right": sum(bool(r.get("kind_ok")) for r in rs), "fully_right": sum(bool(r.get("fully_right")) for r in rs),
                        "silent_wrong": sum(1 for r in rs if not r.get("fully_right")
                                            and not any(x in str(r.get("status", "")) for x in ("to human", "failed"))),
                        "to_human": sum(1 for r in rs if "to human" in str(r.get("status", ""))),
                        "ai_calls": sum(int(r.get("ai_calls") or 0) for r in rs)}
    out = {"summary": summary, "rows": rows, "run": datetime.now().isoformat(timespec="seconds")}
    (RES / "results.json").write_text(json.dumps(out, indent=1, default=str, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(summary, indent=1))
    return out


if __name__ == "__main__":
    if "--test" in sys.argv:
        test("--fresh" in sys.argv)
    elif len(sys.argv) > 1:
        res = understand(sys.argv[1])
        for t in res["tables"]:
            print(f"{t['table']}: {t['kind']} [{t['status']}] -> {t['stage']}")
            print(f"   how: {'; '.join(t['how'])}   mapping: {t['mapping']}")
            for i in t["issues"]:
                print(f"   ! {i}")
        print(f"AI calls: {res['ai_calls']}")
    else:
        print(__doc__)
