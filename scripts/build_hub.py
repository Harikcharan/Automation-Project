"""
build_hub.py - ONE front page for every evaluation dashboard of the research.

    .venv/Scripts/python scripts/build_hub.py            # rebuild reports/index.html and open it
    .venv/Scripts/python scripts/build_hub.py --no-open

It reads the saved results of each benchmark (it runs nothing itself):
    results/parsing/scores.json                      S1 invoice parsing
    results/rulebook/icai_parse_scores.json          S3 ICAI parsing (999-page sample)
    results/rulebook/retrieval/retrieval_scores.json S3 rule-book search
and shows the overview: the six research steps, each winner with its evidence, the shared evaluation
method, and every metric explained. Each dashboard opens inside the page or in its own tab.
The benchmark scripts call build() after they rebuild their own dashboard, so this page stays current.
"""

import argparse
import json
import webbrowser
from datetime import datetime
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
RES = PROJECT / "results"
OUT = PROJECT / "reports" / "index.html"


def load(path):
    p = RES / path
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def invoice_summary():
    d = load("parsing/scores.json")
    if not d:
        return None
    names = {c["key"]: c["name"] for c in d["catalog"]}
    ran = {k: t for k, t in d["tools"].items() if t.get("ran") and t["by_quality"].get("all", {}).get("field_accuracy") is not None}
    rank = sorted(ran, key=lambda k: ran[k]["by_quality"]["all"]["field_accuracy"], reverse=True)
    c = d["comparisons"]["all"]
    return {"winner": names[rank[0]], "metric": ran[rank[0]]["by_quality"]["all"]["field_accuracy"],
            "metric_label": "of invoice fields read correctly", "runner": names[c["runner_up"]],
            "runner_metric": ran[c["runner_up"]]["by_quality"]["all"]["field_accuracy"],
            "test": "McNemar", "p": c["p_value"], "detail": f"right on {c['only_best']} invoices where {names[c['runner_up']]} was wrong, wrong on {c['only_runner_up']} where it was right",
            "items": f"{d['invoices'] * len(d['qualities'])} invoices ({d['invoices']} each digital, scanned, photo)",
            "tested": len(ran), "listed": len(d["catalog"]),
            "bars": [{"name": names[k], "v": ran[k]["by_quality"]["all"]["field_accuracy"]} for k in rank],
            "extra": f"Fully correct invoices: {ran[rank[0]]['by_quality']['all']['full_correct_rate']:.1%}"}


def icai_parse_summary():
    d = load("rulebook/icai_parse_scores.json")
    if not d:
        return None
    names = {c["key"]: c["name"] for c in d["catalog"]}
    done = {k: t for k, t in d["tools"].items() if t.get("complete")}
    rank = sorted(done, key=lambda k: done[k]["all"]["overall"], reverse=True)
    c = d["comparison"]
    return {"winner": names[rank[0]], "metric": done[rank[0]]["all"]["overall"], "metric_label": "overall parsing score",
            "runner": names[c["runner_up"]], "runner_metric": done[c["runner_up"]]["all"]["overall"],
            "test": "Wilcoxon", "p": c["p_value"], "detail": f"higher on {c['best_better']} pages, lower on {c['runner_up_better']}",
            "items": f"{d['pages']} audit-sample pages from every course and paper",
            "tested": len(done), "listed": len(d["catalog"]),
            "bars": [{"name": names[k], "v": done[k]["all"]["overall"]} for k in rank],
            "extra": f"Table rows kept intact: {done[rank[0]]['all']['table']:.1%}"}


def retrieval_summary():
    d = load("rulebook/retrieval/retrieval_scores.json")
    if not d or not d.get("final"):
        return None
    R, fin = d["runs"], d["final"]
    m = R[fin]["m"]["exam"]
    test_runs = {k: r for k, r in R.items() if r["library"] == "test"}
    rank = sorted(test_runs, key=lambda k: (test_runs[k]["m"]["practice"]["r5"], test_runs[k]["m"]["practice"]["mrr"]), reverse=True)
    tied = [t for t in d["tests"] if t["p_mcnemar_holm"] >= 0.05 and t["p_wilcoxon_holm"] >= 0.05]
    fast = sorted([R[t["other"]] for t in tied if R[t["other"]]["query_ms"] < R[fin]["query_ms"] / 10],
                  key=lambda r: (-r["m"]["practice"]["r5"], -r["m"]["practice"]["mrr"]))
    sig = sum(1 for t in d["tests"] if (t["p_mcnemar_holm"] < 0.05 and t["only_final"] > t["only_other"]) or t["p_wilcoxon_holm"] < 0.05)
    runner = fast[0] if fast else R[rank[1]]
    store = sorted([s for s in d["stores"] if s["agreement"] >= 0.99], key=lambda s: s["query_ms"])
    bars, seen = [], set()
    for k in sorted(test_runs, key=lambda k: test_runs[k]["m"]["exam"]["r5"], reverse=True):
        lab = test_runs[k]["label"]
        if lab not in seen:
            seen.add(lab)
            bars.append({"name": lab, "v": test_runs[k]["m"]["exam"]["r5"]})
    return {"winner": R[fin]["label"], "metric": m["r5"], "metric_label": "of exam questions answered in the top 5 passages",
            "runner": runner["label"], "runner_metric": runner["m"]["exam"]["r5"], "test": "McNemar + Wilcoxon (Holm)",
            "p": None, "chip": f"beats {sig} of {len(d['tests'])} setups",
            "detail": f"Statistically tied with the other {len(d['tests']) - sig}, including {runner['label']} at {runner['query_ms']:.0f} ms per question (the winner takes {R[fin]['query_ms'] / 1000:.0f} s)",
            "items": f"{len(d['questions'])} accounting questions with ICAI answer quotes ({sum(q['split'] == 'exam' for q in d['questions'])} exam, {sum(q['split'] == 'practice' for q in d['questions'])} practice)",
            "tested": len(R), "listed": len(R), "bars": bars[:8],
            "extra": f"Whole library: {max((r['m']['exam']['r5'] for r in R.values() if r['library'] == 'full'), default=0):.0%} · storage: {store[0]['name'] if store else '–'}"}


def journal_summary():
    d = load("classification/classification_scores.json")
    if not d or not d.get("methods"):
        return None
    ms = d["methods"]
    best = ms[0]
    t = (d.get("tests") or {}).get("test") or []
    runner = next((x for x in ms[1:]), None)
    sig = sum(1 for x in t if x["p_holm"] < 0.05 and x["only_best"] > x["only_other"])
    hard = max(ms, key=lambda x: x["summ"]["hard"]["entry"])
    c = d["counts"]
    return {"winner": best["name"], "metric": best["summ"]["test"]["entry"], "metric_label": "of exam transactions with the whole entry right",
            "runner": runner["name"] if runner else "–", "runner_metric": runner["summ"]["test"]["entry"] if runner else None,
            "test": "McNemar (Holm)", "p": None, "chip": f"beats {sig} of {len(t)} methods",
            "detail": f"Hard set (new parties and wording): best is {hard['name']} at {hard['summ']['hard']['entry']:.0%}; the winner scores {best['summ']['hard']['entry']:.0%}",
            "items": f"{c['test']} exam + {c['hard']} hard + {c['dev']} practice transactions: invoices, returns, bank lines, petty cash",
            "tested": len(ms), "listed": len(ms), "bars": [{"name": x["name"], "v": x["summ"]["test"]["entry"]} for x in ms],
            "extra": f"{sum(1 for x in ms if x['family'].startswith('AI'))} AI model runs, on this laptop and a free Kaggle GPU"}


def agent_summary():
    d = load("agent/agent_scores.json")
    if not d or not d.get("runs"):
        return None
    rs, best = d["runs"], next(r for r in d["runs"] if r["key"] == d["best"])
    acc = lambda r: r["main_ok"] / max(1, r["n_main"])
    t = d.get("tests") or []
    sig = sum(1 for x in t if x["p_holm"] < 0.05 and x["only_best"] > x["only_other"])
    runner = next((r for r in rs if r["key"] != best["key"]), None)
    running = [r for r in rs if not r["complete"]]
    return {"winner": best["name"], "metric": acc(best), "metric_label": f"of {d['n_main']} main questions answered right",
            "runner": runner["name"] if runner else "–", "runner_metric": acc(runner) if runner else None,
            "test": "McNemar (Holm)", "p": None, "chip": f"beats {sig} of {len(t)} runs",
            "detail": f"Safety, attack, privacy and learning questions: {best['extra_ok']}/{best['n_extra']} right",
            "items": f"{d['n_main']} questions (books, calculations, charts, ICAI rules, live markets, traps) + {d['n_extra']} safety and learning",
            "tested": len(rs), "listed": len(rs), "bars": [{"name": r["name"], "v": acc(r)} for r in rs],
            "extra": (f"Still running: {', '.join(r['name'] for r in running)}" if running else "All runs complete"),
            "complete": not running}


def build(open_it=False):
    data = {"generated": datetime.now().strftime("%d %b %Y, %H:%M"), "invoice": invoice_summary(),
            "icai": icai_parse_summary(), "rag": retrieval_summary(), "s2": journal_summary(), "s4": agent_summary()}
    html = TEMPLATE.replace("__DATA__", json.dumps(data, ensure_ascii=False).replace("</", "<\\/"))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(html, encoding="utf-8")
    print(f"Hub: {OUT}")
    if open_it:
        webbrowser.open(OUT.as_uri())


TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>Agentic FS Evaluation</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;500;600;700&family=IBM+Plex+Mono:wght@400;500;600&family=IBM+Plex+Serif:wght@500;600&display=swap">
<style>
/* Layout: an audit-file index on the left (working-paper refs), the open paper on the right.
   Palette: cool ledger neutrals + one deep-teal accent; tick-mark green only for "evaluated". */
:root{
  color-scheme: light;
  --page:#f2f5f7; --surface:#ffffff; --surface-2:#f6f8fa; --side:#0f1d2b; --side-ink:#d5dee6; --side-ink-2:#8696a5; --side-hover:#18293a;
  --ink:#0f1d2b; --ink-2:#4b5967; --ink-3:#7a8694; --grid:#e2e7ec; --axis:#b7c1cb; --border:rgba(15,29,43,.11);
  --accent:#0b6e8a; --accent-soft:#e2f0f4; --accent-ink:#ffffff; --bar:#c9d6de;
  --good:#0aac23; --good-ink:#006c10; --warn:#b77a00; --plan:#7a8694;
  --shadow:0 1px 2px rgba(15,29,43,.04),0 2px 6px rgba(15,29,43,.05);
  --sans:"IBM Plex Sans",system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;
  --serif:"IBM Plex Serif",Georgia,"Times New Roman",serif;
  --mono:"IBM Plex Mono",ui-monospace,Consolas,monospace;
}
@media (prefers-color-scheme: dark){ :root:not([data-theme="light"]){
  color-scheme: dark;
  --page:#0b1117; --surface:#121a22; --surface-2:#17212b; --side:#080d12; --side-ink:#d5dee6; --side-ink-2:#7d8c9a; --side-hover:#121c26;
  --ink:#e7edf2; --ink-2:#a0adb9; --ink-3:#74818e; --grid:#233039; --axis:#3a4855; --border:rgba(255,255,255,.09);
  --accent:#3fb0d0; --accent-soft:#123039; --accent-ink:#0b1117; --bar:#2c3b47;
  --good:#0aac23; --good-ink:#53c556; --warn:#e0a32b; --plan:#74818e; --shadow:none;
}}
:root[data-theme="dark"]{
  color-scheme: dark;
  --page:#0b1117; --surface:#121a22; --surface-2:#17212b; --side:#080d12; --side-ink:#d5dee6; --side-ink-2:#7d8c9a; --side-hover:#121c26;
  --ink:#e7edf2; --ink-2:#a0adb9; --ink-3:#74818e; --grid:#233039; --axis:#3a4855; --border:rgba(255,255,255,.09);
  --accent:#3fb0d0; --accent-soft:#123039; --accent-ink:#0b1117; --bar:#2c3b47;
  --good:#0aac23; --good-ink:#53c556; --warn:#e0a32b; --plan:#74818e; --shadow:none;
}
*{box-sizing:border-box}
html,body{margin:0;height:100%}
body{background:var(--page);color:var(--ink);font:14px/1.55 var(--sans);-webkit-font-smoothing:antialiased}
h1,h2,h3{margin:0;text-wrap:balance}
.num{font-variant-numeric:tabular-nums}
a{color:var(--accent)}
:focus-visible{outline:2px solid var(--accent);outline-offset:2px}

/* The index is a thin rail of working-paper refs; it slides open OVER the page on hover (never pushes it). */
.app{--rail:72px;--open:272px;height:100%;padding-left:calc(var(--rail) + env(safe-area-inset-left,0px))}
/* ---- index (sidebar) ---- */
.side{position:fixed;inset:0 auto 0 0;z-index:30;width:calc(var(--rail) + env(safe-area-inset-left,0px));background:var(--side);color:var(--side-ink);display:flex;flex-direction:column;overflow:hidden auto;padding:22px 8px 18px max(8px,env(safe-area-inset-left,0px));gap:20px;transition:width .3s cubic-bezier(.22,.8,.3,1),box-shadow .3s ease}
.side.open{width:calc(var(--open) + env(safe-area-inset-left,0px));box-shadow:10px 0 32px rgba(5,10,15,.30)}
.side .brand,.side .navgrp,.side .sidefoot{width:calc(var(--open) - 16px);flex:none}
.side .fade{opacity:0;transition:opacity .15s ease}
.side.open .fade{opacity:1;transition:opacity .22s ease .08s}
.brand{display:flex;gap:10px;align-items:center;padding:0 6px}
.brand .mark{width:44px;height:44px;flex:none;border-radius:8px;border:1px solid rgba(255,255,255,.18);display:grid;place-items:center;font:600 15px var(--serif);color:#fff}
.brand .txt{min-width:0}
@media (prefers-reduced-motion:reduce){.side,.side .fade,.side.open .fade{transition:none}}
.brand .eb{font:600 10.5px/1.4 var(--mono);letter-spacing:.1em;text-transform:uppercase;color:var(--side-ink-2)}
.brand .t{font:600 18px/1.25 var(--serif);color:#fff;margin-top:3px;white-space:nowrap}
.navgrp{display:grid;gap:2px}
.navgrp .gl{font:600 10px/1.4 var(--mono);letter-spacing:.1em;text-transform:uppercase;color:var(--side-ink-2);padding:0 8px 6px}
.nav{display:grid;grid-template-columns:44px minmax(0,1fr);gap:2px 8px;align-items:start;padding:9px 6px;border-radius:7px;color:var(--side-ink);text-decoration:none;border:1px solid transparent}
.nav:hover{background:var(--side-hover)}
.nav[aria-current="page"]{background:var(--side-hover);border-color:rgba(255,255,255,.08)}
.nav[aria-current="page"] .ref{background:var(--accent);color:var(--accent-ink);border-color:var(--accent)}
.nav .ref{font:600 11px/1 var(--mono);border:1px solid rgba(255,255,255,.18);border-radius:4px;padding:5px 0;text-align:center;grid-row:span 2;color:var(--side-ink)}
.nav .nm{font-weight:500;font-size:13.5px;color:#fff;white-space:nowrap}
.nav .sb{font-size:11.5px;color:var(--side-ink-2);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.nav.off{opacity:.5;pointer-events:none}
.nav.off .nm{color:var(--side-ink)}
.sidefoot{margin-top:auto;padding:0 8px;font-size:11.5px;color:var(--side-ink-2)}
.sidefoot code{font:11px var(--mono);color:var(--side-ink)}

/* ---- main ---- */
.main{min-width:0;display:flex;flex-direction:column;height:100%;overflow:hidden}
.bar{display:flex;flex-wrap:wrap;gap:8px 16px;align-items:center;justify-content:space-between;padding:12px max(16px,env(safe-area-inset-right,0px)) 12px 24px;background:var(--surface);border-bottom:1px solid var(--border)}
.bar .where{display:flex;align-items:baseline;gap:10px;min-width:0}
.bar .where .ref{font:600 11px var(--mono);color:var(--accent);letter-spacing:.06em}
.bar .where b{font-weight:600;font-size:15px}
.bar .where span.s{color:var(--ink-2);font-size:12.5px}
.btn{display:inline-flex;align-items:center;gap:6px;font:500 13px var(--sans);padding:7px 12px;border-radius:7px;border:1px solid var(--border);background:var(--surface);color:var(--ink);text-decoration:none;cursor:pointer}
.btn:hover{background:var(--surface-2)}
.btn.pri{background:var(--accent);border-color:var(--accent);color:var(--accent-ink)}
.btn.pri:hover{filter:brightness(1.08)}
.view{flex:1;min-height:0;overflow-y:auto}
iframe{display:block;width:100%;height:100%;border:0;background:var(--page)}

/* ---- overview ---- */
.ov{max-width:1240px;margin:0 auto;padding-block:36px 56px;padding-left:max(24px,env(safe-area-inset-left,0px));padding-right:max(24px,env(safe-area-inset-right,0px));display:grid;gap:40px}
.hero .eb,.sec .eb{font:600 11px/1.4 var(--mono);letter-spacing:.1em;text-transform:uppercase;color:var(--accent)}
.hero h1{font:600 clamp(26px,3.2vw,36px)/1.18 var(--serif);letter-spacing:-.01em;margin-top:10px;max-width:24ch}
.hero p{font-size:15.5px;color:var(--ink-2);max-width:68ch;margin:12px 0 0}
.facts{display:flex;flex-wrap:wrap;gap:10px 28px;margin-top:22px}
.fact .v{font:600 24px/1.1 var(--sans);letter-spacing:-.02em;font-variant-numeric:tabular-nums}
.fact .l{font-size:12px;color:var(--ink-2);margin-top:3px}
.sec{display:grid;gap:16px}
.sec h2{font:600 21px/1.25 var(--serif);letter-spacing:-.005em;margin-top:4px}
.sec .lead{color:var(--ink-2);max-width:72ch;margin:4px 0 0}

/* pipeline: the six steps in their real order */
.pipe{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:0;counter-reset:s}
.st{position:relative;padding:16px 16px 18px;background:var(--surface);border:1px solid var(--border);margin-left:-1px;display:flex;flex-direction:column;gap:6px;min-width:0}
.st:first-child{border-radius:10px 0 0 10px;margin-left:0}
.st:last-child{border-radius:0 10px 10px 0}
.st .code{font:600 11px var(--mono);color:var(--ink-3);letter-spacing:.06em}
.st h3{font-size:14.5px;font-weight:600;line-height:1.3}
.st p{margin:0;font-size:12.5px;color:var(--ink-2)}
.st .w{margin-top:auto;padding-top:8px;border-top:1px dashed var(--grid);font-size:12.5px}
.st .w b{display:block;font-weight:600}
.st.done{box-shadow:inset 0 3px 0 var(--good)}
.st.part{box-shadow:inset 0 3px 0 var(--accent)}
.st.plan{background:var(--surface-2)}
.st.plan h3{color:var(--ink-2)}
.tick{display:inline-flex;align-items:center;gap:5px;font:600 11px var(--mono);letter-spacing:.03em;padding:2px 8px;border-radius:999px;border:1px solid var(--border);width:max-content}
.tick.done{color:var(--good-ink);border-color:color-mix(in oklab,var(--good) 45%,transparent)}
.tick.done::before{content:"✓"}
.tick.part{color:var(--accent);border-color:color-mix(in oklab,var(--accent) 45%,transparent)}
.tick.part::before{content:"";width:7px;height:7px;border-radius:50%;background:var(--accent)}
.tick.plan{color:var(--plan)}
.tick.plan::before{content:"○"}
@media (max-width:1100px){.pipe{grid-template-columns:repeat(3,minmax(0,1fr));gap:10px}.st,.st:first-child,.st:last-child{border-radius:10px;margin-left:0}}
@media (max-width:560px){.pipe{grid-template-columns:minmax(0,1fr)}}

/* findings: one working paper per benchmark */
.finds{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}
@media (max-width:1100px){.finds{grid-template-columns:minmax(0,1fr)}}
.fd{background:var(--surface);border:1px solid var(--border);border-radius:10px;box-shadow:var(--shadow);display:flex;flex-direction:column;min-width:0}
.fd-h{padding:18px 20px 0}
.fd-h .ref{font:600 11px var(--mono);letter-spacing:.06em;color:var(--accent)}
.fd-h h3{font-size:16px;font-weight:600;line-height:1.35;margin-top:6px}
.big{display:flex;align-items:baseline;gap:10px;padding:14px 20px 0}
.big .v{font:600 44px/1 var(--sans);letter-spacing:-.03em;font-variant-numeric:tabular-nums}
.big .l{font-size:12.5px;color:var(--ink-2);max-width:20ch;line-height:1.35}
.win{padding:6px 20px 0;font-size:13.5px}
.win b{font-weight:600}
.chart{padding:14px 20px 4px;display:grid;gap:5px}
.br{display:grid;grid-template-columns:minmax(0,132px) minmax(0,1fr) 50px;gap:10px;align-items:center;font-size:12px}
.br .n{color:var(--ink-2);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.br .tr{height:10px;background:var(--grid);border-radius:0 4px 4px 0;overflow:hidden}
.br .tr i{display:block;height:100%;background:var(--bar);border-radius:0 4px 4px 0}
.br.top .n{color:var(--ink);font-weight:600}
.br.top .tr i{background:var(--accent)}
.br .v{text-align:right;font-variant-numeric:tabular-nums;color:var(--ink-2)}
.br.top .v{color:var(--ink);font-weight:600}
.axisnote{font-size:11px;color:var(--ink-3);padding:2px 20px 0}
dl.ev{margin:14px 20px 0;padding-top:12px;border-top:1px solid var(--grid);display:grid;grid-template-columns:96px minmax(0,1fr);gap:6px 12px;font-size:12.5px}
dl.ev dt{color:var(--ink-3);font:500 11px/1.6 var(--mono);text-transform:uppercase;letter-spacing:.05em}
dl.ev dd{margin:0;color:var(--ink-2)}
dl.ev dd b{color:var(--ink);font-weight:600}
.verd{display:inline-flex;font-weight:600;font-size:12px;padding:1px 8px;border-radius:999px}
.verd.yes{color:var(--good-ink);background:color-mix(in oklab,var(--good) 12%,transparent)}
.verd.tie{color:var(--warn);background:color-mix(in oklab,var(--warn) 12%,transparent)}
.fd-f{margin-top:auto;padding:16px 20px 18px;display:flex;flex-wrap:wrap;gap:8px}

/* method: the five stages every benchmark follows, in order */
.method{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:12px;counter-reset:m;margin:0;padding:0;list-style:none}
@media (max-width:1000px){.method{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media (max-width:540px){.method{grid-template-columns:minmax(0,1fr)}}
.method li{background:var(--surface);border:1px solid var(--border);border-radius:10px;padding:16px;display:grid;gap:6px;align-content:start}
.method li::before{counter-increment:m;content:counter(m,decimal-leading-zero);font:600 12px var(--mono);color:var(--accent)}
.method b{font-weight:600;font-size:14px}
.method span{font-size:12.5px;color:var(--ink-2)}

/* metrics glossary */
.tw{overflow-x:auto;background:var(--surface);border:1px solid var(--border);border-radius:10px}
table{border-collapse:collapse;width:100%;font-size:13px}
th{font:600 10.5px/1.4 var(--mono);color:var(--ink-3);text-align:left;padding:12px 14px;border-bottom:1px solid var(--axis);letter-spacing:.07em;text-transform:uppercase;white-space:nowrap}
td{padding:11px 14px;border-bottom:1px solid var(--grid);vertical-align:top}
tr:last-child td{border-bottom:0}
td.m{font-weight:600;white-space:nowrap}
td.f{font:12px/1.5 var(--mono);color:var(--ink-2);min-width:240px}
.stepchip{font:600 10.5px var(--mono);padding:2px 6px;border-radius:4px;background:var(--accent-soft);color:var(--accent);white-space:nowrap}
.role{font-size:11.5px;color:var(--ink-2);white-space:nowrap}
.foot{font-size:12px;color:var(--ink-3);border-top:1px solid var(--grid);padding-top:16px}
.foot code{font:11.5px var(--mono);color:var(--ink-2)}

/* phone: the index becomes a scrolling strip on top */
@media (max-width:860px){
  .app{padding-left:0;display:grid;grid-template-columns:minmax(0,1fr);grid-template-rows:auto minmax(0,1fr)}
  .side,.side.open{position:static;width:auto;box-shadow:none;flex-direction:row;overflow-x:auto;overflow-y:hidden;padding:10px max(12px,env(safe-area-inset-left,0px));gap:12px;align-items:center}
  .side .brand,.side .navgrp,.side .sidefoot{width:auto}.side .fade{opacity:1}.brand .mark{display:none}
  .brand .t{font-size:15px;white-space:nowrap;margin:0}.brand .eb,.navgrp .gl,.sidefoot,.nav .sb{display:none}
  .navgrp{display:flex;gap:4px}.nav{display:flex;gap:6px;white-space:nowrap;padding:6px 8px}.nav .ref{padding:4px 6px}
  .bar{padding-left:max(16px,env(safe-area-inset-left,0px))}
}
@media (prefers-reduced-motion:no-preference){.br .tr i{transition:width .5s ease}}
</style>
</head>
<body>
<div class="app">
  <nav class="side" aria-label="Working papers">
    <div class="brand"><div class="mark" aria-hidden="true">FS</div><div class="txt fade"><div class="eb">MBA research</div><div class="t">Agentic FS Evaluation</div></div></div>
    <div class="navgrp" id="nav-a"></div>
    <div class="navgrp" id="nav-b"></div>
    <div class="sidefoot fade" id="sidefoot"></div>
  </nav>
  <div class="main">
    <div class="bar" id="bar"></div>
    <div class="view" id="view"></div>
  </div>
</div>
<script>
const D = __DATA__;
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const pct = (v,d=1) => v==null ? "–" : (v*100).toFixed(d)+"%";
const pval = p => p==null ? "–" : p<0.001 ? "p < 0.001" : "p = "+p.toFixed(3);

const PAPERS = [
  {id:"overview", ref:"OV", name:"Overview", sub:"All steps, winners and method"},
  {id:"invoice", ref:"S1", name:"Invoice parsing", file:"parsing_dashboard.html", data:D.invoice, q:"Which free tool reads Indian GST invoices most accurately?"},
  {id:"journal", ref:"S2", name:"Journal entries", file:"classification_dashboard.html", data:D.s2, q:"Which method writes the correct journal entry for each document?"},
  {id:"icai-parsing", ref:"S3·A", name:"ICAI book parsing", file:"icai_parsing_dashboard.html", data:D.icai, q:"Which free tool turns the ICAI study material into clean text?"},
  {id:"rulebook", ref:"S3·B", name:"Rule-book search", file:"icai_retrieval_dashboard.html", data:D.rag, q:"Which search setup finds the right ICAI rule for a question?"},
  {id:"agent", ref:"S4", name:"Finance agent", file:"agent_dashboard.html", data:D.s4, q:"Which free AI brain makes the best finance agent, and does the safety-and-learning layer help?"},
];
const LATER = [["S5","Statement generation"],["S6","Verification checks"]];

function nav(){
  const cur = route();
  document.getElementById("nav-a").innerHTML = `<div class="gl fade">Evaluated</div>` + PAPERS.map(p=>`<a class="nav" href="#${p.id}" title="${esc(p.name)}" ${p.id===cur?'aria-current="page"':""}>
    <span class="ref">${p.ref}</span><span class="nm fade">${esc(p.name)}</span><span class="sb fade">${p.data?`Winner: ${esc(p.data.winner)}`:esc(p.sub||"Not run yet")}</span></a>`).join("");
  document.getElementById("nav-b").innerHTML = `<div class="gl fade">Next steps</div>` + LATER.map(([r,n])=>`<span class="nav off" aria-disabled="true" title="${n} (planned)"><span class="ref">${r}</span><span class="nm fade">${n}</span><span class="sb fade">Planned</span></span>`).join("");
  document.getElementById("sidefoot").innerHTML = `Updated ${esc(D.generated)}<br>Rebuild: <code>python scripts/build_hub.py</code>`;
}
const route = () => { const h = location.hash.slice(1); return PAPERS.some(p=>p.id===h) ? h : "overview"; };

function show(){
  const id = route(), p = PAPERS.find(x=>x.id===id), bar = document.getElementById("bar"), view = document.getElementById("view");
  nav();
  if(id==="overview"){
    bar.innerHTML = `<div class="where"><span class="ref">OV</span><b>Overview</b><span class="s">Updated ${esc(D.generated)}</span></div>`;
    view.innerHTML = overview(); view.scrollTop = 0; return;
  }
  bar.innerHTML = `<div class="where"><span class="ref">${p.ref}</span><b>${esc(p.name)}</b><span class="s">${esc(p.q)}</span></div>
    <div style="display:flex;gap:8px"><a class="btn" href="#overview">← Overview</a><a class="btn pri" href="${p.file}" target="_blank" rel="noopener">Open in new tab ↗</a></div>`;
  view.innerHTML = `<iframe src="${p.file}" title="${esc(p.name)} dashboard"></iframe>`;
}

function bars(list, fmt){
  const top = list.slice(0,6);
  return `<div class="chart" role="img" aria-label="Scores of the top setups">${top.map((b,i)=>`<div class="br ${i===0?"top":""}"><span class="n" title="${esc(b.name)}">${esc(b.name)}</span><span class="tr"><i style="width:${Math.max(0,b.v)*100}%"></i></span><span class="v">${fmt(b.v)}</span></div>`).join("")}</div>
    <div class="axisnote">Bars run from 0% to 100% · top ${top.length} of ${list.length} shown</div>`;
}
function finding(p){
  const d = p.data;
  if(!d) return `<article class="fd"><div class="fd-h"><span class="ref">${p.ref}</span><h3>${esc(p.q)}</h3></div><p class="win" style="color:var(--ink-2)">Not run yet.</p></article>`;
  const sig = d.p==null ? `<span class="verd tie">${esc(d.chip||"mixed result")}</span>` : d.p<0.05 ? `<span class="verd yes">real difference · ${pval(d.p)}</span>` : `<span class="verd tie">no real difference · ${pval(d.p)}</span>`;
  return `<article class="fd">
    <div class="fd-h"><span class="ref">${p.ref} · ${esc(p.name)}</span><h3>${esc(p.q)}</h3></div>
    <div class="big"><span class="v">${pct(d.metric)}</span><span class="l">${esc(d.metric_label)}</span></div>
    <div class="win">Winner <b>${esc(d.winner)}</b></div>
    ${bars(d.bars, v=>pct(v))}
    <dl class="ev">
      <dt>Runner-up</dt><dd><b>${esc(d.runner)}</b> · ${pct(d.runner_metric)}</dd>
      <dt>Test</dt><dd>${esc(d.test)} ${sig}<br>${esc(d.detail)}</dd>
      <dt>Tested on</dt><dd>${esc(d.items)}</dd>
      <dt>Also</dt><dd>${esc(d.extra)}</dd>
    </dl>
    <div class="fd-f"><a class="btn pri" href="#${p.id}">Open the evidence</a><a class="btn" href="${p.file}" target="_blank" rel="noopener">New tab ↗</a></div>
  </article>`;
}
const METRICS = [
  ["S1","Field accuracy","Primary","Share of invoice fields (number, date, GSTIN, amounts, tax) read exactly right.","correct fields ÷ all fields"],
  ["S1","Fully correct invoices","Primary","Invoices with every field right. One wrong field means a wrong journal entry.","invoices with all fields right ÷ invoices"],
  ["S2","Entry correct","Primary","The whole journal entry is right: every account, Dr/Cr side and amount.","entries equal to the answer key ÷ transactions"],
  ["S2","Account right","Primary","The main account (for bank lines, the other account) is right.","right accounts ÷ transactions"],
  ["S2","Hard-set score","Supporting","Entry correct on new parties, new wording and messy bank lines.","same formula on the hard exam set"],
  ["S3·A","Words","Primary","How completely and cleanly the page text was read.","F1 = 2 × found × correct ÷ (found + correct)"],
  ["S3·A","Order","Primary","Whether words come out in reading order.","word pairs kept side by side ÷ word pairs on the page"],
  ["S3·A","Table rows","Primary","Whether each label stays on the same line as its amounts, as in a balance sheet.","rows kept whole ÷ table rows on the page"],
  ["S3·A","Overall","Primary","One score per page.","average of Words, Order and Table rows"],
  ["S3·B","Recall@5","Primary","Whether the passage holding the answer is in the top 5 results the agent will read.","questions answered in top 5 ÷ questions"],
  ["S3·B","MRR","Primary","How high the first right passage ranks.","average of 1 ÷ rank of the first right passage"],
  ["All","McNemar test","Test","For right/wrong results: is the winner right more often than chance would explain?","exact binomial test on the items where the two disagree"],
  ["All","Wilcoxon signed-rank","Test","For scores: does the winner score higher item by item, not just on average?","rank the paired differences, compare W+ with its expected value"],
  ["S3·B","Holm correction","Test","Keeps the chance of a false 'better' claim at 5% when many setups are compared.","sort p-values, multiply the k-th smallest by (m − k + 1)"],
];
function overview(){
  const P = PAPERS.slice(1);
  const nTools = Math.max(D.invoice?.tested||0, D.icai?.tested||0), nSetups = D.rag?.tested||0;
  const stepCard = (code, name, desc, status, win) => `<div class="st ${status}"><span class="code">${code}</span><h3>${name}</h3><p>${desc}</p>
    <span class="tick ${status}">${status==="done"?"Evaluated":status==="part"?"In progress":"Planned"}</span>${win?`<div class="w">${win}</div>`:""}</div>`;
  return `<div class="ov">
  <header class="hero"><span class="eb">Evaluation file · free tools only</span>
    <h1>Agentic AI for Automated Financial Statement Preparation</h1>
    <p>Which free tool works best at each step from a purchase invoice to the Balance Sheet and P&amp;L? Every tool was run on the same items, scored against a fixed answer key, and checked with a statistical test. Each finding below links to its full evidence.</p>
    <div class="facts">
      <div class="fact"><div class="v num">${nTools}</div><div class="l">parsing tools compared</div></div>
      <div class="fact"><div class="v num">${nSetups}</div><div class="l">search setups compared</div></div>
      <div class="fact"><div class="v num">276</div><div class="l">invoices with answer keys</div></div>
      <div class="fact"><div class="v num">999</div><div class="l">ICAI test pages</div></div>
      <div class="fact"><div class="v num">99</div><div class="l">accounting questions</div></div>
    </div>
  </header>

  <section class="sec" aria-labelledby="h-pipe"><div><span class="eb">The research pipeline</span><h2 id="h-pipe">Six steps from invoice to financial statements</h2>
    <p class="lead">The steps run in this order in the finished system. Each one is evaluated separately, so a weak step can be found and replaced.</p></div>
    <div class="pipe">
      ${stepCard("S1","Read the invoice","Turn a PDF, scan or photo into text and fields.","done", D.invoice?`<b>${esc(D.invoice.winner)}</b>${pct(D.invoice.metric)} of fields`:"")}
      ${stepCard("S2","Journal entries","Pick the accounts to debit and credit for every document.","done", D.s2?`<b>${esc(D.s2.winner)}</b>${pct(D.s2.metric)} entries right`:"")}
      ${stepCard("S3","ICAI rule book","Read the study material and find the rule that applies.","done", D.icai&&D.rag?`<b>${esc(D.icai.winner)}</b>${pct(D.icai.metric)} parsing<br><b>Hybrid + re-ranker</b>${pct(D.rag.metric)} found in top 5`:"")}
      ${stepCard("S4","Agent","Answer questions with tools: books, Python, charts, ICAI rules, internet; safely.", D.s4?(D.s4.complete?"done":"part"):"plan", D.s4?`<b>${esc(D.s4.winner)}</b>${pct(D.s4.metric)} questions right`:"")}
      ${stepCard("S5","Statements","Build the trial balance, P&amp;L and Balance Sheet.","plan","")}
      ${stepCard("S6","Verification","Check totals and rules before anything is posted.","plan","")}
    </div></section>

  <section class="sec" aria-labelledby="h-find"><div><span class="eb">Findings</span><h2 id="h-find">What each benchmark found</h2>
    <p class="lead">One card per benchmark: the question, the winner, how close the others came, and whether the lead holds up under a statistical test.</p></div>
    <div class="finds">${P.map(finding).join("")}</div></section>

  <section class="sec" aria-labelledby="h-meth"><div><span class="eb">Method</span><h2 id="h-meth">How every step is evaluated</h2>
    <p class="lead">The same five stages, in this order, for every benchmark. Each dashboard shows all five with worked examples.</p></div>
    <ol class="method">
      <li><b>Fix the answer key</b><span>Before any tool runs: the true invoice fields, the exact ICAI page text, or the ICAI passage that answers each question.</span></li>
      <li><b>Run every tool alone</b><span>One tool at a time on this laptop, same inputs, timed. Finished work is saved and never redone.</span></li>
      <li><b>Score every item</b><span>Each output is compared with the answer key using the metrics below. Nothing is judged by eye.</span></li>
      <li><b>Test the ranking</b><span>McNemar or Wilcoxon checks that the winner's lead is bigger than luck. Ties are reported as ties.</span></li>
      <li><b>Show the evidence</b><span>Worked examples, the test's working and every item's raw score, with CSV downloads.</span></li>
    </ol></section>

  <section class="sec" aria-labelledby="h-met"><div><span class="eb">Metrics</span><h2 id="h-met">Every metric, in plain words</h2>
    <p class="lead">Primary metrics decide the winner. Tests decide whether the win is real. Higher is better for every score.</p></div>
    <div class="tw"><table><thead><tr><th>Step</th><th>Metric</th><th>Role</th><th>What it tells you</th><th>How it is calculated</th></tr></thead>
    <tbody>${METRICS.map(m=>`<tr><td><span class="stepchip">${m[0]}</span></td><td class="m">${m[1]}</td><td class="role">${m[2]}</td><td>${m[3]}</td><td class="f">${m[4]}</td></tr>`).join("")}</tbody></table></div></section>

  <footer class="foot">Built from the saved results on ${esc(D.generated)}. Each benchmark has one script that runs everything and rebuilds its dashboard: <code>scripts/invoice_parsing.py</code> · <code>scripts/icai_parsing.py</code> · <code>scripts/icai_retrieval.py</code>. This page: <code>scripts/build_hub.py</code>.</footer>
  </div>`;
}
/* Menu: closed at start; opens while the mouse (or keyboard focus) is on it, closes shortly after it leaves. */
(function(){
  const side = document.querySelector(".side");
  let timer = null;
  const open = () => { clearTimeout(timer); side.classList.add("open"); };
  const close = () => { clearTimeout(timer); timer = setTimeout(()=>side.classList.remove("open"), 140); };
  side.addEventListener("mouseenter", open);
  side.addEventListener("mouseleave", close);
  side.addEventListener("focusin", open);
  side.addEventListener("focusout", e => { if(!side.contains(e.relatedTarget)) close(); });
})();
addEventListener("hashchange", show);
show();
</script>
</body>
</html>
"""


def main():
    ap = argparse.ArgumentParser(description="Build the one front page for all evaluation dashboards.")
    ap.add_argument("--no-open", action="store_true", help="do not open the browser")
    build(open_it=not ap.parse_args().no_open)


if __name__ == "__main__":
    main()
