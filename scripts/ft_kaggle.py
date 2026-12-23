"""
ft_kaggle.py - fine-tune Qwen 2.5 7B on a free Kaggle GPU (T4) for the workspace's front desk + automation chat.

Steps:
  --push    upload data/finetune/{train,valid}.jsonl as a PRIVATE Kaggle dataset and start the GPU job
  --status  is it still running?
  --fetch   download the result: the model file (GGUF, ~4.7 GB), the LoRA adapter, the training log and the held-back score
  --install make the Ollama model "qwen-ws" from the downloaded GGUF (then: python scripts/local_models_test.py qwen-ws)

Method: QLoRA with Unsloth (the 7B model is loaded in 4-bit, only small "adapter" layers are trained; fits a 16 GB T4).
Only the ANSWERS are trained on (train_on_responses_only), so the model learns to answer, not to repeat the prompt.
"""

import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from s2_kaggle import kaggle, USER  # noqa: E402

PROJECT = Path(__file__).resolve().parents[1]
DATA = PROJECT / "data" / "finetune"
WORK = PROJECT / "data" / "kaggle_ft"
DS_DIR, NB_DIR, OUT_DIR = WORK / "dataset", WORK / "notebook", WORK / "output"
DATASET, KERNEL = f"{USER}/ws-finetune-data", f"{USER}/ws-qwen7b-finetune"
OLLAMA_NAME = "qwen-ws"

NOTEBOOK = r'''
import os, sys, glob, json, re, shutil, subprocess, time
t0 = time.time()
log = open("/kaggle/working/train_log.txt", "a")
def say(*a):
    s = " ".join(str(x) for x in a); print(s, flush=True); log.write(s + "\n"); log.flush()
sh = lambda c: subprocess.run(c, shell=True)
sh("pip install -q unsloth 2>&1 | tail -n 3")
sh("nvidia-smi --query-gpu=name,memory.total --format=csv | tee -a /kaggle/working/train_log.txt")

from unsloth import FastLanguageModel
from unsloth.chat_templates import train_on_responses_only
from datasets import Dataset
from trl import SFTTrainer, SFTConfig
import torch

src = os.path.dirname(glob.glob("/kaggle/input/**/train.jsonl", recursive=True)[0])
rows = lambda f: [json.loads(x) for x in open(os.path.join(src, f), encoding="utf-8")]
train, valid = rows("train.jsonl"), rows("valid.jsonl")
say("train", len(train), "valid", len(valid))

model, tok = FastLanguageModel.from_pretrained("unsloth/Qwen2.5-7B-Instruct-bnb-4bit", max_seq_length=2048, load_in_4bit=True, dtype=None)
model = FastLanguageModel.get_peft_model(model, r=16, lora_alpha=16, lora_dropout=0, bias="none",
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
        use_gradient_checkpointing="unsloth", random_state=3407)
text = lambda r: tok.apply_chat_template(r["messages"], tokenize=False)
ds = Dataset.from_list([{"text": text(r)} for r in train])
vds = Dataset.from_list([{"text": text(r)} for r in valid])
trainer = SFTTrainer(model=model, tokenizer=tok, train_dataset=ds, eval_dataset=vds,
    args=SFTConfig(dataset_text_field="text", max_seq_length=2048, per_device_train_batch_size=2, gradient_accumulation_steps=4,
                   num_train_epochs=1, learning_rate=2e-4, warmup_steps=10, logging_steps=10, eval_strategy="steps", eval_steps=100,
                   optim="adamw_8bit", weight_decay=0.01, lr_scheduler_type="linear", seed=3407, fp16=not torch.cuda.is_bf16_supported(),
                   bf16=torch.cuda.is_bf16_supported(), output_dir="/kaggle/temp/outputs", report_to="none", save_strategy="no"))
trainer = train_on_responses_only(trainer, instruction_part="<|im_start|>user\n", response_part="<|im_start|>assistant\n")
res = trainer.train()
for h in trainer.state.log_history:
    say(json.dumps(h))
say("training minutes", round((time.time() - t0) / 60, 1))
model.save_pretrained("/kaggle/working/lora"); tok.save_pretrained("/kaggle/working/lora")

# held-back check: the 155 practice questions the model never trained on
FastLanguageModel.for_inference(model)
score = {"n": 0, "readable": 0, "exact": 0, "action_ok": 0, "router": 0, "intake": 0, "inputs_ok": 0, "run_ok": 0}
for r in valid:
    msgs = r["messages"][:2]
    ids = tok.apply_chat_template(msgs, add_generation_prompt=True, return_tensors="pt").to("cuda")
    out = model.generate(input_ids=ids, max_new_tokens=400, do_sample=False)
    got = tok.decode(out[0][ids.shape[1]:], skip_special_tokens=True)
    want = json.loads(r["messages"][2]["content"])
    score["n"] += 1
    try:
        g = json.loads(re.search(r"\{.*\}", got, re.S).group(0))
        score["readable"] += 1
    except Exception:
        g = {}
    if r["job"] == "router":
        score["router"] += 1
        score["action_ok"] += g.get("action") == want["action"] and g.get("card") == want["card"]
    else:
        score["intake"] += 1
        score["run_ok"] += g.get("run") == want["run"]
    score["inputs_ok"] += g.get("inputs") == want["inputs"]
    score["exact"] += g == want
say("HELD-BACK", json.dumps(score))
json.dump(score, open("/kaggle/working/heldback_score.json", "w"))

# the laptop file: 4-bit GGUF for Ollama (built in /kaggle/temp: the merged 16-bit model needs ~15 GB)
try:
    model.save_pretrained_gguf("/kaggle/temp/gguf", tok, quantization_method="q4_k_m")
    g = sorted(glob.glob("/kaggle/temp/**/*.gguf", recursive=True), key=os.path.getsize)
    say("gguf files", [(p, os.path.getsize(p) // 2**20) for p in g])
    q = [p for p in g if "q4_k_m" in p.lower()] or g
    shutil.copy(q[-1], "/kaggle/working/qwen-ws-q4_k_m.gguf")
    say("GGUF OK", os.path.getsize("/kaggle/working/qwen-ws-q4_k_m.gguf") // 2**20, "MB")
except Exception as e:
    say("GGUF FAILED (the LoRA adapter is saved; convert later)", repr(e)[:800])
say("total minutes", round((time.time() - t0) / 60, 1))
'''


def push():
    for f in ("train.jsonl", "valid.jsonl"):
        if not (DATA / f).exists():
            sys.exit(f"missing {DATA / f}: run scripts/ft_data.py first")
    if DS_DIR.exists():
        shutil.rmtree(DS_DIR)
    DS_DIR.mkdir(parents=True)
    for f in ("train.jsonl", "valid.jsonl", "stats.json"):
        shutil.copy(DATA / f, DS_DIR / f)
    (DS_DIR / "dataset-metadata.json").write_text(json.dumps({"title": "ws-finetune-data", "id": DATASET, "licenses": [{"name": "other"}]}), encoding="utf-8")
    if kaggle("datasets", "status", DATASET, check=False).returncode == 0:
        kaggle("datasets", "version", "-p", str(DS_DIR), "-m", "update", "-r", "skip")
    else:
        kaggle("datasets", "create", "-p", str(DS_DIR), "-r", "skip")          # private by default
    for _ in range(60):                                                 # the job must not start before Kaggle has the files
        time.sleep(15)
        st = kaggle("datasets", "status", DATASET, check=False)
        if "ready" in (st.stdout + st.stderr).lower():
            break
    time.sleep(20)
    NB_DIR.mkdir(parents=True, exist_ok=True)
    (NB_DIR / "run.py").write_text(NOTEBOOK, encoding="utf-8")
    (NB_DIR / "kernel-metadata.json").write_text(json.dumps({
        "id": KERNEL, "title": "ws-qwen7b-finetune", "code_file": "run.py", "language": "python", "kernel_type": "script",
        "is_private": True, "enable_gpu": True, "enable_internet": True, "dataset_sources": [DATASET],
        "competition_sources": [], "kernel_sources": []}), encoding="utf-8")
    kaggle("kernels", "push", "-p", str(NB_DIR), "--accelerator", "NvidiaTeslaT4")


def fetch():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    kaggle("kernels", "output", KERNEL, "-p", str(OUT_DIR), "--force")
    for f in ("train_log.txt", "heldback_score.json"):
        if (OUT_DIR / f).exists():
            print(f"---- {f}\n" + (OUT_DIR / f).read_text(encoding="utf-8")[-3000:])


def install():
    gguf = OUT_DIR / "qwen-ws-q4_k_m.gguf"
    if not gguf.exists():
        sys.exit("no GGUF yet: run --fetch")
    base = subprocess.run(["ollama", "show", "qwen2.5:7b", "--modelfile"], capture_output=True, text=True, encoding="utf-8").stdout
    lines = base.splitlines()
    while lines and (lines[0].startswith("#") or not lines[0].strip()):          # only the comment block at the top
        lines.pop(0)
    keep = [ln for ln in lines if not ln.startswith("FROM ")]                       # same chat template and settings as qwen2.5:7b
    mf = OUT_DIR / "Modelfile"
    mf.write_text(f"FROM {gguf.as_posix()}\n" + "\n".join(keep) + "\n", encoding="utf-8")
    subprocess.run(["ollama", "create", OLLAMA_NAME, "-f", str(mf)], check=True)
    print(f"installed Ollama model {OLLAMA_NAME}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    for a in ("push", "status", "fetch", "install"):
        ap.add_argument(f"--{a}", action="store_true")
    a = ap.parse_args()
    if a.push:
        push()
    if a.status:
        kaggle("kernels", "status", KERNEL)
    if a.fetch:
        fetch()
    if a.install:
        install()
