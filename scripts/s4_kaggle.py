"""
s4_kaggle.py - run the S4 agent test for the local brains (GPT-OSS 20B, Qwen 2.5 7B) on a free Kaggle GPU.

The agent code, the books, the ICAI index and the test questions are uploaded as a PRIVATE Kaggle dataset; the notebook
runs Ollama on the GPU and the same agent_benchmark.py as the laptop; answers come back into results/agent/runs/.
GPT-OSS 120B is too big for Kaggle's GPUs and stays on Groq.

    .venv-rag/Scripts/python scripts/s4_kaggle.py --push                # pack, upload, start
    .venv-rag/Scripts/python scripts/s4_kaggle.py --status
    .venv-rag/Scripts/python scripts/s4_kaggle.py --fetch               # answers -> results/agent/runs/
"""

import argparse
import json
import shutil
import sys
import tarfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from s2_kaggle import kaggle, USER  # noqa: E402

PROJECT = Path(__file__).resolve().parents[1]
WORK = PROJECT / "data" / "kaggle_s4"
DS_DIR, NB_DIR, OUT_DIR = WORK / "dataset", WORK / "notebook", WORK / "output"
DATASET, KERNEL = f"{USER}/s4-agent-files", f"{USER}/s4-agent-test-gpu"
BRAINS = ["gpt-oss-20b-local"]          # Qwen 2.5 7B now runs on the laptop; GPT-OSS 120B is too big for Kaggle
OLLAMA_MODELS = ["gpt-oss:20b"]
FILES = ["scripts/agent.py", "scripts/agent_benchmark.py", "results/agent/books.db", "results/agent/icai_index/emb.npy",
         "results/agent/icai_index/chunks.jsonl", "data/agent_tests/questions.json", "data/agent_tests/questions_extra.json",
         "results/agent/memory/knowledge.jsonl"] + [f"results/agent/runs/{b}__react.jsonl" for b in BRAINS]   # answers so far: only missing ones run

NOTEBOOK = r'''
import os, subprocess, tarfile, glob, shutil, time, json, urllib.request
sh = lambda c: subprocess.run(c, shell=True)
sh("apt-get -qq update && apt-get -qq install -y zstd pciutils lshw > /dev/null")
sh("curl -fsSL https://ollama.com/install.sh | sh")
sh("pip -q install ddgs yfinance sentence-transformers")
env = dict(os.environ, OLLAMA_CONTEXT_LENGTH="16384", OLLAMA_KEEP_ALIVE="60m")
srv = subprocess.Popen(["ollama", "serve"], env=env, stdout=open("/kaggle/working/ollama_serve.log", "w"), stderr=subprocess.STDOUT)
for _ in range(60):
    try:
        urllib.request.urlopen("http://127.0.0.1:11434/api/version", timeout=2); break
    except Exception:
        time.sleep(2)
for m in __MODELS__:
    sh(f"ollama pull {m} > /dev/null 2>&1")
sh("ollama list | tee /kaggle/working/models.txt; nvidia-smi")
src = glob.glob("/kaggle/input/**/proj.tar.gz", recursive=True)
proj = "/kaggle/temp/proj"                       # not in /kaggle/working, so the output stays small
if src:
    tarfile.open(src[0]).extractall(proj)
else:                                            # Kaggle may have unpacked the archive already
    d = [p for p in glob.glob("/kaggle/input/**/scripts", recursive=True)][0]
    shutil.copytree(os.path.dirname(d), proj, dirs_exist_ok=True)
for brain in __BRAINS__:
    print(f"===== {brain}", flush=True)
    for qf in ("", "--extra"):
        cmd = f"cd {proj} && python scripts/agent_benchmark.py --run --brain {brain} {qf} 2>&1 | tail -n 400 > /kaggle/working/log_{brain}{qf.replace('--', '_')}.txt"
        sh(cmd)
    sh(f"tail -n 12 /kaggle/working/log_{brain}.txt")
sh(f"cp -r {proj}/results/agent/runs /kaggle/working/runs")
sh(f"cd {proj}/results/agent && tar czf /kaggle/working/sandbox.tar.gz sandbox")
srv.terminate()
'''


def pack():
    if DS_DIR.exists():
        shutil.rmtree(DS_DIR)
    DS_DIR.mkdir(parents=True)
    with tarfile.open(DS_DIR / "proj.tar.gz", "w:gz") as t:
        for f in FILES:
            p = PROJECT / f
            if p.exists():
                t.add(p, arcname=f)
            else:
                print(f"  (missing, skipped: {f})")
    (DS_DIR / "dataset-metadata.json").write_text(json.dumps({"title": "s4-agent-files", "id": DATASET, "licenses": [{"name": "other"}]}), encoding="utf-8")
    print(f"packed {DS_DIR / 'proj.tar.gz'} ({(DS_DIR / 'proj.tar.gz').stat().st_size / 1e6:.0f} MB)")


def push():
    pack()
    if kaggle("datasets", "status", DATASET, check=False).returncode == 0:
        kaggle("datasets", "version", "-p", str(DS_DIR), "-m", "update", "-r", "skip")
    else:
        kaggle("datasets", "create", "-p", str(DS_DIR), "-r", "skip")          # private by default
    import time
    for _ in range(60):                                                 # the job must not start before Kaggle has the new files
        time.sleep(20)
        st = kaggle("datasets", "status", DATASET, check=False)
        if "ready" in (st.stdout + st.stderr).lower():
            break
    time.sleep(30)
    NB_DIR.mkdir(parents=True, exist_ok=True)
    (NB_DIR / "run.py").write_text(NOTEBOOK.replace("__MODELS__", json.dumps(OLLAMA_MODELS)).replace("__BRAINS__", json.dumps(BRAINS)), encoding="utf-8")
    (NB_DIR / "kernel-metadata.json").write_text(json.dumps({
        "id": KERNEL, "title": "s4-agent-test-gpu", "code_file": "run.py", "language": "python", "kernel_type": "script",
        "is_private": True, "enable_gpu": True, "enable_internet": True, "dataset_sources": [DATASET],
        "competition_sources": [], "kernel_sources": []}), encoding="utf-8")
    kaggle("kernels", "push", "-p", str(NB_DIR))


def fetch():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    kaggle("kernels", "output", KERNEL, "-p", str(OUT_DIR), "--force", "--file-pattern", r"(runs/.*\.jsonl|log_.*\.txt|models\.txt|sandbox\.tar\.gz)$")
    runs = PROJECT / "results" / "agent" / "runs"
    for f in (OUT_DIR / "runs").glob("*.jsonl"):
        if any(f.name.startswith(b) for b in BRAINS):
            shutil.copy(f, runs / f.name)
            print(f"  {f.name}: {sum(1 for _ in open(f, encoding='utf-8'))} answers")
    sb = OUT_DIR / "sandbox.tar.gz"
    if sb.exists():
        with tarfile.open(sb) as t:
            t.extractall(PROJECT / "results" / "agent", filter="data")
    print((OUT_DIR / "models.txt").read_text(encoding="utf-8") if (OUT_DIR / "models.txt").exists() else "")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--push", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--fetch", action="store_true")
    a = ap.parse_args()
    if a.push:
        push()
    if a.status:
        kaggle("kernels", "status", KERNEL)
    if a.fetch:
        fetch()
