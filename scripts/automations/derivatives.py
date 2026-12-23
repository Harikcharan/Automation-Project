"""Options and currency forwards: price, risk measures (Greeks) and the Ind AS 109 accounting entry. Excel with live formulas."""

import math
from pathlib import Path

try:
    from automations import inr
except ImportError:                     # running on its own
    from __init__ import inr

META = {
    "id": "derivatives", "title": "Options and forwards", "category": "Treasury & derivatives",
    "summary": "Prices a European option (Black-Scholes, checked by a binomial tree) with its Greeks, or marks a currency forward to market, "
               "and gives the Ind AS 109 journal entry. Excel with live formulas.",
    "inputs": [
        {"name": "instrument", "label": "Instrument", "type": "choice", "default": "option", "choices": ["option", "forward"]},
        {"name": "option_type", "label": "Option type", "type": "choice", "default": "call", "choices": ["call", "put"], "help": "for options"},
        {"name": "spot", "label": "Share price today (₹)", "type": "number", "default": 100},
        {"name": "strike", "label": "Strike price (₹)", "type": "number", "default": 100},
        {"name": "years", "label": "Time to expiry (years)", "type": "number", "default": 1},
        {"name": "rate", "label": "Risk-free rate (% a year)", "type": "percent", "default": 7},
        {"name": "volatility", "label": "Volatility (% a year)", "type": "percent", "default": 25},
        {"name": "dividend_yield", "label": "Dividend yield (%)", "type": "percent", "default": 0},
        {"name": "contracts", "label": "Number of options held", "type": "number", "default": 1000},
        {"name": "premium_paid", "label": "Premium paid per option (₹, 0 if unknown)", "type": "number", "default": 0},
        {"name": "notional", "label": "Forward: foreign currency amount", "type": "number", "default": 1000000},
        {"name": "contract_rate", "label": "Forward: agreed rate (₹ per unit)", "type": "number", "default": 84.0},
        {"name": "market_forward_rate", "label": "Forward: today's rate for the same date", "type": "number", "default": 85.2},
        {"name": "days_left", "label": "Forward: days to settlement", "type": "number", "default": 90},
        {"name": "position", "label": "Forward: we agreed to", "type": "choice", "default": "buy", "choices": ["buy", "sell"]},
    ],
    "example": "Price a 3-month call option on a ₹420 share, strike ₹400, volatility 30%",
}


def ncdf(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def npdf(x):
    return math.exp(-x * x / 2) / math.sqrt(2 * math.pi)


def black_scholes(S, K, T, r, sigma, q=0.0, kind="call"):
    d1 = (math.log(S / K) + (r - q + sigma ** 2 / 2) * T) / (sigma * math.sqrt(T))
    d2 = d1 - sigma * math.sqrt(T)
    if kind == "call":
        price = S * math.exp(-q * T) * ncdf(d1) - K * math.exp(-r * T) * ncdf(d2)
        delta = math.exp(-q * T) * ncdf(d1)
        theta = (-S * math.exp(-q * T) * npdf(d1) * sigma / (2 * math.sqrt(T)) - r * K * math.exp(-r * T) * ncdf(d2) + q * S * math.exp(-q * T) * ncdf(d1))
        rho = K * T * math.exp(-r * T) * ncdf(d2)
    else:
        price = K * math.exp(-r * T) * ncdf(-d2) - S * math.exp(-q * T) * ncdf(-d1)
        delta = -math.exp(-q * T) * ncdf(-d1)
        theta = (-S * math.exp(-q * T) * npdf(d1) * sigma / (2 * math.sqrt(T)) + r * K * math.exp(-r * T) * ncdf(-d2) - q * S * math.exp(-q * T) * ncdf(-d1))
        rho = -K * T * math.exp(-r * T) * ncdf(-d2)
    gamma = math.exp(-q * T) * npdf(d1) / (S * sigma * math.sqrt(T))
    vega = S * math.exp(-q * T) * npdf(d1) * math.sqrt(T)
    return {"price": price, "d1": d1, "d2": d2, "delta": delta, "gamma": gamma, "vega_per_1pct": vega / 100, "theta_per_day": theta / 365, "rho_per_1pct": rho / 100}


def binomial(S, K, T, r, sigma, q=0.0, kind="call", steps=500):
    dt = T / steps
    u = math.exp(sigma * math.sqrt(dt))
    d = 1 / u
    p = (math.exp((r - q) * dt) - d) / (u - d)
    disc = math.exp(-r * dt)
    vals = [max(0.0, (S * u ** j * d ** (steps - j) - K) if kind == "call" else (K - S * u ** j * d ** (steps - j))) for j in range(steps + 1)]
    for _ in range(steps):
        vals = [disc * (p * vals[j + 1] + (1 - p) * vals[j]) for j in range(len(vals) - 1)]
    return vals[0]


def forward_mtm(notional, contract_rate, market_rate, days, r, position="buy"):
    sign = 1 if position == "buy" else -1
    undiscounted = sign * (market_rate - contract_rate) * notional
    return undiscounted / (1 + r * days / 365), undiscounted


def _excel_option(path, x, res):
    from openpyxl import Workbook
    from openpyxl.styles import Font
    wb = Workbook()
    ws = wb.active
    ws.title = "Option"
    blue = Font(color="0000FF")
    rows = [("Share price today (S)", x["spot"]), ("Strike price (K)", x["strike"]), ("Time to expiry, years (T)", x["years"]),
            ("Risk-free rate (r)", x["rate"]), ("Volatility (sigma)", x["volatility"]), ("Dividend yield (q)", x["dividend_yield"]),
            ("Number of options", x["contracts"])]
    ws["A1"] = f"European {x['option_type']} option - Black-Scholes (blue = inputs, black = formulas)"
    ws["A1"].font = Font(bold=True, size=13)
    for i, (k, v) in enumerate(rows, 3):
        ws.cell(i, 1, k)
        c = ws.cell(i, 2, v)
        c.font = blue
    f = {"d1": "=(LN(B3/B4)+(B6-B8+B7^2/2)*B5)/(B7*SQRT(B5))", "d2": "=B11-B7*SQRT(B5)"}
    ws["A11"], ws["B11"] = "d1", f["d1"]
    ws["A12"], ws["B12"] = "d2", f["d2"]
    call = x["option_type"] == "call"
    ws["A13"] = "Option price (per option)"
    ws["B13"] = ("=B3*EXP(-B8*B5)*NORM.S.DIST(B11,TRUE)-B4*EXP(-B6*B5)*NORM.S.DIST(B12,TRUE)" if call
                 else "=B4*EXP(-B6*B5)*NORM.S.DIST(-B12,TRUE)-B3*EXP(-B8*B5)*NORM.S.DIST(-B11,TRUE)")
    ws["A14"] = "Delta (change in price for ₹1 move in the share)"
    ws["B14"] = "=EXP(-B8*B5)*NORM.S.DIST(B11,TRUE)" if call else "=-EXP(-B8*B5)*NORM.S.DIST(-B11,TRUE)"
    ws["A15"] = "Gamma"
    ws["B15"] = "=EXP(-B8*B5)*NORM.S.DIST(B11,FALSE)/(B3*B7*SQRT(B5))"
    ws["A16"] = "Vega (for 1% more volatility)"
    ws["B16"] = "=B3*EXP(-B8*B5)*NORM.S.DIST(B11,FALSE)*SQRT(B5)/100"
    ws["A17"] = "Fair value of the holding"
    ws["B17"] = "=B13*B9"
    ws["A19"] = "Check: put-call parity  C - P = S·e^(-qT) - K·e^(-rT)"
    ws["A20"], ws["B20"] = "Binomial tree price (500 steps, by code)", round(res["binomial"], 4)
    ws["A21"], ws["B21"] = "Difference from Black-Scholes", "=B13-B20"
    for r_ in range(11, 22):
        ws.cell(r_, 2).number_format = "#,##0.0000"
    ws.column_dimensions["A"].width, ws.column_dimensions["B"].width = 52, 18
    wb.save(path)


def _excel_forward(path, x, mtm, undisc):
    from openpyxl import Workbook
    from openpyxl.styles import Font
    wb = Workbook()
    ws = wb.active
    ws.title = "Forward"
    blue = Font(color="0000FF")
    ws["A1"] = "Currency forward - mark to market (blue = inputs, black = formulas)"
    ws["A1"].font = Font(bold=True, size=13)
    rows = [("Foreign currency amount", x["notional"]), ("Agreed (contract) rate", x["contract_rate"]), ("Today's forward rate for the same date", x["market_forward_rate"]),
            ("Days to settlement", x["days_left"]), ("Discount rate (r)", x["rate"]), ("Position: +1 = we buy, -1 = we sell", 1 if x["position"] == "buy" else -1)]
    for i, (k, v) in enumerate(rows, 3):
        ws.cell(i, 1, k)
        ws.cell(i, 2, v).font = blue
    ws["A10"], ws["B10"] = "Gain / (loss) at settlement date", "=B8*(B5-B4)*B3"
    ws["A11"], ws["B11"] = "Fair value today (discounted)", "=B10/(1+B7*B6/365)"
    ws["A13"] = "Journal entry (Ind AS 109: derivative at fair value through profit or loss)"
    ws["A14"] = "=IF(B11>=0,\"Dr Derivative asset (forward contract)\",\"Dr Loss on forward contract (P&L)\")"
    ws["B14"] = "=ABS(B11)"
    ws["A15"] = "=IF(B11>=0,\"    Cr Gain on forward contract (P&L)\",\"    Cr Derivative liability (forward contract)\")"
    ws["C15"] = "=ABS(B11)"
    for r_ in (10, 11, 14):
        ws.cell(r_, 2).number_format = "#,##0.00"
    ws["C15"].number_format = "#,##0.00"
    ws.column_dimensions["A"].width, ws.column_dimensions["B"].width, ws.column_dimensions["C"].width = 58, 18, 18
    wb.save(path)


def run(inputs, outdir):
    outdir = Path(outdir)
    x = {m["name"]: inputs.get(m["name"], m["default"]) for m in META["inputs"]}
    for k in ("rate", "volatility", "dividend_yield"):
        x[k] = float(x[k]) / 100 if float(x[k]) > 1 else float(x[k])          # 7 -> 0.07 (also accepts 0.07)
    checks, assumptions = [], []
    if x["instrument"] == "forward":
        mtm, undisc = forward_mtm(float(x["notional"]), float(x["contract_rate"]), float(x["market_forward_rate"]), float(x["days_left"]), x["rate"], x["position"])
        _excel_forward(outdir / "forward_mtm.xlsx", x, mtm, undisc)
        check_sign = (mtm > 0) == ((x["market_forward_rate"] > x["contract_rate"]) == (x["position"] == "buy")) or mtm == 0
        checks.append({"check": "Gain when the market moved our way", "pass": check_sign, "detail": f"market {x['market_forward_rate']} vs agreed {x['contract_rate']}, we {x['position']}"})
        checks.append({"check": "Discounting reduces the value", "pass": abs(mtm) <= abs(undisc), "detail": f"{inr(mtm)} vs {inr(undisc)}"})
        side = "asset (gain)" if mtm >= 0 else "liability (loss)"
        summary = (f"**Currency forward, we agreed to {x['position']} {inr(x['notional'], 0)} at ₹{x['contract_rate']}**\n\n"
                   f"- Today's rate for the same date: ₹{x['market_forward_rate']}\n"
                   f"- Gain/(loss) at settlement: ₹{inr(undisc)}\n- **Fair value today: ₹{inr(mtm)}** (a derivative {side})\n\n"
                   f"Formula: $FV = \\text{{position}} \\times (F_{{today}} - F_{{agreed}}) \\times N \\div (1 + r \\times d/365)$\n\n"
                   f"**Entry (Ind AS 109, fair value through P&L):** "
                   + (f"Dr Derivative asset ₹{inr(abs(mtm))} / Cr Gain on forward contract ₹{inr(abs(mtm))}" if mtm >= 0 else
                      f"Dr Loss on forward contract ₹{inr(abs(mtm))} / Cr Derivative liability ₹{inr(abs(mtm))}"))
        assumptions.append("Not designated as a hedge (no hedge accounting), so the change in fair value goes to profit or loss.")
        return {"summary": summary, "files": ["forward_mtm.xlsx"], "checks": checks, "numbers": {"fair_value": round(mtm, 2)}, "assumptions": assumptions}
    S, K, T = float(x["spot"]), float(x["strike"]), float(x["years"])
    kind = x["option_type"]
    bs = black_scholes(S, K, T, x["rate"], x["volatility"], x["dividend_yield"], kind)
    other = black_scholes(S, K, T, x["rate"], x["volatility"], x["dividend_yield"], "put" if kind == "call" else "call")
    bi = binomial(S, K, T, x["rate"], x["volatility"], x["dividend_yield"], kind)
    c, p = (bs["price"], other["price"]) if kind == "call" else (other["price"], bs["price"])
    parity = c - p - (S * math.exp(-x["dividend_yield"] * T) - K * math.exp(-x["rate"] * T))
    checks += [{"check": "Put-call parity holds", "pass": abs(parity) < 1e-6, "detail": f"difference {parity:.2e}"},
               {"check": "Binomial tree (500 steps) agrees with Black-Scholes", "pass": abs(bi - bs["price"]) < max(0.01, 0.005 * bs["price"]),
                "detail": f"{bi:.4f} vs {bs['price']:.4f}"},
               {"check": "Price within no-arbitrage bounds", "pass": bs["price"] >= max(0, (S - K * math.exp(-x['rate'] * T)) if kind == "call" else (K * math.exp(-x['rate'] * T) - S)) - 1e-9,
                "detail": "price ≥ intrinsic value (discounted)"}]
    res = dict(bs, binomial=bi)
    _excel_option(outdir / "option_pricing.xlsx", x, res)
    n = float(x["contracts"])
    fv = bs["price"] * n
    prem = float(x["premium_paid"]) * n
    entry = ""
    if prem:
        ch = fv - prem
        entry = (f"\n\n**Entry at reporting date (Ind AS 109):** option bought for ₹{inr(prem)}, fair value now ₹{inr(fv)} → "
                 + (f"Dr Derivative asset ₹{inr(ch)} / Cr Gain on derivative (P&L) ₹{inr(ch)}" if ch >= 0 else
                    f"Dr Loss on derivative (P&L) ₹{inr(-ch)} / Cr Derivative asset ₹{inr(-ch)}"))
    summary = (f"**European {kind} option: S = ₹{inr(S)}, K = ₹{inr(K)}, T = {T:g} years, r = {x['rate']:.2%}, σ = {x['volatility']:.2%}**\n\n"
               f"| Measure | Value | Meaning |\n|---|---|---|\n| **Price** | ₹{bs['price']:,.4f} | fair value of one option |\n"
               f"| Delta | {bs['delta']:.4f} | price change for a ₹1 move in the share |\n| Gamma | {bs['gamma']:.5f} | how fast delta changes |\n"
               f"| Vega | ₹{bs['vega_per_1pct']:.4f} | price change for 1% more volatility |\n| Theta | ₹{bs['theta_per_day']:.4f} | value lost per day |\n"
               f"| Rho | ₹{bs['rho_per_1pct']:.4f} | price change for 1% higher rates |\n\n"
               f"Formula: $C = S e^{{-qT}} N(d_1) - K e^{{-rT}} N(d_2)$, with $d_1 = \\dfrac{{\\ln(S/K) + (r - q + \\sigma^2/2)T}}{{\\sigma\\sqrt{{T}}}}$ and $d_2 = d_1 - \\sigma\\sqrt{{T}}$\n\n"
               f"Holding of {inr(n, 0)} options: fair value ₹{inr(fv)}." + entry)
    assumptions += ["European option (exercise only at expiry); constant volatility and interest rate (Black-Scholes assumptions).",
                    "Not designated as a hedge, so fair value changes go to profit or loss."]
    return {"summary": summary, "files": ["option_pricing.xlsx"], "checks": checks,
            "numbers": {"price": round(bs["price"], 4), "delta": round(bs["delta"], 4), "fair_value": round(fv, 2)}, "assumptions": assumptions}


def tests():
    out = []
    c = black_scholes(42, 40, 0.5, 0.10, 0.20, 0, "call")["price"]          # Hull, Options Futures and Other Derivatives, Example 15.6
    p = black_scholes(42, 40, 0.5, 0.10, 0.20, 0, "put")["price"]
    out.append(("Hull example: call = 4.76", abs(c - 4.76) < 0.005, f"{c:.4f}"))
    out.append(("Hull example: put = 0.81", abs(p - 0.81) < 0.005, f"{p:.4f}"))
    out.append(("Binomial agrees with Black-Scholes", abs(binomial(42, 40, 0.5, 0.10, 0.20, 0, "call") - c) < 0.01, ""))
    v, _ = forward_mtm(1_000_000, 84.0, 85.2, 0, 0.07, "buy")
    out.append(("Forward: buy at 84, market 85.2, 1 mn → gain 12 lakh", abs(v - 1_200_000) < 0.01, f"{inr(v)}"))
    return out
