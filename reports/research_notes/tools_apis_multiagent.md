# Free tools, APIs and multi-agent design for "Finance Assistant"

Research date: 14 December 2026. Written in simple English.

How these notes were checked:
- I read the official pages where I could and list them under each part.
- On 14 Dec 2026 I tested many endpoints from this laptop with plain `curl` calls (no login, no key). The result is in the "Live test" column: **OK** means it returned real data that day.
- Windows note: curl on this laptop failed TLS with `CRYPT_E_NO_REVOCATION_CHECK` until I added `--ssl-no-revoke`. Python `requests` is not affected.
- Nothing about the user was sent in any request.

---

## Part A: Government of India platforms

### A1. API Setu (apisetu.gov.in): what it is

- API Setu is the Government of India's "Open API" platform. It is run by MeitY, through NeGD and Digital India Corporation. It started in March 2020 under MeitY's 2015 Open API policy (SOP v02/2024).
- It is both a **marketplace and a directory**. Publishers include ministries, state departments, universities, exam boards, insurers and PSUs. Consumers subscribe to their APIs.
- The home page shows these partner platforms: DigiLocker, MeriPehchaan, UMANG, MyScheme, NAD, CBSE, GSTN, MCA and WCD.
- Use-case groups in the directory: KYC verification, education, banking and insurance (vendor verification), and employment.
- The APIs.guru mirror indexes **181 API Setu specifications** (OpenAPI files at `apisetu.gov.in/api_specification_v8/<name>.yaml`). Examples:

| Publisher on API Setu | What the API does | Base URL (from spec) |
|---|---|---|
| Income Tax Department (`pan`) | PAN Verification Record (via DigiLocker) | `https://apisetu.gov.in/pan/v3` → `POST /pancr/certificate` |
| EPFO (`epfindia`) | UAN card, Pension Certificate, Scheme Certificate | `https://apisetu.gov.in/epfindia/v3` |
| DGFT (`dgft`) | Importer-Exporter Code (IEC) verification | `https://apisetu.gov.in/dgft` → `GET /v1/iec/{iec}` |
| Dept. of Pension (`bhavishya`) | Pension documents | spec on API Setu |
| MoRTH and state transport departments | Driving licence, RC | ~35 specs |
| CBSE, state boards, universities | Marksheets and certificates | many specs |
| LIC and general/life insurers | Policy documents | many specs |
| UCO Bank, BPCL, HPCL, IOCL | Bank and LPG documents | specs |
| NeGD (`negd`), DigiLocker Issuer (`issuer`) | DigiLocker helper APIs | specs |

GSTN, e-way bill and MCA appear on API Setu only as partner logos or use cases. Their working APIs are reached through their own channels (see A3).

### A2. API Setu access model: the honest verdict

**An individual developer cannot just sign up and call these APIs.**

1. **Organisation registration.** Sign-up is at `https://partners.apisetu.gov.in/signup`. The SOP asks for:
   - a valid use case;
   - Proof of Identity and an Authority Letter;
   - **Organisation PAN, GST registration certificate and Certificate of Incorporation**;
   - a **domain-registered email** (not Gmail).

   Only one request is accepted per organisation (SOP v02/2024).
2. **Two approvals.** The API Setu team approves the sign-up. Then **each publisher must approve your subscription**: "access granted only after the publisher's approval" (API Setu docs).
3. **Credentials.** Every consumer spec I checked (179 of 180 consumer specs) needs two headers: `X-APISETU-CLIENTID` and `X-APISETU-APIKEY`. The only spec with no auth is the DigiLocker **Issuer** spec. That one is not for consumers: issuers build and host it themselves.
4. **Consent.** The consumer must capture the citizen's consent (physical or electronic) and keep consent logs (SOP, "Consent Management").
5. **Sandbox.** The site mentions a sandbox, but it sits behind the same partner login.
6. **DigiLocker.** Requesters first register on API Setu. A committee reviews eligibility. Per the DigiLocker FAQ, Aadhaar-based login is no longer supported.

**Is any API Setu API callable without registration?** I found none. All consumer APIs need a client id and API key.

What this means for us: a student prototype cannot use API Setu directly. The legal ways in are (a) apply as a registered company or institution, or (b) pay a licensed aggregator (KYC/verification vendors that resell PAN, GSTIN or EPFO checks).

### A3. Other Indian official sources

| Source | What is free | Programmatic access | Key or registration? | Live test 14-Dec-2026 |
|---|---|---|---|---|
| **data.gov.in (OGD Platform)** | Thousands of datasets, free | `https://api.data.gov.in/resource/<resource-id>?api-key=KEY&format=json&offset=0&limit=10` | **Yes. Free key** from "My Account" after signing up at data.gov.in | Without a key it returns `{"error":"Authorization field missing"}`. The endpoint is live. |
| **MoSPI API (eSankhyiki)** | CPI (from 2013), item-level CPI, WPI, and more | `https://api.mospi.gov.in/api/cpi/getCPIIndex?Format=JSON` | **Optional.** Without a token it returns only the **first 10 records**. For full data, sign up once (`/api/users/usersignup`), then call `/api/login` for a token valid 15 minutes (CPI API User Manual). | **OK**: returned Dec-2025 CPI rows with no token |
| **RBI DBIE** (`data.rbi.org.in`, new URL from 21-Jun-2024) | All RBI statistics | **No official public REST API found.** Download Excel from the portal. | No login needed to download | Portal OK (JavaScript app) |
| **RBI reference rate** | USD, GBP, EUR, JPY, AED, IDR reference rates (set by FBIL since 10-Jul-2018) | Archive form `rbi.org.in/scripts/ReferenceRateArchive.aspx` gives an Excel download | No key, but there is no JSON API | Not tested (form page) |
| **NSE** | Index and quote pages, archives | **Unofficial.** Undocumented JSON (`/api/marketStatus` and others) changes often and blocks bots. The **official free archive** CSV files are stable, e.g. `https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv` (list of all equities with ISIN). | No key | `marketStatus` OK. `allIndices` gave a 301 redirect. `EQUITY_L.csv` OK. |
| **BSE** | Web pages | `api.bseindia.com` is the internal site API, **not public** | n/a | **403 Access Denied** |
| **MCA (V3)** | Company/LLP master data: view free on mca.gov.in | **No official public API.** Paid third-party vendors sell it. Scraping may break MCA's terms. | Registered user needed only to buy documents | not tested |
| **GST: search taxpayer** | `services.gst.gov.in/services/searchtp`: free manual search with CAPTCHA | **No free official API.** GSTIN APIs (public and taxpayer) go through **GSPs** (GST Suvidha Providers) or ASPs. Some vendors give a few free lookups. | GSP contract needed | Page OK (manual only) |
| **GST rates / HSN** | GST portal "Search HSN/SAC" and CBIC rate pages | No API. Use the portal manually, or keep our own rate table from CBIC notifications (slabs changed from 22-Sep-2025). | n/a | n/a |
| **E-way bill / e-invoice** | Portal use is free for taxpayers | API only for a GSTIN that turns on "API registration → For GSP" with OTP, and through a chosen GSP. Direct API for e-invoice IRP only above Rs 5 crore turnover (ClearTax guide). | Needs a real GSTIN and a GSP | n/a |
| **Income-tax e-filing** | "Verify PAN status" and other **pre-login web services** are free for people | APIs only for **ERIs** (registered e-return intermediaries) and **approved agencies**. They need a Login API session, taxpayer consent for "Add Client", and approval from the Income Tax Department (e-filing API specifications page). | Yes: ERI or agency approval | n/a |
| **EPFO** | Member portal and passbook (personal login) | API Setu (UAN card, pension certificate) needs org approval. Private "EPFO passbook API" vendors use UAN plus OTP consent, and this area is under court scrutiny. | Yes | n/a |

**Bottom line for Part A:**
- From Government of India sources, **data.gov.in (free key)** and **MoSPI (works without a key for small pulls; a free sign-up gives full data)** are the two sources the agent can really call.
- **NSE archive CSVs** are usable official files.
- Everything that touches identity or tax data (PAN, GSTIN, EPFO, e-way bill, ITR, DigiLocker) is **restricted**. It needs an organisation, an intermediary licence and user consent.

---

## Part B: Free finance and data APIs for the prototype

Legend: **Key?** No = no sign-up needed. Free key = free sign-up.

| # | Name | Endpoint example (tested) | Key? | Rate limit / quota | Licence / terms notes | Live test |
|---|---|---|---|---|---|---|
| 1 | **yfinance** (Python, Apache-2.0) | `yf.Ticker("RELIANCE.NS").income_stmt / .balance_sheet / .cashflow / .quarterly_* / .ttm_*`, `.info`, `.fast_info`, `.history()`, `.dividends`, `.news`, `.calendar`, `yf.Search`, `yf.Sector`, `yf.Industry`, `yf.Market`. **Top movers:** `yf.screen("day_gainers" / "day_losers" / "most_actives", count≤250)`. These presets are US-focused, so for India build an `EquityQuery` filtered on region `in`. | No | Unofficial; Yahoo throttles heavy use | README: "Yahoo! finance API is intended for personal use only". Unofficial and can break. | Yahoo chart JSON for RELIANCE.NS: **OK** |
| 2 | **mfapi.in** (Indian MF NAV) | `https://api.mfapi.in/mf/125497/latest`, `/mf/125497` (full history), `/mf/search?q=parag`, `/mf` (all schemes) | No | Site says "no rate limiting"; updated 6 times a day | Community service; terms page empty, so cache results | **OK** |
| 3 | **AMFI NAVAll.txt** (official) | `https://portal.amfiindia.com/spages/NAVAll.txt` (the `www.amfiindia.com` URL now redirects here) | No | One daily text file, `;`-separated | Official AMFI file, best source of truth | **OK** |
| 4 | **Frankfurter** (ECB and other central banks) | `https://api.frankfurter.dev/v1/latest?base=USD&symbols=INR` (gave INR 92.42 on 11-Dec-2026). New **v2**: `/v2/rates?date=...`, `/v2/rates?from=...&to=...`, 219 currencies, history back to 1948 | No | "No quotas" (abuse throttling only) | Open source; can self-host. **Old domain `api.frankfurter.app` now returns 301**, so update any code. | **OK** |
| 5 | **ECB direct** | `https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml`, `https://data-api.ecb.europa.eu/service/data/EXR/D.USD.EUR.SP00.A?lastNObservations=1&format=jsondata` | No | Fair use | Official ECB | **OK** |
| 6 | **open.er-api.com** (ExchangeRate-API open access) | `https://open.er-api.com/v6/latest/USD` | No | Limited per IP; a 429 lasts 20 minutes. Updates once a day. | **Attribution required**: show "Rates By Exchange Rate API" with a link | **OK** |
| 7 | **RBI/FBIL reference rate** | RBI archive form, Excel download (see A3) | No | n/a | Official; best for Indian accounting (AS 11 / Ind AS 21 closing rate) | manual |
| 8 | **Gold/silver: gold-api.com** | `https://api.gold-api.com/price/XAU`, `/price/XAG`, `/price/XAU/INR` | No (for real-time) | 6 requests per second free; **history is paid** | Check /terms. Price is per troy ounce, not the Indian 10 g retail rate. | **OK** |
| 9 | **CoinGecko** | `https://api.coingecko.com/api/v3/simple/price?ids=bitcoin&vs_currencies=inr` | No (keyless) or free Demo key | Keyless: shared IP pool, about 5-30 calls/min, "not for production". Demo key: about 30 calls/min (some pages say 100), **10,000 calls/month**. | Attribution expected on the free tier | **OK** |
| 10 | **World Bank API v2** | `https://api.worldbank.org/v2/country/IN/indicator/FP.CPI.TOTL.ZG?format=json` | No | Fair use (one call timed out, the retry worked) | CC BY 4.0 data | **OK** (India CPI 2025 = 2.40%) |
| 11 | **IMF DataMapper** | `https://www.imf.org/external/datamapper/api/v2/NGDP_RPCH/IND?periods=2025,2026` | No | Not stated | **v1 path (`/api/v1/...`) returned 403**, so use **v2**. IMF SDMX at `https://api.imf.org/external/sdmx/2.1/dataflow` also answers. | v2 **OK** |
| 12 | **FRED** (St Louis Fed) | `https://api.stlouisfed.org/fred/series/observations?series_id=CPIAUCSL&api_key=KEY&file_type=json` | **Free key** (fredaccount.stlouisfed.org) | Not stated on the key page | One key per app; each user should use their own key | Without a key: "api_key is not set" |
| 13 | **IFSC (Razorpay)** | `https://ifsc.razorpay.com/HDFC0000001` | No | Not stated | Open data (Razorpay's IFSC project) | **OK** |
| 14 | **India PIN code** | `https://api.postalpincode.in/pincode/110001` | No | Not stated | Community API on India Post data | **OK** |
| 15 | **Wikipedia REST** | `https://en.wikipedia.org/api/rest_v1/page/summary/Goods_and_Services_Tax_(India)` | No | Be polite; send a descriptive User-Agent | CC BY-SA text | **OK** |
| 16 | **Google News RSS** | `https://news.google.com/rss/search?q=RBI+repo+rate&hl=en-IN&gl=IN&ceid=IN:en` | No | Unofficial; can throttle | Headlines and links only; respect publisher rights | **OK** |
| 17 | **Economic Times RSS** | `https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms` | No | n/a | Headlines only, personal use | **OK** |
| 18 | **Moneycontrol RSS** | `https://www.moneycontrol.com/rss/latestnews.xml` | No | n/a | Headlines only | **OK** |
| 19 | **Nager.Date holidays** | `https://date.nager.at/api/v3/PublicHolidays/2026/IN` | No | n/a | **India not supported: returns HTTP 204 (empty).** Use a local CSV of NSE trading holidays or a gazetted holiday list instead. | 204 = no data |
| 20 | **SEC EDGAR** (US filings + XBRL) | `https://data.sec.gov/submissions/CIK0000320193.json`, `/api/xbrl/companyfacts/CIK##########.json`, `/api/xbrl/frames/us-gaap/AccountsPayableCurrent/USD/CY2019Q1I.json` | No | **Max 10 requests per second** per user; bulk ZIP files are available nightly | Public data. SEC asks automated tools to send a descriptive User-Agent; use a generic app name, not personal details. | **OK** |
| 21 | **OpenCorporates** | `https://api.opencorporates.com/v0.4/companies/search?q=infosys` | **Yes: token now required** | Free only for approved open-data projects | Share-alike terms | **401** "Invalid Api Token". **Not usable without approval.** |
| 22 | **MoSPI CPI** (India inflation) | `https://api.mospi.gov.in/api/cpi/getCPIIndex?Format=JSON` | Optional (10 rows without a token) | Token lasts 15 minutes | Official GoI | **OK** |
| 23 | **data.gov.in** | see A3 | Free key | n/a | Government Open Data Licence – India | key needed |
| 24 | **NSE archives** | `https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv` | No | Be polite | Official files; do not hammer them | **OK** |

**Deprecated or broken in Dec 2026:**
- `api.frankfurter.app` now redirects; use `api.frankfurter.dev`.
- IMF DataMapper `/api/v1/` gives 403; use `/api/v2/`.
- OpenCorporates needs a token.
- Nager.Date has no India data.
- The AMFI `www` URL redirects to `portal.amfiindia.com`.
- BSE API is blocked.
- NSE JSON is unstable.

**Most useful for the chatbot (suggested new tools):**
1. `fx_rate`: Frankfurter, with open.er-api as fallback.
2. `mf_nav`: mfapi.in, with AMFI file as fallback.
3. `india_cpi`: MoSPI, with World Bank as fallback.
4. `macro_indicator`: World Bank and IMF v2.
5. `ifsc_lookup`.
6. `pincode_lookup`.
7. `news_rss`: Google News and ET.
8. `wiki_summary`.
9. `sec_company_facts`.
10. `crypto_price`.
11. `gold_price`.
12. `stock_fundamentals`: yfinance statements and screen.
13. `nse_equity_list`.
14. `datagovin_search`: free key.

---

## Part C: Power BI and dashboard hand-over

### C1. What is free in Power BI

- **Power BI Desktop** (Windows) is a free download. You can build full reports locally.
- **Power BI service, Fabric (Free) licence:** you can "create reports and dashboards for their own use". You **cannot share or collaborate** and cannot publish to other people's workspaces (Microsoft Learn, licence page, updated Dec 2026).
  - Sharing needs **Pro or PPU**, or content on Premium/Fabric F64+ capacity.
  - The free service also needs a work or school account.
- A **Fabric trial** gives PPU-like features for a limited time.

### C2. How our agent can "hand over" data to Power BI

| Method | Can the agent make it? | Notes |
|---|---|---|
| **CSV/Excel star schema** (fact_journal, dim_account, dim_party, dim_date, fact_tb, fact_bank) | Yes, easy | Best and simplest. One folder of CSVs; user does Get Data → Folder/Text. |
| **SQLite/DuckDB file** | Yes | Power BI needs an ODBC driver for SQLite, so CSV is simpler. |
| **.pbids file** (JSON connection file) | Yes | Opens Power BI Desktop with the source ready, e.g. `{"version":"0.1","connections":[{"details":{"protocol":"folder","address":{"path":"D:\\...\\powerbi_export"}},"mode":"Import"}]}`. Limits: **one data source per file**, no credentials, no table selection. Protocols include `file`, `folder`, `tds` (SQL Server), `odata` and `http`. |
| **PBIX** | **No** | Binary, undocumented. PBIX↔PBIP conversion only works through Desktop "Save as". |
| **PBIP project (TMDL + PBIR text files)** | **Partly** | PBIP is text-based and Microsoft says you can "programmatically generate and modify item definition text files". So the agent *could* write a TMDL semantic model (tables, relationships, DAX measures). Some report files have undocumented schemas, and wrong edits can stop Desktop opening. Advanced; optional later step. |

Recommended hand-over:
1. Export a star schema as CSV.
2. Add a `.pbids` file (folder protocol).
3. Add a `measures.dax.txt` with ready DAX: Revenue, Gross Profit, Current Ratio, and others.
4. Add a short "how to open" note.
5. Optional later: a PBIP template made once by hand in Desktop. The agent only refreshes the CSVs.

### C3. Free alternatives made from Python

| Tool | Licence | Good for | Note |
|---|---|---|---|
| **Plotly → standalone HTML** | MIT | Our current HTML dashboards (reports/index.html) | Zero server; works offline; best fit now |
| **Streamlit** | Apache-2.0 | Interactive app on the laptop (`streamlit run`) | Python only; easy chat + charts |
| **Apache Superset** | Apache-2.0 | BI server with SQL | Heavy (Docker); overkill for a laptop |
| **Metabase (OSS)** | AGPL | Simple BI on a database | Java/Docker; easy question builder |
| **Evidence / Quarto** | MIT | Markdown + SQL reports | Optional |

---

## Part D: Multi-agent design

### D1. Patterns and what they fix

| Pattern | How it works | Best use in our project | Cost |
|---|---|---|---|
| **Maker-checker** | Agent A makes, agent B (ideally a different model) checks against rules; B can veto and send it back | Journal entries, GST split, reconciliations: the classic accounting control | ~2× calls |
| **Deterministic checker** | Python rules, not an LLM, check the output: Dr = Cr, GST = rate × taxable, TB balances, BS balances | **Most valuable and free**: catches arithmetic errors with 0 tokens | ~0 |
| **Self-consistency / voting** | Sample the same prompt N times and take the majority | Ambiguous classifications (ledger head, GST rate) | N× calls |
| **Debate / critic** | Agents argue over rounds | Rarely worth it; voting gives most of the gain (Choi et al. 2025) | high |
| **Planner-executor** | Planner writes steps; executor runs tools | Multi-step chat questions | +1 call |
| **Router + specialists** | Small, cheap router picks one specialist with 3-5 tools | Chatbot: fewer tools per prompt means fewer wrong tool calls and fewer tokens | +1 small call |
| **Human-in-the-loop** | Pause for approval on low confidence | Posting to books, final statements | 0 tokens |

### D2. Frameworks (all free/open source)

| Framework | Licence | Groq / Gemini / Ollama | Comment |
|---|---|---|---|
| **LangGraph** | MIT | Yes (LangChain integrations `langchain-groq`, `langchain-google-genai`, `langchain-ollama`) | Graph of states and nodes; checkpoints, human-in-the-loop, durable execution. **Best fit for the accounting pipeline.** |
| **CrewAI** | MIT | Gemini native; Groq and Ollama via LiteLLM (`groq/...`, `ollama/...`) | Role-based "crew"; quick to start, less control |
| **AutoGen** (Microsoft) | MIT (code) | via OpenAI-compatible clients | **Archived / maintenance mode.** Successor is Microsoft Agent Framework. Do not start new work here. |
| **AG2** (community fork of AutoGen) | Apache-2.0 | via LiteLLM / OpenAI-compatible | Group-chat style |
| **OpenAI Agents SDK** | MIT | Any OpenAI-compatible `base_url` (Groq, Ollama) or LiteLLM | Handoffs and guardrails. Call `set_tracing_disabled(True)` if there is no OpenAI key. |
| **smolagents** (Hugging Face) | Apache-2.0 | LiteLLMModel, Ollama, Transformers | Very small; CodeAgent writes Python, which fits our sandbox; has managed agents |
| **Google ADK** | Apache-2.0 | Gemini native; others via `LiteLlm` wrapper; Ollama connector | Good if Gemini is the main model |

**Advice:** our code is plain Python today (`scripts/agent.py`) and uses no framework. Two options:
- **Keep plain Python** and add a small router and a checker loop (fewest new dependencies, easiest to explain in the thesis).
- **Use LangGraph** only for the pipeline graph, where checkpoints and human approval are worth it.

Avoid AutoGen (archived).

### D3. Research evidence (2023-2026)

| Paper | Design | Measured result | Caveats |
|---|---|---|---|
| Du et al. 2023, *Improving Factuality and Reasoning through Multiagent Debate* (arXiv 2305.14325) | 3 agents, 2 debate rounds | Arithmetic 67.0→**81.8%**; GSM8K 77.0→**85.0%**; MMLU 63.9→**71.1%**; Biographies 66.0→73.8% | Many more calls; simple majority vote already gave 81% on GSM8K |
| Wang et al. 2023 (ICLR), *Self-Consistency* (arXiv 2203.11171) | Sample and vote | GSM8K **+17.9**, SVAMP +11.0, AQuA +12.2 points | N× cost |
| Li et al. 2024 (TMLR), *More Agents Is All You Need* (arXiv 2402.05120) | Sampling-and-voting with 40 agents | Llama2-13B GSM8K 0.35→**0.59**, beating single Llama2-70B (0.54); GPT-3.5 0.73→0.85 | Tokens grow with the number of agents; gains fall on tasks that are too hard |
| Choi, Zhu, Li 2025 (NeurIPS), *Debate or Vote* (arXiv 2508.17536) | Compare debate vs voting on 7 benchmarks | **Majority voting explains most of the gain from debate** | Use voting before debate |
| Cemri et al. 2025, *Why Do Multi-Agent LLM Systems Fail?* (arXiv 2503.13657) | 1,600+ traces, 7 frameworks | Gains over single agent "often minimal"; 14 failure modes in 3 groups: system design, inter-agent misalignment, **task verification** | Errors compound; weak verification is a key cause |
| FinCon, Yu et al. 2024 (arXiv 2407.06567) | Manager-analyst hierarchy + risk-control self-critique | Best cumulative return on all 8 stocks, e.g. TSLA **82.9%** vs FinMem 34.6%; portfolio 1 CR 113.8% vs best baseline 19.5% (GPT-4-Turbo, Oct-2022 to Jun-2023) | One test window, median of 5 runs, more hallucination on longer portfolio prompts |
| TradingAgents, Xiao et al. 2024 (arXiv 2412.20138) | Analysts, bull/bear researchers, trader, risk team | AAPL CR **26.6%** vs Buy&Hold −5.2%; Sharpe 8.21 (Jan-Mar 2024) | Only 3 months "because intensive LLM use is costly"; Sharpe unusually high |
| FinRobot, Yang et al. 2024 (arXiv 2405.14767) | 4-layer open-source platform, Financial Chain-of-Thought agents | Platform paper; no head-to-head accuracy numbers in the abstract | Good code reference: github.com/AI4Finance-Foundation/FinRobot |
| FinMaster, Jiang et al. 2025 (arXiv 2505.13533; ACL Findings 2026) | Benchmark of 183 accounting/audit/consulting tasks | LLMs ~**96%** on basic tasks but **~40%** on complex multi-step ones; single-metric 58%→**37%** multi-metric (error propagation) | Shows why we need checkers in a long pipeline |
| Wang et al. 2025, *Automating Financial Statement Audits with LLMs* (arXiv 2506.17282) | Single-LLM 5-stage audit on 371 S&P 500 statements | GPT-4 finds the error *type* 0.90 but the exact *entry* only **0.74** (single error) / 0.59 (multiple); end-to-end success **3-4%** | Single prompt, older models, synthetic errors |
| Vijayaraghavan et al. 2026, *Team of Rivals* (arXiv 2601.14351) | Planner + executors + independent **critics with veto**, cross-vendor models | Invoice-vs-QuickBooks reconciliation: single agent **60%** correct (10 trials); asking the same model to self-verify *hurt* (3 of 5 correct answers changed to wrong); multi-agent **90%** (18/20). In production, critics caught >90% of errors before users saw them. | Company's own system; small baselines; **2-3× latency, ~39% of credits spent on retries** |

**Lessons for our design:**
1. **Independent checking works; self-checking by the same model may hurt.** Use code-based checks first, and a *different* model as the LLM critic: Groq GPT-OSS checks Gemini, or the reverse.
2. **Voting is cheaper than debate** for the same gain. Use 3-sample voting only on uncertain items.
3. **Long chains lose accuracy** (FinMaster 58→37%). So put a hard gate after each stage and do not pass errors forward.
4. More agents means more calls, which matters on free tiers. Groq `openai/gpt-oss-120b` free plan: **30 RPM, 1K requests/day, 8K tokens/min, 200K tokens/day** (Groq rate-limits page). Gemini free limits are shown in AI Studio. So spend LLM calls only where rules cannot decide.

### D4. Recommended architecture 1: accounting pipeline

Documents → Journal → Reconciliation → Statements. The flow is fixed (a LangGraph-style state machine or plain Python stages). Each stage has a **maker**, a **rule checker** and, only when needed, an **LLM critic**.

```
[1 Intake]     file type, scanned? → OCR (local)                    (no LLM)
     |
[2 Extractor]  Maker: Gemini Flash (vision) → JSON invoice fields
     |         Rule checker: Pydantic schema, GSTIN regex+checksum, date, qty*rate=amount,
     |                       CGST=SGST, IGST vs intra-state, totals tie
     |         If fail → retry once with the error message → if still fail → Critic (Groq gpt-oss-120b)
     |         If confidence low → HUMAN REVIEW queue
[3 Classifier] Maker: Groq gpt-oss-20b → ledger head + GST rate (with ICAI/CoA retrieval)
     |         Voting: 3 samples ONLY when the first answer's confidence is low
     |         Rule checker: account exists in CoA, nature matches (asset/expense), ITC eligibility table
[4 Journal]    Deterministic Python builds JE from classified fields (no LLM)
     |         Gate: Dr = Cr, party ledger exists, period open
[5 Reconcile]  Python matching (bank vs books, GSTR-2B vs purchase register, party ledgers)
     |         LLM (Groq 20b) only to EXPLAIN unmatched items and suggest entries
     |         Critic (different model) approves any suggested adjusting entry → human approval
[6 Statements] Python: TB → P&L → BS (Schedule III mapping)
     |         Gate: TB balances, BS balances, P&L profit = change in reserves, cash-flow ties
[7 Reviewer]   LLM writes notes/ratios commentary; Critic checks every number against SQL
     |
[8 Export]     HTML dashboard + CSV star schema + .pbids for Power BI
```

Rules for this pipeline:
- About 80% of the checks are Python and cost 0 tokens.
- LLM calls are needed in only 3 places: extract, classify, explain.
- The critic is always a **different provider** from the maker.
- Ollama Qwen 2.5 7B is the offline fallback when both cloud quotas run out.
- Log every stage's input, output and checker result. This gives the thesis its per-stage error rates.

### D5. Recommended architecture 2: chatbot (router + specialists)

```
User question
   |
[Router]  small fast model (Groq gpt-oss-20b, or local Qwen 7B when offline)
          Output JSON: {"specialist": "...", "needs_plan": true/false}
          Fallback: keyword rules if the router call fails
   |
   +-- Books Analyst ...... tools: sql_books (read-only), python_sandbox, memory_search
   +-- Tax & Standards .... tools: icai_search, gst_rate_table (local), web_search, read_webpage
   +-- Markets ............ tools: yfinance (prices/statements/screen), mf_nav, nse_equity_list, crypto_price, gold_price
   +-- Macro & FX ......... tools: fx_rate (Frankfurter/ECB), india_cpi (MoSPI), world_bank, imf, fred(key), datagovin(key)
   +-- Lookup ............. tools: ifsc_lookup, pincode_lookup, wiki_summary, sec_edgar, news_rss
   |
[Planner] only when needs_plan = true (multi-part question): splits into ≤3 sub-tasks → specialists
   |
[Verifier] (a) Python: every number in the answer must appear in a tool result (string/number match)
           (b) LLM critic (different provider) ONLY for answers with calculations or advice
           Fail → one repair round → else answer with "not verified" flag
   |
Answer + sources + which tools were used
```

Why this design fits the free tiers:
- Each specialist sees only 3-5 tools, so its prompt is smaller and its tool choice is more accurate.
- A typical question costs **2-3 LLM calls**: router, specialist, and sometimes the critic. Debate would cost 6-10.
- Cache API results (FX daily, NAV daily, CPI monthly) in SQLite so repeated questions use no API calls.
- Rotate providers: Gemini as maker, Groq as checker, Ollama as offline backup. Respect the `retry-after` header on 429 errors.
- Measure it: run the existing `agent_benchmark.py` questions with a single agent and with router + verifier. Report accuracy, calls per question and latency. This is the thesis's own evidence, alongside the papers above.

---

## Sources actually read or tested

**API Setu and Government of India**
- https://apisetu.gov.in/ ; https://directory.apisetu.gov.in/ ; https://docs.apisetu.gov.in/document-central/explore-apisetu/Overview.html
- API Setu SOP v02/2024: https://cdn.apisetu.gov.in/portal/assets/sop-apisetu-v0.pdf
- NeGD API Setu press note: https://negd.gov.in/wp-content/uploads/2025/02/Press-Note-API-Setu.pdf
- API Setu specs via APIs.guru: https://api.apis.guru/v2/list.json and specs `apisetu.gov.in/pan`, `/epfindia`, `/dgft` (security headers `X-APISETU-CLIENTID`, `X-APISETU-APIKEY`)
- DigiLocker onboarding FAQ: https://www.digilocker.gov.in/assets/FAQ%20DL%20EL_onboarding.pdf
- MoSPI CPI API User Manual: https://api.mospi.gov.in/API/CPI%20API%20User%20Manual.pdf
- data.gov.in key usage (datagovindia package docs): https://econabhishek.github.io/datagovindia/reference/register_api_key.html
- RBI DBIE URL change: https://website.rbi.org.in/web/rbi/-/press-releases/reserve-bank-s-database-on-indian-economy-portal-change-in-url ; RBI reference rate archive: https://rbi.org.in/scripts/ReferenceRateArchive.aspx
- Income-tax e-filing API specifications: https://www.incometax.gov.in/iec/foportal/api-specifications ; Verify PAN help: https://www.incometax.gov.in/iec/foportal/help/how-to-verify-pan
- GSP / e-way bill API access guides: https://sovos.com/in/wiki/enabling-api-access-to-gsp/ ; https://cleartax.in/s/gst-suvidha-provider-gsp-e-invoicing-api-access
- MCA data (secondary): https://surepass.io/faq/what-is-the-mca-data-api/

**Free APIs**
- yfinance: https://ranaroussi.github.io/yfinance/reference/index.html ; https://ranaroussi.github.io/yfinance/reference/api/yfinance.screen.html ; https://github.com/ranaroussi/yfinance
- mfapi: https://www.mfapi.in/
- Frankfurter: https://frankfurter.dev/
- ExchangeRate-API open access: https://www.exchangerate-api.com/docs/free
- CoinGecko: https://docs.coingecko.com/docs/keyless-public-api ; https://www.coingecko.com/en/api/pricing
- SEC EDGAR: https://www.sec.gov/search-filings/edgar-application-programming-interfaces ; https://www.sec.gov/about/developer-resources
- FRED key: https://fred.stlouisfed.org/docs/api/api_key.html
- IMF DataMapper help: https://www.imf.org/external/datamapper/api/help
- gold-api: https://gold-api.com/
- Groq rate limits: https://console.groq.com/docs/rate-limits

**Power BI**
- PBIDS: https://learn.microsoft.com/en-us/power-bi/connect-data/desktop-data-sources
- Licences: https://learn.microsoft.com/en-us/power-bi/fundamentals/service-features-license-type
- PBIP projects: https://learn.microsoft.com/en-us/power-bi/developer/projects/projects-overview

**Frameworks**
- LangGraph: https://docs.langchain.com/oss/python/langgraph/overview
- CrewAI LLMs: https://docs.crewai.com/en/concepts/llms
- AutoGen (archived): https://github.com/microsoft/autogen
- smolagents: https://huggingface.co/docs/smolagents/index
- OpenAI Agents SDK models: https://openai.github.io/openai-agents-python/models/
- Google ADK models: https://adk.dev/agents/models/
- Licence comparison (secondary): https://dev.to/aws/nine-agent-frameworks-compared-with-data-and-code-2imh

**Papers**
- https://arxiv.org/abs/2305.14325 (PDF tables read)
- https://arxiv.org/abs/2203.11171
- https://arxiv.org/html/2402.05120
- https://arxiv.org/abs/2508.17536
- https://arxiv.org/abs/2503.13657
- https://arxiv.org/html/2407.06567
- https://arxiv.org/html/2412.20138
- https://arxiv.org/abs/2405.14767
- https://arxiv.org/html/2505.13533v1
- https://arxiv.org/html/2506.17282v1
- https://arxiv.org/html/2601.14351v1

**Live endpoint tests (14-Dec-2026, plain curl, no key):** all URLs in the Part B table.
