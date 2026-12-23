"""
agent_tools_plus.py - the Finance Assistant's extra toolboxes (chat only; the S4 benchmark keeps its original tools).

Why toolboxes: 25+ tool descriptions in every request would use up the free AI allowances (tokens per minute) and confuse
small models. So the chat always has the core tools, a router opens the toolboxes a question needs, and the AI itself can
open another toolbox with open_toolbox(name). This is the first "specialist" layer of the multi-agent design.

All services are free. No key needed, except data.gov.in (free key, saved by the user in a file - never pasted in chat).

    market       stock_quote, market_movers, company_fundamentals, company_financials, mutual_fund, commodity_price, crypto_price
    economy      currency_rate, world_bank, news, wikipedia
    india_gov    ifsc_lookup, pincode_lookup, gstin_check, pan_check, data_gov_in, api_call
    calculators  fin_calc
    reports      dashboard, export_excel, export_powerbi
"""
import ipaddress
import json
import math
import re
import socket
import sqlite3
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import quote, urlparse

import requests

import agent as A

UA = {"User-Agent": "Mozilla/5.0 (Finance Assistant research prototype)"}
CACHE = A.RES / "cache"
INR_CR = 1e7


def _get(url, **kw):
    r = requests.get(url, headers=UA, timeout=kw.pop("timeout", 20), **kw)
    r.raise_for_status()
    return r


def _fmt(x, nd=2):
    try:
        return f"{float(x):,.{nd}f}"
    except Exception:
        return str(x)


def _tickers(s):
    items = s if isinstance(s, list) else re.split(r"[,\s]+", str(s))
    return [t.strip().upper() for t in items if t.strip()][:15]


# =====================================================================================
# MARKET
# =====================================================================================
def stock_quote(tickers):
    import yfinance as yf
    out = []
    for t in _tickers(tickers):
        h = yf.Ticker(t).history(period="7d").dropna(subset=["Close"])   # skip today's "nan" row
        if h.empty:
            out.append(f"{t}: no data (NSE shares end in .NS, BSE in .BO; ^NSEI Nifty 50, ^BSESN Sensex)")
            continue
        last, prev = h["Close"].iloc[-1], (h["Close"].iloc[-2] if len(h) > 1 else h["Close"].iloc[-1])
        out.append(f"{t}: {last:,.2f} on {h.index[-1]:%Y-%m-%d} ({(last / prev - 1) * 100:+.2f}% vs previous close {prev:,.2f})")
    return "Yahoo Finance (prices can be delayed ~15 min)\n" + "\n".join(out)


def _nifty50():
    CACHE.mkdir(parents=True, exist_ok=True)
    f = CACHE / "nifty50.csv"
    if not f.exists() or time.time() - f.stat().st_mtime > 7 * 86400:
        for u in ("https://www.niftyindices.com/IndexConstituent/ind_nifty50list.csv",
                  "https://archives.nseindia.com/content/indices/ind_nifty50list.csv"):
            try:
                f.write_text(_get(u).text, encoding="utf-8")
                break
            except Exception:
                continue
    import csv
    rows = list(csv.DictReader(open(f, encoding="utf-8")))
    return {r["Symbol"] + ".NS": r["Company Name"] for r in rows}


def market_movers(index="nifty50", period="1d", top=5, day=None):
    """day = YYYY-MM-DD: the movers OF THAT trading day (14 Dec 2026 fix: asked for Friday, the tool gave Monday and the AI
    labelled it Friday - now the asked day is honoured and the answer states plainly which day it covers)."""
    import yfinance as yf
    names = _nifty50()
    per = {"1d": "1mo", "5d": "2mo", "1mo": "4mo", "3mo": "7mo", "1y": "2y"}.get(period, "1mo")
    back = {"1d": 1, "5d": 5, "1mo": 21, "3mo": 63, "1y": 252}.get(period, 1)
    px = yf.download(list(names), period=per if not day else None, start=None if not day else
                     (datetime.strptime(day, "%Y-%m-%d") - timedelta(days=int(back * 1.6) + 10)).strftime("%Y-%m-%d"),
                     end=None if not day else (datetime.strptime(day, "%Y-%m-%d") + timedelta(days=1)).strftime("%Y-%m-%d"),
                     progress=False, auto_adjust=True, threads=True)["Close"].dropna(how="all")
    if day and px.index[-1].strftime("%Y-%m-%d") != day:
        return (f"{day} was not a trading day (no prices). The nearest earlier trading day was {px.index[-1]:%A %d %b %Y}; "
                "ask again with that date.")
    last_day = px.index[-1]
    live = last_day.date() == date.today() and datetime.now().hour < 16
    ch = []
    for t in px.columns:
        s = px[t].dropna()
        if len(s) > back:
            ch.append((t, s.iloc[-1], s.iloc[-1 - back], (s.iloc[-1] / s.iloc[-1 - back] - 1) * 100))
    ch.sort(key=lambda x: -x[3])
    line = lambda x: f"  {names.get(x[0], x[0])} ({x[0]}): {x[2]:,.2f} -> {x[1]:,.2f}  {x[3]:+.2f}%"
    top = int(top or 5)
    when = f"{last_day:%A %d %b %Y}" + (" - TODAY, market still open, prices are live/intraday" if live else " (closing prices)")
    return (f"Nifty 50 movers over {period} ENDING ON {when}. Compared with the close {back} trading day(s) earlier. "
            f"(Yahoo Finance; {len(ch)} of {len(names)} shares priced). Report this exact day to the user; if they asked for a different "
            "day, call again with day=YYYY-MM-DD.\n"
            "Top gainers:\n" + "\n".join(line(x) for x in ch[:top]) + "\nTop losers:\n" + "\n".join(line(x) for x in ch[::-1][:top]))


def company_fundamentals(ticker):
    import yfinance as yf
    t = _tickers(ticker)[0]
    i = yf.Ticker(t).info or {}
    if not i.get("longName") and not i.get("shortName"):
        return f"No company data for {t}."
    cur = i.get("currency", "")
    keys = [("Sector", "sector"), ("Industry", "industry"), ("Price", "currentPrice"), ("Market cap", "marketCap"),
            ("P/E (trailing)", "trailingPE"), ("P/E (forward)", "forwardPE"), ("Price/Book", "priceToBook"), ("EPS (trailing)", "trailingEps"),
            ("Dividend yield", "dividendYield"), ("52-week high", "fiftyTwoWeekHigh"), ("52-week low", "fiftyTwoWeekLow"), ("Beta", "beta"),
            ("Return on equity", "returnOnEquity"), ("Debt/Equity", "debtToEquity"), ("Profit margin", "profitMargins"),
            ("Revenue growth (yoy)", "revenueGrowth"), ("Revenue (ttm)", "totalRevenue"), ("Book value/share", "bookValue")]
    out = [f"{i.get('longName') or i.get('shortName')} ({t}), currency {cur} - Yahoo Finance"]
    for lab, k in keys:
        v = i.get(k)
        if v is None:
            continue
        if k in ("marketCap", "totalRevenue") and cur == "INR":
            v = f"Rs {v / INR_CR:,.0f} crore"
        elif k in ("returnOnEquity", "profitMargins", "revenueGrowth"):
            v = f"{v * 100:.2f}%"
        elif k == "dividendYield":
            v = f"{v:.2f}%" if v > 1 else f"{v * 100:.2f}%"
        else:
            v = _fmt(v) if isinstance(v, (int, float)) else v
        out.append(f"  {lab}: {v}")
    return "\n".join(out)


def company_financials(ticker, statement="income", frequency="annual"):
    import yfinance as yf
    t = _tickers(ticker)[0]
    tk = yf.Ticker(t)
    q = frequency == "quarterly"
    df = {"income": tk.quarterly_income_stmt if q else tk.income_stmt, "balance": tk.quarterly_balance_sheet if q else tk.balance_sheet,
          "cashflow": tk.quarterly_cashflow if q else tk.cashflow}.get(statement, tk.income_stmt)
    if df is None or df.empty:
        return f"No {statement} statement for {t}."
    cur = (tk.fast_info.get("currency") if hasattr(tk, "fast_info") else "") or ""
    div, unit = (INR_CR, "Rs crore") if cur == "INR" else (1e6, f"{cur} million")
    df = (df.iloc[:, :4] / div).round(2)
    df.columns = [c.strftime("%Y-%m-%d") for c in df.columns]
    df = df.dropna(how="all").head(28)
    return f"{t} {frequency} {statement} statement, figures in {unit} (Yahoo Finance)\n" + df.to_string()


def mutual_fund(query):
    q = str(query).strip()
    if q.isdigit():
        code, name = int(q), None
    else:
        hits = _get(f"https://api.mfapi.in/mf/search?q={quote(q)}").json()
        if not hits:
            return f"No mutual fund scheme matches '{q}'."
        pref = [h for h in hits if "direct" in h["schemeName"].lower() and "growth" in h["schemeName"].lower()] or hits
        code, name = pref[0]["schemeCode"], pref[0]["schemeName"]
    d = _get(f"https://api.mfapi.in/mf/{code}").json()
    nav = [(datetime.strptime(x["date"], "%d-%m-%Y").date(), float(x["nav"])) for x in d.get("data", [])]
    if not nav:
        return f"No NAV history for scheme {code}."
    meta = d.get("meta", {})
    (d0, n0) = nav[0]
    out = [f"{meta.get('scheme_name', name)} (code {code}), {meta.get('fund_house', '')}, {meta.get('scheme_category', '')}",
           f"Latest NAV: Rs {n0:,.4f} on {d0:%d %b %Y}  (source: mfapi.in, from AMFI data)"]
    for yrs in (1, 3, 5):
        past = next(((dd, nn) for dd, nn in nav if dd <= d0 - timedelta(days=365 * yrs)), None)
        if past:
            cagr = ((n0 / past[1]) ** (1 / yrs) - 1) * 100
            out.append(f"  {yrs}-year return: {cagr:.2f}% a year (NAV {past[1]:,.4f} on {past[0]:%d %b %Y})")
    if not q.isdigit():
        others = [h["schemeName"] + f" ({h['schemeCode']})" for h in hits[:6] if h["schemeCode"] != code]
        if others:
            out.append("Other matching schemes: " + "; ".join(others))
    out.append("Past returns do not guarantee future returns.")
    return "\n".join(out)


def _usd_inr():
    return _get("https://api.frankfurter.app/latest?from=USD&to=INR").json()["rates"]["INR"]


def commodity_price(name="gold"):
    import yfinance as yf
    m = {"gold": ("GC=F", "troy ounce"), "silver": ("SI=F", "troy ounce"), "crude": ("CL=F", "barrel (WTI)"), "brent": ("BZ=F", "barrel (Brent)"),
         "natural gas": ("NG=F", "mmBtu"), "copper": ("HG=F", "pound"), "aluminium": ("ALI=F", "tonne"), "aluminum": ("ALI=F", "tonne")}
    k = next((k for k in m if k in str(name).lower()), "gold")
    tk, unit = m[k]
    h = yf.Ticker(tk).history(period="7d")
    if h.empty:
        return f"No price for {k}."
    usd, rate = h["Close"].iloc[-1], _usd_inr()
    out = f"{k.title()} ({tk}, international futures) {usd:,.2f} USD per {unit} on {h.index[-1]:%Y-%m-%d}; USD/INR {rate} (ECB)."
    if k == "gold":
        out += f"\n= about Rs {usd * rate / 31.1035 * 10:,.0f} per 10 g before import duty and GST (Indian retail prices are higher)."
    if k == "silver":
        out += f"\n= about Rs {usd * rate / 31.1035 * 1000:,.0f} per kg before import duty and GST."
    return out


def crypto_price(coins="bitcoin"):
    alias = {"btc": "bitcoin", "eth": "ethereum", "sol": "solana", "xrp": "ripple", "doge": "dogecoin", "bnb": "binancecoin", "ada": "cardano"}
    ids = [alias.get(c.lower(), c.lower()) for c in re.split(r"[,\s]+", str(coins)) if c.strip()][:10]
    d = _get("https://api.coingecko.com/api/v3/simple/price", params={"ids": ",".join(ids), "vs_currencies": "inr,usd",
                                                                        "include_24hr_change": "true"}).json()
    if not d:
        return "No such coin on CoinGecko (use names like bitcoin, ethereum)."
    return "CoinGecko\n" + "\n".join(f"  {k}: Rs {_fmt(v.get('inr'), 0)} / USD {_fmt(v.get('usd'))}  (24h {v.get('inr_24h_change', 0):+.2f}%)"
                                     for k, v in d.items()) + "\nCrypto is not legal tender in India; gains are taxed at 30% (s.115BBH) - check current law."


# =====================================================================================
# ECONOMY, NEWS, GENERAL KNOWLEDGE
# =====================================================================================
def currency_rate(base="USD", target="INR", amount=1, on_date=None):
    path = on_date if on_date else "latest"
    d = _get(f"https://api.frankfurter.app/{path}", params={"from": base.upper(), "to": target.upper(), "amount": amount}).json()
    r = d["rates"].get(target.upper())
    return f"{amount} {base.upper()} = {r} {target.upper()} on {d['date']} (European Central Bank reference rate via frankfurter.app; RBI's own reference rate can differ slightly)"


WB = {"gdp": "NY.GDP.MKTP.CD", "gdp growth": "NY.GDP.MKTP.KD.ZG", "inflation": "FP.CPI.TOTL.ZG", "unemployment": "SL.UEM.TOTL.ZS",
      "population": "SP.POP.TOTL", "gdp per capita": "NY.GDP.PCAP.CD", "exports": "NE.EXP.GNFS.ZS", "imports": "NE.IMP.GNFS.ZS",
      "fdi": "BX.KLT.DINV.CD.WD", "lending rate": "FR.INR.LEND", "real interest rate": "FR.INR.RINR", "debt": "GC.DOD.TOTL.GD.ZS",
      "tax revenue": "GC.TAX.TOTL.GD.ZS", "current account": "BN.CAB.XOKA.GD.ZS"}


def world_bank(indicator="gdp growth", country="IN", years=8):
    ind = str(indicator).lower().strip()
    code = WB.get(ind) or next((v for k, v in sorted(WB.items(), key=lambda kv: -len(kv[0])) if k in ind), indicator)
    # only the simple per_page form answers fast (tested 14 Dec 2026: mrnev= and date= filters time out); newest years come first
    # a fixed request size (their server answers repeated requests from its cache fast) + a 7-day local copy
    url, prm = f"https://api.worldbank.org/v2/country/{country}/indicator/{code}", {"format": "json", "per_page": 12}
    CACHE.mkdir(parents=True, exist_ok=True)
    cf = CACHE / f"wb_{country}_{code}.json"
    if cf.exists() and time.time() - cf.stat().st_mtime < 7 * 86400:
        j = json.loads(cf.read_text(encoding="utf-8"))
    else:
        j = None
        for t in (20, 30):                                  # the World Bank server is sometimes very slow: one retry
            try:
                j = _get(url, params=prm, timeout=t).json()
                cf.write_text(json.dumps(j), encoding="utf-8")
                break
            except requests.RequestException:
                time.sleep(2)
        if j is None:
            return (f"The World Bank server did not answer in time for '{indicator}' ({code}). Tell the user it is slow right now; "
                    "use web_search for the figure (cite the source) or try again in a few minutes.")
    if len(j) < 2 or not j[1]:
        return f"No World Bank data for '{indicator}' ({code}). Known: {', '.join(WB)}."
    rows = [x for x in j[1] if x["value"] is not None][:int(years or 8)]
    name = j[1][0]["indicator"]["value"]
    return f"World Bank: {name}, {j[1][0]['country']['value']} (latest available years)\n" + "\n".join(
        f"  {x['date']}: {_fmt(x['value'])}" for x in rows)


def news(query, n=8):
    import feedparser
    f = feedparser.parse(_get(f"https://news.google.com/rss/search?q={quote(str(query))}&hl=en-IN&gl=IN&ceid=IN:en").content)
    if not f.entries:
        return "No news found."
    return "Google News (India)\n" + "\n".join(
        f"{i}. {e.title}\n   {e.get('published', '')[:16]} | {e.get('source', {}).get('title', '')} | {e.link}" for i, e in enumerate(f.entries[:int(n or 8)], 1))


def wikipedia(topic):
    t = str(topic).strip()
    s = _get("https://en.wikipedia.org/w/api.php", params={"action": "opensearch", "search": t, "limit": 1, "format": "json"}).json()
    title = (s[1] or [t])[0]
    d = _get(f"https://en.wikipedia.org/api/rest_v1/page/summary/{quote(title.replace(' ', '_'))}").json()
    return f"Wikipedia: {d.get('title')}\n{d.get('extract', 'No summary.')}\n{d.get('content_urls', {}).get('desktop', {}).get('page', '')}"


# =====================================================================================
# INDIA / GOVERNMENT
# =====================================================================================
def ifsc_lookup(ifsc):
    try:
        d = _get(f"https://ifsc.razorpay.com/{str(ifsc).strip().upper()}").json()
    except requests.HTTPError:
        return f"IFSC {ifsc} not found (it should be 11 characters, like HDFC0000001)."
    return "Razorpay IFSC directory (from RBI lists)\n" + "\n".join(f"  {k}: {d.get(k)}" for k in
                                                                     ("BANK", "IFSC", "BRANCH", "ADDRESS", "CITY", "DISTRICT", "STATE", "MICR", "NEFT", "RTGS", "IMPS", "UPI"))


def pincode_lookup(pincode):
    d = _get(f"https://api.postalpincode.in/pincode/{str(pincode).strip()}").json()[0]
    if d.get("Status") != "Success":
        return f"PIN code {pincode} not found."
    po = d["PostOffice"]
    return f"India Post: PIN {pincode} - {po[0]['District']}, {po[0]['State']} ({len(po)} post offices)\n" + "\n".join(
        f"  {p['Name']} ({p['BranchType']}, {p['DeliveryStatus']})" for p in po[:10])


GST_STATES = {"01": "Jammu and Kashmir", "02": "Himachal Pradesh", "03": "Punjab", "04": "Chandigarh", "05": "Uttarakhand", "06": "Haryana",
              "07": "Delhi", "08": "Rajasthan", "09": "Uttar Pradesh", "10": "Bihar", "11": "Sikkim", "12": "Arunachal Pradesh", "13": "Nagaland",
              "14": "Manipur", "15": "Mizoram", "16": "Tripura", "17": "Meghalaya", "18": "Assam", "19": "West Bengal", "20": "Jharkhand",
              "21": "Odisha", "22": "Chhattisgarh", "23": "Madhya Pradesh", "24": "Gujarat", "26": "Dadra and Nagar Haveli and Daman and Diu",
              "27": "Maharashtra", "29": "Karnataka", "30": "Goa", "31": "Lakshadweep", "32": "Kerala", "33": "Tamil Nadu", "34": "Puducherry",
              "35": "Andaman and Nicobar Islands", "36": "Telangana", "37": "Andhra Pradesh", "38": "Ladakh", "97": "Other Territory", "99": "Centre Jurisdiction"}
PAN_TYPE = {"P": "Individual", "C": "Company", "H": "HUF", "F": "Firm / LLP", "A": "Association of Persons", "T": "Trust", "B": "Body of Individuals",
            "L": "Local Authority", "J": "Artificial Juridical Person", "G": "Government"}
_B36 = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def gstin_checksum(g14):
    s = 0
    for i, ch in enumerate(g14):
        p = _B36.index(ch) * (2 if i % 2 else 1)
        s += p // 36 + p % 36
    return _B36[(36 - s % 36) % 36]


def pan_check(pan):
    p = str(pan).strip().upper()
    if not re.fullmatch(r"[A-Z]{5}[0-9]{4}[A-Z]", p):
        return f"{p}: NOT a valid PAN format (5 letters, 4 digits, 1 letter)."
    return f"{p}: valid PAN format; holder type '{p[3]}' = {PAN_TYPE.get(p[3], 'unknown')}. (Format check only - not verified with the Income Tax Department.)"


def gstin_check(gstin):
    g = str(gstin).strip().upper()
    if not re.fullmatch(r"[0-9]{2}[A-Z0-9]{10}[0-9A-Z][Z0-9A-Z][0-9A-Z]", g):
        return f"{g}: NOT a valid GSTIN format (15 characters: 2-digit state code + PAN + entity no. + Z + check character)."
    ok = gstin_checksum(g[:14]) == g[14]
    return (f"{g}: check character {'CORRECT' if ok else 'WRONG - probably a typing error or a fake GSTIN'}; state {g[:2]} = "
            f"{GST_STATES.get(g[:2], 'unknown')}; PAN {g[2:12]} ({PAN_TYPE.get(g[5], 'unknown')}); registration no. {g[12]} for this PAN in the state.\n"
            "(Offline check of the format and check digit. Whether it is active and its legal name need the GST portal search: "
            "https://services.gst.gov.in/services/searchtp )")


def data_gov_in(resource_id, filters=None, limit=10):
    kf = Path.home() / ".datagovin" / "api_key.txt"
    if not kf.exists():
        return ("data.gov.in needs a free API key. Ask the user to sign up at https://data.gov.in (My Account -> API key) and save the key "
                f"in the file {kf} (do not paste it in the chat). Then try again.")
    params = {"api-key": kf.read_text().strip(), "format": "json", "limit": int(limit or 10)}
    for k, v in (filters or {}).items():
        params[f"filters[{k}]"] = v
    d = _get(f"https://api.data.gov.in/resource/{resource_id}", params=params).json()
    return f"data.gov.in: {d.get('title', resource_id)} ({d.get('total', '?')} records)\n" + json.dumps(d.get("records", [])[:int(limit or 10)], ensure_ascii=False, indent=1)[:3000]


def _public_host(host):
    try:
        for fam, _, _, _, sa in socket.getaddrinfo(host, None):
            ip = ipaddress.ip_address(sa[0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
                return False
        return True
    except Exception:
        return False


def api_call(url, params=None):
    """GET any PUBLIC web API (read-only). Blocks this laptop and the local network, so it cannot reach private systems."""
    u = urlparse(str(url))
    if u.scheme not in ("http", "https") or not u.hostname or not _public_host(u.hostname):
        return "Refused: only public http(s) internet addresses can be called."
    A.log_web("api", url)
    r = requests.get(url, params=params or {}, headers=UA, timeout=20, stream=True)
    body = r.raw.read(300_000, decode_content=True)
    ct = r.headers.get("Content-Type", "")
    txt = body.decode(r.encoding or "utf-8", errors="replace")
    if "json" in ct:
        try:
            txt = json.dumps(json.loads(txt), ensure_ascii=False, indent=1)
        except Exception:
            pass
    elif "html" in ct:
        txt = re.sub(r"\s+", " ", re.sub(r"(?s)<[^>]+>", " ", re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", txt)))
    return f"(GET {r.url} -> status {r.status_code}, {ct})\n{txt[:3500]}"


# =====================================================================================
# CALCULATORS
# =====================================================================================
def fin_calc(kind, params):
    import numpy_financial as npf
    p = params if isinstance(params, dict) else json.loads(params or "{}")
    k = str(kind).lower()
    f = lambda key, d=None: float(p[key]) if key in p else d
    if k == "emi":
        P, r, n = f("principal"), f("annual_rate") / 1200, int(f("months"))
        emi = P * r * (1 + r) ** n / ((1 + r) ** n - 1) if r else P / n
        return f"EMI = Rs {emi:,.2f} a month for {n} months; total paid Rs {emi * n:,.2f}; total interest Rs {emi * n - P:,.2f}"
    if k == "loan_schedule":
        P, r, n = f("principal"), f("annual_rate") / 1200, int(f("months"))
        emi = P * r * (1 + r) ** n / ((1 + r) ** n - 1) if r else P / n
        rows, bal = [], P
        for m in range(1, n + 1):
            i = bal * r
            bal -= emi - i
            if m <= 12 or m == n:
                rows.append(f"  month {m:>3}: EMI {emi:,.2f} = interest {i:,.2f} + principal {emi - i:,.2f}; balance {max(bal, 0):,.2f}")
        return f"Loan schedule (first 12 months and the last)\n" + "\n".join(rows)
    if k == "npv":
        r, cf = f("rate") / 100, [float(x) for x in p["cashflows"]]
        return f"NPV at {r * 100:g}% = {sum(c / (1 + r) ** t for t, c in enumerate(cf)):,.2f} (first cash flow at time 0, not discounted)"
    if k == "irr":
        return f"IRR = {npf.irr([float(x) for x in p['cashflows']]) * 100:.4f}% per period"
    if k == "xirr":
        from scipy.optimize import brentq
        ds = [datetime.strptime(d, "%Y-%m-%d").date() for d in p["dates"]]
        cf = [float(x) for x in p["cashflows"]]
        g = lambda r: sum(c / (1 + r) ** ((d - ds[0]).days / 365) for c, d in zip(cf, ds))
        return f"XIRR = {brentq(g, -0.99, 10) * 100:.4f}% a year"
    if k == "cagr":
        return f"CAGR = {((f('end') / f('start')) ** (1 / f('years')) - 1) * 100:.4f}% a year"
    if k == "sip":
        m, r, yrs = f("monthly"), f("annual_rate") / 1200, f("years")
        n = int(yrs * 12)
        fv = m * (((1 + r) ** n - 1) / r) * (1 + r) if r else m * n
        return f"SIP of Rs {m:,.0f}/month for {yrs:g} years at {f('annual_rate'):g}%: invested Rs {m * n:,.0f}, value Rs {fv:,.0f}, gain Rs {fv - m * n:,.0f}"
    if k in ("fd", "compound", "lumpsum"):
        P, r, yrs, c = f("principal"), f("annual_rate") / 100, f("years"), f("compounding_per_year", 4)
        fv = P * (1 + r / c) ** (c * yrs)
        return f"Maturity value = Rs {fv:,.2f} (interest Rs {fv - P:,.2f}), {int(c)} compounding(s) a year"
    if k == "depreciation":
        cost, yrs, method = f("cost"), int(f("years", 5)), p.get("method", "wdv").lower()
        salvage, rate = f("salvage", 0), f("rate")
        rows, bv = [], cost
        for y in range(1, yrs + 1):
            d = (cost - salvage) / f("life") if method == "slm" and f("life") else (cost * rate / 100 if method == "slm" else bv * rate / 100)
            bv -= d
            rows.append(f"  year {y}: depreciation {d:,.2f}; closing book value {bv:,.2f}")
        return f"{method.upper()} depreciation schedule (full years; part-year use needs time-apportioning)\n" + "\n".join(rows)
    if k == "gst":
        amt, rate, incl, inter = f("amount"), f("rate"), bool(p.get("inclusive", False)), bool(p.get("interstate", False))
        base = amt / (1 + rate / 100) if incl else amt
        tax = base * rate / 100
        split = f"IGST {tax:,.2f}" if inter else f"CGST {tax / 2:,.2f} + SGST {tax / 2:,.2f}"
        return f"Taxable value {base:,.2f}; GST @ {rate:g}% = {tax:,.2f} ({split}); invoice total {base + tax:,.2f}"
    if k == "black_scholes":
        from scipy.stats import norm
        S, K, T, r, s = f("spot"), f("strike"), f("years"), f("rate") / 100, f("volatility") / 100
        d1 = (math.log(S / K) + (r + s * s / 2) * T) / (s * math.sqrt(T))
        d2 = d1 - s * math.sqrt(T)
        call = S * norm.cdf(d1) - K * math.exp(-r * T) * norm.cdf(d2)
        put = K * math.exp(-r * T) * norm.cdf(-d2) - S * norm.cdf(-d1)
        return f"Black-Scholes: call = {call:,.4f}, put = {put:,.4f} (d1 {d1:.4f}, d2 {d2:.4f}; European options, no dividends)"
    if k == "breakeven":
        fc, price, vc = f("fixed_costs"), f("price"), f("variable_cost")
        units = fc / (price - vc)
        return f"Break-even = {units:,.2f} units = Rs {units * price:,.2f} of sales (contribution {price - vc:,.2f}/unit, P/V ratio {(price - vc) / price * 100:.2f}%)"
    if k == "rule72":
        return f"Money doubles in about {72 / f('annual_rate'):.1f} years at {f('annual_rate'):g}% (exact: {math.log(2) / math.log(1 + f('annual_rate') / 100):.2f} years)"
    return ("Unknown kind. Use one of: emi, loan_schedule, npv, irr, xirr, cagr, sip, fd, depreciation, gst, black_scholes, breakeven, rule72. "
            "Or use the python tool for anything else.")


# =====================================================================================
# REPORTS: dashboards, Excel, Power BI
# =====================================================================================
def _books_df(sql):
    import pandas as pd
    q = str(sql).strip().rstrip(";")
    if not re.match(r"(?is)^\s*(select|with)\b", q) or re.search(r"(?i)\b(insert|update|delete|drop|alter|create|attach|pragma)\b", q):
        raise ValueError("only SELECT queries on the books are allowed")
    with sqlite3.connect(f"file:{A.BOOKS}?mode=ro", uri=True) as db:
        return pd.read_sql_query(q, db)


def dashboard(title, charts, run_dir):
    """charts: [{"sql": "...", "kind": "bar|line|pie|table", "x": col, "y": col, "title": "..."}] -> one interactive HTML page."""
    import plotly.express as px
    import plotly.io as pio
    charts = charts if isinstance(charts, list) else json.loads(charts)
    parts = []
    for c in charts[:8]:
        df = _books_df(c["sql"]) if c.get("sql") else __import__("pandas").DataFrame(c.get("rows", []))
        kind, x, y, t = c.get("kind", "bar"), c.get("x") or df.columns[0], c.get("y") or df.columns[-1], c.get("title", "")
        if kind == "table" or df.empty:
            parts.append(f"<h3>{t}</h3>" + df.head(200).to_html(index=False, float_format=lambda v: f"{v:,.2f}"))
            continue
        fig = {"line": px.line, "pie": None, "area": px.area, "scatter": px.scatter}.get(kind, px.bar)
        fig = px.pie(df, names=x, values=y, title=t) if kind == "pie" else fig(df, x=x, y=y, title=t, markers=True) if kind == "line" else fig(df, x=x, y=y, title=t)
        fig.update_layout(template="plotly_white", height=420, margin=dict(l=40, r=20, t=60, b=40))
        parts.append(pio.to_html(fig, include_plotlyjs=False, full_html=False))
    html = (f"<!doctype html><html><head><meta charset='utf-8'><title>{title}</title>"
            "<script src='https://cdn.plot.ly/plotly-2.35.2.min.js'></script><style>body{font-family:Segoe UI,Arial;margin:24px;max-width:1100px}"
            "table{border-collapse:collapse;font-size:13px}td,th{border:1px solid #ddd;padding:4px 8px;text-align:right}</style></head>"
            f"<body><h1>{title}</h1><p>Finance Assistant dashboard, {datetime.now():%d %b %Y %H:%M}. Source: the business books.</p>"
            + "".join(f"<section>{p}</section>" for p in parts) + "</body></html>")
    name = re.sub(r"[^A-Za-z0-9]+", "_", title).strip("_")[:40] + ".html"
    (run_dir / name).write_text(html, encoding="utf-8")
    return f"Dashboard saved as {name} ({len(parts)} chart(s)); the chat shows a link to open it."


def export_excel(sql, name, run_dir):
    df = _books_df(sql)
    fn = re.sub(r"[^A-Za-z0-9]+", "_", str(name or "export")).strip("_")[:40] + ".xlsx"
    df.to_excel(run_dir / fn, index=False)
    return f"Saved {len(df)} rows to {fn}; the chat shows a download link."


def export_powerbi(run_dir):
    """The books as a Power BI-ready star schema (Excel + CSV) and a .pbids file that opens Power BI Desktop on it."""
    import pandas as pd
    out = run_dir / "powerbi"
    out.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(f"file:{A.BOOKS}?mode=ro", uri=True) as db:
        fact = pd.read_sql_query("SELECT j.entry_id, j.fy, j.date, j.line_no, j.account, j.debit, j.credit, j.debit - j.credit AS amount_dr_minus_cr, "
                                 "e.source, e.category FROM journal_lines j JOIN entries e USING(entry_id)", db)
        acc = pd.read_sql_query("SELECT account, account_group, statement FROM accounts", db)
        tb = pd.read_sql_query("SELECT * FROM trial_balance", db)
    d = pd.to_datetime(fact["date"])
    dates = pd.DataFrame({"date": pd.date_range(d.min(), d.max()).strftime("%Y-%m-%d")})
    dd = pd.to_datetime(dates["date"])
    dates["year"], dates["month_no"], dates["month"] = dd.dt.year, dd.dt.month, dd.dt.strftime("%b %Y")
    dates["fy"] = [f"{y}-{str(y + 1)[2:]}" if m >= 4 else f"{y - 1}-{str(y)[2:]}" for y, m in zip(dd.dt.year, dd.dt.month)]
    dates["fy_quarter"] = ["Q" + str((m - 4) % 12 // 3 + 1) for m in dd.dt.month]
    xl = out / "finance_model.xlsx"
    with pd.ExcelWriter(xl) as w:
        for nm, df in (("fact_journal", fact), ("dim_account", acc), ("dim_date", dates), ("trial_balance", tb)):
            df.to_excel(w, sheet_name=nm, index=False)
            df.to_csv(out / f"{nm}.csv", index=False)
    (out / "Open in Power BI.pbids").write_text(json.dumps({"version": "0.1", "connections": [
        {"details": {"protocol": "file", "address": {"path": str(xl.resolve())}}, "options": {}, "mode": None}]}, indent=1), encoding="utf-8")
    (out / "README_PowerBI.txt").write_text(
        "1. Install Power BI Desktop (free, Microsoft Store).\n2. Double-click 'Open in Power BI.pbids' and tick all 4 sheets -> Load.\n"
        "3. Model view: link fact_journal[account] -> dim_account[account] and fact_journal[date] -> dim_date[date] (many-to-one).\n"
        "4. New measures (DAX):\n"
        "   Revenue = -CALCULATE(SUM(fact_journal[amount_dr_minus_cr]), dim_account[account_group] = \"Revenue from Operations\")\n"
        "   Expenses = CALCULATE(SUM(fact_journal[amount_dr_minus_cr]), dim_account[statement] = \"PL\") + [Revenue]\n"
        "   Net Profit = -CALCULATE(SUM(fact_journal[amount_dr_minus_cr]), dim_account[statement] = \"PL\")\n"
        "   Net Profit % = DIVIDE([Net Profit], [Revenue])\n"
        "5. Slicers: dim_date[fy], dim_date[month]; visuals: revenue by month, expenses by account_group, top parties.\n"
        "Publishing to the Power BI service needs a Microsoft work account; Power BI Desktop itself is free.\n", encoding="utf-8")
    import shutil
    shutil.make_archive(str(run_dir / "powerbi_pack"), "zip", out)
    return (f"Power BI pack ready: {len(fact)} journal lines, {len(acc)} accounts, {len(dates)} dates. Files: powerbi_pack.zip "
            f"(finance_model.xlsx, 4 CSVs, 'Open in Power BI.pbids', README). Also in folder {out}.")


# =====================================================================================
# TOOLBOXES, ROUTER, DISPATCH
# =====================================================================================
S, N, O, B = {"type": "string"}, {"type": "number"}, {"type": "object"}, {"type": "boolean"}
TOOLS_PLUS = {
    "stock_quote": ("market", "Latest price and day change for one or more shares/indices (Yahoo Finance). tickers: comma list, NSE ends in .NS (TCS.NS), "
                    "BSE .BO, ^NSEI Nifty 50, ^BSESN Sensex, US shares plain (AAPL).", {"tickers": S}, ["tickers"]),
    "market_movers": ("market", "Top gainers and losers of the Nifty 50 over a period (1d = last trading day vs the day before, 5d, 1mo, 3mo, 1y). "
                      "Use for 'today's/Friday's winners', 'best performing shares'. day=YYYY-MM-DD gives a SPECIFIC trading day (work out the "
                      "date from today's date, e.g. last Friday); without day you get the latest day.", {"period": S, "top": N, "day": S}, []),
    "company_fundamentals": ("market", "Company profile and ratios: sector, market cap, P/E, P/B, EPS, dividend yield, 52-week range, ROE, debt/equity, margins.",
                             {"ticker": S}, ["ticker"]),
    "company_financials": ("market", "A listed company's published income statement, balance sheet or cash flow (annual or quarterly, last 4 periods).",
                           {"ticker": S, "statement": {"type": "string", "enum": ["income", "balance", "cashflow"]},
                            "frequency": {"type": "string", "enum": ["annual", "quarterly"]}}, ["ticker"]),
    "mutual_fund": ("market", "Indian mutual fund NAV and 1/3/5-year returns (AMFI data via mfapi.in). query: fund name words or the scheme code.",
                    {"query": S}, ["query"]),
    "commodity_price": ("market", "Gold, silver, crude, brent, natural gas, copper, aluminium international prices, with INR conversion (gold per 10 g).",
                        {"name": S}, ["name"]),
    "crypto_price": ("market", "Crypto prices in INR and USD with 24h change (CoinGecko). coins: bitcoin, ethereum, ...", {"coins": S}, ["coins"]),
    "currency_rate": ("economy", "Exchange rate between two currencies, today or on a date YYYY-MM-DD (ECB reference rates).",
                      {"base": S, "target": S, "amount": N, "on_date": S}, ["base", "target"]),
    "world_bank": ("economy", "Country economic data from the World Bank by year: gdp, gdp growth, inflation, unemployment, population, gdp per capita, "
                   "exports, imports, fdi, lending rate, debt, tax revenue, current account. country: ISO code (IN, US, CN).",
                   {"indicator": S, "country": S, "years": N}, ["indicator"]),
    "news": ("economy", "Latest news headlines with dates, sources and links (Google News India).", {"query": S}, ["query"]),
    "wikipedia": ("economy", "Short encyclopedia summary of a person, company, place or concept (Wikipedia).", {"topic": S}, ["topic"]),
    "ifsc_lookup": ("india_gov", "Bank branch details from an IFSC code (bank, branch, address, MICR, NEFT/RTGS/IMPS/UPI).", {"ifsc": S}, ["ifsc"]),
    "pincode_lookup": ("india_gov", "Indian PIN code -> district, state and post offices (India Post).", {"pincode": S}, ["pincode"]),
    "gstin_check": ("india_gov", "Check a GSTIN: format, check digit (catches typing errors and many fake GSTINs), state, PAN and entity type.",
                    {"gstin": S}, ["gstin"]),
    "pan_check": ("india_gov", "Check a PAN's format and holder type (individual, company, firm, HUF, trust...).", {"pan": S}, ["pan"]),
    "data_gov_in": ("india_gov", "Open Government Data India (data.gov.in) dataset records by resource id, with optional filters {field: value}.",
                    {"resource_id": S, "filters": O, "limit": N}, ["resource_id"]),
    "api_call": ("india_gov", "Call any PUBLIC web API or open-data URL with GET (read-only) and read the JSON/text. Use for government and other "
                 "open APIs not covered by another tool (e.g. API Setu public specs, RBI/SEBI open data).", {"url": S, "params": O}, ["url"]),
    "fin_calc": ("calculators", "Exact finance calculator. kind: emi, loan_schedule, npv, irr, xirr, cagr, sip, fd, depreciation, gst, black_scholes, "
                 "breakeven, rule72. params examples: emi {principal, annual_rate, months}; npv {rate, cashflows[]}; xirr {dates[], cashflows[]}; "
                 "sip {monthly, annual_rate, years}; fd {principal, annual_rate, years, compounding_per_year}; depreciation {cost, method slm|wdv, rate or life, "
                 "years, salvage}; gst {amount, rate, inclusive, interstate}; black_scholes {spot, strike, years, rate, volatility}; breakeven {fixed_costs, "
                 "price, variable_cost}; rule72 {annual_rate}.", {"kind": S, "params": O}, ["kind", "params"]),
    "dashboard": ("reports", "Make an interactive dashboard page (Plotly) from the books. charts: list of {sql, kind bar|line|pie|area|table, x, y, title} "
                  "(up to 8). The user gets a link.", {"title": S, "charts": {"type": "array", "items": {"type": "object"}}}, ["title", "charts"]),
    "export_excel": ("reports", "Save the result of a SELECT on the books as an Excel file the user can download.", {"sql": S, "name": S}, ["sql"]),
    "export_powerbi": ("reports", "Export the whole books as a Power BI-ready model (Excel/CSV star schema + .pbids file + DAX measures) for Power BI "
                       "Desktop.", {}, []),
}
BOXES = {}
for _n, (_b, *_r) in TOOLS_PLUS.items():
    BOXES.setdefault(_b, []).append(_n)
BOX_INFO = {"market": "shares, indices, top gainers/losers, company ratios and financial statements, mutual funds, gold/commodities, crypto",
            "economy": "currency rates, World Bank country data (GDP, inflation...), news headlines, Wikipedia",
            "india_gov": "IFSC, PIN code, GSTIN and PAN checks, data.gov.in open data, calling any public/government API",
            "calculators": "exact EMI, NPV, IRR, XIRR, CAGR, SIP, FD, depreciation, GST, Black-Scholes, break-even",
            "reports": "interactive dashboards, Excel downloads, Power BI export of the books"}
OPEN_TOOLBOX = {"type": "function", "function": {
    "name": "open_toolbox", "description": "Open a toolbox to get more tools. Toolboxes: " + "; ".join(f"{k} = {v}" for k, v in BOX_INFO.items())
    + ". Already-open toolboxes' tools are listed with the other tools.",
    "parameters": {"type": "object", "properties": {"name": {"type": "string", "enum": list(BOXES)}}, "required": ["name"]}}}
ROUTES = {"market": r"share|stock|nifty|sensex|market|ticker|gainer|loser|winner|equity|ipo|p/?e\b|dividend|mutual fund|\bnav\b|\bsip\b|gold|silver|"
                    r"crude|commodit|crypto|bitcoin|ethereum|invest|portfolio|company.*(result|profit|revenue)|quarter",
          "economy": r"currenc|exchange rate|dollar|usd|euro|\bgbp\b|rupee|gdp|inflation|cpi|unemploy|economy|news|latest|headline|who is|what is .* company|wikipedia",
          "india_gov": r"ifsc|pin ?code|gstin|\bpan\b|data\.gov|api ?setu|government|scheme|pension|epfo|\bapi\b|ministry|digilocker|open data",
          "calculators": r"emi|loan|npv|irr|xirr|cagr|\bsip\b|\bfd\b|fixed deposit|depreciat|black.?scholes|option price|break.?even|calculat|rule of 72|double",
          "reports": r"dashboard|power ?bi|excel|download|export|report|visuali|chart|graph"}


def schema(name):
    _, d, p, r = TOOLS_PLUS[name]
    return {"type": "function", "function": {"name": name, "description": d, "parameters": {"type": "object", "properties": p, "required": r}}}


def route(question, history=None):
    """The router: which toolboxes to open before the AI starts (keywords in the question and the last turn)."""
    text = (question + " " + " ".join(h.get("q", "") for h in (history or [])[-1:])).lower()
    return [b for b, rx in ROUTES.items() if re.search(rx, text)]


class Toolset:
    """The tools the chat AI can see for one question: the core tools + opened toolboxes + open_toolbox."""

    def __init__(self, question, history=None):
        self.open = route(question, history)

    def schemas(self):
        return A.TOOL_SCHEMAS_V2 + [schema(n) for b in self.open for n in BOXES[b]] + [OPEN_TOOLBOX]

    def handles(self, name):
        return name == "open_toolbox" or name in TOOLS_PLUS

    def run(self, name, args, run_dir):
        try:
            if name == "open_toolbox":
                b = args.get("name")
                if b not in BOXES:
                    return f"No toolbox '{b}'. Toolboxes: {', '.join(BOXES)}."
                if b not in self.open:
                    self.open.append(b)
                return f"Toolbox '{b}' is open. New tools: {', '.join(BOXES[b])}."
            if TOOLS_PLUS[name][0] not in self.open:                   # a tool from a closed box: open it on the way
                self.open.append(TOOLS_PLUS[name][0])
            a = dict(args)
            if name in ("dashboard", "export_excel", "export_powerbi"):
                a["run_dir"] = run_dir
            if name == "stock_quote" or name.startswith(("market", "company", "mutual", "commodity", "crypto")):
                A.log_web("market", json.dumps(args)[:200])
            return globals()[name](**a)
        except Exception as e:
            return f"Tool error: {type(e).__name__}: {str(e)[:300]}"


GUIDE = """

Toolboxes (more tools):
- Besides the core tools you have toolboxes: """ + "; ".join(f"{k} ({v})" for k, v in BOX_INFO.items()) + """.
  Some are already open for this question (their tools are in your tool list). If you need another, call open_toolbox first.
- Never tell the user that a tool or data is "not available" before trying the right toolbox. If a tool returns an error,
  try once more or another tool, and then tell the user the exact error in plain words - do not pretend it worked.
- Prefer the exact tools over guessing: market prices -> stock_quote / market_movers; ratios -> company_fundamentals;
  calculations -> fin_calc or python; charts and dashboards -> python (PNG) or dashboard; Power BI -> export_powerbi.
- Prices and news change: always give the date of the data and its source. Market data is information, not investment advice.

Formulas (the chat screen shows them like a textbook):
- Write every formula in standard mathematical notation with LaTeX: inline between $...$, a main formula on its own line
  between $$...$$, e.g. $$C = S_0 N(d_1) - K e^{-rT} N(d_2)$$ or $$EMI = \\frac{P \\cdot r (1+r)^n}{(1+r)^n - 1}$$.
- NEVER write a formula as Python or programming code (no *, **, math.exp, np.log) unless the user asks for code.
- After the formula, explain each symbol in plain words, then show a small worked example with numbers.
- Do not use $ for rupees (write Rs or the rupee sign), so money is not mistaken for a formula.
- Only maths goes inside $...$ (no words, no space right after the opening $): write "e = base of natural log, $e \\approx 2.71828$".
- Always answer in English unless the user writes in another language."""

LABELS = {"stock_quote": "Getting share prices", "market_movers": "Finding the top gainers and losers", "company_fundamentals": "Reading company ratios",
          "company_financials": "Reading company financial statements", "mutual_fund": "Getting mutual fund NAV", "commodity_price": "Getting commodity prices",
          "crypto_price": "Getting crypto prices", "currency_rate": "Getting exchange rates", "world_bank": "Getting World Bank data",
          "news": "Reading the latest news", "wikipedia": "Reading Wikipedia", "ifsc_lookup": "Looking up the IFSC", "pincode_lookup": "Looking up the PIN code",
          "gstin_check": "Checking the GSTIN", "pan_check": "Checking the PAN", "data_gov_in": "Reading data.gov.in", "api_call": "Calling a public API",
          "fin_calc": "Calculating", "dashboard": "Building a dashboard", "export_excel": "Preparing an Excel file", "export_powerbi": "Preparing the Power BI pack",
          "open_toolbox": "Opening a toolbox"}
