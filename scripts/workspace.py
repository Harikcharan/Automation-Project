"""
workspace.py - the Finance Workspace: automation dashboard + chat in ONE page, on this laptop only.

    .venv-rag/Scripts/python scripts/workspace.py          # opens http://127.0.0.1:8770
or double-click "Start Finance Workspace.bat" in the project folder.

Left: the automation cards (financial statements, valuation, derivatives, ... and cards the AI has built).
Right: the chat. Type anything:
    * a card can do it            -> the card runs with the numbers from your message
    * no card can do it yet       -> the Builder team writes a new card, tests it, has it reviewed, and gives you the result;
                                     you decide whether the new card stays on the dashboard
    * a question                  -> Finance Assistant answers (books, ICAI material, web), fact-checked
Nothing is reachable from other computers: the server listens on 127.0.0.1 only.
"""

import json
import os
import re
import sys
import threading
import time
import traceback
import uuid
import webbrowser
from datetime import datetime
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

sys.path.insert(0, str(Path(__file__).resolve().parent))
import agent_chat as AC          # noqa: E402  (chat job, start-up self-check, file routes)
import automations as AU         # noqa: E402
import workspace_agent as W      # noqa: E402
import media_tools as M          # noqa: E402  (audio/video transcripts, picture/screen reading, image/chart/video making)

PORT = 8770
JOBS = AC.JOBS
WORK_LOCK = threading.Lock()                       # one automation run or build at a time (free AI plans, one user)
UPLOAD_TYPES = {".csv", ".tsv", ".txt", ".xlsx", ".xls", ".xml", ".json", ".pdf", ".db", ".sqlite", ".jpg", ".jpeg", ".png",
                ".webp", ".gif", ".zip", *M.MEDIA_TYPES}
PICTURE_TYPES = (".png", ".jpg", ".jpeg", ".webp", ".gif")
INVOICE_WORDS = re.compile(r"\b(invoices?|bills?|gst|tax invoice|purchase|vendor|supplier)\b", re.I)


def is_screen(attachment):
    """A grab from the Share screen button. Saved uploads get a time stamp in front, so look for '-screen-' or a leading 'screen-'."""
    n = Path(str(attachment or "")).name.lower()
    return n.startswith("screen-") or "-screen-" in n


def wants_vision(message, attachment):
    """A picture or a screen grab that is not a pile of invoices: let the vision model look at it and explain it."""
    if not attachment or not str(attachment).lower().endswith(PICTURE_TYPES):
        return False
    if is_screen(attachment):
        return True
    return not INVOICE_WORDS.search(message or "")


def public_cards():
    reg = AU.registry()
    cards = []
    for k, m in reg.items():
        c = {x: m.get(x) for x in ("id", "title", "category", "summary", "inputs", "example", "status")}
        rep = m.get("build_report") or {}
        if rep:
            c["build"] = {"request": rep.get("request"), "maker": rep.get("maker"), "reviewer": rep.get("reviewer"), "verdict": rep.get("review_verdict"),
                          "open_problems": rep.get("open_problems", []), "tests": rep.get("tests", []), "rounds": len(rep.get("rounds", [])),
                          "finished": rep.get("finished")}
        cards.append(c)
    have = {c["title"].split(" (")[0].lower() for c in cards}
    planned = [{"category": cat, "title": t, "summary": s, "id": "plan-" + re.sub(r"[^a-z0-9]+", "-", t.lower()).strip("-")}
               for cat, t, cid, s in AU.CATALOG if cid is None and t.split(" (")[0].lower() not in have]
    return {"cards": cards, "planned": planned, "areas": AU.AREAS, "recent": recent_runs()}


def recent_runs(n=12):
    """The last automation runs, newest first, for the home page and the area pages."""
    if not W.LOG.exists():
        return []
    reg = AU.registry()
    out = []
    for line in reversed(W.LOG.read_text(encoding="utf-8").splitlines()[-400:]):
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        if r.get("kind") == "run" and r.get("card") in reg and (W.RUNS / r.get("run", "")).exists():
            out.append({"card": r["card"], "title": reg[r["card"]]["title"], "category": reg[r["card"]]["category"], "when": r["when"],
                        "ok": r.get("checks_ok"), "run": r["run"], "files": sorted(f.name for f in (W.RUNS / r["run"]).iterdir() if f.suffix in (".xlsx", ".png"))})
        if len(out) >= n:
            break
    return out


# ---- saved conversations (18 Dec 2026, user: "if he wants a new chat ... see his chat history ... work on a previous chat?") ----
# One JSON file per conversation: the messages as shown, the context the AI needs to carry on (history, details panel, open questions).
CHATS = W.WS / "chats"
CHAT_ID = re.compile(r"[a-z0-9]{6,40}")
CHAT_MAX = 8 * 1024 * 1024


def chat_list(n=200):
    if not CHATS.exists():
        return []
    out = []
    for f in CHATS.glob("*.json"):
        try:
            c = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        out.append({k: c.get(k) for k in ("id", "key", "label", "title", "created", "updated", "messages")})
    return sorted(out, key=lambda c: c.get("updated") or "", reverse=True)[:n]


def chat_save(b):
    cid = str(b.get("id") or "")
    if not CHAT_ID.fullmatch(cid):
        raise ValueError("bad chat id")
    key = str(b.get("key") or "")
    if not re.fullmatch(r"(assistant|card:[a-z0-9_]{1,60}|idea:[a-z0-9-]{1,80})", key):
        raise ValueError("bad chat key")
    CHATS.mkdir(parents=True, exist_ok=True)
    f = CHATS / f"{cid}.json"
    old = {}
    if f.exists():
        try:
            old = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            old = {}
    now = datetime.now().isoformat(timespec="seconds")
    c = {"id": cid, "key": key, "label": str(b.get("label") or "")[:120], "title": str(b.get("title") or "Chat")[:120],
         "created": old.get("created") or now, "updated": now, "messages": int(b.get("messages") or 0),
         "html": str(b.get("html") or ""), "state": b.get("state") if isinstance(b.get("state"), dict) else {}}
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(c, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, f)
    return {"ok": True, "updated": now}


def resolve_uploads(inputs):
    """'upload:<name>' from the page -> the real path inside the uploads folder (and nothing outside it)."""
    out = dict(inputs or {})
    for k, v in out.items():
        if isinstance(v, str) and v.startswith("upload:"):
            f = (W.UPLOADS / Path(v[7:]).name).resolve()
            out[k] = str(f) if f.exists() and W.UPLOADS.resolve() in f.parents else ""
    return out


def intake_job(jid, card, message, history, current, attachment, rerun=False):
    job = JOBS[jid]
    current = resolve_uploads(current)
    try:
        job["steps"].append("Reading what you wrote")
        r = W.intake(card, history, message, current, attachment, rerun=rerun)
        job["intake"] = r
        if r["run"] and not r["questions"]:
            with WORK_LOCK:
                res = W.run(card, r["inputs"], on_step=job["steps"].append)
            res["intake"] = r
            return finish(job, "run", res)
        finish(job, "intake", r)
    except Exception as e:
        fail(job, e)


def build_job(jid, request):
    job = JOBS[jid]
    try:
        with WORK_LOCK:
            job["steps"].append("The Builder team is writing a new automation for this")
            b = W.build(request, on_step=job["steps"].append)
            if not b["card"]:
                return finish(job, "build_failed", {"problems": b.get("problems", []), "rounds": len(b["report"]["rounds"])})
            res = W.run(b["card"], {}, on_step=job["steps"].append)
            rep = b["report"]
            res["build"] = {"request": rep["request"], "maker": rep.get("maker"), "reviewer": rep.get("reviewer"), "verdict": rep.get("review_verdict"),
                            "open_problems": rep.get("open_problems", []), "tests": rep.get("tests", []), "rounds": len(rep["rounds"])}
            finish(job, "build", res)
    except Exception as e:
        fail(job, e)


def finish(job, kind, payload):
    job["kind"], job["result"] = kind, payload
    job["done"] = True


def fail(job, e):
    with open(W.WS / "errors.log", "a", encoding="utf-8") as f:
        f.write(f"\n{datetime.now():%Y-%m-%d %H:%M:%S}\n{traceback.format_exc()}")
    busy = isinstance(e, AC.A.DailyLimit) or "limit" in str(e).lower() or "429" in str(e)
    job["error"] = ("All the free AI services have used up their allowance for now. Please try again in a while." if busy
                    else f"Something went wrong: {type(e).__name__}: {str(e)[:200]}")
    job["done"] = True


def run_card_job(jid, card, inputs):
    job = JOBS[jid]
    try:
        with WORK_LOCK:
            res = W.run(card, inputs, on_step=job["steps"].append)
        finish(job, "run", res)
    except Exception as e:
        fail(job, e)


def learn_job(job, url, message):
    """'Learn this <link>': read the web page / video / forum thread / PDF, keep a checked note in memory for every later
    user, and tell the user in plain words what was learned (or why not)."""
    t0 = time.time()
    kind = AC.L.FORMAT_WORD.get(AC.A.format_of(url), "web page")
    job["steps"].append(f"Reading the {kind} and learning from it")
    rest = " ".join(W.WEB_LINK.sub(" ", message).split())             # "learn this <link>" is not a question: pass a hint only if the user asked one
    ok, out = AC.L.learn_from_url(url, hint=rest if len(rest.split()) >= 5 else "")
    if ok:
        weak = AC.A.source_kind(url) in ("community", "other")
        answer = (f"Done. I read the {kind} and saved this to my memory, so I can answer anyone who asks about it later:\n\n"
                  f"{out}\n\nSource: {url}" + ("\n\nNote: this is not an official source, so I will mention that when I use it."
                                               if weak else ""))
    else:
        answer = f"I could not learn from that link: {out}. Nothing was saved to memory."
    finish(job, "chat", {"answer": answer, "run_id": None, "charts": [], "files": [], "seconds": round(time.time() - t0, 1),
                         "check": {"status": "ok" if ok else "warn", "line": "saved to memory" if ok else "not saved"},
                         "refused": False, "providers": [], "notes": [], "trace": [], "learned": ok})


def message_job(jid, message, history, attachment):
    job = JOBS[jid]
    try:
        job["steps"].append("Reading your request")
        url = W.learn_link(message)
        if url:
            return learn_job(job, url, message)
        if attachment and M.is_media(attachment):                       # video / audio: turn the speech into text first
            job["steps"].append("Listening to your recording")
            M.transcribe(attachment, job["steps"].append)
            attachment = attachment + ".transcript.txt"                 # from here on the chat reads the transcript
            message = (f"{message}\n\n(The attached file is the word-for-word transcript of the user's recording. "
                       "Answer from it; if they only asked to explain it, give a clear summary with the key points.)")
        elif wants_vision(message, attachment):                         # picture / screen grab: the vision model looks at it
            return vision_job(job, message, attachment, history)
        kind = M.wants_generation(message)                              # "make an image / chart / video of ..."
        if kind:
            return make_job(job, kind, message, attachment, history)
        r = W.route(message, attachment, history=history)
        job["route"] = r
        if r["action"] == "chat":
            job["steps"].append("This is a question: Finance Assistant will answer it")
            AC.run_job(jid, W.chat_prompt(message, attachment), history)   # sets job result / error / done; chat reads the file
            job["kind"] = "chat"
            return
        with WORK_LOCK:
            if r["action"] == "run":
                title = AU.registry()[r["card"]]["title"]
                job["steps"].append(f"The automation '{title}' can do this")
                res = W.run(r["card"], r["inputs"], on_step=job["steps"].append)
                res["route_why"] = r["why"]
                return finish(job, "run", res)
            # users never build: route() only returns run or chat; anything else is answered in chat
        job["steps"].append("No card does this yet: Finance Assistant will answer it")
        AC.run_job(jid, W.chat_prompt(message, attachment), history)
        job["kind"] = "chat"
    except M.MediaError as e:                                           # an honest, plain answer instead of an error box
        media_answer(job, str(e), status="warn")
    except Exception as e:
        fail(job, e)


def media_answer(job, answer, run_id=None, charts=(), files=(), providers=(), status="ok", line="", t0=None):
    finish(job, "chat", {"answer": answer, "run_id": run_id, "charts": list(charts), "files": list(files),
                         "seconds": round(time.time() - (t0 or job.get("t0") or time.time()), 1),
                         "check": {"status": status, "line": line or ("done" if status == "ok" else "could not finish")},
                         "refused": False, "providers": list(providers), "notes": [], "trace": []})


def vision_job(job, message, attachment, history):
    t0 = time.time()
    screen = is_screen(attachment)
    job["steps"].append("Looking at your screen" if screen else "Looking at your picture")
    text, prov = M.describe_image(attachment, question=message, history=history)
    media_answer(job, text, providers=[prov], line=f"read by {prov}", t0=t0)


def make_job(job, kind, message, attachment, history):
    t0 = time.time()
    if kind == "image":
        job["steps"].append("Drawing your picture (free image service)")
        res = M.make_image(message, job["steps"].append)
        answer = "Here is the picture I made for you. Ask me to change anything (style, colours, what is in it)."
    elif kind == "chart":
        job["steps"].append("Working out the numbers and drawing the chart")
        res = M.make_chart(message, attachment, history)
        answer = "Here is your chart. Ask me if you want a different chart type, colours or figures."
    else:
        res = M.make_video(message, job["steps"].append)
        answer = (f"Here is your short video \"{res.get('title', 'video')}\" ({res.get('seconds_long', '?')} seconds, "
                  f"{len(res.get('scenes', []))} scenes). It is a slideshow-style explainer made from free AI pictures, "
                  "with captions.")
        if res.get("missed"):
            answer += f" {res['missed']} scene picture(s) could not be fetched, so plain title cards were used there."
    media_answer(job, answer, run_id=res["run_id"], charts=res.get("charts", []), files=res.get("files", []),
                 providers=[res["provider"]] if res.get("provider") else [], line=f"{kind} made", t0=t0)


class H(AC.H):
    def do_GET(self):
        p = unquote(self.path.split("?")[0])
        if p == "/":
            return self.send(200, PAGE.replace("__PAGE_VERSION__", PAGE_VERSION), "text/html")
        if p == "/api/version":
            return self.send(200, {"v": PAGE_VERSION})
        if p == "/api/cards":
            return self.send(200, public_cards())
        if p == "/api/chats":
            return self.send(200, {"chats": chat_list()})
        if p.startswith("/api/chats/"):
            cid = p.rsplit("/", 1)[1]
            f = CHATS / f"{cid}.json"
            if CHAT_ID.fullmatch(cid) and f.exists():
                return self.send(200, json.loads(f.read_text(encoding="utf-8")))
            return self.send(404, {"error": "chat not found"})
        if p.startswith("/api/sheet/"):                                 # /api/sheet/<run>/<name.xlsx>: the workbook, viewable in the page
            parts = p.split("/")
            if len(parts) == 5 and parts[4].lower().endswith(".xlsx"):
                f = (W.RUNS / parts[3] / parts[4]).resolve()
                if W.RUNS.resolve() in f.parents and f.exists():
                    try:
                        return self.send(200, W.sheet_view(f))
                    except Exception as e:
                        return self.send(500, {"error": f"{type(e).__name__}: {e}"[:300]})
            return self.send(404, {"error": "not found"})
        if p.startswith("/ws-file/"):                                  # /ws-file/<run>/<name>, only inside the workspace runs folder
            parts = p.split("/")
            types = {".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", ".png": "image/png", ".csv": "text/csv",
                     ".html": "text/html", ".pdf": "application/pdf", ".zip": "application/zip"}
            if len(parts) == 4 and Path(parts[3]).suffix.lower() in types:
                f = (W.RUNS / parts[2] / parts[3]).resolve()
                if W.RUNS.resolve() in f.parents and f.exists():
                    if f.suffix.lower() == ".xlsx" and not W.is_baked(f):
                        try:                                           # 18 Dec: never hand out an Excel whose formula cells show blank
                            W.bake_values(f)
                        except Exception as e:
                            W.log("bake", file=f.name, error=str(e)[:200])
                    self.send_response(200)
                    self.send_header("Content-Type", types[f.suffix.lower()])
                    if f.suffix.lower() not in (".png", ".html", ".pdf"):
                        self.send_header("Content-Disposition", f'attachment; filename="{f.name}"')
                    self.end_headers()
                    return self.wfile.write(f.read_bytes())
            return self.send(404, {"error": "not found"})
        return super().do_GET()

    def do_POST(self):
        p = self.path
        if p == "/api/message":
            b = self.body()
            q = (b.get("message") or "").strip()[:3000]
            att = b.get("attachment")
            if att:
                f = (W.UPLOADS / Path(att).name).resolve()
                att = str(f) if f.exists() and W.UPLOADS.resolve() in f.parents else None
            if not q and not att:
                return self.send(400, {"error": "empty"})
            jid = uuid.uuid4().hex[:12]
            JOBS[jid] = {"steps": [], "done": False, "started": time.time()}
            threading.Thread(target=message_job, args=(jid, q or ("Explain this recording" if att and M.is_media(att) else "Explain what is on this screen" if att and is_screen(att) else "Explain this document" if att and W.doc_kind(att) == "other" else "Read these invoices" if att and W.looks_like_invoices(att) else "Prepare the financial statements from this file"),
                                                                       b.get("history") or [], att), daemon=True).start()
            return self.send(200, {"job": jid})
        if p == "/api/card_message":                                   # the chat inside one automation
            b = self.body()
            card = b.get("card")
            if card not in AU.registry():
                return self.send(400, {"error": "unknown card"})
            att = b.get("attachment")
            if att:
                f = (W.UPLOADS / Path(att).name).resolve()
                att = str(f) if f.exists() and W.UPLOADS.resolve() in f.parents else None
            msg = (b.get("message") or "").strip()[:4000] or ("Use this file" if att else "")
            if not msg:
                return self.send(400, {"error": "empty"})
            jid = uuid.uuid4().hex[:12]
            JOBS[jid] = {"steps": [], "done": False, "started": time.time()}
            threading.Thread(target=intake_job, args=(jid, card, msg, b.get("history") or [], b.get("inputs") or {}, att, bool(b.get("rerun"))), daemon=True).start()
            return self.send(200, {"job": jid})
        if p == "/api/build":                                          # switched off: the team builds cards, users do not
            return self.send(403, {"error": "New automations are built by the team, not from the page."})
            b = self.body()
            req = (b.get("request") or "").strip()[:4000]
            if not req:
                return self.send(400, {"error": "empty"})
            jid = uuid.uuid4().hex[:12]
            JOBS[jid] = {"steps": [], "done": False, "started": time.time()}
            threading.Thread(target=build_job, args=(jid, req), daemon=True).start()
            return self.send(200, {"job": jid})
        if p == "/api/run":
            b = self.body()
            card = b.get("card")
            if card not in AU.registry():
                return self.send(400, {"error": "unknown card"})
            inputs = resolve_uploads(b.get("inputs"))
            jid = uuid.uuid4().hex[:12]
            JOBS[jid] = {"steps": [], "done": False, "started": time.time()}
            threading.Thread(target=run_card_job, args=(jid, card, inputs), daemon=True).start()
            return self.send(200, {"job": jid})
        if p == "/api/upload":
            name = re.sub(r"[^A-Za-z0-9._ -]", "_", unquote(self.headers.get("X-Filename", "upload")))[-80:]
            n = int(self.headers.get("Content-Length", 0) or 0)
            if Path(name).suffix.lower() not in UPLOAD_TYPES:
                return self.send(400, {"error": f"File type not supported. Use one of: {', '.join(sorted(UPLOAD_TYPES))}"})
            cap = 200 if M.is_media(name) else 50                     # recordings are big; everything else stays at 50 MB
            if n > cap * 1024 * 1024:
                return self.send(400, {"error": f"File is larger than {cap} MB"})
            batch = self.headers.get("X-Batch", "")
            if batch:                                    # several files / a whole folder: kept together in one folder
                if not re.fullmatch(r"\d{8}-\d{6}-[a-z0-9]{4,12}", batch):
                    return self.send(400, {"error": "bad batch"})
                rel = [re.sub(r"[^A-Za-z0-9._ -]", "_", x)[-80:] for x in unquote(self.headers.get("X-Path", name)).replace("\\", "/").split("/")
                       if x not in ("", ".", "..")][-4:] or [name]
                # 18 Dec (user: "it couldn't attach 2 files" - last year's BS and the owner's note): Path.resolve() on Windows spells the
                # drive differently ('D:' / 'd:') while another upload is creating the folder, so this check refused good files at random.
                # The parts are already cleaned (no '..', only safe characters); compare plain absolute paths, case-folded.
                dest = (W.UPLOADS / batch).joinpath(*rel)
                base = os.path.normcase(os.path.abspath(W.UPLOADS))
                if not os.path.normcase(os.path.abspath(dest)).startswith(base + os.sep):
                    return self.send(400, {"error": "bad path"})
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(self.rfile.read(n))
                return self.send(200, {"file": batch, "name": name, "folder": True})
            stamp = f"{datetime.now():%Y%m%d-%H%M%S}-{name}"
            (W.UPLOADS / stamp).write_bytes(self.rfile.read(n))
            return self.send(200, {"file": stamp, "name": name})
        if p in ("/api/chats/save", "/api/chats/delete"):
            if int(self.headers.get("Content-Length", 0) or 0) > CHAT_MAX:
                return self.send(400, {"error": "chat too large to save"})
            b = self.body()
            try:
                if p.endswith("save"):
                    return self.send(200, chat_save(b))
                cid = str(b.get("id") or "")
                if not CHAT_ID.fullmatch(cid):
                    return self.send(400, {"error": "bad chat id"})
                (CHATS / f"{cid}.json").unlink(missing_ok=True)
                return self.send(200, {"ok": True})
            except ValueError as e:
                return self.send(400, {"error": str(e)})
        if p in ("/api/approve", "/api/reject"):
            card = (self.body().get("card") or "")
            if not re.fullmatch(r"[a-z0-9_]{1,60}", card):
                return self.send(400, {"error": "bad card"})
            try:
                (W.approve if p.endswith("approve") else W.reject)(card)
                return self.send(200, {"ok": True})
            except FileNotFoundError:
                return self.send(404, {"error": "not found"})
        return super().do_POST()


PAGE = (Path(__file__).resolve().parent / "workspace_page.html").read_text(encoding="utf-8")
PAGE_VERSION = __import__("hashlib").md5(PAGE.encode("utf-8")).hexdigest()[:10]


def main():
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    url = f"http://127.0.0.1:{PORT}"
    print(f"Finance Workspace is running at {url}  (close this window to stop it)")
    threading.Thread(target=AC.A.warm_memory, daemon=True).start()   # load memory search now, so the first question is fast
    if "--no-open" not in sys.argv:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    srv.serve_forever()


if __name__ == "__main__":
    main()
