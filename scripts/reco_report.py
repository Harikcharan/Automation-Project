"""
reco_report.py - the reconciliation agents' report: multi-agent vs single agent, every planted problem, the reconciliation
statements (party, BRS, GST ITC), the correcting entries waiting for approval and the human review queue.

    .venv-rag/Scripts/python scripts/reco_report.py      -> reports/reco_agents.html + results/reco/reconciliation.xlsx
"""
import csv
import html
import json
from collections import defaultdict
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
DATA = PROJECT / "data" / "synthetic" / "sri_lakshmi_electricals" / "reco"
RES = PROJECT / "results" / "reco"
OUT = PROJECT / "reports" / "reco_agents.html"
e = lambda x: html.escape(str(x))
inr = lambda v: ("-" if v < 0 else "") + _ind(abs(v))


def _ind(v):
    s = f"{v:,.2f}"
    whole, dec = s.split(".")
    w = whole.replace(",", "")
    if len(w) > 3:
        head, tail = w[:-3], w[-3:]
        head = ",".join([head[max(0, i - 2):i] for i in range(len(head), 0, -2)][::-1])
        w = head + "," + tail
    return w + "." + dec


def ent_html(ent):
    if not ent:
        return "<span class=mut>no entry</span>"
    rows = "".join(f"<tr><td>{e(a)}{' Dr' if float(d or 0) else ''}</td><td class=n>{inr(float(d)) if float(d or 0) else ''}</td>"
                   f"<td class=n>{inr(float(c)) if float(c or 0) else ''}</td></tr>" for a, d, c in ent)
    return f"<table class=ent>{rows}</table>"


def main():
    R = json.loads((RES / "results.json").read_text(encoding="utf-8"))
    key = {k["id"]: k for k in json.load(open(DATA / "answer_key.json", encoding="utf-8"))}
    S = R["systems"]
    sysnames = [s for s in ("multi", "single") if s in S]
    label = {"multi": "Multi-agent (code matcher + explainer + validator + reviewer)", "single": "Single agent (one AI does everything)"}

    # ---------- KPI comparison ----------
    rows = [("Planted problems", "planted"), ("Found (detected)", "detected"), ("Reason right", "reason_ok"), ("Correcting entry right", "entry_ok"),
            ("Fully right (found + reason + entry)", "fully_correct"), ("Sent to human review", "flagged_for_human"),
            ("<b>Silent errors</b> (wrong and not flagged)", "silent_errors"), ("False alarms", "false_alarms"), ("AI calls", "ai_calls"),
            ("AI time (seconds)", "ai_seconds")]
    kpi = "<tr><th>Measure</th>" + "".join(f"<th>{e(label[s])}</th>" for s in sysnames) + "</tr>"
    for lab, k in rows:
        cells = ""
        for s in sysnames:
            v = S[s]["summary"][k]
            pct = f" <span class=mut>({v / S[s]['summary']['planted'] * 100:.0f}%)</span>" if k in ("detected", "reason_ok", "entry_ok", "fully_correct") else ""
            cells += f"<td class=n>{v}{pct}</td>"
        kpi += f"<tr><td>{lab}</td>{cells}</tr>"
    prov = "".join(f"<li>{e(label[s])}: {', '.join(S[s]['summary']['providers'])}</li>" for s in sysnames)

    # ---------- per planted problem ----------
    pp = {s: {r["plant"]: r for r in S[s]["per_plant"]} for s in sysnames}
    mark = lambda r: ("<span class=ok>right</span>" if r["correct"] else "<span class=hr>to human</span>" if r["flagged_for_human"] else
                      "<span class=bad>wrong (silent)</span>" if r["detected"] else "<span class=bad>missed</span>")
    plant_rows = ""
    for pid, k in key.items():
        plant_rows += (f"<tr><td>{pid}</td><td>{e(k['reco'])}</td><td>{e(k['party'])}</td><td>{e(k['description'])}</td><td><code>{e(k['reason'])}</code></td>"
                       + "".join(f"<td>{mark(pp[s][pid])}<div class=mut>{e(', '.join(str(g['reason']) for g in pp[s][pid]['got']) or '-')}</div></td>" for s in sysnames) + "</tr>")

    # ---------- multi-agent statements ----------
    M = S.get("multi", {}).get("items", {})
    stm = ""
    if M:
        ours = defaultdict(float)
        for r in csv.DictReader(open(DATA / "our_party_ledgers.csv", encoding="utf-8")):
            ours[r["party"]] += float(r["debit"] or 0) - float(r["credit"] or 0)
        byp = defaultdict(list)
        for it in M["party"]:
            byp[it["exception"]["party"]].append(it)
        for p, its in sorted(byp.items()):
            theirs = ours[p] - sum(it["exception"]["amount"] for it in its)
            lines = "".join(f"<tr><td>{e((it['exception'].get('ours') or it['exception'].get('theirs') or {}).get('ref', ''))} "
                            f"<span class=mut>({e(it['answer'].get('reason'))}; {e(it['answer'].get('action', ''))})</span></td>"
                            f"<td class=n>{inr(-it['exception']['amount'])}</td></tr>" for it in its)
            side = "receivable from them" if ours[p] >= 0 else "payable to them"
            stm += (f"<h4>{e(p)}</h4><table class=st><tr><td>Balance as per our books ({side}, + = Dr)</td><td class=n>{inr(ours[p])}</td></tr>{lines}"
                    f"<tr class=tot><td>Balance as per their statement (in our sign)</td><td class=n>{inr(theirs)}</td></tr></table>")
        # BRS
        op = json.load(open(DATA / "opening.json", encoding="utf-8"))["bank"]
        cbk = op + sum(float(r["deposit"] or 0) - float(r["withdrawal"] or 0) for r in csv.DictReader(open(DATA / "our_cash_book.csv", encoding="utf-8")))
        stb = float(list(csv.DictReader(open(DATA / "bank_statement.csv", encoding="utf-8")))[-1]["balance"])
        brs = "".join(f"<tr><td>{e((it['exception'].get('book') or it['exception'].get('bank'))['text'])} <span class=mut>({e(it['answer'].get('reason'))})</span></td>"
                      f"<td class=n>{inr(-it['exception']['amount'])}</td></tr>" for it in M["bank"])
        chk = round(cbk - sum(it["exception"]["amount"] for it in M["bank"]) - stb, 2)
        brs = (f"<table class=st><tr><td>Balance as per cash book, 31 Mar 2026</td><td class=n>{inr(cbk)}</td></tr>{brs}"
               f"<tr class=tot><td>Balance as per bank statement</td><td class=n>{inr(stb)}</td></tr></table>"
               f"<p class=mut>Check: {'agrees to the paisa' if abs(chk) < 0.01 else 'difference ' + inr(chk)}.</p>")
        gst = "".join(f"<tr><td>{e(it['exception']['party'])}: {e((it['exception'].get('books') or {}).get('inv_no') or (it['exception'].get('2b') or {}).get('inum'))}</td>"
                      f"<td>{e(it['answer'].get('reason'))}</td><td>{e(it['answer'].get('action', ''))}</td></tr>" for it in M["gst"])
        gst = f"<table class=st><tr><th>Invoice</th><th>Reason</th><th>Action</th></tr>{gst}</table>"
        cleared = "".join(f"<li>{e(c['what'])}: books {e(c['books'])} / 2B {e(c['2b'])}</li>" for c in R.get("cleared_by_code", []))
        jes, seen = "", set()
        for reco in ("party", "gst", "bank"):
            for it in M[reco]:
                a = it["answer"]
                sig = json.dumps(sorted(map(str, a.get("entry") or [])))   # same entry found from two sides (e.g. wrong-party transfer, P1 & G2a): post once
                if a.get("entry") and it["status"] != "human_review" and sig not in seen:
                    seen.add(sig)
                    jes += f"<tr><td>{reco}</td><td>{e(it['exception'].get('party', ''))}</td><td>{e(a.get('reason'))}</td><td>{ent_html(a['entry'])}</td><td>{e(it['status'])}</td></tr>"
        queue = "".join(f"<tr><td>{reco}</td><td>{e(it['exception'].get('party', ''))}</td><td>{e(it['exception']['type'])} {inr(it['exception']['amount'])}</td>"
                        f"<td>{e('; '.join(it['problems']))}</td></tr>" for reco in ("party", "gst", "bank") for it in M[reco] if it["status"] == "human_review")
        stm = (f"<h2>4. Reconciliation statements (multi-agent)</h2><h3>Party reconciliations</h3>{stm}<h3>Bank Reconciliation Statement</h3>{brs}"
               f"<h3>GST: purchase register vs GSTR-2B</h3>{gst}<p>Cleared by code as <b>not a problem</b>:</p><ul>{cleared}</ul>"
               f"<h2>5. Correcting entries waiting for your approval</h2><p class=mut>Nothing is posted to the books until a person approves.</p>"
               f"<table><tr><th>Reco</th><th>Party</th><th>Reason</th><th>Entry</th><th>How decided</th></tr>{jes}</table>"
               f"<h2>6. Human review queue</h2>" + (f"<table><tr><th>Reco</th><th>Party</th><th>Item</th><th>Why</th></tr>{queue}</table>" if queue else "<p>Empty.</p>"))

    page = f"""<!doctype html><html lang=en><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>Reconciliation Agents</title><style>
:root{{--bg:#fbfaf7;--fg:#1d232b;--mut:#66707d;--line:#dfdbd2;--ok:#2f7d4f;--bad:#b23b2e;--hr:#a5631b;--card:#fff}}
body{{background:var(--bg);color:var(--fg);font:14.5px/1.5 "Segoe UI",system-ui,sans-serif;margin:0;padding:26px max(16px,env(safe-area-inset-right,0px)) 40px max(16px,env(safe-area-inset-left,0px))}}
main{{max-width:1150px;margin:auto}}h1{{margin:0}}h2{{margin-top:32px;border-bottom:2px solid var(--line);padding-bottom:4px}}
table{{border-collapse:collapse;width:100%;background:var(--card);font-size:13.5px;margin:6px 0}}th,td{{border:1px solid var(--line);padding:6px 8px;vertical-align:top;text-align:left}}
th{{background:#f0ede6}}.n{{text-align:right;white-space:nowrap}}.mut{{color:var(--mut);font-size:12.5px}}.ok{{color:var(--ok);font-weight:600}}
.bad{{color:var(--bad);font-weight:600}}.hr{{color:var(--hr);font-weight:600}}.tot td{{font-weight:600;background:#f6f4ef}}table.st{{max-width:760px}}
table.ent{{width:auto;font-size:12.5px;margin:0}}table.ent td{{border:none;padding:1px 6px}}h4{{margin:16px 0 2px}}.wrap{{overflow-x:auto}}
</style></head><body><main>
<h1>Reconciliation Agents</h1>
<p class=mut>Sri Lakshmi Electricals, FY 2025-26. Test data: real books + {len(key)} problems planted on purpose (scripts/reco_data.py); the agents never see the answer key.</p>
<h2>1. Multi-agent vs single agent</h2><div class=wrap><table>{kpi}</table></div>
<p class=mut>AI providers used:</p><ul class=mut>{prov}</ul>
<h2>2. What each problem was, and what each system said</h2>
<div class=wrap><table><tr><th>#</th><th>Reco</th><th>Party</th><th>Planted problem</th><th>Right reason</th>{''.join(f'<th>{e(s)}</th>' for s in sysnames)}</tr>{plant_rows}</table></div>
<h2>3. How the multi-agent team works</h2>
<ol><li><b>Matcher (code)</b> matches every line: same document number, or same amount within 10 days; finds digits-swapped pairs and duplicates; clears
format-only and small date differences.</li><li><b>Explainer (AI)</b> gives the reason, who corrects, the action and the correcting entry for each unmatched item.</li>
<li><b>Validator (code)</b>: the entry balances, uses real accounts, equals the difference; the reason is possible for that kind of item.</li>
<li><b>Reviewer (a different AI provider)</b> re-checks only doubtful items.</li><li>Still failing: <b>human review queue</b>. Nothing is posted without approval.</li></ol>
{stm}
</main></body></html>"""
    OUT.write_text(page, encoding="utf-8")
    try:
        import pandas as pd
        with pd.ExcelWriter(RES / "reconciliation.xlsx") as w:
            pd.DataFrame([dict(r, system=s) for s in sysnames for r in S[s]["per_plant"]]).drop(columns=["got"]).to_excel(w, sheet_name="per_problem", index=False)
            pd.DataFrame([S[s]["summary"] for s in sysnames]).to_excel(w, sheet_name="summary", index=False)
            if M:
                pd.DataFrame([{"reco": reco, "party": it["exception"].get("party", ""), "type": it["exception"]["type"], "amount": it["exception"]["amount"],
                               "reason": it["answer"].get("reason"), "action": it["answer"].get("action"), "entry": json.dumps(it["answer"].get("entry")),
                               "status": it["status"], "problems": "; ".join(it["problems"])} for reco in ("party", "gst", "bank") for it in M[reco]]).to_excel(w, sheet_name="multi_agent_items", index=False)
    except Exception as ex:
        print("Excel not written:", ex)
    print(f"-> {OUT}")


if __name__ == "__main__":
    main()
