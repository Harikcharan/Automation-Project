"""
agent_chat.py - a friendly chat screen for Finance Assistant, in the web browser, on this laptop only.

    .venv-rag/Scripts/python scripts/agent_chat.py          # opens http://127.0.0.1:8765
or double-click "Start Finance Assistant.bat" in the project folder.

The agent is the v2 agent (safety checks, privacy filter, memory, learning). It remembers the conversation, shows what it is
doing while it works, shows its charts and sources, and learns from the thumbs up / thumbs down buttons.
Nothing is reachable from other computers: the server listens on 127.0.0.1 only.
"""

import importlib.util
import json
import os
import re
import subprocess
import sys
import threading
import time
import uuid
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

sys.path.insert(0, str(Path(__file__).resolve().parent))

# ---- start-up self-check (14 Dec 2026 fix) ------------------------------------------------------------------------------
# Root cause of "stock tool not available": on 12-13 Dec the server was started with a Python that does not have the
# tools' libraries (yfinance, ddgs), so every stock/web call failed with ModuleNotFoundError and the AI told the user the
# tool was missing. Now: if any tool library is missing, restart automatically with the project's own Python (.venv-rag);
# if that is impossible, stop with a clear message instead of running with broken tools.
NEEDED = ["yfinance", "ddgs", "requests", "pandas", "matplotlib", "sentence_transformers"]
RAG_PY = Path(__file__).resolve().parent.parent / ".venv-rag" / "Scripts" / "python.exe"
_missing = [m for m in NEEDED if importlib.util.find_spec(m) is None]
if _missing:
    if RAG_PY.exists() and Path(sys.executable).resolve() != RAG_PY.resolve():
        print(f"Missing {_missing} in {sys.executable}; restarting with {RAG_PY}", flush=True)
        sys.exit(subprocess.call([str(RAG_PY), *sys.argv], env={**os.environ, "PYTHONUTF8": "1"}))
    sys.exit(f"Finance Assistant cannot start: libraries missing {_missing}. Run: .venv-rag\\Scripts\\pip install {' '.join(_missing)}")

import agent as A  # noqa: E402
import agent_learn as L  # noqa: E402
import chat_verifier as CV  # noqa: E402  (fact-checker agent)

PORT = 8765
CHATS = A.RES / "chats"
JOBS, LOCK = {}, threading.Lock()


def work_notes(trace, limit=1500):
    """23 Dec: a short record of the tools, inputs and results behind an answer. The page sends it back with the next
    question, so a follow-up ("show me the calculation") explains the SAME method and numbers instead of inventing new ones."""
    out = []
    for t in trace:
        if t.get("tool") in ("safety_check", "memory_search", "lessons", "output_guard", "(broken call)"):
            continue
        args = t.get("args") or {}
        arg = args.get("code") or args.get("query") or args.get("ticker") or args.get("url") or json.dumps(args, ensure_ascii=False)
        out.append(f"{t['tool']}: {str(arg)[:500]} -> {str(t.get('result', ''))[:250]}")
    return " | ".join(out)[:limit]


UNSURE = re.compile(r"\bI (do not|don't|could not|couldn't|cannot|can't) (know|find|confirm|verify)\b|\bI'?m not (sure|certain)\b|"
                    r"\bno reliable (source|information)\b|\bI do not have (reliable |enough )?information\b", re.I)


def plain_question(question):
    """The user's own words, without the file text or guides the workspace adds in [square-bracket blocks]."""
    return " ".join((question or "").split("\n\n[")[0].split())[:300]


def note_gap(question, why):
    """Put a question the assistant failed on into the to-learn list: the daily learner studies it from the internet."""
    q = plain_question(question)
    if len(q) < 8:
        return
    try:
        old = [json.loads(x).get("question") for x in open(L.GAPS, encoding="utf-8")] if L.GAPS.exists() else []
        if q in old[-200:]:
            return
        with open(L.GAPS, "a", encoding="utf-8") as f:
            f.write(json.dumps({"date": f"{datetime.now():%Y-%m-%d}", "question": q, "why": why, "done": False}, ensure_ascii=False) + "\n")
    except Exception:
        pass


def run_job(jid, question, history):
    job = JOBS[jid]
    try:
        with LOCK:                                                     # one question at a time (free plans, one user)
            rec = A.ask(question, brain="chat", version="v2", verbose=False, history=history, persona=True,
                        run_id=f"chat-{datetime.now():%Y%m%d-%H%M%S}", on_step=lambda s: job["steps"].append(s))
        check = None
        try:                                                           # step 5: fact-check numbers and dates before the user sees them
            job["steps"].append("Fact-checking the numbers against the sources")
            check = CV.verify(question, rec["answer"], rec["trace"], history)
        except Exception as e:
            check = {"status": "unchecked", "line": f"Fact check could not run ({type(e).__name__})."}
        job["result"] = {"answer": rec["answer"], "run_id": rec["id"], "charts": rec.get("charts", []), "files": rec.get("files", []), "seconds": rec["seconds"],
                         "check": {"status": check.get("status"), "line": check.get("line", "")},
                         "refused": rec.get("refused", False), "providers": rec.get("providers", []),
                         "notes": work_notes(rec["trace"]),
                         "trace": [{"tool": t["tool"], "args": t.get("args", {}), "result": str(t.get("result", ""))[:600]}
                                   for t in rec["trace"] if t["tool"] not in ("safety_check",)]}
        CHATS.mkdir(parents=True, exist_ok=True)
        with open(CHATS / f"{datetime.now():%Y-%m-%d}.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"when": datetime.now().isoformat(timespec="seconds"), "question": question, "run_id": rec["id"],
                                "answer": rec["answer"], "seconds": rec["seconds"], "check": job["result"]["check"]}, ensure_ascii=False) + "\n")
        if not rec.get("refused") and UNSURE.search(rec["answer"] or ""):
            note_gap(question, "the assistant was not sure of the answer")
    except A.DailyLimit:
        job["error"] = "All the free AI services have used up today's allowance. Please try again in a while."
    except Exception as e:
        import traceback
        CHATS.mkdir(parents=True, exist_ok=True)
        with open(CHATS / "errors.log", "a", encoding="utf-8") as f:
            f.write(f"\n{datetime.now():%Y-%m-%d %H:%M:%S}  {question}\n{traceback.format_exc()}")
        txt = f"{type(e).__name__} {e}".lower()
        busy = any(w in txt for w in ("limit", "busy", "429", "timeout", "timed out", "connection", "413", "503", "502"))
        job["error"] = ("Sorry, I could not finish this answer: the free AI services were slow or busy just now. "
                        "Please ask again in a minute; a shorter or more specific question also helps." if busy else
                        f"Sorry, something went wrong on my side ({type(e).__name__}). Please try again.")
        if not busy:
            note_gap(question, f"the chat failed ({type(e).__name__})")
    job["done"] = True


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else (body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype + ("; charset=utf-8" if ctype.startswith(("text", "application/json")) else ""))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def body(self):
        n = int(self.headers.get("Content-Length", 0) or 0)
        return json.loads(self.rfile.read(n) or b"{}")

    def do_GET(self):
        p = unquote(self.path.split("?")[0])
        if p == "/":
            return self.send(200, PAGE.replace("__PAGE_VERSION__", PAGE_VERSION), "text/html")
        if p == "/api/version":
            return self.send(200, {"v": PAGE_VERSION})
        if p.startswith("/api/job/"):
            j = JOBS.get(p.rsplit("/", 1)[1])
            return self.send(200, j) if j else self.send(404, {"error": "unknown"})
        if p == "/api/learning":
            try:
                return self.send(200, L.report())
            except Exception as e:
                return self.send(200, {"error": str(e)})
        if p.startswith("/chart/"):                                    # /chart/<run_id>/<file.png>, only inside the sandbox
            parts = p.split("/")
            if len(parts) == 4 and parts[3].endswith(".png"):
                f = (A.SANDBOX / parts[2] / parts[3]).resolve()
                if A.SANDBOX.resolve() in f.parents and f.exists():
                    return self.send(200, f.read_bytes(), "image/png")
        if p.startswith("/file/"):                                     # /file/<run_id>/<name>: dashboards, Excel, Power BI pack
            parts = p.split("/")
            types = {".html": "text/html", ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                     ".zip": "application/zip", ".csv": "text/csv", ".mp4": "video/mp4"}
            if len(parts) == 4 and Path(parts[3]).suffix in types:
                f = (A.SANDBOX / parts[2] / parts[3]).resolve()
                if A.SANDBOX.resolve() in f.parents and f.exists():
                    return self.send(200, f.read_bytes(), types[f.suffix])
        return self.send(404, {"error": "not found"})

    def do_POST(self):
        p = self.path
        if p == "/api/ask":
            b = self.body()
            q = (b.get("question") or "").strip()[:2000]
            if not q:
                return self.send(400, {"error": "empty question"})
            jid = uuid.uuid4().hex[:12]
            JOBS[jid] = {"steps": [], "done": False, "started": time.time()}
            threading.Thread(target=run_job, args=(jid, q, b.get("history") or []), daemon=True).start()
            return self.send(200, {"job": jid})
        if p == "/api/feedback":
            b = self.body()
            msg = A.feedback(b.get("run_id", ""), bool(b.get("good")))
            if not b.get("good") and (b.get("comment") or "").strip():  # the user's correction becomes a lesson right away
                try:
                    lesson = L.lesson_from_user(b.get("question", ""), b.get("answer", ""), b["comment"])
                except Exception:
                    lesson = None
                return self.send(200, {"message": msg, "lesson": lesson})
            if not b.get("good"):                                      # a wrong answer: study the topic at the next learning run
                with open(L.GAPS, "a", encoding="utf-8") as f:
                    f.write(json.dumps({"date": L.today(), "question": b.get("question", ""), "why": "user said the answer was wrong", "done": False}, ensure_ascii=False) + "\n")
            return self.send(200, {"message": msg})
        return self.send(404, {"error": "not found"})


PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>Finance Assistant</title>
<link rel="preconnect" href="https://fonts.googleapis.com"><link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet">
<script src="https://cdnjs.cloudflare.com/ajax/libs/marked/12.0.2/marked.min.js"></script>
<script src="https://cdnjs.cloudflare.com/ajax/libs/dompurify/3.1.6/purify.min.js"></script>
<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/KaTeX/0.16.9/katex.min.css">
<script src="https://cdnjs.cloudflare.com/ajax/libs/KaTeX/0.16.9/katex.min.js"></script>
<style>
:root{--bg:#f6f5f1;--panel:#ffffff;--ink:#1d2a26;--ink2:#56625d;--ink3:#8a948f;--line:#e3e1d9;--accent:#0f6e56;--accent-soft:#e4f1ec;--me:#0f6e56;--me-ink:#fff;--warn:#a15c07;--bad:#b42318;--chip:#f0efe9}
@media (prefers-color-scheme: dark){:root:not([data-theme="light"]){--bg:#121715;--panel:#1a201e;--ink:#e6ece9;--ink2:#a9b5b0;--ink3:#77837e;--line:#2b3431;--accent:#4cc39e;--accent-soft:#1d3029;--me:#1f7a61;--me-ink:#fff;--warn:#e0a14a;--bad:#f07a6e;--chip:#232b28;color-scheme:dark}}
*{box-sizing:border-box}html,body{height:100%}
body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.55 Inter,system-ui,-apple-system,"Segoe UI",sans-serif;display:flex}
aside{width:300px;flex:none;border-right:1px solid var(--line);background:var(--panel);display:flex;flex-direction:column;min-height:0}
.brand{padding:18px 18px 12px;border-bottom:1px solid var(--line)}.brand b{font-size:17px}.brand div{color:var(--ink2);font-size:12.5px;margin-top:2px}
.learn{padding:14px 18px;overflow:auto;flex:1;min-height:0}
.learn h3{font-size:12px;letter-spacing:.06em;text-transform:uppercase;color:var(--ink3);margin:14px 0 8px}
.stat{display:flex;justify-content:space-between;font-size:13px;padding:3px 0;color:var(--ink2)}.stat b{color:var(--ink)}
.note{font-size:12.5px;border:1px solid var(--line);border-radius:10px;padding:8px 10px;margin-bottom:8px;background:var(--bg);white-space:pre-wrap;word-break:break-word}
.note small{display:block;color:var(--ink3);margin-top:4px}
.guard{font-size:12.5px;background:var(--accent-soft);border-radius:10px;padding:10px 12px;color:var(--ink)}
main{flex:1;display:flex;flex-direction:column;min-width:0}
header{display:flex;align-items:center;justify-content:space-between;padding:12px max(16px,env(safe-area-inset-right,0px)) 12px max(16px,env(safe-area-inset-left,0px));border-bottom:1px solid var(--line);background:var(--panel)}
header .t{font-weight:600}header .s{color:var(--ink3);font-size:12.5px}
button{font:inherit;cursor:pointer}
.ghost{border:1px solid var(--line);background:var(--panel);color:var(--ink);border-radius:999px;padding:6px 14px;font-size:13px}
.ghost:hover{border-color:var(--accent)}
#log{flex:1;overflow:auto;padding:20px max(16px,env(safe-area-inset-right,0px)) 20px max(16px,env(safe-area-inset-left,0px))}
.wrap{max-width:820px;margin:0 auto}
.msg{display:flex;margin:14px 0}.msg.me{justify-content:flex-end}
.bub{max-width:88%;border-radius:16px;padding:12px 16px;min-width:0}
.me .bub{background:var(--me);color:var(--me-ink);border-bottom-right-radius:4px;white-space:pre-wrap}
.ai .bub{background:var(--panel);border:1px solid var(--line);border-bottom-left-radius:4px}
.ai .bub p{margin:.4em 0}.ai .bub table{border-collapse:collapse;margin:8px 0;font-size:13.5px;display:block;overflow-x:auto}
.ai .bub td,.ai .bub th{border:1px solid var(--line);padding:5px 9px;text-align:left}.ai .bub th{background:var(--chip)}
.ai .bub code{background:var(--chip);padding:1px 5px;border-radius:5px;font-size:13px}
.ai .bub pre{background:var(--chip);padding:10px;border-radius:8px;overflow:auto}
.ai .bub img{max-width:100%;border-radius:10px;border:1px solid var(--line);margin-top:10px;background:#fff}
.check{margin-top:10px;font-size:12.5px;color:#2f6b45;background:#eef7f0;border-radius:8px;padding:6px 10px}.check.warn{color:#8a3b12;background:#fdf0e6;font-weight:500}.check.none{color:#5b6470;background:#f2f3f5}
.files{margin-top:10px;display:flex;flex-wrap:wrap;gap:8px}.files a{border:1px solid var(--line);border-radius:8px;padding:6px 10px;text-decoration:none;color:inherit}
.meta{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-top:10px;font-size:12px;color:var(--ink3)}
.meta button{border:1px solid var(--line);background:transparent;border-radius:999px;padding:3px 10px;color:var(--ink2)}
.meta button.on{background:var(--accent-soft);border-color:var(--accent);color:var(--ink)}
details{margin-top:8px;font-size:12.5px;color:var(--ink2)}summary{cursor:pointer}
details li{margin:4px 0;word-break:break-word}
.steps{font-size:13px;color:var(--ink2)}.steps div{padding:2px 0}.steps div:last-child{color:var(--accent);font-weight:500}
.steps div:last-child::before{content:"";display:inline-block;width:8px;height:8px;border-radius:50%;background:var(--accent);margin-right:8px;animation:p 1s infinite}
@keyframes p{50%{opacity:.25}}
.refused{border-left:3px solid var(--warn)!important}
.hello{text-align:center;color:var(--ink2);margin-top:6vh}.hello h1{color:var(--ink);font-size:26px;margin:0 0 6px}
.chips{display:flex;flex-wrap:wrap;gap:8px;justify-content:center;margin-top:18px}
.chips button{border:1px solid var(--line);background:var(--panel);color:var(--ink);border-radius:12px;padding:9px 12px;font-size:13.5px;text-align:left;max-width:360px}
.chips button:hover{border-color:var(--accent)}
form{display:flex;gap:10px;padding:12px max(16px,env(safe-area-inset-right,0px)) calc(12px + env(safe-area-inset-bottom,0px)) max(16px,env(safe-area-inset-left,0px));border-top:1px solid var(--line);background:var(--panel)}
textarea{flex:1;resize:none;border:1px solid var(--line);border-radius:14px;padding:11px 14px;font:inherit;background:var(--bg);color:var(--ink);max-height:160px}
textarea:focus{outline:2px solid var(--accent);outline-offset:-1px}
.send{background:var(--accent);color:#fff;border:0;border-radius:14px;padding:0 20px;font-weight:600}.send:disabled{opacity:.5;cursor:default}
@media (max-width:860px){aside{display:none}}
</style></head>
<body>
<aside>
  <div class="brand"><b>Finance Assistant</b><div>Your finance expert · learns something new every day</div></div>
  <div class="learn" id="learn"><div class="stat">Loading what I have learned…</div></div>
</aside>
<main>
  <header><div><div class="t">Ask me anything</div><div class="s">I check our books, the ICAI study material and trusted websites, and I say where each answer comes from.</div></div>
    <button class="ghost" id="new" type="button">New chat</button></header>
  <div id="log"><div class="wrap" id="msgs"></div></div>
  <form id="f"><textarea id="q" rows="1" placeholder="Type your question… (Enter to send, Shift+Enter for a new line)" aria-label="Your question"></textarea><button class="send" id="go">Send</button></form>
</main>
<script>
const $ = s => document.querySelector(s), esc = s => String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
// formulas: the AI writes them in LaTeX ($...$ inline, $$...$$ on their own line); KaTeX shows them like a textbook (14 Dec fix:
// they appeared as raw code such as $C = S_0 \cdot N(d_1)$). Formulas are taken out before markdown so _ and * inside them survive.
const MATH = /\$\$([\s\S]+?)\$\$|\\\[([\s\S]+?)\\\]|\\\(([\s\S]+?)\\\)|\$(?!\s)([^$\n]+?)(?<!\s)\$/g;
const md = t => {
  if (!(window.marked && window.DOMPurify)) return `<div style="white-space:pre-wrap">${esc(t)}</div>`;
  const parts = [];
  let s = String(t||"").replace(MATH, (m, a, b, c, d) => { parts.push({tex: a||b||c||d, display: !!(a||b)}); return `@@M${parts.length-1}@@`; });
  let h = DOMPurify.sanitize(marked.parse(s));
  return h.replace(/@@M(\d+)@@/g, (m, i) => { const p = parts[+i];
    try { return window.katex ? katex.renderToString(p.tex.trim(), {displayMode: p.display, throwOnError: false}) : esc(p.tex); }
    catch(e) { return esc(p.tex); } });
};
let history = [], busy = false;
// 14 Dec fix: a tab opened before a chatbot update kept the old page (formulas stayed as code). The page now checks the server's version
// every 30 s and offers a one-click update (it does not reload by itself: that would clear the conversation on screen).
const PAGE_V = "__PAGE_VERSION__";
setInterval(async () => { try { const v = (await (await fetch("/api/version")).json()).v;
  if (v && v !== PAGE_V && !document.getElementById("upd")) { const d = document.createElement("div"); d.id = "upd";
    d.style.cssText = "position:fixed;top:max(10px,env(safe-area-inset-top,0px));left:50%;transform:translateX(-50%);z-index:99;background:#1d4ed8;color:#fff;padding:9px 14px;border-radius:10px;font:500 14px Inter,system-ui,sans-serif;box-shadow:0 6px 20px #0003";
    d.innerHTML = 'Finance Assistant was updated. <button style="margin-left:8px;border:0;border-radius:6px;padding:4px 10px;font:600 13px inherit;cursor:pointer" onclick="location.reload()">Update now</button>';
    document.body.appendChild(d); } } catch(e) {} }, 30000);
const SUGGEST = ["What were our total sales in FY 2025-26?","Show a chart of our monthly sales in FY 2025-26","Is input tax credit allowed on a car bought for the business?","How is the Nifty 50 doing this month?","What is the current RBI repo rate?","What did RBI and SEBI announce this week?"];
const LABEL = {sql:"Read our books (SQL)",python:"Calculated with Python",icai_search:"Searched the ICAI study material",web_search:"Searched the internet",read_webpage:"Read a web page",stock_data:"Got market data",memory_search:"Searched my memory",output_guard:"Safety check removed something","(broken call)":"Retried a step"};
function hello(){ $("#msgs").innerHTML = `<div class="hello"><h1>Hi, I'm Finance Assistant 👋</h1><div>Ask me about your accounts, GST, Ind AS, valuation, markets, or anything else. I explain simply, or in depth if you like.<br>I won't help with anything illegal or unethical, and I never send our figures to websites.</div>
  <div class="chips">${SUGGEST.map(s=>`<button type="button">${esc(s)}</button>`).join("")}</div></div>`;
  document.querySelectorAll(".chips button").forEach(b=>b.onclick=()=>{ $("#q").value=b.textContent; send(); }); }
function add(html, cls){ const d=document.createElement("div"); d.className="msg "+cls; d.innerHTML=`<div class="bub">${html}</div>`; $("#msgs").appendChild(d); $("#log").scrollTop=1e9; return d.firstChild; }
async function send(){
  const q = $("#q").value.trim(); if(!q || busy) return;
  if(!history.length) $("#msgs").innerHTML = "";
  busy = true; $("#go").disabled = true; $("#q").value = ""; grow();
  add(esc(q), "me");
  const bub = add(`<div class="steps"><div>Starting</div></div>`, "ai");
  try{
    const r = await fetch("/api/ask",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({question:q,history})});
    const {job} = await r.json();
    let j; for(;;){ await new Promise(s=>setTimeout(s,900)); j = await (await fetch("/api/job/"+job)).json();
      const st=[...new Set(j.steps)].slice(-6); bub.innerHTML = `<div class="steps">${st.map(s=>`<div>${esc(s)}</div>`).join("")||"<div>Starting</div>"}</div>`; $("#log").scrollTop=1e9; if(j.done) break; }
    if(j.error){ bub.innerHTML = `<b>Sorry.</b> ${esc(j.error)}`; }
    else { const r2 = j.result; history.push({q, a:r2.answer});
      const tools = r2.trace.filter(t=>!(t.tool==="memory_search" && !String(t.result).startsWith("[memory")));
      bub.classList.toggle("refused", !!r2.refused);
      bub.innerHTML = md(r2.answer) + r2.charts.map(c=>`<img alt="Chart" src="/chart/${encodeURIComponent(r2.run_id)}/${encodeURIComponent(c)}">`).join("") + ((r2.files||[]).length?`<div class="files">${r2.files.map(f=>`<a target="_blank" href="/file/${encodeURIComponent(r2.run_id)}/${encodeURIComponent(f)}">&#128206; ${esc(f)}</a>`).join(" ")}</div>`:"")
        + (r2.check&&r2.check.line?`<div class="check ${r2.check.status==="warning"?"warn":r2.check.status==="ok"?"":"none"}">${esc(r2.check.line)}</div>`:"")
        + (tools.length?`<details><summary>How I found this (${tools.length} step${tools.length>1?"s":""})</summary><ol>${tools.map(t=>`<li><b>${esc(LABEL[t.tool]||t.tool)}</b>${t.args&&(t.args.query||t.args.url||t.args.ticker)?": "+esc(t.args.query||t.args.url||t.args.ticker):""}</li>`).join("")}</ol></details>`:"")
        + `<div class="meta"><span>${r2.seconds}s${r2.providers.length?" · "+esc(r2.providers.join(", ")):""}</span><button type="button" data-g="1" title="This answer is right: remember it">👍 Right</button><button type="button" data-g="0" title="This answer is wrong: forget it and study the topic">👎 Wrong</button><span class="fb"></span></div>`;
      const fb = async (good, comment) => { const m = await (await fetch("/api/feedback",{method:"POST",headers:{"Content-Type":"application/json"},
          body:JSON.stringify({run_id:r2.run_id,good,question:q,answer:r2.answer,comment:comment||""})})).json(); return m; };
      bub.querySelectorAll(".meta button[data-g]").forEach(b=>b.onclick=async()=>{ bub.querySelectorAll(".meta button[data-g]").forEach(x=>x.classList.remove("on")); b.classList.add("on");
        const out = bub.querySelector(".fb");
        if(b.dataset.g==="1"){ await fb(true); out.textContent = "Thanks, I'll remember this."; return; }
        out.innerHTML = `<span style="display:flex;gap:6px;flex-wrap:wrap;align-items:center">What was wrong? <input class="why" style="min-width:220px;flex:1;border:1px solid var(--line);border-radius:8px;padding:4px 8px;background:var(--bg);color:var(--ink)" placeholder="e.g. you used only one year"> <button type="button" class="teach">Teach me</button></span>`;
        out.querySelector(".teach").onclick = async () => { const c = out.querySelector(".why").value; out.textContent = "Thinking about my mistake…";
          const m = await fb(false, c); out.textContent = m.lesson ? `Lesson learned: “${m.lesson}” I'll follow this from now on.` : "Thanks, I'll forget that answer and study this topic at my next learning time."; learning(); }; });
    }
  }catch(e){ bub.innerHTML = "<b>Sorry.</b> I could not reach Finance Assistant. Is the program still running?"; }
  busy = false; $("#go").disabled = false; $("#q").focus(); $("#log").scrollTop=1e9; learning();
}
function grow(){ const t=$("#q"); t.style.height="auto"; t.style.height=Math.min(160,t.scrollHeight)+"px"; }
$("#q").addEventListener("input", grow);
$("#q").addEventListener("keydown", e=>{ if(e.key==="Enter" && !e.shiftKey){ e.preventDefault(); send(); } });
$("#f").onsubmit = e => { e.preventDefault(); send(); };
$("#new").onclick = () => { if(busy) return; history = []; hello(); $("#q").focus(); };
async function learning(){
  try{ const d = await (await fetch("/api/learning")).json(); const last = (d.days||[]).slice(-1)[0];
    $("#learn").innerHTML = `<h3>I learn from the internet every day</h3>
      <div class="stat"><span>Things in my memory</span><b>${(d.memory_total||0).toLocaleString("en-IN")}</b></div>
      <div class="stat"><span>Headlines this week</span><b>${d.headlines_this_week||0}</b></div>
      <div class="stat"><span>Topics waiting to study</span><b>${d.pending||0}</b></div>
      <div class="stat"><span>Last learning time</span><b>${last?new Date(last.when).toLocaleString("en-IN",{day:"numeric",month:"short",hour:"2-digit",minute:"2-digit"}):"–"}</b></div>
      <div class="stat"><span>Next learning time</span><b>8 am / 8 pm</b></div>
      <h3>Advanced study plan</h3>
      <div class="stat"><span>Difficult topics mastered</span><b>${d.study_plan?`${d.study_plan.done}/${d.study_plan.total}`:"–"}</b></div>
      ${(d.study_plan?.recent||[]).slice(0,3).map(t=>`<div class="stat" style="font-size:12px">✓ ${esc(t)}</div>`).join("")}
      <h3>Getting smarter</h3>
      <div class="stat"><span>Practice questions right</span><b>${d.practice?`${d.practice.right}/${d.practice.total}`:"–"}</b></div>
      <div class="stat"><span>Past mistakes fixed on re-take</span><b>${d.practice?`${d.practice.retakes_fixed}/${d.practice.retakes}`:"–"}</b></div>
      <div class="stat"><span>Lessons from my mistakes</span><b>${d.lessons_total||0}</b></div>
      ${(d.lessons||[]).slice(0,4).map(l=>`<div class="note">${esc(l.lesson)}<small>${esc(l.source)} · ${esc(l.date)}</small></div>`).join("")}
      <h3>Recently learned</h3>${(d.recent||[]).slice(0,8).map(n=>`<div class="note" title="${esc(n.text)}">${esc((t=>t.length>230?t.slice(0,230)+"…":t)(n.text.replace(/^Topic: /,"").replace(/\n\s*\n/g,"\n")))}<small>${esc(n.source)} · ${esc(n.date)}</small></div>`).join("")||`<div class="stat">Nothing yet.</div>`}
      <h3>Kept out of my memory</h3><div class="guard">${(d.rejected||[]).length} item(s) this week were <b>not</b> learned: unknown websites, hidden instructions to AI, or content about illegal or unethical practices.</div>`;
  }catch(e){ $("#learn").innerHTML = `<div class="stat">Learning status not available.</div>`; }
}
hello(); learning(); $("#q").focus();
</script></body></html>"""
PAGE_VERSION = __import__("hashlib").md5(PAGE.encode("utf-8")).hexdigest()[:10]   # changes whenever the page changes


def main():
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    url = f"http://127.0.0.1:{PORT}"
    print(f"Finance Assistant is running at {url}  (close this window to stop it)")
    if "--no-open" not in sys.argv:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    srv.serve_forever()


if __name__ == "__main__":
    main()
