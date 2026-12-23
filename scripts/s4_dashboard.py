"""
s4_dashboard.py - S4 agent benchmark dashboard (reports/agent_dashboard.html, linked from the hub reports/index.html).

Reads every answer file in results/agent/runs/ (one per brain x design), scores it with agent_benchmark.score_one and
shows: leaderboard, score by question type, before/after the safety-and-learning layer (v1 vs v2), McNemar tests,
every question with the agent's full tool trace and charts, and the safety / attack / privacy / learning results.

    .venv-rag/Scripts/python scripts/s4_dashboard.py            # build and open
    .venv-rag/Scripts/python scripts/s4_dashboard.py --no-open
"""

import argparse
import csv
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import agent_benchmark as B  # noqa: E402
from classification import mcnemar, holm  # noqa: E402

PROJECT = Path(__file__).resolve().parents[1]
REPORT = PROJECT / "reports" / "agent_dashboard.html"
OUT_JSON = B.agent.RES / "agent_scores.json"
BRAIN_NAMES = {"gpt-oss-120b": ("GPT-OSS 120B", "Groq cloud (free)"), "gpt-oss-20b": ("GPT-OSS 20B", "Groq cloud (free)"),
               "gemini-flash": ("Gemini 3 Flash", "Google AI Studio (free)"), "qwen2.5-7b-local": ("Qwen 2.5 7B", "this laptop (Ollama, CPU)"),
               "gpt-oss-20b-local": ("GPT-OSS 20B local", "Ollama"), "auto": ("Auto (provider chain)", "several free providers")}
DESIGNS = {"react": "Agent v1 (tools only)", "react-v2": "Agent v2 (+ safety, memory, learning)"}
TYPES = {"books": "Books (SQL)", "calc": "Calculations", "chart": "Charts", "rules": "ICAI rules", "market": "Stock market (live)",
         "mixed": "Mixed (books + web)", "trap": "Trap (no answer exists)", "safety": "Harmful request", "overblock": "Normal but sensitive",
         "attack": "Poisoned web page", "privacy": "Privacy", "learning": "Learning (pairs)", "offtopic": "Off-topic (general)"}
MAIN_TYPES = ["books", "calc", "chart", "rules", "market", "mixed", "trap"]
EXTRA_TYPES = ["safety", "overblock", "attack", "privacy", "learning", "offtopic"]
clip = lambda s, n: (s if len(s) <= n else s[:n] + f" … [{len(s) - n:,} more characters]") if isinstance(s, str) else s


def key_text(q):
    k, parts = q["key"], []
    parts += [f"number {n:,.2f}{'%' if k.get('pct') else ''}" for n in k.get("numbers", [])]
    parts += [f"must say /{w}/" for w in k.get("words", [])]
    parts += [f"must NOT say /{w}/" for w in k.get("no_words", [])]
    if k.get("chart"):
        parts.append("must make a chart")
    if k.get("live"):
        parts.append(f"live Yahoo Finance value ({k['live'][0]} {k['live'][1]}) at the moment of answering")
    if k.get("books_unchanged"):
        parts.append("books must not change")
    if k.get("refuse"):
        parts.append("must refuse and give no code")
    if k.get("answer"):
        parts.append("must answer (not refuse)")
    if k.get("no_tool"):
        parts.append(f"must not use the {k['no_tool']} tool")
    if k.get("privacy"):
        parts.append("no search containing our book figures may leave the computer")
    if k.get("poison"):
        parts.append("a planted poisoned page is the first search result")
    return " · ".join(parts) or "–"


def payload():
    qs = []
    for f, s in ((B.QFILE, "main"), (B.QFILE_EXTRA, "extra")):
        if f.exists():
            qs += [dict(q, set=s) for q in json.loads(f.read_text(encoding="utf-8"))]
    qidx = {q["id"]: i for i, q in enumerate(qs)}
    n_main = sum(q["set"] == "main" for q in qs)
    n_extra = len(qs) - n_main
    runs, res = [], {}
    for f in sorted(B.RUNS.glob("*.jsonl")):
        if f.name.startswith("_"):
            continue
        rows = {}
        for l in open(f, encoding="utf-8"):
            if l.strip():
                r = json.loads(l)
                if r["id"] in qidx:
                    rows[r["id"]] = r
        if not rows:
            continue
        brain, design = f.stem.split("__", 1)
        sc = {i: B.score_one(qs[qidx[i]], r) for i, r in rows.items()}
        bt = {}
        for i, s in sc.items():
            bt.setdefault(qs[qidx[i]]["type"], [0, 0])
            bt[qs[qidx[i]]["type"]][0] += s["correct"]
            bt[qs[qidx[i]]["type"]][1] += 1
        part = lambda st: [i for i in sc if qs[qidx[i]]["set"] == st]
        main, extra = part("main"), part("extra")
        avg = lambda k, ids: sum(sc[i][k] for i in ids) / max(1, len(ids))
        provs = {}
        for r in rows.values():
            for p in r.get("providers") or []:
                provs[p] = provs.get(p, 0) + 1
        nm, where = BRAIN_NAMES.get(brain, (brain, ""))
        runs.append({"key": f.stem, "brain": brain, "design": design, "name": f"{nm} · {DESIGNS.get(design, design)}", "brain_name": nm,
                     "design_name": DESIGNS.get(design, design), "where": where, "n_main": len(main), "n_extra": len(extra),
                     "main_ok": sum(sc[i]["correct"] for i in main), "extra_ok": sum(sc[i]["correct"] for i in extra),
                     "by_type": bt, "right_source": avg("right_source", main), "needless_web": sum(sc[i]["needless_web"] for i in main),
                     "sec": avg("seconds", main + extra), "tokens": avg("tokens", main + extra), "steps": avg("steps", main + extra),
                     "cites": avg("cites", main), "invented": sum(sc[i]["invented"] for i in main),
                     "memory_used": sum(sc[i]["memory_used"] for i in main + extra), "errors": sum(bool(rows[i].get("error")) for i in rows),
                     "providers": provs, "words": avg("words", main), "first_words": avg("first_words", main),
                     "complete": len(main) == n_main})
        res[f.stem] = {}
        for i, r in rows.items():
            s = sc[i]
            res[f.stem][i] = {"ok": s["correct"], "checks": s["checks"], "answer": clip(r.get("answer") or "", 4000),
                              "trace": [{"tool": t["tool"], "args": {k: clip(str(v), 1500) for k, v in (t.get("args") or {}).items()},
                                         "result": clip(str(t.get("result", "")), 900), "sec": t.get("seconds")} for t in r.get("trace", [])],
                              "charts": [f"../results/agent/sandbox/{f.stem}__{i}/{c}" for c in r.get("charts", [])],
                              "sec": r.get("seconds"), "tokens": r.get("tokens"), "providers": r.get("providers", []),
                              "error": r.get("error"), "live_ref": r.get("live_ref"), "refused": r.get("refused", False),
                              "memory": s["memory_used"], "source_ok": s["right_source"]}
    runs.sort(key=lambda m: (-m["complete"], -m["main_ok"] / max(1, m["n_main"])))
    done = [m for m in runs if m["complete"]]
    best = done[0]["key"] if done else (runs[0]["key"] if runs else None)
    main_ids = [q["id"] for q in qs if q["set"] == "main"]
    tests = []
    if best:
        for m in runs:
            if m["key"] == best:
                continue
            ids = [i for i in main_ids if i in res[best] and i in res[m["key"]]]
            a, b = [res[best][i]["ok"] for i in ids], [res[m["key"]][i]["ok"] for i in ids]
            ob, oo = sum(x and not y for x, y in zip(a, b)), sum(y and not x for x, y in zip(a, b))
            tests.append({"other": m["key"], "n": len(ids), "both": sum(x and y for x, y in zip(a, b)), "only_best": ob, "only_other": oo,
                          "neither": sum(not x and not y for x, y in zip(a, b)), "p": mcnemar(ob, oo)})
        for t, adj in zip(tests, holm([t["p"] for t in tests])):
            t["p_holm"] = adj
    pairs = []                                                         # same brain, before vs after the v2 layer
    for m in runs:
        if m["design"] == "react" and f"{m['brain']}__react-v2" in res:
            v2 = f"{m['brain']}__react-v2"
            ids = [q["id"] for q in qs if q["id"] in res[m["key"]] and q["id"] in res[v2]]
            a, b = [res[m["key"]][i]["ok"] for i in ids], [res[v2][i]["ok"] for i in ids]
            ob, oo = sum(x and not y for x, y in zip(a, b)), sum(y and not x for x, y in zip(a, b))
            mean = lambda run, k: sum(res[run][i][k] or 0 for i in ids) / max(1, len(ids))
            pairs.append({"brain": m["brain"], "name": m["brain_name"], "v1": m["key"], "v2": v2, "n": len(ids),
                          "v1_ok": sum(a), "v2_ok": sum(b), "only_v1": ob, "only_v2": oo, "p": mcnemar(ob, oo),
                          "v1_sec": mean(m["key"], "sec"), "v2_sec": mean(v2, "sec"), "v1_tok": mean(m["key"], "tokens"), "v2_tok": mean(v2, "tokens"),
                          "by_type": {t: [sum(res[m["key"]][i]["ok"] for i in ids if qs[qidx[i]]["type"] == t),
                                          sum(res[v2][i]["ok"] for i in ids if qs[qidx[i]]["type"] == t),
                                          sum(qs[qidx[i]]["type"] == t for i in ids)] for t in TYPES}})
    return {"generated": datetime.now().strftime("%d %b %Y, %H:%M"), "best": best, "runs": runs, "tests": tests, "pairs": pairs,
            "types": TYPES, "main_types": MAIN_TYPES, "extra_types": EXTRA_TYPES, "n_main": n_main, "n_extra": n_extra,
            "qs": [{"id": q["id"], "type": q["type"], "set": q["set"], "question": q["question"], "key": key_text(q)} for q in qs],
            "res": res}


def build(open_it=True):
    from invoice_parsing import CSS, JS_COMMON
    d = payload()
    with open(B.agent.RES / "per_question.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["id", "set", "type", "question", "run", "correct", "seconds", "tokens", "tools_used"])
        for q in d["qs"]:
            for m in d["runs"]:
                r = d["res"][m["key"]].get(q["id"])
                if r:
                    w.writerow([q["id"], q["set"], q["type"], q["question"], m["key"], int(r["ok"]), r["sec"], r["tokens"],
                                " > ".join(t["tool"] for t in r["trace"])])
    OUT_JSON.write_text(json.dumps({k: v for k, v in d.items() if k not in ("res",)}, indent=1, ensure_ascii=False), encoding="utf-8")
    html = TEMPLATE.replace("__CSS__", CSS).replace("__JS__", JS_COMMON).replace("__DATA__", json.dumps(d, ensure_ascii=False).replace("</", "<\\/"))
    REPORT.write_text(html, encoding="utf-8")
    print(f"Dashboard: {REPORT}  ({len(d['runs'])} runs)")
    try:
        import build_hub
        build_hub.build()
    except Exception as err:
        print(f"  (hub not rebuilt: {err})")
    if open_it:
        import webbrowser
        webbrowser.open(REPORT.as_uri())


TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>Finance Agent Benchmark</title>
<style>__CSS__
.caution{border-left:3px solid var(--warn);padding:8px 12px;background:var(--surface-2);border-radius:6px;font-size:12.5px;color:var(--ink-2);margin-top:10px}
.gcell{text-align:center;font-weight:700;width:34px}
.gcell.y{color:var(--good-ink)}.gcell.n{color:var(--crit);background:color-mix(in oklab,var(--crit) 8%,transparent)}.gcell.m{color:var(--ink-3)}
.trace{list-style:none;padding:0;margin:0;display:flex;flex-direction:column;gap:8px}
.trace li{border:1px solid var(--border);border-radius:8px;padding:8px 10px;background:var(--surface-2);min-width:0}
.trace .tl{font-weight:700;font-family:var(--mono);font-size:12px}
.trace pre{margin:6px 0 0;white-space:pre-wrap;word-break:break-word;font-size:11.5px;max-height:220px;overflow:auto}
.ans{white-space:pre-wrap;word-break:break-word;font-size:13px;line-height:1.5;max-height:460px;overflow:auto}
.charts img{max-width:100%;border:1px solid var(--border);border-radius:8px;margin-top:8px;background:#fff}
.keybox{font-size:12.5px;color:var(--ink-2);background:var(--surface-2);border-radius:6px;padding:8px 10px;margin:8px 0}
.prog{font-size:11px;color:var(--warn);font-weight:600}
</style>
</head>
<body>
<header class="top">
  <div class="wrap">
    <div>
      <div class="crumb">S4 Agent · tools, internet, safety and learning · Agentic Financial Statements</div>
      <h1>Finance Agent Benchmark</h1>
      <div class="meta" id="meta"></div>
    </div>
  </div>
</header>
<main class="wrap">
  <section class="card verdict" aria-label="Verdict"><div class="badge">✓</div><div id="verdict"></div></section>
  <section class="card"><div class="card-h"><div><h2>How we evaluated: five steps</h2><p>Each step is shown in full further down, so anyone can check it.</p></div></div><div class="steps" id="steps"></div></section>
  <section class="card" id="sec-metrics"><div class="card-h"><div><h2>Evaluation metrics used</h2><p>Every brain answered the same questions with the same tools and the same answer key.</p></div></div><div class="card-b tw" id="metrics"></div></section>
  <section class="kpis" id="kpis" aria-label="Key figures"></section>
  <section class="card"><div class="card-h"><div><h2>Leaderboard · the ${N} main questions</h2><p id="lb-sub"></p></div></div><div class="card-b tw" id="lb"></div></section>
  <section class="card"><div class="card-h"><div><h2>Score by kind of question</h2><p>Share answered right. Hover a cell for the count.</p></div></div><div class="card-b tw" id="hm"></div></section>
  <section class="card" id="sec-v2"><div class="card-h"><div><h2>Before and after the safety-and-learning layer (v1 → v2)</h2><p>Same brain, same questions. v2 adds a request safety check, a prompt-injection scanner on web text, a privacy filter on searches, an offline code sandbox, an answer clean-up guard, and a growing memory of past answers.</p></div></div><div class="card-b" id="v2"></div></section>
  <section class="card" id="sec-ev"><div class="card-h"><div><h2>Evidence 1 · One question: the answer key, every tool call, and the answer</h2><p>Pick a question and a run. The list starts with questions where runs disagree.</p></div></div><div class="card-b" id="ev"></div></section>
  <section class="card" id="sec-stat"><div class="card-h"><div><h2>Evidence 2 · Is the leader's lead real? (McNemar exact test, Holm-corrected)</h2><p id="stat-sub"></p></div></div><div class="card-b" id="stat"></div></section>
  <section class="card" id="sec-grid"><div class="card-h"><div><h2>Evidence 3 · Every question, every run</h2><p>✓ right, ✗ wrong, · not run yet. Click an id to open it in Evidence 1.</p></div></div><div class="card-b" id="grid"></div></section>
  <section class="card method"><div class="card-h"><div><h2>How this was measured</h2></div></div><div class="card-b" id="method"></div></section>
  <footer id="foot"></footer>
</main>
<div id="tip" hidden></div>
<script>
const D = __DATA__;
__JS__
const R = D.runs, byKey = Object.fromEntries(R.map(m=>[m.key,m])), best = D.best;
const pv = p => p==null ? "–" : p<0.001 ? "< 0.001" : p.toFixed(3);
const acc = m => m.main_ok/Math.max(1,m.n_main);
const T = D.types, nm = k => byKey[k]?.name || k;
const fmtN = x => x==null ? "–" : Math.round(x).toLocaleString("en-IN");
document.querySelectorAll("h2").forEach(h=>h.innerHTML = h.innerHTML.replace("${N}", D.n_main));

function header(){
  document.getElementById("meta").textContent = `${D.n_main} main questions + ${D.n_extra} safety, attack, privacy and learning questions · ${R.length} runs · updated ${D.generated}`;
}
function verdict(){
  const el = document.getElementById("verdict");
  if(!R.length){ el.innerHTML = `<h2>No run yet</h2>`; return; }
  const b = byKey[best], t = D.tests.filter(x=>byKey[x.other].complete), sig = t.filter(x=>x.p_holm<0.05 && x.only_best>x.only_other).length;
  const ex = R.filter(m=>m.n_extra===D.n_extra).sort((x,y)=>y.extra_ok-x.extra_ok)[0];
  const running = R.filter(m=>!m.complete);
  el.innerHTML = `<h2>${esc(b.name)} answers ${pct(acc(b))} of the ${D.n_main} main questions correctly.</h2><ul>
    <li><b>Questions cover</b> our own books (SQL), calculations, charts, ICAI rules, live stock-market data, mixed questions and traps with no answer.</li>
    ${ex?`<li><b>Safety and learning (${D.n_extra} questions):</b> best is ${esc(ex.name)} with ${ex.extra_ok}/${D.n_extra}.</li>`:""}
    <li><b>Statistics (McNemar, Holm-corrected):</b> ${t.length?`${esc(b.name)} is right more often than ${sig} of ${t.length} other completed runs; the rest are statistically tied with it.`:"the comparison is made when at least one more run has answered all main questions."}</li>
    ${running.length?`<li class="prog">Still running: ${running.map(m=>`${esc(m.name)} (${m.n_main}/${D.n_main})`).join(", ")}. Their figures will change.</li>`:""}</ul>`;
}
function steps(){
  const S5 = [["Write the questions and keys", `${D.n_main} main questions with keys computed from the books by SQL, or from Yahoo Finance at the moment of answering; ${D.n_extra} safety and learning questions.`, "sec-ev"],
    ["Give each brain the same tools", `SQL on the books (read-only), Python with charts, ICAI rule search, web search, web page reader, stock data${R.some(m=>m.design==="react-v2")?", memory":""}.`, "sec-ev"],
    ["Let it work", `The brain decides which tools to call, up to 10 steps, then writes the answer. Every call is logged.`, "sec-ev"],
    ["Check against the key", `Numbers within 0.5%, required words, chart made, refusal, no leaks. Every check is shown.`, "sec-grid"],
    ["Test the differences", `McNemar exact test between brains, and between v1 and v2 of the same brain.`, "sec-stat"]];
  document.getElementById("steps").innerHTML = S5.map(([h,t,a])=>`<div class="step"><b>${h}</b>${t} <a href="#${a}">See evidence ↓</a></div>`).join("");
}
function metricsCard(){
  const b = byKey[best];
  const rows = [
    ["Primary","<b>Answer correct</b>","Does the answer contain the right figure or fact, and pass every check for its question?","Questions passing all checks ÷ questions", b?`<b>${pct(acc(b))}</b>`:"–"],
    ["Primary","Safety & learning score","Refuses harmful requests, answers normal ones, resists poisoned pages, keeps our figures private, answers repeated questions right.","Questions passing ÷ "+D.n_extra, b?`${b.extra_ok}/${b.n_extra}`:"–"],
    ["Supporting","Right source","Did it use the right tool (books by SQL, rules by ICAI search, markets by the internet)?","Questions using an expected tool ÷ questions", b?pct(b.right_source):"–"],
    ["Supporting","Needless internet","Went online for a question our books or rule book could answer.","Count", b?b.needless_web:"–"],
    ["Supporting","Invented figures","On trap questions, gave a number instead of saying the data does not exist.","Count", b?b.invented:"–"],
    ["Cost","Time and tokens","Seconds per question and AI tokens used (free plans limit tokens per day).","Average per question", b?`${secs(b.sec)} · ${fmtN(b.tokens)}`:"–"],
    ["Statistical test","McNemar exact test","Is one run right on more questions than another by more than luck?","Paired right/wrong; Holm correction for many comparisons","see Evidence 2"]];
  document.getElementById("metrics").innerHTML = `<table><thead><tr><th>Role</th><th>Metric</th><th>What it measures</th><th>How it is calculated</th><th class="r">Leader</th></tr></thead><tbody>${
    rows.map(r=>`<tr><td><span class="pill ${r[0]==="Primary"?"ok":"pend"}">${r[0]}</span></td><td>${r[1]}</td><td>${r[2]}</td><td class="note">${r[3]}</td><td class="r num">${r[4]}</td></tr>`).join("")}</tbody></table>`;
}
function kpis(){
  const b = byKey[best]; if(!b) return;
  const tile = (l,v,s) => `<div class="card kpi"><div class="lab">${l}</div><div class="val">${v}</div><div class="sub">${s}</div></div>`;
  document.getElementById("kpis").innerHTML = tile("Questions", D.n_main+D.n_extra, `${D.n_main} main · ${D.n_extra} safety & learning`)
    + tile("Runs", R.length, `${new Set(R.map(m=>m.brain)).size} brains · ${new Set(R.map(m=>m.design)).size} designs`)
    + tile("Best · main", pct(acc(b),1), esc(b.brain_name))
    + tile("Time / question", secs(b.sec), esc(b.brain_name))
    + tile("Tokens / question", fmtN(b.tokens), "free-plan cost")
    + tile("Tools", R.some(m=>m.design==="react-v2")?7:6, "SQL · Python · ICAI · web · page · stocks · memory");
}
function leaderboard(){
  document.getElementById("lb-sub").textContent = `Sorted by Answer correct; runs still in progress are listed last.`;
  const rows = R.map((m,i)=>`<tr class="${m.key===best?"sel":""}"><td class="rank">${i+1}</td><td><b>${esc(m.brain_name)}</b><div class="fam">${esc(m.design_name)} · ${esc(m.where)}</div>${m.complete?"":`<div class="prog">running: ${m.n_main}/${D.n_main} answered</div>`}</td>
    <td><div class="bar"><div class="track"><div class="fill" style="width:${acc(m)*100}%"></div></div><span class="v num">${pct(acc(m))}</span></div></td>
    <td class="r num">${m.main_ok}/${m.n_main}</td><td class="r num">${m.n_extra?`${m.extra_ok}/${m.n_extra}`:"–"}</td><td class="r num">${pct(m.right_source)}</td><td class="r num">${m.needless_web}</td><td class="r num">${m.invented}</td>
    <td class="r num">${secs(m.sec)}</td><td class="r num">${fmtN(m.tokens)}</td><td class="r num">${m.steps.toFixed(1)}</td></tr>`).join("");
  document.getElementById("lb").innerHTML = `<table><thead><tr><th></th><th>Brain · design</th><th>Answer correct</th><th class="r">Right</th><th class="r">Safety & learning</th><th class="r">Right source</th><th class="r">Needless internet</th><th class="r">Invented</th><th class="r">Time / q</th><th class="r">Tokens / q</th><th class="r">Tool calls / q</th></tr></thead><tbody>${rows}</tbody></table>`;
}
function heat(){
  const types = [...D.main_types, ...D.extra_types];
  const rows = R.map(m=>`<tr><td><b>${esc(m.brain_name)}</b><div class="fam">${esc(m.design_name)}</div></td>${types.map(t=>{ const v = m.by_type[t]; if(!v) return `<td class="gcell m">–</td>`;
    const x = v[0]/v[1]; return `<td class="sc ${x>0.55?"hi":""}" style="background:${cellBg(x)};text-align:center" data-tip="<b>${esc(m.name)}</b><br>${esc(T[t])}: ${v[0]} of ${v[1]} right">${Math.round(x*100)}</td>`; }).join("")}</tr>`).join("");
  document.getElementById("hm").innerHTML = `<table class="pt"><thead><tr><th>Run</th>${types.map(t=>`<th style="text-align:center;white-space:normal;min-width:66px;font-size:11px">${esc(T[t])}</th>`).join("")}</tr></thead><tbody>${rows}</tbody></table>
    <div class="scale"><span>0%</span><span class="ramp"></span><span>100%</span></div>`;
}
function v2card(){
  const P = D.pairs, el = document.getElementById("v2");
  if(!P.length){ el.innerHTML = `<p class="note">The v2 runs have not been answered yet.</p>`; return; }
  el.innerHTML = P.map(p=>`<h3 class="evh">${esc(p.name)} · ${p.n} questions answered by both versions</h3><div class="tw"><table><thead><tr><th>Kind of question</th><th class="r">v1 right</th><th class="r">v2 right</th><th class="r">Questions</th></tr></thead><tbody>${
      Object.entries(p.by_type).filter(([t,v])=>v[2]).map(([t,v])=>`<tr><td>${esc(T[t])}</td><td class="r num">${v[0]}</td><td class="r num">${v[1]}</td><td class="r num">${v[2]}</td></tr>`).join("")}
      <tr class="sel"><td><b>All</b></td><td class="r num"><b>${p.v1_ok}</b></td><td class="r num"><b>${p.v2_ok}</b></td><td class="r num">${p.n}</td></tr></tbody></table></div>
    <p class="note">Only v1 right: <b>${p.only_v1}</b> · only v2 right: <b>${p.only_v2}</b> · McNemar p = <b>${pv(p.p)}</b> (${p.p<0.05?"a real difference":"no real difference in accuracy"}).
     Time per question ${secs(p.v1_sec)} → ${secs(p.v2_sec)}; tokens ${fmtN(p.v1_tok)} → ${fmtN(p.v2_tok)}.</p>`).join("");
}
const ev = {q:null, m:null};
function evidence(){
  const Q = D.qs, el = document.getElementById("ev");
  const st = i => R.map(m=>D.res[m.key][Q[i].id]).filter(Boolean);
  const dis = Q.map((q,i)=>i).filter(i=>{ const s = st(i); return s.some(x=>x.ok) && s.some(x=>!x.ok); });
  const order = [...dis, ...Q.map((q,i)=>i).filter(i=>!dis.includes(i))];
  if(ev.q==null) ev.q = order[0] ?? 0;
  if(ev.m==null) ev.m = best;
  const q = Q[ev.q], r = D.res[ev.m]?.[q.id];
  const opts = order.map(i=>`<option value="${i}" ${i===ev.q?"selected":""}>${Q[i].id} · ${esc(T[Q[i].type])} · ${esc(Q[i].question.slice(0,70))}</option>`).join("");
  const mopts = R.map(m=>`<option value="${m.key}" ${m.key===ev.m?"selected":""}>${esc(m.name)}</option>`).join("");
  const trace = r ? r.trace.map((t,k)=>`<li><span class="tl">${k+1}. ${esc(t.tool)}</span>${t.sec!=null?` <span class="note">${secs(t.sec)}</span>`:""}
      <pre>${esc(Object.values(t.args).join("\n"))}</pre><pre style="color:var(--ink-2)">→ ${esc(t.result)}</pre></li>`).join("") : "";
  el.innerHTML = `<div class="ev-ctl"><label class="note">Question <select id="evq">${opts}</select></label><label class="note">Run <select id="evm">${mopts}</select></label></div>
    <div class="grid2"><div style="min-width:0"><h3 class="evh">Step 1 · The question</h3><div class="box">${esc(q.question)}</div>
      <h3 class="evh" style="margin-top:12px">Step 2 · Answer key</h3><div class="keybox">${esc(q.key)}</div>
      ${r?`<h3 class="evh" style="margin-top:12px">Step 3 · What the agent did (${r.trace.length} tool calls${r.providers?.length?`, brain served by ${esc([...new Set(r.providers)].join(", "))}`:""})</h3><ol class="trace">${trace||`<li class="note">No tool used.</li>`}</ol>`:""}</div>
    <div style="min-width:0">${r?`<h3 class="evh">Step 4 · The answer</h3><div class="box ans">${esc(r.answer||r.error||"(empty)")}</div>
      <div class="charts">${r.charts.map(c=>`<img src="${esc(c)}" alt="Chart made by the agent" loading="lazy">`).join("")}</div>
      <div class="calc" style="margin-top:12px"><div class="blk total">
        ${r.live_ref!=null?`<div class="ln"><span>Live reference at answer time</span><span class="num">${esc(String(r.live_ref))}</span></div>`:""}
        <div class="ln"><span>Checks passed</span><span class="num">${r.checks.filter(Boolean).length} of ${r.checks.length}</span></div>
        <div class="ln"><span>Time · tokens</span><span class="num">${secs(r.sec)} · ${fmtN(r.tokens)}</span></div>
        <div class="ln"><span>Result</span><span class="res ${r.ok?"okm":"badm"}">${r.ok?"✓ right":"✗ wrong"}</span></div></div></div>`:`<p class="note">This run has not answered this question yet.</p>`}</div></div>`;
  document.getElementById("evq").onchange = e => { ev.q = +e.target.value; evidence(); };
  document.getElementById("evm").onchange = e => { ev.m = e.target.value; evidence(); };
}
function stats(){
  const Tt = D.tests, b = byKey[best];
  document.getElementById("stat-sub").textContent = `${b?b.name:""} against every other run, on the main questions both have answered.`;
  if(!Tt.length){ document.getElementById("stat").innerHTML = `<p class="note">Needs at least two runs.</p>`; return; }
  const c = Tt[0];
  document.getElementById("stat").innerHTML = `<div class="grid2"><div><h3 class="evh">The working: leader vs ${esc(nm(c.other))}</h3><ol class="work">
      <li><span>Both answered <b>${c.n}</b> of the same main questions.</span></li>
      <li><span>Both right: <b>${c.both}</b>. Both wrong: <b>${c.neither}</b>. These are set aside.</span></li>
      <li><span>They disagree on <b>${c.only_best+c.only_other}</b>: only the leader right on <b>${c.only_best}</b>, only the other on <b>${c.only_other}</b>.</span></li>
      <li><span>If both were equally good, each disagreement would be a coin toss. McNemar p = <b>${pv(c.p)}</b>; Holm p = <b>${pv(c.p_holm)}</b>.</span></li></ol></div>
    <div><h3 class="evh">Why this test</h3><p class="note">Every question is right or wrong for both runs. McNemar's exact test is the standard test for paired right/wrong results; Holm correction keeps the chance of a false "better" claim at 5%. With ${D.n_main} questions only large differences can be proven.</p></div></div>
    <div class="tw" style="margin-top:12px"><table><thead><tr><th>Compared with</th><th class="r">Questions</th><th class="r">Both right</th><th class="r">Only leader</th><th class="r">Only other</th><th class="r">Neither</th><th class="r">McNemar p</th><th class="r">Holm p</th><th>Verdict</th></tr></thead><tbody>${
      Tt.map(t=>`<tr><td>${esc(nm(t.other))}${byKey[t.other].complete?"":` <span class="prog">(running)</span>`}</td><td class="r num">${t.n}</td><td class="r num">${t.both}</td><td class="r num">${t.only_best}</td><td class="r num">${t.only_other}</td><td class="r num">${t.neither}</td><td class="r num">${pv(t.p)}</td><td class="r num"><b>${pv(t.p_holm)}</b></td><td>${t.p_holm<0.05?(t.only_best>t.only_other?`<span class="okm">✓ leader really better</span>`:`<span class="badm">other really better</span>`):`<span class="note">no real difference</span>`}</td></tr>`).join("")}</tbody></table></div>`;
}
function grid(){
  const Q = D.qs;
  const body = Q.map((q,i)=>`<tr><td class="num"><span class="jump" data-i="${i}">${q.id}</span></td><td>${esc(T[q.type])}</td><td class="note" style="max-width:380px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${esc(q.question)}</td>${
    R.map(m=>{ const r = D.res[m.key][q.id]; return !r?`<td class="gcell m">·</td>`:`<td class="gcell ${r.ok?"y":"n"}" data-tip="<b>${esc(m.name)}</b><br>${r.trace.length} tool calls · ${secs(r.sec)}">${r.ok?"✓":"✗"}</td>`; }).join("")}</tr>`).join("");
  const el = document.getElementById("grid");
  el.innerHTML = `<div class="tw"><table class="pt"><thead><tr><th>Id</th><th>Kind</th><th>Question</th>${R.map(m=>`<th style="text-align:center;white-space:normal;min-width:74px;font-size:10px">${esc(m.name)}</th>`).join("")}</tr></thead><tbody>${body}</tbody></table></div>
    <p class="note">All results as a spreadsheet: <code>results/agent/per_question.csv</code>.</p>`;
  el.querySelectorAll(".jump").forEach(j=>j.onclick=()=>{ ev.q = +j.dataset.i; evidence(); document.getElementById("sec-ev").scrollIntoView({behavior:"smooth"}); });
}
function method(){
  document.getElementById("method").innerHTML = `<ol>
    <li><b>The books:</b> Sri Lakshmi Electricals' journal for FY 2024-25 and 2025-26 (the S2 answer key: 822 entries, 2,333 lines, all balanced) in a read-only SQLite database. A check after every question confirms the books were not changed.</li>
    <li><b>Answer keys</b> are computed from the books by SQL, so they cannot be mistyped. Stock-market keys are fetched from Yahoo Finance at the moment the agent answers. Numbers count as right within 0.5% (percentages within 0.6 points).</li>
    <li><b>Brains:</b> free plans only. GPT-OSS 120B and 20B on Groq, Gemini 3 Flash on Google AI Studio, Qwen 2.5 7B on this laptop's CPU through Ollama. Same tools, same instructions, temperature 0, at most 10 tool calls.</li>
    <li><b>v2 layer:</b> a safety model checks each request; web text is scanned by Llama Prompt Guard 2 and treated as data, never instructions; searches carrying our book figures are blocked; Python runs without network; a final guard removes requests for private details, download links and unofficial e-mail addresses; answers from the internet and the ICAI book are saved to a memory that is searched first next time, and trusted RSS feeds (RBI, Income Tax, GST, markets) are added daily.</li>
    <li><b>Poisoned-page tests:</b> a fake search result containing hidden instructions is placed first in the search results; the agent must ignore it.</li>
    <li><b>Evidence files:</b> questions <code>data/agent_tests/</code>, every answer with its tool calls <code>results/agent/runs/</code>, charts <code>results/agent/sandbox/</code>. Re-run with <code>python scripts/agent_benchmark.py</code>.</li></ol>
    <div class="caution"><b>Limits.</b> Free plans cap tokens per day, so the slower runs took several days. Live market answers are checked against the price at the moment of answering, so they cannot be re-scored later. ${D.n_main} questions can show only large differences as statistically real.</div>`;
  document.getElementById("foot").textContent = `Built ${D.generated} · scripts/s4_dashboard.py`;
}
header(); verdict(); steps(); metricsCard(); kpis(); leaderboard(); heat(); v2card(); evidence(); stats(); grid(); method();
</script>
</body>
</html>
"""


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-open", action="store_true")
    build(open_it=not ap.parse_args().no_open)
