"""Media tools for the Finance Workspace chat: turn uploaded video/audio into text, and make images, charts and short videos.

Everything stays inside the browser chat:
  - transcribe(path)        video/audio -> text (ffmpeg pulls the sound, Groq Whisper writes it down), cached next to the upload
  - wants_generation(text)  "make an image / chart / video of ..." -> "image" | "chart" | "video" | None
  - make_chart(...)         the AI only fills a small JSON table; matplotlib draws it (AI code is never run)
  - make_image(prompt)      free Pollinations image service -> PNG
  - make_video(prompt)      AI writes 4 scenes -> one image each -> captions -> ffmpeg slow-zoom slideshow -> MP4
Files go to results/agent/sandbox/gen-<time>/ so the existing /chart and /file routes serve them.
"""
import json
import re
import subprocess
import textwrap
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

import requests

import agent as A
import workspace_agent as W

MEDIA_TYPES = (".mp4", ".mov", ".mkv", ".webm", ".avi", ".mp3", ".wav", ".m4a", ".ogg", ".aac")
IMG_URL = "https://image.pollinations.ai/prompt/{p}?width={w}&height={h}&nologo=true&seed={s}"
WHISPER_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
COLORS = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
INK, INK2, GRID = "#191919", "#666666", "#e6e6e6"

GEN_RE = re.compile(
    r"\b(generate|create|make|draw|design|produce|render|show me|give me|build|paint|sketch|plot)\b"
    r"(?:\W+\w+){0,6}?\W+(an?\s+|the\s+|some\s+|\d+\s+)?"
    r"(?P<what>images?|pictures?|photos?|illustrations?|logos?|posters?|banners?|infographics?|"
    r"charts?|graphs?|plots?|diagrams?|bar chart|pie chart|line chart|"
    r"videos?|animations?|clips?|reels?|movies?)\b", re.I)


class MediaError(Exception):
    """A clear, user-facing reason why a media step could not be done."""


def is_media(path):
    return Path(str(path or "")).suffix.lower() in MEDIA_TYPES


def ffmpeg():
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def out_dir():
    d = A.SANDBOX / f"gen-{datetime.now():%Y%m%d-%H%M%S}-{int(time.time() * 1000) % 1000:03d}"
    d.mkdir(parents=True, exist_ok=True)
    return d


# =================================================================================================================
# 1. VIDEO / AUDIO -> TEXT
# =================================================================================================================
def transcribe(path, on_step=None):
    """Return the spoken words of a video/audio file. Cached as <file>.transcript.txt so a second question is instant."""
    path = Path(path)
    cache = path.with_name(path.name + ".transcript.txt")
    if cache.exists() and cache.stat().st_size:
        return cache.read_text(encoding="utf-8")
    step = on_step or (lambda s: None)
    step("Taking the sound out of your file")
    parts_dir = path.with_name(path.name + ".parts")
    parts_dir.mkdir(exist_ok=True)
    for old in parts_dir.glob("*.mp3"):
        old.unlink()
    # mono 16 kHz 32 kbit/s = about 14 MB per hour; 20-minute pieces stay far below Groq's 25 MB limit
    cmd = [ffmpeg(), "-y", "-loglevel", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", "16000", "-b:a", "32k",
           "-f", "segment", "-segment_time", "1200", str(parts_dir / "part%03d.mp3")]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
    parts = sorted(parts_dir.glob("*.mp3"))
    if r.returncode or not parts or all(p.stat().st_size < 2000 for p in parts):
        err = (r.stderr or "").lower()
        if "does not contain any stream" in err or "matches no streams" in err or not parts:
            raise MediaError("This video has no sound track, so there are no spoken words to turn into text. "
                             "I can only read what is said in a video or audio file.")
        raise MediaError("I could not read the sound in this file. Please try an MP4, MP3, WAV or M4A file.")
    if not A.GROQ_KEY.exists():
        raise MediaError("Speech-to-text needs the free Groq key (C:/Users/<you>/.groq/api_key.txt), and it is missing.")
    key = A.GROQ_KEY.read_text(encoding="utf-8-sig").strip()
    texts = []
    for i, p in enumerate(parts, 1):
        step(f"Writing down the speech (part {i} of {len(parts)})" if len(parts) > 1 else "Writing down the speech")
        with open(p, "rb") as f:
            resp = requests.post(WHISPER_URL, headers={"Authorization": f"Bearer {key}"},
                                 files={"file": (p.name, f, "audio/mpeg")},
                                 data={"model": "whisper-large-v3", "response_format": "text", "temperature": "0"},
                                 timeout=300)
        if resp.status_code == 429:
            raise A.DailyLimit("The free speech-to-text limit is used up for now. Please try again later.")
        if resp.status_code != 200:
            raise MediaError(f"The speech-to-text service did not answer (code {resp.status_code}). Please try again.")
        texts.append(resp.text.strip())
    text = "\n\n".join(t for t in texts if t).strip()
    if not text:
        raise MediaError("I listened to the whole file but found no clear speech in it.")
    cache.write_text(text, encoding="utf-8")
    return text


# =================================================================================================================
# 2. WHAT DOES THE USER WANT MADE?
# =================================================================================================================
def wants_generation(message):
    """'image' | 'chart' | 'video' | None. Questions like 'how do I make a chart in Excel?' are NOT requests to make one."""
    msg = (message or "").strip()
    if not msg or re.match(r"^\s*(how|why|what|which|when|where|can you explain|explain)\b", msg, re.I):
        return None
    # accounting phrases that contain the word 'chart' but are not pictures
    if re.search(r"\bcharts?\s+of\s+accounts?\b|\borg(ani[sz]ation(al)?)?\s+chart\b|\bflow\s*chart\b", msg, re.I):
        return None
    m = GEN_RE.search(msg)
    if not m:
        return None
    w = m.group("what").lower()
    if re.match(r"(video|animation|clip|reel|movie)", w):
        return "video"
    if re.match(r"(chart|graph|plot|diagram|bar chart|pie chart|line chart)", w):
        return "chart"
    return "image"


# =================================================================================================================
# 3. CHART (AI fills numbers only, matplotlib draws)
# =================================================================================================================
CHART_SYS = """You turn a request into ONE chart specification. Reply with JSON only, no other text:
{"type": "bar" | "barh" | "line" | "pie", "title": "...", "xlabel": "...", "ylabel": "...",
 "labels": ["...", "..."], "series": [{"name": "...", "values": [numbers]}], "note": "one short sentence about what the chart shows"}
Rules:
- Use ONLY numbers the user gave or that appear in the attached file text. Never invent figures.
- If there are no numbers to plot, reply {"need": "what numbers you need, in one simple sentence"}.
- Every series has exactly one value per label. Numbers are plain (no commas, no currency signs).
- line for change over time, bar for comparing items, barh when labels are long, pie only for parts of one whole (max 6 parts).
- At most 8 series."""


def indian(v):
    """1234567 -> 12,34,567 (Indian grouping)."""
    neg, v = v < 0, abs(v)
    s = f"{v:,.0f}" if v >= 1000 else (f"{v:.2f}".rstrip("0").rstrip(".") if v % 1 else f"{v:.0f}")
    if v >= 1000:
        whole = f"{int(round(v))}"
        last3, rest = whole[-3:], whole[:-3]
        rest = re.sub(r"(\d)(?=(\d\d)+$)", r"\1,", rest)
        s = (rest + "," if rest else "") + last3
    return ("-" if neg else "") + s


def check_spec(spec):
    if not isinstance(spec, dict):
        raise MediaError("I could not understand the numbers for the chart. Please write them as a small table.")
    if spec.get("need"):
        raise MediaError(str(spec["need"]))
    labels = [str(x) for x in (spec.get("labels") or [])][:40]
    series = []
    for s in (spec.get("series") or [])[:8]:
        vals = []
        for v in (s.get("values") or []):
            try:
                vals.append(float(str(v).replace(",", "")))
            except ValueError:
                vals.append(0.0)
        if len(vals) == len(labels) and vals:
            series.append({"name": str(s.get("name") or ""), "values": vals})
    if not labels or not series:
        raise MediaError("I need at least one label and one number to draw a chart. Please give the figures.")
    kind = spec.get("type") if spec.get("type") in ("bar", "barh", "line", "pie") else "bar"
    if kind == "pie" and (len(series) > 1 or any(v < 0 for v in series[0]["values"])):
        kind = "bar"
    return {"type": kind, "title": str(spec.get("title") or "")[:90], "xlabel": str(spec.get("xlabel") or "")[:60],
            "ylabel": str(spec.get("ylabel") or "")[:60], "labels": labels, "series": series,
            "note": str(spec.get("note") or "")[:300]}


def draw_chart(spec, png):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.ticker import FuncFormatter
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10, "text.color": INK, "axes.labelcolor": INK2,
                         "xtick.color": INK2, "ytick.color": INK2, "axes.edgecolor": GRID})
    fig, ax = plt.subplots(figsize=(9, 5.2), dpi=130)
    fig.patch.set_facecolor("white")
    labels, series, n = spec["labels"], spec["series"], len(spec["series"])
    fmt = FuncFormatter(lambda v, _: indian(v))
    if spec["type"] == "pie":
        vals = series[0]["values"]
        wedges, *_ = ax.pie(vals, colors=COLORS[:len(vals)], startangle=90, counterclock=False,
                            wedgeprops={"linewidth": 2, "edgecolor": "white"},
                            autopct=lambda p: f"{p:.0f}%" if p >= 4 else "", pctdistance=0.75,
                            textprops={"color": "white", "fontsize": 10, "fontweight": "bold"})
        ax.legend(wedges, [f"{lab}  {indian(v)}" for lab, v in zip(labels, vals)], loc="center left",
                  bbox_to_anchor=(1.0, 0.5), frameon=False, labelcolor=INK)
        ax.axis("equal")
    else:
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        idx = list(range(len(labels)))
        if spec["type"] == "line":
            for i, s in enumerate(series):
                ax.plot(idx, s["values"], color=COLORS[i], linewidth=2, marker="o", markersize=5, label=s["name"])
            ax.set_xticks(idx, labels)
        else:
            width = 0.8 / n
            for i, s in enumerate(series):
                pos = [x - 0.4 + width * (i + 0.5) for x in idx]
                bar = ax.barh if spec["type"] == "barh" else ax.bar
                bars = bar(pos, s["values"], width * 0.92, color=COLORS[i], label=s["name"], zorder=2)
                if n == 1 and len(labels) <= 12:
                    ax.bar_label(bars, labels=[indian(v) for v in s["values"]], padding=3, color=INK, fontsize=9)
            (ax.set_yticks if spec["type"] == "barh" else ax.set_xticks)(idx, labels)
            if spec["type"] == "barh":
                ax.invert_yaxis()
        val_axis = ax.xaxis if spec["type"] == "barh" else ax.yaxis
        val_axis.set_major_formatter(fmt)
        ax.grid(axis="x" if spec["type"] == "barh" else "y", color=GRID, linewidth=0.8, zorder=0)
        ax.set_axisbelow(True)
        ax.set_xlabel(spec["xlabel"])
        ax.set_ylabel(spec["ylabel"])
        if spec["type"] != "barh" and max(len(lab) for lab in labels) * len(labels) > 70:
            plt.setp(ax.get_xticklabels(), rotation=30, ha="right")
        if n >= 2:
            ax.legend(frameon=False, labelcolor=INK, loc="upper left", bbox_to_anchor=(1.0, 1.0))
    ax.set_title(spec["title"], loc="left", fontsize=13, fontweight="bold", color=INK, pad=12)
    fig.tight_layout()
    fig.savefig(png, facecolor="white")
    plt.close(fig)


def make_chart(message, attachment=None, history=None):
    ctx = ""
    if attachment and Path(attachment).suffix.lower() in W.TEXT_FILES + (".csv", ".tsv"):
        try:
            ctx = (Path(attachment).read_text(encoding="utf-8", errors="replace")[:12000]
                   if Path(attachment).suffix.lower() in (".csv", ".tsv", ".txt", ".md")
                   else W.file_text(attachment, limit=12000))
        except Exception:
            ctx = ""
    past = W.history_text(history, n=3)
    user = (f"Earlier chat:\n{past}\n\n" if past else "") + (f"Attached file text:\n{ctx}\n\n" if ctx else "") + \
        f"Request: {message}"
    raw, prov = W.ask("chat", CHART_SYS, user)
    spec = check_spec(W.parse_json(raw))
    d = out_dir()
    draw_chart(spec, d / "chart.png")
    (d / "chart_spec.json").write_text(json.dumps(spec, indent=1), encoding="utf-8")
    return {"run_id": d.name, "charts": ["chart.png"], "files": [], "spec": spec, "provider": prov}


# =================================================================================================================
# 4. IMAGE (Pollinations, free, no key)
# =================================================================================================================
def clean_prompt(message):
    p = re.sub(r"^\s*(please\s+)?(can you\s+|could you\s+)?", "", message or "", flags=re.I)
    p = re.sub(r"[\r\n]+", " ", p).strip()
    return p[:400]


def fetch_image(prompt, w, h, seed, tries=3, on_wait=None):
    """Ask the free picture service. Its free limit is about 1 picture every 45 seconds; when it says
    "Retry after Ns" we wait that long (with a note to the user) and try again, so no picture is lost."""
    last = None
    for t in range(tries):
        url = IMG_URL.format(p=quote(prompt, safe=""), w=w, h=h, s=seed + 1000 * t)
        wait = 4 * (t + 1)
        try:
            r = requests.get(url, timeout=90)
            if r.status_code == 200 and r.headers.get("content-type", "").startswith("image/") and len(r.content) > 2000:
                return r.content
            last = f"code {r.status_code}"
            m = re.search(r"retry after (\d+)\s*s", r.text or "", re.I)
            if m:
                wait = min(int(m.group(1)) + 2, 60)
            elif r.status_code in (402, 429):
                wait = 47
        except requests.RequestException as e:
            last = type(e).__name__
        if t < tries - 1:
            if on_wait:
                on_wait(f"The free picture service allows 1 picture every 45 seconds - waiting {wait} s")
            time.sleep(wait)
    raise MediaError(f"The free image service did not send a picture ({last}). Please try again in a minute.")


def save_png(data, path, size=None):
    from io import BytesIO
    from PIL import Image
    img = Image.open(BytesIO(data)).convert("RGB")
    if size and img.size != size:
        img = img.resize(size, Image.LANCZOS)
    img.save(path, "PNG")
    return img


def make_image(message, on_step=None):
    prompt = clean_prompt(message)
    d = out_dir()
    save_png(fetch_image(prompt, 1024, 1024, int(time.time()) % 100000, on_wait=on_step), d / "image.png")
    return {"run_id": d.name, "charts": ["image.png"], "files": [], "prompt": prompt}


# =================================================================================================================
# 5. VIDEO (scenes -> images -> captions -> slow zoom -> MP4)
# =================================================================================================================
VIDEO_SYS = """You plan a short explainer video of 4 scenes. Reply with JSON only:
{"title": "...", "scenes": [{"picture": "a detailed description of one picture, no words or letters in it",
 "caption": "one short line shown on screen (max 12 words)"}]}
Rules: exactly 4 scenes that tell the idea in order; captions in simple English; finance and accounting facts must be correct."""
W_VID, H_VID, SEC = 1280, 720, 4


def caption(img, text, title=None):
    from PIL import ImageDraw, ImageFont
    draw = ImageDraw.Draw(img, "RGBA")

    def font(size, bold=False):
        for name in (("arialbd.ttf", "DejaVuSans-Bold.ttf") if bold else ("arial.ttf", "DejaVuSans.ttf")):
            try:
                return ImageFont.truetype(name, size)
            except OSError:
                continue
        return ImageFont.load_default()
    f = font(38, bold=True)
    lines = textwrap.wrap(text, 48)[:2]
    band = 40 + 50 * len(lines)
    draw.rectangle([0, H_VID - band, W_VID, H_VID], fill=(0, 0, 0, 165))
    for i, line in enumerate(lines):
        tw = draw.textlength(line, font=f)
        draw.text(((W_VID - tw) / 2, H_VID - band + 20 + 50 * i), line, font=f, fill="white")
    if title:
        ft = font(30, bold=True)
        draw.rectangle([0, 0, W_VID, 64], fill=(0, 0, 0, 140))
        draw.text((28, 15), title[:70], font=ft, fill="white")
    return img


def plain_card(color):
    from PIL import Image
    return Image.new("RGB", (W_VID, H_VID), color)


def make_video(message, on_step=None):
    step = on_step or (lambda s: None)
    step("Writing the video plan (4 scenes)")
    raw, prov = W.ask("chat", VIDEO_SYS, f"Video request: {message}")
    plan = W.parse_json(raw) or {}
    scenes = [s for s in (plan.get("scenes") or []) if isinstance(s, dict) and s.get("picture")][:5]
    if len(scenes) < 2:
        raise MediaError("I could not plan the scenes for this video. Please describe the video in one or two lines.")
    title = str(plan.get("title") or "")[:70]
    d = out_dir()
    seed, misses = int(time.time()) % 100000, 0
    for i, s in enumerate(scenes, 1):
        step(f"Drawing scene {i} of {len(scenes)}")
        try:
            img = save_png(fetch_image(str(s["picture"])[:380] + ", cinematic, high detail, no text", W_VID, H_VID, seed + i,
                                       on_wait=step),
                           d / f"raw{i}.png", size=(W_VID, H_VID))
        except MediaError:
            misses += 1
            img = plain_card(COLORS[(i - 1) % len(COLORS)])
        caption(img, str(s.get("caption") or "")[:120], title if i == 1 else None).save(d / f"scene{i}.png")
    if misses == len(scenes):
        raise MediaError("The free image service is not answering right now, so I could not draw the video. "
                         "Please try again in a minute.")
    step("Joining the scenes into a video")
    frames = SEC * 25
    cmd = [ffmpeg(), "-y", "-loglevel", "error"]
    for i in range(1, len(scenes) + 1):
        cmd += ["-loop", "1", "-t", str(SEC), "-i", str(d / f"scene{i}.png")]
    chains = []
    for i in range(len(scenes)):
        zoom = "min(zoom+0.0007,1.12)" if i % 2 == 0 else "if(eq(on,0),1.12,max(zoom-0.0007,1.0))"
        chains.append(f"[{i}:v]scale=2560:1440,zoompan=z='{zoom}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
                      f":d={frames}:s={W_VID}x{H_VID}:fps=25,trim=duration={SEC},setsar=1,"
                      f"fade=t=in:st=0:d=0.4,fade=t=out:st={SEC - 0.4}:d=0.4[v{i}]")
    fc = ";".join(chains) + ";" + "".join(f"[v{i}]" for i in range(len(scenes))) + \
        f"concat=n={len(scenes)}:v=1:a=0,format=yuv420p[out]"
    cmd += ["-filter_complex", fc, "-map", "[out]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
            "-movflags", "+faststart", str(d / "video.mp4")]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    if r.returncode or not (d / "video.mp4").exists():
        raise MediaError("I made the pictures but could not join them into a video. Please try again.")
    for p in d.glob("raw*.png"):
        p.unlink()
    return {"run_id": d.name, "charts": [], "files": ["video.mp4"], "scenes": scenes, "title": title,
            "seconds_long": SEC * len(scenes), "provider": prov, "missed": misses}


# =================================================================================================================
# 6. SCREENSHOT / PICTURE -> EXPLANATION (free Groq vision model)
# =================================================================================================================
VISION_URL = "https://api.groq.com/openai/v1/chat/completions"
VISION_MODEL = "qwen/qwen3.8-27b"            # free on Groq, reads pictures (checked 23 Dec 2026; Llama 4 Scout was removed)
GEMINI_VISION = "gemini-3.5-flash-lite"      # free backup
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent"
VISION_SYS = ("You are a friendly finance and accounting tutor for an Indian MBA student. You are shown a picture or a "
              "screenshot of their screen. First say in one line what the picture is. Then answer their request in "
              "simple English, using short headings and bullet points. Read numbers exactly as shown; if a number is "
              "unclear, say so instead of guessing. Use Indian number format (1,00,000) and Rs. when amounts are rupees.")


def image_data_url(path, max_side=1600, max_bytes=3_500_000):
    """Picture -> base64 data URL small enough for the vision API (Groq allows about 4 MB)."""
    import base64
    import io
    from PIL import Image
    img = Image.open(path)
    img = img.convert("RGB")
    if max(img.size) > max_side:
        img.thumbnail((max_side, max_side))
    for q in (90, 80, 70, 55):
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=q)
        if buf.tell() <= max_bytes:
            break
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def describe_image(path, question=None, history=None):
    """Explain a screenshot or picture. Returns (answer_text, provider)."""
    if not A.GROQ_KEY.exists():
        raise MediaError("Reading pictures needs the free Groq key (C:/Users/<you>/.groq/api_key.txt), and it is missing.")
    try:
        url = image_data_url(path)
    except Exception:
        raise MediaError("I could not open this picture. Please send a PNG or JPG file.")
    q = (question or "").strip() or "Explain what is on this screen."
    if history:
        q = "Earlier in our chat:\n" + W.history_text(history)[-3000:] + "\n\nNow: " + q
    errors = []
    for fn in (_vision_groq, _vision_gemini):
        try:
            text = fn(url, q)
        except A.DailyLimit as e:
            errors.append(e)
            continue
        except Exception as e:  # network trouble or a bad answer -> try the backup
            errors.append(e)
            continue
        text = re.sub(r"(?s)<think>.*?</think>", "", text or "").strip()
        if text:
            return text, fn.provider
    if errors and all(isinstance(e, A.DailyLimit) for e in errors):
        raise A.DailyLimit("The free picture-reading limit is used up for now. Please try again later.")
    raise MediaError("The picture-reading service did not answer just now. Please try again in a minute.")


def _post(url, **kw):
    resp = None
    for attempt in range(2):
        try:
            resp = requests.post(url, timeout=90, **kw)
        except requests.RequestException:
            resp = None
            continue
        if resp.status_code in (500, 502, 503) and attempt == 0:
            time.sleep(1)
            continue
        break
    if resp is None:
        raise MediaError("no connection")
    if resp.status_code == 429:
        raise A.DailyLimit("limit")
    if resp.status_code != 200:
        raise MediaError(f"code {resp.status_code}")
    return resp.json()


def _vision_groq(url, q, system=None, tokens=1500):
    key = A.GROQ_KEY.read_text(encoding="utf-8-sig").strip()
    body = {"model": VISION_MODEL, "temperature": 0.2 if system is None else 0, "max_completion_tokens": tokens,
            "messages": [{"role": "system", "content": system or VISION_SYS},
                         {"role": "user", "content": [{"type": "text", "text": q},
                                                      {"type": "image_url", "image_url": {"url": url}}]}]}
    return _post(VISION_URL, headers={"Authorization": f"Bearer {key}"}, json=body)["choices"][0]["message"]["content"]


_vision_groq.provider = "groq " + VISION_MODEL.split("/")[-1]


def _vision_gemini(url, q, system=None, tokens=None):
    kf = Path.home() / ".gemini" / "api_key.txt"
    if not kf.exists():
        raise MediaError("no gemini key")
    key = kf.read_text(encoding="utf-8-sig").strip()
    body = {"systemInstruction": {"parts": [{"text": system or VISION_SYS}]},
            "contents": [{"parts": [{"text": q}, {"inline_data": {"mime_type": "image/jpeg",
                                                                  "data": url.split(",", 1)[1]}}]}]}
    j = _post(GEMINI_URL.format(m=GEMINI_VISION), headers={"x-goog-api-key": key}, json=body)
    return "".join(p.get("text", "") for p in j["candidates"][0]["content"]["parts"])


_vision_gemini.provider = "gemini " + GEMINI_VISION


# =================================================================================================================
# 7. SCANNED PDF PAGE -> TEXT (23 Dec: a screenshot saved as PDF was refused with "run OCR yourself")
# =================================================================================================================
OCR_SYS = ("You copy text from a picture of a document page. Write out ALL the text on the page exactly as shown, top to "
           "bottom. Keep table rows on one line each, with the columns separated by ' | '. Copy every number exactly, with "
           "its commas and brackets. Do not explain, summarise, translate or add anything. If a word cannot be read, "
           "write [unclear]. If the page has no text, write [no text].")


def read_page_text(png_path):
    """Copy the text from one page picture (a scanned PDF page). Vision model first (good with tables and
    screenshots), the local Tesseract program as the offline backup. Returns '' when nothing could read it."""
    try:
        url = image_data_url(png_path, max_side=2000)
    except Exception:
        return ""
    if A.GROQ_KEY.exists():
        for fn in (_vision_groq, _vision_gemini):
            try:
                text = fn(url, "Copy all the text on this page.", system=OCR_SYS, tokens=4000)
            except Exception:
                continue
            text = re.sub(r"(?s)<think>.*?</think>", "", text or "").strip()
            if text and text != "[no text]":
                return text
    return _tesseract(png_path)


def _tesseract(png_path):
    exe = Path(r"C:/Program Files/Tesseract-OCR/tesseract.exe")
    if not exe.exists():
        return ""
    import subprocess
    try:
        out = subprocess.run([str(exe), str(png_path), "stdout", "--psm", "6"], capture_output=True, timeout=120)
        return out.stdout.decode("utf-8", "replace").strip()
    except Exception:
        return ""
