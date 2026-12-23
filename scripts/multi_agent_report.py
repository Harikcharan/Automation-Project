"""
multi_agent_report.py - one page with the results of every multi-agent team against one AI working alone (build-order step 6).

    .venv-rag/Scripts/python scripts/multi_agent_report.py      -> reports/multi_agent_results.html

Reads: results/reco/results.json (reconciliation), results/accountant_agents/results_hard.json (journal entries),
results/compliance_audit/results.json (compliance + audit), results/agent/verifier/eval.json (chat fact-checker),
results/accountant_agents/results_test.json (accountant team on the untouched exam set, if run).
A team that has not been run yet is shown as "not run yet".
"""
import html
import json
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
RES = PROJECT / "results"
OUT = PROJECT / "reports" / "multi_agent_results.html"
e = lambda x: html.escape(str(x))


def load(p):
    f = RES / p
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None


def pct(a, b):
    return f"{a}/{b} <span class=mut>({a / b * 100:.0f}%)</span>" if b else "-"


def team_rows():
    rows = []
    r = load("reco/results.json")
    if r:
        m, s = r["systems"]["multi"]["summary"], r["systems"]["single"]["summary"]
        rows.append({"team": "Reconciliation", "what": "Party ledger vs statement, purchase register vs GSTR-2B, cash book vs bank (27 planted problems)",
                     "unit": "problems", "n": m["planted"], "m_right": m["fully_correct"], "s_right": s["fully_correct"], "m_silent": m["silent_errors"],
                     "s_silent": s["silent_errors"], "m_human": m["flagged_for_human"], "s_human": s["flagged_for_human"], "m_fa": m["false_alarms"],
                     "s_fa": s["false_alarms"], "m_calls": m["ai_calls"], "s_calls": s["ai_calls"], "link": "reco_agents.html"})
    a = load("accountant_agents/results_hard.json")
    if a:
        m, s = a["systems"]["multi"]["summary"], a["systems"]["single"]["summary"]
        rows.append({"team": "Accountant (journal entries)", "what": f"S2 hard set: {m['documents']} tricky invoices, bank lines and vouchers",
                     "unit": "documents", "n": m["documents"], "m_right": m["entry_right"], "s_right": s["entry_right"], "m_silent": m["silent_errors"],
                     "s_silent": s["silent_errors"], "m_human": m["to_human"], "s_human": s["to_human"], "m_fa": None, "s_fa": None,
                     "m_calls": m["ai_calls"], "s_calls": s["ai_calls"], "link": None,
                     "voters": {k[6:]: v["summary"]["entry_right"] for k, v in a["systems"].items() if k.startswith("voter_")}})
    a2 = load("accountant_agents/results_test.json")          # untouched exam set: the fixes were made on the hard set
    if a2:
        m, s = a2["systems"]["multi"]["summary"], a2["systems"]["single"]["summary"]
        rows.append({"team": "Accountant - untouched exam set", "what": f"S2 exam set: {m['documents']} transactions never used to tune the agents",
                     "unit": "documents", "n": m["documents"], "m_right": m["entry_right"], "s_right": s["entry_right"], "m_silent": m["silent_errors"],
                     "s_silent": s["silent_errors"], "m_human": m["to_human"], "s_human": s["to_human"], "m_fa": None, "s_fa": None,
                     "m_calls": m["ai_calls"], "s_calls": s["ai_calls"], "link": None})
    c = load("compliance_audit/results.json")
    if c:
        m, s = c["systems"]["multi"]["summary"], c["systems"]["single"]["summary"]
        rows.append({"team": "Compliance + auditor", "what": f"Tax-law dates and red flags: {m['problems_planted']} problems + {m['traps']} legal look-alikes (traps)",
                     "unit": "problems", "n": m["problems_planted"], "m_right": m["right"], "s_right": s["right"], "m_silent": m["silent_errors"],
                     "s_silent": s["silent_errors"], "m_human": m["to_human"], "s_human": s["to_human"], "m_fa": m["false_alarms"], "s_fa": s["false_alarms"],
                     "m_calls": m["ai_calls"], "s_calls": s["ai_calls"], "link": None, "traps": (m["traps_cleared"], s["traps_cleared"], m["traps"])})
    return rows


def main():
    rows = team_rows()
    kpi = ""
    for t in rows:
        fa = lambda v: "-" if v is None else v
        kpi += (f"<tr><td><b>{e(t['team'])}</b><div class=mut>{e(t['what'])}</div></td>"
                f"<td class=n>{pct(t['s_right'], t['n'])}</td><td class=n><b>{pct(t['m_right'], t['n'])}</b></td>"
                f"<td class=n>{t['s_silent']}</td><td class=n><b>{t['m_silent']}</b></td><td class=n>{t['m_human']}</td>"
                f"<td class=n>{fa(t['s_fa'])}</td><td class=n>{fa(t['m_fa'])}</td><td class=n>{t['s_calls']} / {t['m_calls']}</td></tr>")
    extra = ""
    for t in rows:
        if t.get("voters"):
            extra += ("<h3>Accountant: does voting help?</h3><p>Each voter alone (with the code facts) vs the team:</p><ul>"
                      + "".join(f"<li>{e(k)} alone: {pct(v, t['n'])}</li>" for k, v in t["voters"].items())
                      + f"<li><b>team (vote + rules + reviewer): {pct(t['m_right'], t['n'])}</b>, with {t['m_human']} sent to a person</li></ul>")
        if t.get("traps"):
            extra += (f"<h3>Compliance: legal items that look like problems</h3><p>Traps cleared correctly: team {t['traps'][0]}/{t['traps'][2]}, "
                      f"single AI {t['traps'][1]}/{t['traps'][2]}. The single AI also grouped legal items with real problems in one finding "
                      "(for example the in-time ITC claim with the late one), so its false alarms are, if anything, under-counted.</p>")
    v = load("agent/verifier/eval.json")
    ver = "<p class=mut>Not run yet.</p>"
    if v:
        s = v["summary"]
        ver = (f"<p>{s['answers']} real chat answers, then the same answers with one number changed (a copying mistake) or a wrong weekday.</p>"
               f"<table class=st><tr><th></th><th>No fact-checker</th><th>Code only</th><th>Code + second AI</th></tr>"
               f"<tr><td>Wrong number caught</td><td class=n>{s['no_checker']['wrong number caught']}</td><td class=n>{s['code_only']['wrong number flagged as not found']}</td>"
               f"<td class=n><b>{s['code_plus_ai']['wrong number caught']}</b></td></tr>"
               f"<tr><td>Wrong weekday caught</td><td class=n>{s['no_checker']['wrong weekday caught']}</td><td class=n>{s['code_only']['wrong weekday caught']}</td>"
               f"<td class=n><b>{s['code_plus_ai']['wrong weekday caught']}</b></td></tr>"
               f"<tr><td>Real answers wrongly flagged</td><td class=n>0</td><td class=n>{s['code_only']['real answers flagged']}</td>"
               f"<td class=n>{s['code_plus_ai']['false alarms on real answers']}</td></tr></table>")
    page = f"""<!doctype html><html lang=en><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>Multi-Agent Results</title><style>
:root{{--bg:#fbfaf7;--fg:#1d232b;--mut:#66707d;--line:#dfdbd2;--card:#fff;--acc:#1f5f8b}}
@media (prefers-color-scheme:dark){{:root{{--bg:#16191d;--fg:#e6e8eb;--mut:#9aa3ad;--line:#2e343b;--card:#1d2126;--acc:#7fb6dc}}}}
body{{background:var(--bg);color:var(--fg);font:14.5px/1.55 "Segoe UI",system-ui,sans-serif;margin:0;padding:26px max(16px,env(safe-area-inset-right,0px)) 40px max(16px,env(safe-area-inset-left,0px))}}
main{{max-width:1150px;margin:auto}}h1{{margin:0 0 4px}}h2{{margin-top:30px;border-bottom:2px solid var(--line);padding-bottom:4px}}
.wrap{{overflow-x:auto}}table{{border-collapse:collapse;width:100%;background:var(--card);font-size:13.5px;margin:6px 0}}
th,td{{border:1px solid var(--line);padding:7px 9px;vertical-align:top;text-align:left}}th{{background:color-mix(in srgb,var(--line) 45%,var(--card))}}
.n{{text-align:right;white-space:nowrap}}.mut{{color:var(--mut);font-size:12.5px}}table.st{{max-width:720px}}.box{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px 16px}}
a{{color:var(--acc)}}</style></head><body><main>
<h1>Multi-Agent Results</h1>
<p class=mut>Sri Lakshmi Electricals, FY 2025-26. Every team is tested on books with problems planted on purpose, against ONE AI doing the same job alone.
Design: <a href="multi_agent_design.html">multi_agent_design.html</a>.</p>
<div class=box><b>How every team works:</b> code finds and calculates what it can know for sure and gives those facts to the AI &rarr; the AI decides what it means
&rarr; code rules check every answer &rarr; a second AI from another company reviews doubtful cases &rarr; anything still uncertain goes to a person. Nothing is posted silently.</div>
<h2>1. Team vs one AI alone</h2>
<div class=wrap><table><tr><th>Team</th><th>Right: single AI</th><th>Right: team</th><th>Silent errors: single</th><th>Silent errors: team</th>
<th>Team sent to a person</th><th>False alarms: single</th><th>False alarms: team</th><th>AI calls (single / team)</th></tr>{kpi}</table></div>
<p class=mut><b>Silent error</b> = wrong and not flagged: the costliest kind, because nobody looks at it. Items sent to a person are not counted as right.</p>
{extra}
<h2>2. Chat fact-checker</h2>{ver}
<h2>3. Limits</h2><ul>
<li>Test books are synthetic, with problems planted by us; the answer keys need an accountant's review.</li>
<li>Free AI services have daily limits: on a busy day a weaker fallback model may answer, and results vary a little from run to run.</li>
<li>Judgement items (traders under s.43B(h), unusual journals, capital vs revenue) are meant to go to a person.</li></ul>
<p class=mut>Details: <a href="reco_agents.html">reconciliation report</a>. Built by scripts/multi_agent_report.py.</p>
</main></body></html>"""
    OUT.write_text(page, encoding="utf-8")
    print(f"-> {OUT}")


if __name__ == "__main__":
    main()
