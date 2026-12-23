"""
s2_kaggle.py - run the slow S2 AI runs on a free Kaggle GPU instead of the laptop CPU.

The questions are built HERE, exactly as classification.py builds them (same system prompt, same 5 past examples,
same 3 ICAI passages), so Kaggle only answers them. Same models (same Ollama version and model files), same settings
(temperature 0, seed 42, 8192 context, JSON). 50 zero-shot questions per model are asked again as a hardware check:
their answers are compared with the laptop's answers.

    .venv-rag/Scripts/python scripts/s2_kaggle.py --export   # build the questions file
    .venv-rag/Scripts/python scripts/s2_kaggle.py --push     # upload (private) and start the GPU notebook
    .venv-rag/Scripts/python scripts/s2_kaggle.py --status   # is it still running?
    .venv-rag/Scripts/python scripts/s2_kaggle.py --fetch    # download answers, hardware check, save the runs

Needs the Kaggle token in C:/Users/<you>/.kaggle/access_token (never in this file).
"""

import argparse
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import classification as c  # noqa: E402

PROJECT = Path(__file__).resolve().parents[1]
KAGGLE = str(PROJECT / ".venv" / "Scripts" / "kaggle.exe")
USER = "harikkarnati"
DATASET, KERNEL = f"{USER}/s2-journal-prompts", f"{USER}/s2-journal-entry-gpu"
WORK = PROJECT / "data" / "kaggle_s2"
DS_DIR, NB_DIR, OUT_DIR = WORK / "dataset", WORK / "notebook", WORK / "output"
OLLAMA_VERSION = "0.40.21"                              # same as the laptop
CHECK_N = 50                                            # zero-shot questions asked again per model (hardware check)


def user_message(r, ex, rules):
    """Exactly the user message of classification.method_llm."""
    user = ""
    if rules.get(r["id"]):
        user += "Relevant passages from the ICAI study material:\n" + "\n---\n".join(rules[r["id"]]) + "\n\n"
    if ex.get(r["id"]):
        user += "Similar entries from last year's books and the decision taken:\n" + "\n\n".join(
            f"{h['text']}\nDecision: {json.dumps(c.label_of(h))}" for h in ex[r["id"]]) + "\n\n"
    return user + f"Document:\n{r['text']}\n\nDecision (JSON only):"


def export():
    top2 = json.loads((c.RES / "selection.json").read_text(encoding="utf-8"))["top2"]
    recs = c.load_eval()
    cur = [r for r in recs if r["split"] in ("test", "hard")]          # exam + hard, as in classification.py
    ex = c.neighbours(cur, c.load("history.jsonl"))
    rules = c.rule_passages(cur)
    DS_DIR.mkdir(parents=True, exist_ok=True)
    rows = []
    for m in top2:
        for r in [x for x in recs if x["split"] == "test"][:CHECK_N]:
            rows.append({"run": f"llm_zero__{c.slug(m)}", "model": m, "id": r["id"], "user": user_message(r, {}, {})})
        for v in ("fewshot", "rules"):
            for r in cur:
                rows.append({"run": f"llm_{v}__{c.slug(m)}", "model": m, "id": r["id"],
                             "user": user_message(r, ex, rules if v == "rules" else {})})
    with open(DS_DIR / "prompts.jsonl", "w", encoding="utf-8") as fh:
        for x in rows:
            fh.write(json.dumps(x, ensure_ascii=False) + "\n")
    (DS_DIR / "system.txt").write_text(c.system_prompt(), encoding="utf-8")
    (DS_DIR / "dataset-metadata.json").write_text(json.dumps(
        {"title": "s2-journal-prompts", "id": DATASET, "licenses": [{"name": "other"}]}), encoding="utf-8")
    print(f"exported {len(rows)} questions for {top2} -> {DS_DIR}")


NOTEBOOK = r'''
import glob, json, os, subprocess, time, urllib.request
MODELS = __MODELS__
sh = lambda cmd: subprocess.run(cmd, shell=True)
sh("apt-get -qq update && apt-get -qq install -y zstd pciutils lshw > /dev/null")
sh("curl -fsSL https://ollama.com/install.sh | OLLAMA_VERSION=__VER__ sh")
sh("ollama --version")
srv = subprocess.Popen(["ollama", "serve"], stdout=open("/kaggle/working/ollama_serve.log", "w"), stderr=subprocess.STDOUT)
for _ in range(60):
    try:
        urllib.request.urlopen("http://127.0.0.1:11434/api/version", timeout=2); break
    except Exception:
        time.sleep(2)
for m in MODELS:
    sh(f"ollama pull {m} > /dev/null 2>&1")
sh("ollama list | tee /kaggle/working/models.txt; nvidia-smi")
src = glob.glob("/kaggle/input/**/prompts.jsonl", recursive=True)[0]
system = open(os.path.join(os.path.dirname(src), "system.txt"), encoding="utf-8").read()
rows = [json.loads(l) for l in open(src, encoding="utf-8")]
out = "/kaggle/working/answers.jsonl"
done = set()
t0 = time.time()
with open(out, "a", encoding="utf-8") as fh:
    for n, x in enumerate(rows, 1):
        body = json.dumps({"model": x["model"], "stream": False, "format": "json", "keep_alive": "30m",
                           "options": {"temperature": 0, "seed": 42, "num_ctx": 8192},
                           "messages": [{"role": "system", "content": system}, {"role": "user", "content": x["user"]}]}).encode()
        s = time.time()
        try:
            req = urllib.request.Request("http://127.0.0.1:11434/api/chat", data=body, headers={"Content-Type": "application/json"})
            raw = json.loads(urllib.request.urlopen(req, timeout=900).read())["message"]["content"]
        except Exception as e:
            raw = f"ERROR {type(e).__name__}: {e}"
        fh.write(json.dumps({"run": x["run"], "id": x["id"], "raw": raw, "seconds": round(time.time() - s, 2)}, ensure_ascii=False) + "\n")
        fh.flush()
        if n % 50 == 0 or n == len(rows):
            print(f"{n}/{len(rows)}  {(time.time() - t0) / n:.1f} s each", flush=True)
srv.terminate()
'''


def kaggle(*args, check=True):
    r = subprocess.run([KAGGLE, *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                       env={**__import__("os").environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"})
    print((r.stdout + r.stderr).strip())
    if check and r.returncode:
        sys.exit(r.returncode)
    return r


def push():
    exists = kaggle("datasets", "status", DATASET, check=False).returncode == 0
    if exists:
        print("dataset already on Kaggle (to replace it: kaggle datasets version)")
    else:
        kaggle("datasets", "create", "-p", str(DS_DIR), "-r", "zip")          # private by default
    top2 = json.loads((c.RES / "selection.json").read_text(encoding="utf-8"))["top2"]
    NB_DIR.mkdir(parents=True, exist_ok=True)
    (NB_DIR / "run.py").write_text(NOTEBOOK.replace("__MODELS__", json.dumps(top2)).replace("__VER__", OLLAMA_VERSION), encoding="utf-8")
    (NB_DIR / "kernel-metadata.json").write_text(json.dumps({
        "id": KERNEL, "title": "s2-journal-entry-gpu", "code_file": "run.py", "language": "python", "kernel_type": "script",
        "is_private": True, "enable_gpu": True, "enable_internet": True, "dataset_sources": [DATASET],
        "competition_sources": [], "kernel_sources": []}), encoding="utf-8")
    kaggle("kernels", "push", "-p", str(NB_DIR), "--accelerator", "NvidiaTeslaT4")


def fetch():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    kaggle("kernels", "output", KERNEL, "-p", str(OUT_DIR), "--force")
    names = [x["account"] for x in c.chart()]
    ans = {}
    for line in open(OUT_DIR / "answers.jsonl", encoding="utf-8"):
        x = json.loads(line)
        ans.setdefault(x["run"], {})[x["id"]] = {"id": x["id"], "raw": x["raw"][:500], "seconds": x["seconds"], **c.parse_answer(x["raw"], names)}
    print((OUT_DIR / "models.txt").read_text(encoding="utf-8") if (OUT_DIR / "models.txt").exists() else "")
    # hardware check: same question on laptop CPU and Kaggle GPU -> same decision?
    dec = lambda x: (x["account"], x["itc"], x["cash"])
    report = {}
    for run, got in ans.items():
        lap = {}
        for f in (c.RES / "runs" / f"{run}.json", ):
            if f.exists():
                lap = {i: {**p} for i, p in json.loads(f.read_text(encoding="utf-8"))["preds"].items()}
        p = c.RES / "runs" / f"{run}.partial.jsonl"
        if not lap and p.exists():
            for line in open(p, encoding="utf-8"):
                try:
                    x = json.loads(line); lap[x["id"]] = x
                except Exception:
                    pass
        both = [i for i in got if i in lap]
        if both:
            same = sum(dec(got[i]) == dec(lap[i]) for i in both)
            report[run] = {"compared": len(both), "same_decision": same, "share": same / len(both)}
            print(f"hardware check {run}: {same}/{len(both)} same decision ({same / len(both):.1%})")
    (c.RES / "kaggle_hardware_check.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    return ans


def save(ans):
    """Save the 4 GPU runs as normal benchmark runs (laptop partial answers are kept as *.laptop.jsonl)."""
    for run, got in ans.items():
        if run.startswith("llm_zero__"):
            continue                                                       # only a hardware check
        variant, s = run[4:].split("__")
        model = next(m for m in c.LLM_MODELS if c.slug(m) == s)
        p = c.RES / "runs" / f"{run}.partial.jsonl"
        if p.exists():
            p.replace(p.with_name(f"{run}.laptop.jsonl"))
        with open(p, "w", encoding="utf-8") as fh:
            for x in got.values():
                fh.write(json.dumps(x, ensure_ascii=False) + "\n")
        preds = {i: {"account": x["account"], "itc": x["itc"], "cash": x["cash"]} for i, x in got.items()}
        secs = sum(x["seconds"] for x in got.values())
        c.save_run(run, preds, secs, {"family": "AI model (Kaggle GPU)", "name": f"{c.LLM_MODELS[model]} · {c.VARIANTS[variant]}",
                                      "model": model, "variant": variant,
                                      "learns_from": {"fewshot": "5 similar past entries", "rules": "5 similar past entries + ICAI rule book"}[variant],
                                      "invalid_answers": sum(not x["valid"] for x in got.values()), "sec_per_doc": secs / max(1, len(got)),
                                      "covers": "exam+hard", "hardware": "Kaggle NVIDIA T4 GPU"})


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--export", action="store_true")
    ap.add_argument("--push", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--fetch", action="store_true", help="download and run the hardware check only")
    ap.add_argument("--save", action="store_true", help="also save the GPU runs into the benchmark (stop the laptop run first)")
    a = ap.parse_args()
    if a.export:
        export()
    if a.push:
        push()
    if a.status:
        kaggle("kernels", "status", KERNEL)
    if a.fetch or a.save:
        ans = fetch()
        if a.save:
            save(ans)
