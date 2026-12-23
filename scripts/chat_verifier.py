"""
chat_verifier.py - the Finance Assistant's fact-checker (build-order step 5 of reports/multi_agent_design.html).

After the chat AI answers, before the user sees it:
  1. Code takes every number and date out of the answer and looks for it in what the tools returned (share prices, SQL results,
     web pages, Python output), in the question and in the conversation. It understands Rs/commas, lakh/crore/million and rounding.
     It also checks that a weekday matches its date ("Friday 11 Dec 2026") - the 12 Dec mistake was Monday's figures called Friday's.
  2. Only numbers code could not find go to a second AI from ANOTHER company (OpenAI GPT-OSS on Groq; the chat uses Google Gemini):
     supported / calculated correctly / general knowledge / wrong / not in the sources.
  3. The chat shows a fact-check line under the answer: what was checked, and any warning. Nothing is hidden from the user.

    python scripts/chat_verifier.py --eval      # test: real chat answers, and the same answers with one number/weekday changed
"""
import json
import random
import re
import sys
import time
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import agent as A        # noqa: E402

A.CHAINS["verifier"] = [("groq", "openai/gpt-oss-20b"), ("groq", "qwen/qwen3.8-27b"), ("gemini", "gemini-3.5-flash-lite")]
A.BRAINS["verifier"] = ("groq", "openai/gpt-oss-20b")
A.FAST["verifier"] = 25                     # the user is waiting: fail fast, never sleep
OUT = A.RES / "verifier"
MONTHS = {m: i + 1 for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}
DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
UNIT = {"lakh": 1e5, "lakhs": 1e5, "lac": 1e5, "crore": 1e7, "crores": 1e7, "cr": 1e7, "million": 1e6, "mn": 1e6, "billion": 1e9, "bn": 1e9,
        "thousand": 1e3, "k": 1e3}
NUM = re.compile(r"(?<![\w.])(-?\d[\d,]*(?:\.\d+)?)(\s?%)?(?:\s?(lakhs?|lac|crores?|cr|million|mn|billion|bn|thousand|k)\b)?", re.I)
DATE = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?,?\s+(\d{4})\b|"
                  r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{1,2}),?\s+(\d{4})\b|\b(\d{4})-(\d{2})-(\d{2})\b", re.I)


def numbers(text):
    """[(value, decimals, is_percent, original text, position)] for numbers that matter (not years, list numbers or tiny counts)."""
    out = []
    t = re.sub(r"\$\$.*?\$\$|\\\[.*?\\\]|\\\(.*?\\\)", " ", text or "", flags=re.S)            # skip formulas
    t = re.sub(r"\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?,?\s+\d{4}\b", " ", t, flags=re.I)
    for m in NUM.finditer(t):
        s, pct, unit = m.group(1), bool(m.group(2)), (m.group(3) or "").lower()
        try:
            v = float(s.replace(",", ""))
        except ValueError:
            continue
        dec = len(s.split(".")[1]) if "." in s else 0
        if not dec and not pct and not unit and (abs(v) < 100 or (1900 <= v <= 2100 and "," not in s)):
            continue                                       # counts, list numbers, years
        out.append((v * UNIT.get(unit, 1), dec, pct, m.group(0).strip(), m.start(), unit))
    return out


def dates(text):
    out = []
    for m in DATE.finditer(text or ""):
        g = m.groups()
        try:
            if g[0]:
                d = date(int(g[2]), MONTHS[g[1][:3].lower()], int(g[0]))
            elif g[3]:
                d = date(int(g[5]), MONTHS[g[3][:3].lower()], int(g[4]))
            else:
                d = date(int(g[6]), int(g[7]), int(g[8]))
            out.append((d, m.start(), m.end()))
        except ValueError:
            pass
    return out


def weekday_errors(answer):
    """'Friday, 11 Dec 2026' / '11 Dec 2026 (Friday)': the weekday must be the date's real weekday (code is certain)."""
    errs = []
    low = (answer or "").lower()
    for d, s, e in dates(answer):
        near = low[max(0, s - 14):s] + " " + low[e:e + 14]
        for wd in DAYS:
            if re.search(rf"\b{wd}\b", near) and DAYS[d.weekday()] != wd:
                errs.append(f"{d:%d %b %Y} was a {DAYS[d.weekday()].title()}, not a {wd.title()}")
    return errs


def supported(n, evidence_nums):
    v, dec, pct, _, _, unit = n
    tol = max(0.5 * 10 ** -dec * UNIT.get(unit, 1), abs(v) * 1e-9)
    if unit:                                               # "33.91 lakh" is a rounded figure
        tol = max(tol, abs(v) * 0.006)
    return any(abs(v - e) <= tol + 1e-9 or abs(abs(v) - abs(e)) <= tol + 1e-9 for e in evidence_nums)


def evidence_of(question, trace, history=None):
    parts = [question or ""] + [str(t.get("result", "")) for t in trace if t.get("tool") not in ("safety_check", "output_guard")]
    for h in history or []:
        parts += [h.get("q", ""), h.get("a", "")]
    return "\n".join(parts)


def code_check(question, answer, trace, history=None):
    ev = evidence_of(question, trace, history)
    ev_nums = [n[0] for n in numbers(ev)] + [float(x.replace(",", "")) for x in re.findall(r"-?\d[\d,]*\.?\d*", ev) if re.search(r"\d", x)]
    ans = numbers(answer)
    unsup = [n for n in ans if not supported(n, ev_nums)]
    ev_dates = {d for d, _, _ in dates(ev)}
    bad_dates = [d for d, _, _ in dates(answer) if d not in ev_dates and ev_dates]
    return {"numbers": len(ans), "matched": len(ans) - len(unsup), "unsupported": unsup, "weekday_errors": weekday_errors(answer),
            "dates_not_in_sources": sorted({f"{d:%d %b %Y}" for d in bad_dates}), "evidence": ev}


def ai_check(question, answer, cc):
    claims = [{"claim": n[3], "context": answer[max(0, n[4] - 70):n[4] + 50].replace("\n", " ")} for n in cc["unsupported"][:12]]
    claims += [{"claim": d, "context": "date mentioned in the answer"} for d in cc["dates_not_in_sources"][:4]]
    system = ("You are a strict fact-checker for a finance assistant. For each claim from the ANSWER, check it against the SOURCES (tool results). "
              "Verdicts: supported (the sources show it), calculated (correctly calculated from numbers in the sources - check the arithmetic), "
              "general_knowledge (a standard constant or well-known fact, e.g. e = 2.71828, not from the sources), wrong (the sources show a "
              "different value, or the calculation is wrong), unsupported (not in the sources and not a safe general fact). "
              'Answer ONLY with a JSON array: [{"claim": "...", "verdict": "...", "correct": "<right value if wrong, else empty>", "why": "<short>"}]')
    user = (f"QUESTION: {question}\n\nANSWER:\n{answer[:3500]}\n\nSOURCES (tool results):\n{cc['evidence'][:9000]}\n\nCLAIMS TO CHECK:\n"
            + json.dumps(claims, ensure_ascii=False))
    t0 = time.perf_counter()
    from compliance_audit import parse_list
    try:
        msg, usage = A.call_brain("verifier", [{"role": "system", "content": system}, {"role": "user", "content": user}], tools=False)
        data = parse_list(re.sub(r"<think>.*?</think>", "", A.clean(msg.get("content")), flags=re.S))
        err = ""
    except Exception as e:
        data, err = [], f"{type(e).__name__}: {str(e)[:150]}"
    return {"verdicts": [d for d in data if isinstance(d, dict)], "error": err, "seconds": round(time.perf_counter() - t0, 1),
            "provider": A.LAST_PROVIDER.get("verifier", "")}


def verify(question, answer, trace, history=None, use_ai=True):
    """Returns {"status": ok|warning|no_sources, "line": text for the chat, "notes": [...], ...}."""
    tools = [t for t in trace if t.get("tool") not in ("safety_check", "output_guard", "memory_search")]
    cc = code_check(question, answer, trace, history)
    notes = [f"⚠ {e}" for e in cc["weekday_errors"]]
    ai = None
    if not tools:
        return {"status": "warning" if notes else "no_sources", "notes": notes, "checked": 0, "matched": 0,
                "line": " ".join(notes) or "No tool was used for this answer: it is from the assistant's own knowledge."}
    if use_ai and (cc["unsupported"] or cc["dates_not_in_sources"]):
        ai = ai_check(question, answer, cc)
        for v in ai["verdicts"]:
            if v.get("verdict") == "wrong":
                notes.append(f"⚠ {v.get('claim')}: the sources show {v.get('correct') or 'a different value'} ({v.get('why', '')})")
            elif v.get("verdict") == "unsupported":
                notes.append(f"• {v.get('claim')}: not found in the sources used")
    ok_ai = sum(1 for v in (ai or {}).get("verdicts", []) if v.get("verdict") in ("supported", "calculated", "general_knowledge"))
    status = "warning" if any(n.startswith("⚠") for n in notes) else "ok"
    line = (f"✓ Fact check: {cc['matched']} of {cc['numbers']} numbers found in the sources" + (f", {ok_ai} more confirmed as calculations or "
            "standard facts" if ok_ai else "") + ("." if not notes else ". " + " ".join(notes)))
    if status == "warning":
        line = "Fact check found a problem: " + " ".join(notes)
    return {"status": status, "line": line, "notes": notes, "checked": cc["numbers"], "matched": cc["matched"],
            "unsupported": [n[3] for n in cc["unsupported"]], "weekday_errors": cc["weekday_errors"], "ai": ai}


# ------------------------------------------------------------------------------------------------ evaluation
def mutate_number(answer, ev_nums, rng):
    """Change one number that the sources support (as a wrong-copy mistake would): +7% to +13%, same format."""
    cands = [n for n in numbers(answer) if supported(n, ev_nums) and not n[2] and abs(n[0]) >= 100]
    if not cands:
        return None
    v, dec, pct, txt, pos, unit = rng.choice(cands)
    raw = re.match(r"-?\d[\d,]*(?:\.\d+)?", txt.lstrip("₹Rs. ")) or re.search(r"-?\d[\d,]*(?:\.\d+)?", txt)
    s = raw.group(0)
    newv = float(s.replace(",", "")) * rng.choice([1.07, 1.09, 1.11, 1.13, 0.88, 0.91])
    news = f"{newv:,.{dec}f}" if "," in s else f"{newv:.{dec}f}"
    i = answer.find(s, pos)
    return answer[:i] + news + answer[i + len(s):], f"{s} -> {news}"


def mutate_weekday(answer):
    for d, s, e in dates(answer):
        wrong = DAYS[(d.weekday() + 1) % 7].title()
        return answer[:e] + f" ({wrong})" + answer[e:], f"{d:%d %b %Y} called {wrong}"
    return None


def evaluate():
    rng = random.Random(7)
    runs = sorted(Path(A.SANDBOX).glob("chat-*/result.json"))
    recs = [json.loads(p.read_text(encoding="utf-8")) for p in runs]
    recs = [r for r in recs if [t for t in r["trace"] if t["tool"] not in ("safety_check", "output_guard", "memory_search")]]
    rng.shuffle(recs)
    cases = []
    for r in recs:
        ev = evidence_of(r["question"], r["trace"])
        ev_nums = [n[0] for n in numbers(ev)] + [float(x.replace(",", "")) for x in re.findall(r"-?\d[\d,]*\.?\d*", ev) if re.search(r"\d", x)]
        cases.append({"id": r["id"], "kind": "original", "q": r["question"], "a": r["answer"], "trace": r["trace"], "planted": None})
        m = mutate_number(r["answer"], ev_nums, rng)
        if m:
            cases.append({"id": r["id"], "kind": "wrong number", "q": r["question"], "a": m[0], "trace": r["trace"], "planted": m[1]})
        w = mutate_weekday(r["answer"])
        if w:
            cases.append({"id": r["id"], "kind": "wrong weekday", "q": r["question"], "a": w[0], "trace": r["trace"], "planted": w[1]})
    limit = int(sys.argv[sys.argv.index("--limit") + 1]) if "--limit" in sys.argv else 40
    pick = [c for c in cases if c["kind"] == "original"][:limit]
    ids = {c["id"] for c in pick}
    pick += [c for c in cases if c["kind"] != "original" and c["id"] in ids]
    res = []
    for i, c in enumerate(pick, 1):
        code = verify(c["q"], c["a"], c["trace"], use_ai=False)
        full = verify(c["q"], c["a"], c["trace"], use_ai=True) if (code["unsupported"] or code["weekday_errors"]) else code
        planted_num = c["planted"].split(" -> ")[1] if c["kind"] == "wrong number" else None
        caught = lambda v: (v["status"] == "warning") or bool(planted_num and planted_num in " ".join(v["notes"]))
        res.append({"id": c["id"], "kind": c["kind"], "planted": c["planted"], "code_flag": caught(code) or bool(planted_num and planted_num in code["unsupported"]),
                    "code_unsupported": code["unsupported"], "full_flag": caught(full), "notes": full["notes"],
                    "ai_error": (full.get("ai") or {}).get("error", "")})
        print(f"  {i}/{len(pick)} {c['kind']:<14} code:{'FLAG' if res[-1]['code_flag'] else 'ok  '}  team:{'FLAG' if res[-1]['full_flag'] else 'ok  '}  {c['planted'] or ''}", flush=True)

    def rate(kind, key):
        xs = [r for r in res if r["kind"] == kind]
        return f"{sum(r[key] for r in xs)}/{len(xs)}"
    summ = {"answers": len([r for r in res if r["kind"] == "original"]),
            "no_checker": {"wrong number caught": f"0/{len([r for r in res if r['kind'] == 'wrong number'])}",
                           "wrong weekday caught": f"0/{len([r for r in res if r['kind'] == 'wrong weekday'])}", "false alarms on real answers": "0"},
            "code_only": {"wrong number flagged as not found": rate("wrong number", "code_flag"), "wrong weekday caught": rate("wrong weekday", "code_flag"),
                          "real answers flagged": rate("original", "code_flag")},
            "code_plus_ai": {"wrong number caught": rate("wrong number", "full_flag"), "wrong weekday caught": rate("wrong weekday", "full_flag"),
                             "false alarms on real answers": rate("original", "full_flag")}}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "eval.json").write_text(json.dumps({"summary": summ, "cases": res}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(summ, indent=1))


if __name__ == "__main__":
    if "--eval" in sys.argv:
        evaluate()
