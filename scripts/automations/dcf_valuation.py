"""Company valuation by discounted cash flow (DCF): forecast, free cash flow, terminal value, value per share, sensitivity. Excel with live formulas."""

from pathlib import Path

try:
    from automations import inr
except ImportError:                     # running on its own
    from __init__ import inr

META = {
    "id": "dcf_valuation", "title": "Company valuation (DCF)", "category": "Valuation & modelling",
    "summary": "Forecasts revenue, profit and free cash flow, discounts them at WACC, adds a terminal value and gives the value per share, "
               "with a WACC × growth sensitivity table. Can start from a listed company's latest figures (NSE ticker). Excel with live formulas.",
    "inputs": [
        {"name": "company", "label": "Company name", "type": "text", "default": "Example Ltd"},
        {"name": "ticker", "label": "NSE ticker to fill in figures (optional, e.g. TCS.NS)", "type": "text", "default": ""},
        {"name": "revenue", "label": "Latest annual revenue (₹ crore)", "type": "number", "default": 1000},
        {"name": "growth", "label": "Revenue growth (% a year)", "type": "percent", "default": 10},
        {"name": "ebitda_margin", "label": "EBITDA margin (%)", "type": "percent", "default": 20},
        {"name": "dep_pct", "label": "Depreciation (% of revenue)", "type": "percent", "default": 3},
        {"name": "tax_rate", "label": "Tax rate (%)", "type": "percent", "default": 25.17},
        {"name": "capex_pct", "label": "Capital expenditure (% of revenue)", "type": "percent", "default": 5},
        {"name": "nwc_pct", "label": "Working capital (% of extra revenue)", "type": "percent", "default": 10},
        {"name": "wacc", "label": "WACC - discount rate (%)", "type": "percent", "default": 12},
        {"name": "terminal_growth", "label": "Growth after the forecast (%)", "type": "percent", "default": 5},
        {"name": "years", "label": "Forecast years", "type": "number", "default": 5},
        {"name": "net_debt", "label": "Net debt (₹ crore; negative = net cash)", "type": "number", "default": 200},
        {"name": "shares", "label": "Number of shares (crore)", "type": "number", "default": 10},
    ],
    "example": "Value a company with ₹1,000 crore revenue growing 12%, 20% EBITDA margin, WACC 12%",
}


def pct(v):
    v = float(v)
    return v / 100 if abs(v) > 1 else v


def forecast(x):
    rows, rev = [], x["revenue"]
    for t in range(1, int(x["years"]) + 1):
        prev, rev = rev, rev * (1 + x["growth"])
        ebitda = rev * x["ebitda_margin"]
        dep = rev * x["dep_pct"]
        ebit = ebitda - dep
        nopat = ebit * (1 - x["tax_rate"])
        capex = rev * x["capex_pct"]
        dnwc = (rev - prev) * x["nwc_pct"]
        fcff = nopat + dep - capex - dnwc
        rows.append({"year": t, "revenue": rev, "ebitda": ebitda, "dep": dep, "ebit": ebit, "nopat": nopat, "capex": capex, "dnwc": dnwc, "fcff": fcff})
    return rows


def dcf(fcffs, wacc, g):
    if g >= wacc:
        raise ValueError("growth after the forecast must be lower than WACC")
    pv = sum(f / (1 + wacc) ** t for t, f in enumerate(fcffs, 1))
    tv = fcffs[-1] * (1 + g) / (wacc - g)
    pv_tv = tv / (1 + wacc) ** len(fcffs)
    return {"pv_fcff": pv, "tv": tv, "pv_tv": pv_tv, "ev": pv + pv_tv}


def prefill(ticker):
    """Latest figures of a listed company (Yahoo Finance), in ₹ crore."""
    import yfinance as yf
    t = yf.Ticker(ticker)
    info = t.info
    cr = 1e7
    out = {}
    if info.get("totalRevenue"):
        out["revenue"] = info["totalRevenue"] / cr
    if info.get("ebitdaMargins"):
        out["ebitda_margin"] = info["ebitdaMargins"]
    if info.get("totalDebt") is not None and info.get("totalCash") is not None:
        out["net_debt"] = (info["totalDebt"] - info["totalCash"]) / cr
    if info.get("sharesOutstanding"):
        out["shares"] = info["sharesOutstanding"] / cr
    if info.get("currentPrice"):
        out["market_price"] = info["currentPrice"]
    if info.get("longName"):
        out["company"] = info["longName"]
    return out


def excel(path, x, rows, val):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter as C
    wb = Workbook()
    a = wb.active
    a.title = "Assumptions"
    blue, bold = Font(color="0000FF"), Font(bold=True)
    a["A1"] = f"{x['company']} - DCF valuation (₹ crore). Blue = inputs; everything else is a formula."
    a["A1"].font = Font(bold=True, size=13)
    keys = [("revenue", "Latest annual revenue"), ("growth", "Revenue growth"), ("ebitda_margin", "EBITDA margin"), ("dep_pct", "Depreciation % of revenue"),
            ("tax_rate", "Tax rate"), ("capex_pct", "Capex % of revenue"), ("nwc_pct", "Working capital % of extra revenue"), ("wacc", "WACC"),
            ("terminal_growth", "Growth after the forecast"), ("net_debt", "Net debt"), ("shares", "Shares (crore)")]
    ref = {}
    for i, (k, lab) in enumerate(keys, 3):
        a.cell(i, 1, lab)
        c = a.cell(i, 2, x[k])
        c.font = blue
        c.number_format = "0.00%" if k not in ("revenue", "net_debt", "shares") else "#,##0.00"
        ref[k] = f"Assumptions!$B${i}"
    a.column_dimensions["A"].width, a.column_dimensions["B"].width = 40, 16
    f = wb.create_sheet("Forecast")
    n = len(rows)
    labels = ["Year", "Revenue", "EBITDA", "Depreciation", "EBIT", "Tax on EBIT", "NOPAT", "Add: depreciation", "Less: capex",
              "Less: increase in working capital", "Free cash flow to firm (FCFF)", "Discount factor", "Present value of FCFF"]
    for i, l in enumerate(labels, 1):
        f.cell(i, 1, l).font = bold if l.startswith(("Free", "Present", "Year")) else Font()
    f.cell(1, 2, 0)
    f.cell(2, 2, f"={ref['revenue']}")
    for j in range(1, n + 1):
        c, p = C(j + 2), C(j + 1)
        f[f"{c}1"] = j
        f[f"{c}2"] = f"={p}2*(1+{ref['growth']})"
        f[f"{c}3"] = f"={c}2*{ref['ebitda_margin']}"
        f[f"{c}4"] = f"={c}2*{ref['dep_pct']}"
        f[f"{c}5"] = f"={c}3-{c}4"
        f[f"{c}6"] = f"={c}5*{ref['tax_rate']}"
        f[f"{c}7"] = f"={c}5-{c}6"
        f[f"{c}8"] = f"={c}4"
        f[f"{c}9"] = f"=-{c}2*{ref['capex_pct']}"
        f[f"{c}10"] = f"=-({c}2-{p}2)*{ref['nwc_pct']}"
        f[f"{c}11"] = f"={c}7+{c}8+{c}9+{c}10"
        f[f"{c}12"] = f"=1/(1+{ref['wacc']})^{c}1"
        f[f"{c}13"] = f"={c}11*{c}12"
        for r_ in range(2, 14):
            f[f"{c}{r_}"].number_format = "#,##0.00" if r_ != 12 else "0.0000"
    f.column_dimensions["A"].width = 36
    last = C(n + 2)
    v = wb.create_sheet("Valuation")
    items = [("Sum of present values of FCFF", f"=SUM(Forecast!C13:{last}13)"),
             ("Terminal value (Gordon growth)", f"=Forecast!{last}11*(1+{ref['terminal_growth']})/({ref['wacc']}-{ref['terminal_growth']})"),
             ("Present value of terminal value", f"=B4*Forecast!{last}12"),
             ("Enterprise value", "=B3+B5"), ("Less: net debt", f"=-{ref['net_debt']}"), ("Equity value", "=B6+B7"),
             ("Value per share (₹)", f"=B8/{ref['shares']}"), ("Terminal value as % of enterprise value", "=B5/B6")]
    v["A1"] = "Valuation"
    v["A1"].font = Font(bold=True, size=13)
    for i, (l, fm) in enumerate(items, 3):
        v.cell(i, 1, l).font = bold if l.startswith(("Enterprise", "Equity", "Value per")) else Font()
        v.cell(i, 2, fm).number_format = "0.0%" if "%" in l else "#,##0.00"
    v.column_dimensions["A"].width, v.column_dimensions["B"].width = 42, 18
    s = wb.create_sheet("Sensitivity")
    s["A1"] = "Value per share (₹): WACC down the side, growth after the forecast across the top"
    s["A1"].font = Font(bold=True)
    waccs = [x["wacc"] + d for d in (-0.02, -0.01, 0, 0.01, 0.02)]
    gs = [x["terminal_growth"] + d for d in (-0.01, -0.005, 0, 0.005, 0.01)]
    for j, g in enumerate(gs):
        s.cell(3, j + 2, g).number_format = "0.0%"
    for i, w in enumerate(waccs):
        s.cell(i + 4, 1, w).number_format = "0.0%"
        for j in range(len(gs)):
            W, G = f"$A{i + 4}", f"{C(j + 2)}$3"
            s.cell(i + 4, j + 2, f"=(SUMPRODUCT(Forecast!$C$11:${last}$11/(1+{W})^Forecast!$C$1:${last}$1)"
                                 f"+Forecast!${last}$11*(1+{G})/({W}-{G})/(1+{W})^{n}-{ref['net_debt']})/{ref['shares']}").number_format = "#,##0.00"
    s.cell(6, 4).fill = PatternFill("solid", fgColor="E6F1F1")
    wb.save(path)


def chart(path, rows, x):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(7, 3.2), dpi=110)
    ax.bar([f"Y{r['year']}" for r in rows], [r["fcff"] for r in rows], color="#0b5d63")
    ax.set_title(f"{x['company']}: free cash flow forecast (₹ crore)", fontsize=10)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def run(inputs, outdir):
    outdir = Path(outdir)
    x = {m["name"]: inputs.get(m["name"], m["default"]) for m in META["inputs"]}
    assumptions, market = [], None
    if str(x.get("ticker") or "").strip():
        try:
            got = prefill(x["ticker"].strip())
            given = {k for k in inputs if inputs.get(k) not in (None, "")}
            for k, v in got.items():
                if k == "market_price":
                    market = v
                elif k not in given or k == "company":
                    x[k] = v
            assumptions.append(f"Latest revenue, EBITDA margin, net debt and shares taken from Yahoo Finance for {x['ticker']}.")
        except Exception as e:
            assumptions.append(f"Could not fetch {x['ticker']} ({type(e).__name__}); used the figures given.")
    for k in ("growth", "ebitda_margin", "dep_pct", "tax_rate", "capex_pct", "nwc_pct", "wacc", "terminal_growth"):
        x[k] = pct(x[k])
    for k in ("revenue", "net_debt", "shares", "years"):
        x[k] = float(x[k])
    rows = forecast(x)
    val = dcf([r["fcff"] for r in rows], x["wacc"], x["terminal_growth"])
    equity = val["ev"] - x["net_debt"]
    per_share = equity / x["shares"]
    tv_share = val["pv_tv"] / val["ev"]
    excel(outdir / "dcf_valuation.xlsx", x, rows, val)
    chart(outdir / "fcff.png", rows, x)
    checks = [{"check": "Growth after the forecast is below WACC", "pass": x["terminal_growth"] < x["wacc"], "detail": f"{x['terminal_growth']:.1%} < {x['wacc']:.1%}"},
              {"check": "Terminal value is not most of the value (under 85%)", "pass": tv_share < 0.85, "detail": f"{tv_share:.1%} of enterprise value"},
              {"check": "Free cash flow is positive in the last forecast year", "pass": rows[-1]["fcff"] > 0, "detail": f"₹{inr(rows[-1]['fcff'])} crore"}]
    table = "| Year | Revenue | EBITDA | FCFF | PV of FCFF |\n|---|---|---|---|---|\n" + "\n".join(
        f"| {r['year']} | {inr(r['revenue'], 1)} | {inr(r['ebitda'], 1)} | {inr(r['fcff'], 1)} | {inr(r['fcff'] / (1 + x['wacc']) ** r['year'], 1)} |" for r in rows)
    summary = (f"**{x['company']}: value per share ₹{inr(per_share)}**" + (f" (market price ₹{inr(market)})" if market else "") + "\n\n"
               f"{table}\n\n- Present value of the forecast cash flows: ₹{inr(val['pv_fcff'], 1)} crore\n"
               f"- Present value of the terminal value: ₹{inr(val['pv_tv'], 1)} crore ({tv_share:.0%} of the total)\n"
               f"- **Enterprise value: ₹{inr(val['ev'], 1)} crore** − net debt ₹{inr(x['net_debt'], 1)} crore = **equity ₹{inr(equity, 1)} crore**\n\n"
               f"Formulas: $FCFF = EBIT(1-t) + D - \\text{{Capex}} - \\Delta NWC$, terminal value $TV = \\dfrac{{FCFF_n (1+g)}}{{WACC - g}}$, "
               f"$EV = \\sum \\dfrac{{FCFF_t}}{{(1+WACC)^t}} + \\dfrac{{TV}}{{(1+WACC)^n}}$")
    assumptions.append("Cash flows at year end; WACC and growth constant; working capital moves with extra revenue.")
    return {"summary": summary, "files": ["dcf_valuation.xlsx", "fcff.png"], "checks": checks,
            "numbers": {"enterprise_value": round(val["ev"], 2), "equity_value": round(equity, 2), "per_share": round(per_share, 2)}, "assumptions": assumptions}


def tests():
    out = []
    v = dcf([100.0], 0.10, 0.0)
    out.append(("One year of ₹100 at 10%, no growth → EV 1,000", abs(v["ev"] - 1000) < 1e-6, f"{v['ev']:.4f}"))
    v = dcf([100.0, 110.0], 0.10, 0.05)
    exp = 100 / 1.1 + 110 / 1.21 + 110 * 1.05 / 0.05 / 1.21
    out.append(("Two-year Gordon example", abs(v["ev"] - exp) < 1e-6, f"{v['ev']:.4f}"))
    rows = forecast({"revenue": 100, "growth": 0.0, "ebitda_margin": 0.2, "dep_pct": 0.05, "tax_rate": 0.25, "capex_pct": 0.05, "nwc_pct": 0.1, "years": 1})
    out.append(("No growth: FCFF = EBIT × (1 − t) when capex = depreciation", abs(rows[0]["fcff"] - 15 * 0.75) < 1e-9, f"{rows[0]['fcff']}"))
    try:
        dcf([1.0], 0.05, 0.06)
        out.append(("Growth ≥ WACC is refused", False, ""))
    except ValueError:
        out.append(("Growth ≥ WACC is refused", True, ""))
    return out
