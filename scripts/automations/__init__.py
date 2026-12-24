"""
automations - the cards on the Finance Workspace dashboard.

Every automation is ONE Python file with:
    META  = {"id", "title", "category", "summary", "inputs": [{"name", "label", "type", "default", "help", "choices"}], "example"}
    run(inputs: dict, outdir: Path) -> {"summary": markdown text, "files": [file names in outdir], "checks": [{"check", "pass", "detail"}],
                                         "numbers": {...}, "assumptions": [...]}
    tests() -> [(name, passed, detail), ...]       known-answer tests (textbook examples)

Built-in automations live here (scripts/automations/). Automations written by the Builder agent live in
results/workspace/built/ (approved) and results/workspace/pending/ (waiting for the user's approval).
Input types: number, percent, text, choice, file, date.
"""

import importlib.util
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
WS = PROJECT / "results" / "workspace"
BUILT, PENDING = WS / "built", WS / "pending"

# the bigger picture: areas the workspace should cover. Cards that do not exist yet are shown as "can be built on request".
AREAS = {   # menu areas: one line each, shown at the top of the area's dashboard
    "Accounting": "Books to statements: reconciliations, schedules and year-end work.",
    "Valuation & modelling": "What a business is worth, and how its numbers move.",
    "Treasury & derivatives": "Loans, hedges, options and forwards, with their accounting entries.",
    "Mergers & acquisitions": "Deal maths: goodwill, swap ratios and the effect on earnings.",
    "Tax & compliance": "GST, TDS and income-tax computations.",
    "Payroll & cost": "Salaries with statutory deductions, and product costs.",
}
CATALOG = [   # (area, title, card id or None if not built yet, one-line description)
    ("Accounting", "Financial statements (journal to Balance Sheet)", "financial_statements", ""),
    ("Accounting", "Bank reconciliation", "bank_reconciliation", "Match the bank statement with the cash book and list the differences."),
    ("Accounting", "Internal reconstruction (capital reduction)", "internal_reconstruction", "Reduce share capital, settle creditors, write off losses: journal entries, capital reduction account and the new balance sheet."),
    ("Accounting", "Depreciation schedule (Companies Act / Income-tax)", None, "Schedule II useful lives and the Income-tax WDV blocks, side by side."),
    ("Accounting", "Lease accounting (Ind AS 116)", None, "Right-of-use asset, lease liability and the yearly entries."),
    ("Accounting", "Consolidated balance sheet (AS 21)", "consolidation", "Combine a holding company and its subsidiary: goodwill or capital reserve, minority interest, pre- and post-acquisition profits, inter-company items."),
    ("Accounting", "Inventory valuation (FIFO / weighted average)", None, "Closing stock by FIFO or weighted average, with NRV check."),
    ("Valuation & modelling", "Company valuation (DCF)", "dcf_valuation", ""),
    ("Valuation & modelling", "Three-statement financial model", None, "Linked P&L, Balance Sheet and Cash Flow forecast for 5 years."),
    ("Valuation & modelling", "Ratio analysis", None, "Liquidity, profitability, leverage and efficiency ratios with comments."),
    ("Valuation & modelling", "Budget vs actual", None, "Variance report with reasons for the big differences."),
    ("Treasury & derivatives", "Options and forwards (pricing, Greeks, Ind AS 109 entry)", "derivatives", ""),
    ("Treasury & derivatives", "Loan amortisation schedule", None, "EMI, interest and principal for every month, with the yearly split."),
    ("Treasury & derivatives", "Interest rate swap valuation", None, "Value a fixed-for-floating swap and its accounting entry."),
    ("Mergers & acquisitions", "Amalgamation of companies (AS 14)", "amalgamation", "Purchase consideration, realisation account, shareholders' accounts and the transferee's entries by purchase or pooling method."),
    ("Mergers & acquisitions", "Purchase price allocation and goodwill (Ind AS 103)", None, "Fair value the net assets acquired and find goodwill or bargain purchase."),
    ("Mergers & acquisitions", "Accretion / dilution (EPS impact)", None, "How a deal changes the buyer's earnings per share."),
    ("Mergers & acquisitions", "Share swap ratio", None, "Exchange ratio from the value per share of both companies."),
    ("Tax & compliance", "GST return summary (GSTR-3B)", None, "Output tax, input tax credit and cash to pay, by tax head."),
    ("Tax & compliance", "TDS computation", None, "TDS by section and rate, with due dates."),
    ("Tax & compliance", "Income-tax computation", None, "Taxable income and tax under the old and new regimes."),
    ("Payroll & cost", "Payroll with PF, ESI and professional tax", None, "Monthly salary sheet with statutory deductions and employer cost."),
    ("Payroll & cost", "Cost sheet and break-even", None, "Unit cost build-up, contribution and break-even point."),
]


def inr(x, dp=2):
    """Indian digit grouping: 1234567.5 -> 12,34,567.50 (negative with a minus sign)."""
    neg, x = x < 0, abs(float(x))
    s = f"{x:.{dp}f}"
    whole, _, frac = s.partition(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        head = ",".join([head[max(0, i - 2):i] for i in range(len(head), 0, -2)][::-1])
        whole = head + "," + tail
    return ("-" if neg else "") + whole + ("." + frac if frac else "")


def _load(path):
    spec = importlib.util.spec_from_file_location(f"auto_{path.stem}", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def meta_of(path):
    """Read META without trusting the file: AI-built files are only parsed, never imported, in the server."""
    import ast
    tree = ast.parse(path.read_text(encoding="utf-8-sig"))      # -sig: a file saved by Windows tools may start with a BOM
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "META" for t in node.targets):
            return ast.literal_eval(node.value)
    raise ValueError(f"{path.name}: no META")


def registry():
    """All automations: built-in (trusted), AI-built approved, AI-built pending."""
    out = {}
    for status, folder in (("ready", HERE), ("built by AI", BUILT), ("awaiting approval", PENDING)):
        if not folder.exists():
            continue
        for p in sorted(folder.glob("*.py")):
            if p.name.startswith("_"):
                continue
            try:
                m = meta_of(p)
            except Exception as e:                                  # never hide a broken card silently
                print(f"automations: skipped {p.name}: {type(e).__name__}: {e}", flush=True)
                continue
            out[m["id"]] = dict(m, status=status, path=str(p), trusted=(folder == HERE))
            if folder != HERE:
                rep = p.with_suffix(".json")
                if rep.exists():
                    out[m["id"]]["build_report"] = json.loads(rep.read_text(encoding="utf-8"))
    return out


def load_trusted(auto_id):
    p = HERE / f"{auto_id}.py"
    return _load(p)
