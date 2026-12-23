"""
s4_resume.py - restart every unfinished S4 test run (after a power cut, restart or sleep). Runs already going are left alone.

    .venv-rag/Scripts/python scripts/s4_resume.py            # start what is unfinished
    .venv-rag/Scripts/python scripts/s4_resume.py --install  # also run it automatically at every Windows log-on
    .venv-rag/Scripts/python scripts/s4_resume.py --remove   # stop doing that (when S4 is finished)
"""

import json
import subprocess
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
RUNS = PROJECT / "results" / "agent" / "runs"
PY = PROJECT / ".venv-rag" / "Scripts" / "python.exe"
TASK = "Finance agent tests resume"
PLAN = [("gemini-flash", "react"), ("gemini-flash", "react-v2"), ("gpt-oss-120b", "react"), ("gpt-oss-20b", "react"),
        ("qwen2.5-7b-local", "react"), ("qwen2.5-7b-local", "react-v2")]   # v2 on a weak brain: does the safety layer help?                     # gpt-oss-20b-local runs on Kaggle (scripts/s4_kaggle.py)


def total_questions():
    d = PROJECT / "data" / "agent_tests"
    return sum(len(json.loads((d / f).read_text(encoding="utf-8"))) for f in ("questions.json", "questions_extra.json"))


def answered(brain, design):
    f = RUNS / f"{brain}__{design}.jsonl"
    return sum(1 for l in open(f, encoding="utf-8") if l.strip()) if f.exists() else 0


def running():
    out = subprocess.run(["powershell", "-NoProfile", "-Command",
                          "Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | ForEach-Object { $_.CommandLine }"],
                         capture_output=True, text=True).stdout
    return [l for l in out.splitlines() if "agent_benchmark" in l]


def resume():
    n, now = total_questions(), running()
    for brain, design in PLAN:
        done = answered(brain, design)
        busy = any(f"--brain {brain} " in l + " " and (f"--design {design}" in l or (design == "react" and "--design" not in l)) for l in now)
        if done >= n or busy:
            print(f"{brain:18s} {design:9s} {done}/{n}  {'running' if busy else 'finished'}")
            continue
        d = "" if design == "react" else f" --design {design}"
        log = PROJECT / "results" / "agent" / f"run_{brain}{'' if design == 'react' else '_v2'}.log"
        one = f'"{PY}" -u scripts\\agent_benchmark.py --run --until-done{d} --brain {brain} >> "{log}" 2>&1'
        one_x = one.replace("--until-done", "--until-done --extra")
        cmd = f"cmd.exe /c set PYTHONUTF8=1& {one} & {one_x} & {one} & {one_x}"
        subprocess.Popen(cmd, cwd=PROJECT, creationflags=0x00000008 | 0x00000200 | 0x08000000)   # detached, own group, no window
        print(f"{brain:18s} {design:9s} {done}/{n}  restarted")


def install():
    ps = (f"$a = New-ScheduledTaskAction -Execute '{PY}' -Argument '\"{Path(__file__)}\"' -WorkingDirectory '{PROJECT}'; "
          "$t = New-ScheduledTaskTrigger -AtLogOn; "
          "$s = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 5); "
          f"Register-ScheduledTask -TaskName '{TASK}' -Action $a -Trigger $t -Settings $s -Force | Out-Null; 'installed: {TASK}'")
    print(subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True).stdout.strip())


if __name__ == "__main__":
    if "--remove" in sys.argv:
        subprocess.run(["powershell", "-NoProfile", "-Command", f"Unregister-ScheduledTask -TaskName '{TASK}' -Confirm:$false"])
        print("removed")
    else:
        if "--install" in sys.argv:
            install()
        resume()
