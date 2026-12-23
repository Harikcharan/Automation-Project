"""
ICAI rule book benchmark (S3, parts 3a-3d): which way of CUTTING, EMBEDDING, SEARCHING and STORING
the ICAI study material finds the right paragraph for an accountant's question?

One script does everything:
    .venv/Scripts/python scripts/icai_retrieval.py                 # all steps (skips finished work), then dashboard
    .venv/Scripts/python scripts/icai_retrieval.py --dashboard     # only rebuild and open the dashboard

Steps
  1. Question set (the answer key): about 100 accounting questions, each linked to the ICAI page and an
     exact quote that answers it. Split into a practice set (tuning) and an exam set (final scores).
  2. 3a x 3b grid: every chunking method x every embedding model, meaning (vector) search, whole library.
  3. 3c search methods on the best pair: vector, keyword (BM25), hybrid, hybrid + re-ranker.
  4. 3d storage: the same chunks stored in each free vector database (speed, size, same answers?).
  5. Scores, statistics (Wilcoxon + McNemar, Holm correction) and the dashboard with full evidence.

Heavy work runs in .venv-rag (sentence-transformers, chromadb, faiss, lancedb, qdrant, bm25s),
one tool at a time, through a subprocess of this same script.
"""
import argparse
import csv
import json
import math
import os
import random
import re
import subprocess
import sys
import time
import webbrowser
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
QUICK = PROJECT / "results" / "rulebook" / "quick_text.jsonl"       # PyMuPDF text of every page (S3 parsing winner)
QDIR = PROJECT / "data" / "icai_questions"
RES = PROJECT / "results" / "rulebook" / "retrieval"
REPORT = PROJECT / "reports" / "icai_retrieval_dashboard.html"
RAG_PY = PROJECT / ".venv-rag" / "Scripts" / "python.exe"
SEED = 42


# =====================================================================================
# 1. THE LIBRARY (PyMuPDF text, one record per page)
# =====================================================================================
def load_pages():
    with open(QUICK, encoding="utf-8") as f:
        return [json.loads(l) for l in f]


def paper_of(p):
    """Short paper label, e.g. 'Inter P1 Advanced Accounting'."""
    c = {"Foundation Course": "Foundation", "Intermediate Course": "Inter", "Final Course": "Final"}[p["course"]]
    return f"{c} · {p['paper'] or 'General'}"


# =====================================================================================
# 2. QUESTION SET (answer key)
#    Questions are spread by how much each paper matters to an accounting automation system.
# =====================================================================================
QUOTA = {   # (course, paper prefix): number of questions
    ("Foundation Course", "Paper-1 Accounting"): 12,
    ("Intermediate Course", "Paper-1 Advanced Accounting"): 16,
    ("Final Course", "Paper-1 Financial Reporting"): 16,
    ("Intermediate Course", "Section B Goods and Services Tax"): 10,
    ("Final Course", "Paper-5 Indirect Tax Laws"): 6,
    ("Intermediate Course", "Section A Income-tax Law"): 6,
    ("Final Course", "Paper-4 Direct Tax Laws"): 4,
    ("Intermediate Course", "Paper-2 Corporate and Other Laws"): 5,
    ("Foundation Course", "Paper-2 Business Laws"): 3,
    ("Intermediate Course", "Paper-5 Auditing and Ethics"): 3,
    ("Final Course", "Paper-3 Advanced Auditing"): 3,
    ("Intermediate Course", "Paper-4 Cost and Management Accounting"): 4,
    ("Intermediate Course", "Section A Financial Management"): 3,
    ("Final Course", "Paper-2 Advanced Financial Management"): 3,
    ("Foundation Course", "Paper-3 Quantitative Aptitude"): 2,
    ("Foundation Course", "Paper-4 Business Economics"): 2,
    ("Intermediate Course", "Section B Strategic Management"): 2,
}
SKIP_FILES = re.compile(r"initial pages|model test|question paper|suggested answer|annexure|index|glossary|appendix", re.I)
PRACTICE_SHARE = 0.3      # 30% practice (for tuning), 70% exam (final scores)


def pick_question_pages(spare=1.6):
    """Candidate pages for question writing: text-rich body pages, drawn at random per paper (seed 42)."""
    rng = random.Random(SEED)
    pages = load_pages()
    out = []
    for (course, prefix), n in QUOTA.items():
        pool = [p for p in pages if p["course"] == course and p["paper"].startswith(prefix)
                and not SKIP_FILES.search(p["file"]) and p["page"] > 3 and 1500 <= len(p["text"]) <= 6000
                and p["text"].count("?") < 6]
        by_file = defaultdict(list)
        for p in pool:
            by_file[p["file"]].append(p)
        files = sorted(by_file)
        rng.shuffle(files)
        chosen, i = [], 0
        while len(chosen) < math.ceil(n * spare) and any(by_file.values()):   # one page per chapter, round robin
            f = files[i % len(files)]
            if by_file[f]:
                chosen.append(by_file[f].pop(rng.randrange(len(by_file[f]))))
            i += 1
        out += [{"cid": f"C{len(out) + k + 1:03d}", "quota": n, "group": f"{course}|{prefix}", **p} for k, p in enumerate(chosen)]
    (QDIR / "candidates").mkdir(parents=True, exist_ok=True)
    for c in out:
        (QDIR / "candidates" / f"{c['cid']}.txt").write_text(
            f"CANDIDATE {c['cid']} | {c['course']} | {c['paper']} | {c['file']} | PDF page {c['page']}\n\n{c['text']}", encoding="utf-8")
    with open(QDIR / "candidates.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["cid", "group", "quota", "course", "paper", "file", "page"])
        w.writeheader()
        for c in out:
            w.writerow({k: c[k] for k in w.fieldnames})
    print(f"{len(out)} candidate pages for {sum(QUOTA.values())} questions -> {QDIR / 'candidates'}")
    return out


def norm_tokens(text):
    text = text.lower().replace("`", " ").replace("₹", " ")
    text = re.sub(r"(?<=\d),(?=\d)", "", text)
    return re.findall(r"[a-z0-9]+(?:\.\d+)?", text)


def evidence_in(evidence, text, share=0.6):
    """True when the text contains a run of at least 60% of the evidence quote's words, in order.
    This is how a chunk is judged 'relevant': it must carry the answer itself, not just the topic."""
    ev = norm_tokens(evidence)
    if not ev:
        return False
    hay = " " + " ".join(norm_tokens(text)) + " "
    L = max(4, math.ceil(len(ev) * share)) if len(ev) >= 4 else len(ev)
    return any(" " + " ".join(ev[i:i + L]) + " " in hay for i in range(len(ev) - L + 1))


def build_question_set():
    """Merge the drafted questions, check every quote really is on its page, split practice / exam."""
    pages = {(p["file"], p["page"]): p for p in load_pages()}
    qs, problems = [], []
    for f in sorted((QDIR / "drafts").glob("*.json")):
        for q in json.loads(f.read_text(encoding="utf-8")):
            p = pages.get((q["file"], int(q["page"])))
            if p is None:
                problems.append(f"{q.get('question')}: page not found")
            elif not evidence_in(q["evidence"], p["text"], share=1.0):
                problems.append(f"{q['question']}: quote not found on {q['file']} p{q['page']}")
            else:
                qs.append({**q, "page": int(q["page"]), "course": p["course"], "paper": p["paper"]})
    rng = random.Random(SEED)
    by_group = defaultdict(list)
    for q in qs:
        by_group[(q["course"], q["paper"])].append(q)
    final = []
    for g in sorted(by_group):
        items = by_group[g]
        rng.shuffle(items)
        k = round(len(items) * PRACTICE_SHARE)
        final += [{**q, "split": "practice" if i < k else "exam"} for i, q in enumerate(items)]
    for i, q in enumerate(sorted(final, key=lambda q: (q["course"], q["paper"], q["file"], q["page"])), 1):
        q["qid"] = f"Q{i:03d}"
    final.sort(key=lambda q: q["qid"])
    (QDIR / "questions.json").write_text(json.dumps(final, indent=1, ensure_ascii=False), encoding="utf-8")
    with open(QDIR / "questions_for_review.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["qid", "split", "type", "course", "paper", "file", "pdf_page", "question", "short_answer", "evidence_quote", "your_check (ok / fix)"])
        for q in final:
            w.writerow([q["qid"], q["split"], q["type"], q["course"], q["paper"], q["file"], q["page"], q["question"], q["answer"], q["evidence"], ""])
    print(f"{len(final)} questions ({sum(q['split'] == 'exam' for q in final)} exam, "
          f"{sum(q['split'] == 'practice' for q in final)} practice); {len(problems)} rejected")
    for p in problems:
        print("  rejected:", p)
    return final


def load_questions():
    return json.loads((QDIR / "questions.json").read_text(encoding="utf-8"))


def check_draft(path):
    """Used while writing questions: every quote must be found, word for word, on its page."""
    pages = {(p["file"], p["page"]): p for p in load_pages()}
    qs = json.loads(Path(path).read_text(encoding="utf-8"))
    bad = 0
    for q in qs:
        p = pages.get((q["file"], int(q["page"])))
        ok = p is not None and evidence_in(q["evidence"], p["text"], share=1.0)
        n = len(norm_tokens(q["evidence"]))
        msg = "OK " if ok and 10 <= n <= 60 else "BAD"
        bad += msg == "BAD"
        print(f"{msg} {q.get('cid', '?')} words={n:3d} {q['question'][:80]}" + ("" if ok else "  <- quote not found on page"))
    print(f"{len(qs)} questions, {bad} need fixing")

# =====================================================================================
# 3. CLEAN TEXT (same for every chunking method = fair)
#    Lines repeated on many pages of a chapter (running headers, the ICAI copyright footer) are removed.
# =====================================================================================
def documents():
    """One document per PDF: a list of (page, line) after removing headers and footers."""
    by_file = defaultdict(list)
    meta = {}
    for p in load_pages():
        by_file[p["file"]].append(p)
        meta[p["file"]] = {"course": p["course"], "paper": p["paper"]}
    docs = []
    for f, pages in by_file.items():
        pages.sort(key=lambda p: p["page"])
        shape = lambda l: re.sub(r"\d+", "#", l.strip().lower())
        seen = Counter(s for p in pages for s in {shape(l) for l in p["text"].splitlines() if l.strip()})
        cut = max(3, 0.3 * len(pages))
        lines = [(p["page"], " ".join(l.split())) for p in pages for l in p["text"].splitlines()
                 if l.strip() and seen[shape(l)] < cut and not re.fullmatch(r"[\d.\s]+", l.strip())
                 and "institute of chartered accountants of india" not in l.lower()]
        if lines:
            title = re.sub(r"^\d+\s*-\s*|\s*\[[^\]]*\]$", "", Path(f).stem)
            docs.append({"file": f, "title": title, **meta[f], "lines": lines})
    return docs


# =====================================================================================
# 4. CHUNKING METHODS (3a)  - every method aims at about 250 words, so embedding models (512 tokens) see it all
# =====================================================================================
TARGET, OVERLAP = 250, 50
CHUNKERS = {
    "fixed": "Fixed size: 250-word windows, 50-word overlap",
    "paragraph": "Paragraph-aware: whole paragraphs packed up to 250 words",
    "structure": "Structure-aware: ICAI headings and illustrations kept whole, heading added to each chunk",
    "semantic": "Semantic: cut where the topic changes (sentence meaning jumps)",
}
SENT_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z(\"'“])")
H_NUM = re.compile(r"^\d{1,2}(\.\d{1,2}){0,3}\.?\s+[A-Z(][^.]{2,90}$")
H_ILL = re.compile(r"^(illustration|example|case study|case scenario)\s*[-–:]?\s*\d*", re.I)
H_SOL = re.compile(r"^(solution|answer|working notes?)\b", re.I)


def _chunk(doc, parts, extra=None):
    """parts = list of (page, text). Returns a chunk record."""
    text = " ".join(t for _, t in parts).strip()
    return {"file": doc["file"], "course": doc["course"], "paper": doc["paper"],
            "pages": sorted({p for p, _ in parts}), "text": (extra + "\n" if extra else "") + text, "words": len(text.split())}


def paragraphs(doc):
    """Join printed lines into paragraphs: a paragraph ends at a full stop / colon or a short line."""
    lens = sorted(len(t) for _, t in doc["lines"])
    short = 0.6 * lens[len(lens) // 2] if lens else 0
    paras, cur = [], []
    for i, (p, t) in enumerate(doc["lines"]):
        cur.append((p, t))
        nxt = doc["lines"][i + 1][1] if i + 1 < len(doc["lines"]) else ""
        if t.endswith((".", ":", "?", ";")) or len(t) < short or re.match(r"^(\(?[a-z0-9ivx]{1,4}[).]|[•●▪\-–])\s", nxt):
            paras.append(cur)
            cur = []
    if cur:
        paras.append(cur)
    return paras


def pack(doc, units, extra=None, limit=TARGET):
    """Greedy: add whole units (lists of (page, text)) until the limit; split units that are too long by sentence."""
    out, cur, n = [], [], 0
    for u in units:
        w = sum(len(t.split()) for _, t in u)
        if w > limit:                                   # long unit: break into sentences first
            if cur:
                out.append(_chunk(doc, cur, extra))
                cur, n = [], 0
            sents = [(p, s) for p, t in u for s in SENT_SPLIT.split(t)]
            for p, s in sents:
                sw = len(s.split())
                if n + sw > limit and cur:
                    out.append(_chunk(doc, cur, extra))
                    cur, n = [], 0
                cur.append((p, s))
                n += sw
            continue
        if n + w > limit and cur:
            out.append(_chunk(doc, cur, extra))
            cur, n = [], 0
        cur += u
        n += w
    if cur:
        out.append(_chunk(doc, cur, extra))
    return out


def chunk_fixed(doc):
    words = [(p, w) for p, t in doc["lines"] for w in t.split()]
    step = TARGET - OVERLAP
    return [_chunk(doc, [(p, w) for p, w in words[i:i + TARGET]]) for i in range(0, max(1, len(words) - OVERLAP), step)]


def chunk_paragraph(doc):
    return pack(doc, paragraphs(doc))


def chunk_structure(doc):
    """Sections start at numbered or capital headings and at illustrations; a solution stays with its illustration."""
    sections, base, head, cur, is_ill = [], "", "", [], False
    for para in paragraphs(doc):
        first = para[0][1]
        words = len(first.split())
        heading = bool(words <= 14 and (H_NUM.match(first) or (first.isupper() and words >= 2 and sum(c.isalpha() for c in first) > 5)))
        ill = bool(H_ILL.match(first))
        if (heading or ill) and not H_SOL.match(first):
            if cur:
                sections.append((head, cur, is_ill))
            if heading:
                base = head = first[:90]
            else:
                head = f"{base} > {first[:60]}" if base else first[:60]
            cur, is_ill = [], ill
        cur.append(para)
    if cur:
        sections.append((head, cur, is_ill))
    out, small = [], []
    for head, paras, ill in sections:
        prefix = f"{doc['title']} > {head}" if head else doc["title"]
        words = sum(len(t.split()) for para in paras for _, t in para)
        if words < 60 and not ill:                        # tiny section: merge with the next one
            small += paras
            continue
        out += pack(doc, small + paras, extra=prefix, limit=400 if ill else TARGET)
        small = []
    if small:
        out += pack(doc, small, extra=doc["title"])
    return out


def chunk_semantic(doc, model):
    """Sentences grouped until the meaning of the next sentence jumps (top 15% of jumps in this document)."""
    import numpy as np
    text_units = []
    for para in paragraphs(doc):
        joined = " ".join(t for _, t in para)
        page = para[0][0]
        text_units += [(page, s) for s in SENT_SPLIT.split(joined) if s.strip()]
    if len(text_units) < 3:
        return pack(doc, [[u] for u in text_units])
    emb = model.encode([s for _, s in text_units], batch_size=64, normalize_embeddings=True, show_progress_bar=False)
    dist = 1 - (emb[:-1] * emb[1:]).sum(1)
    cut = float(np.percentile(dist, 85))
    groups, cur, n = [], [text_units[0]], len(text_units[0][1].split())
    for i in range(1, len(text_units)):
        w = len(text_units[i][1].split())
        if (dist[i - 1] > cut and n >= 60) or n + w > TARGET:
            groups.append(cur)
            cur, n = [], 0
        cur.append(text_units[i])
        n += w
    groups.append(cur)
    return [_chunk(doc, g) for g in groups]


def make_chunks(name, library="test"):
    """Fixed, paragraph and structure cut the whole library at once (seconds).
    Semantic needs a model for every sentence, so it cuts the test library first; the rest of the
    library is cut only if semantic wins ('full'), APPENDED so existing chunk ids stay valid."""
    out_path = RES / "chunks" / f"{name}.jsonl"
    meta_path = RES / "chunks" / f"{name}.meta.json"
    old = json.loads(meta_path.read_text()) if meta_path.exists() else None
    if old and (name != "semantic" or library == "test" or old.get("library") == "full"):
        print(f"[chunk {name}] already done")
        return
    t0 = time.perf_counter()
    model = None
    docs = documents()
    prev = []
    if name == "semantic":
        from sentence_transformers import SentenceTransformer
        import torch
        torch.set_num_threads(12)
        model = SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2", device="cpu")
        test_files = {q["file"] for q in load_questions()}
        if library == "test":
            docs = [d for d in docs if d["file"] in test_files]
        else:
            prev = load_chunks(name)
            docs = [d for d in docs if d["file"] not in test_files]
    chunks = []
    for i, d in enumerate(docs, 1):
        chunks += {"fixed": chunk_fixed, "paragraph": chunk_paragraph, "structure": chunk_structure}[name](d) if model is None else chunk_semantic(d, model)
        if i % 50 == 0:
            print(f"  [chunk {name}] {i}/{len(docs)} files, {len(chunks)} chunks", flush=True)
    chunks = [{k: v for k, v in c.items() if k != "id"} for c in prev] + [c for c in chunks if c["words"] >= 5]
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        for i, c in enumerate(chunks):
            f.write(json.dumps({"id": i, **c}, ensure_ascii=False) + "\n")
    secs = time.perf_counter() - t0 + (old["seconds"] if old else 0)
    meta_path.write_text(json.dumps({"chunks": len(chunks), "seconds": secs, "library": "full" if name != "semantic" else library,
        "avg_words": sum(c["words"] for c in chunks) / len(chunks)}), encoding="utf-8")
    print(f"[chunk {name}] {len(chunks)} chunks in {secs / 60:.1f} min")


def load_chunks(name):
    with open(RES / "chunks" / f"{name}.jsonl", encoding="utf-8") as f:
        return [json.loads(l) for l in f]


# =====================================================================================
# 5. EMBEDDING MODELS (3b) and vector search
# =====================================================================================
MODELS = {   # key: (Hugging Face name, query prefix, passage prefix, size note)
    "minilm": ("sentence-transformers/all-MiniLM-L6-v2", "", "", "22M parameters, 384 dims, reads 256 tokens"),
    "bge-small": ("BAAI/bge-small-en-v1.5", "Represent this sentence for searching relevant passages: ", "", "33M, 384 dims, 512 tokens"),
    "bge-base": ("BAAI/bge-base-en-v1.5", "Represent this sentence for searching relevant passages: ", "", "110M, 768 dims, 512 tokens"),
    "e5-base": ("intfloat/e5-base-v2", "query: ", "passage: ", "110M, 768 dims, 512 tokens"),
    "nomic": ("nomic-ai/nomic-embed-text-v1.5", "search_query: ", "search_document: ", "137M, 768 dims, 8192 tokens (512 used)"),
}
TOPK = 50


def _patch_nomic():
    """nomic's own model code calls get_extended_attention_mask, which transformers 5 removed.
    Put the old (encoder, non-causal) version back so the model runs unchanged."""
    import torch
    from transformers import PreTrainedModel
    if hasattr(PreTrainedModel, "get_extended_attention_mask"):
        return

    def get_extended_attention_mask(self, attention_mask, input_shape=None, device=None, dtype=None):
        dtype = dtype or getattr(self, "dtype", torch.float32)
        ext = attention_mask[:, None, None, :] if attention_mask.dim() == 2 else attention_mask[:, None, :, :]
        ext = ext.to(dtype=dtype)
        return (1.0 - ext) * torch.finfo(dtype).min

    PreTrainedModel.get_extended_attention_mask = get_extended_attention_mask


def load_model(key):
    import torch
    from sentence_transformers import SentenceTransformer
    torch.set_num_threads(12)
    if key == "nomic":
        _patch_nomic()
    m = SentenceTransformer(MODELS[key][0], device="cpu", trust_remote_code=(key == "nomic"))
    if m.max_seq_length > 512:
        m.max_seq_length = 512
    return m


def library_ids(chunks, library):
    """'test' = every chunk of the 99 chapters that hold an answer (5,643 pages: the hardest wrong answers
    sit in the same chapter). 'full' = the whole ICAI library (25,984 pages)."""
    if library == "full":
        return list(range(len(chunks)))
    files = {q["file"] for q in load_questions()}
    return [i for i, c in enumerate(chunks) if c["file"] in files]


def embed(model_key, chunker, library="test"):
    """Embed every chunk of the library with one model (saved, so it is done only once)."""
    import numpy as np
    out = RES / "emb" / f"{model_key}__{chunker}__{library}.npy"
    if out.exists():
        print(f"[embed {model_key} x {chunker} ({library})] already done")
        return
    chunks = load_chunks(chunker)
    ids = library_ids(chunks, library)
    m = load_model(model_key)
    _, _, pp, _ = MODELS[model_key]
    texts = [pp + chunks[i]["text"] for i in ids]
    order = sorted(range(len(texts)), key=lambda i: len(texts[i]))          # similar lengths together = faster
    vecs = np.zeros((len(texts), m.get_sentence_embedding_dimension()), dtype=np.float16)
    # checkpoint: save progress after every block, so a shutdown / sleep loses at most one block
    out.parent.mkdir(parents=True, exist_ok=True)
    part, part_info = out.with_suffix(".partial.npy"), out.with_suffix(".partial.json")
    start, prev_secs = 0, 0.0
    if part.exists() and part_info.exists():
        info = json.loads(part_info.read_text(encoding="utf-8"))
        if info.get("total") == len(texts):
            vecs = np.load(part)
            start, prev_secs = info["done"], info["seconds"]
            print(f"  [embed {model_key} x {chunker}] resuming at {start}/{len(texts)} chunks", flush=True)
    t0, step = time.perf_counter(), 2048
    for s in range(start, len(order), step):
        idx = order[s:s + step]
        vecs[idx] = m.encode([texts[i] for i in idx], batch_size=32, normalize_embeddings=True, show_progress_bar=False)
        done = min(s + step, len(order))
        el = time.perf_counter() - t0
        np.save(part, vecs)
        part_info.write_text(json.dumps({"total": len(texts), "done": done, "seconds": prev_secs + el}), encoding="utf-8")
        print(f"  [embed {model_key} x {chunker}] {done}/{len(order)} chunks, {(prev_secs + el) / 60:.1f} min, about {el / (done - start) * (len(order) - done) / 60:.0f} min left", flush=True)
    np.save(out, vecs)
    np.save(out.with_suffix(".ids.npy"), np.array(ids, dtype=np.int32))
    part.unlink(missing_ok=True)
    part_info.unlink(missing_ok=True)
    secs = prev_secs + time.perf_counter() - t0
    out.with_suffix(".meta.json").write_text(json.dumps({"chunks": len(texts), "seconds": secs,
        "ms_per_chunk": secs / len(texts) * 1000}), encoding="utf-8")
    print(f"[embed {model_key} x {chunker} ({library})] {len(texts)} chunks in {secs / 60:.1f} min")


def load_emb(model_key, chunker, library):
    import numpy as np
    p = RES / "emb" / f"{model_key}__{chunker}__{library}.npy"
    return np.load(p).astype(np.float32), np.load(p.with_suffix(".ids.npy"))


def save_run(name, results, scores, extra):
    (RES / "runs").mkdir(parents=True, exist_ok=True)
    (RES / "runs" / f"{name}.json").write_text(json.dumps({"name": name, **extra, "results": results, "scores": scores}), encoding="utf-8")


def vector_search(model_key, chunker, library="test"):
    """Meaning search: cosine similarity between the question and every chunk (exact, no index)."""
    import numpy as np
    name = f"vec__{model_key}__{chunker}" + ("__full" if library == "full" else "")
    if (RES / "runs" / f"{name}.json").exists():
        print(f"[search {name}] already done")
        return
    E, ids = load_emb(model_key, chunker, library)
    qs = load_questions()
    m = load_model(model_key)
    t0 = time.perf_counter()
    Q = m.encode([MODELS[model_key][1] + q["question"] for q in qs], normalize_embeddings=True)
    t_embed = time.perf_counter() - t0
    t0 = time.perf_counter()
    S = Q @ E.T
    top = np.argsort(-S, axis=1)[:, :TOPK]
    t_search = time.perf_counter() - t0
    save_run(name, {q["qid"]: [int(ids[i]) for i in top[k]] for k, q in enumerate(qs)},
             {q["qid"]: [round(float(S[k, i]), 4) for i in top[k]] for k, q in enumerate(qs)},
             {"method": "vector", "model": model_key, "chunker": chunker, "library": library, "searched": len(ids),
              "query_ms": (t_embed + t_search) / len(qs) * 1000})
    print(f"[search {name}] done")


# =====================================================================================
# 6. SEARCH METHODS (3c): keyword, hybrid, re-ranker
# =====================================================================================
RERANKERS = {
    "ms-marco-minilm": ("cross-encoder/ms-marco-MiniLM-L-6-v2", "22M parameters, trained on web search"),
    "bge-reranker-base": ("BAAI/bge-reranker-base", "278M parameters, general re-ranker"),
}


def bm25_search(chunker, library="test"):
    """Keyword search (BM25): scores chunks by shared words, rare words count more."""
    import bm25s
    name = f"bm25__{chunker}" + ("__full" if library == "full" else "")
    if (RES / "runs" / f"{name}.json").exists():
        print(f"[search {name}] already done")
        return
    chunks, qs = load_chunks(chunker), load_questions()
    ids = library_ids(chunks, library)
    t0 = time.perf_counter()
    r = bm25s.BM25()
    r.index(bm25s.tokenize([chunks[i]["text"] for i in ids], stopwords="en", show_progress=False), show_progress=False)
    t_index = time.perf_counter() - t0
    t0 = time.perf_counter()
    docs, scores = r.retrieve(bm25s.tokenize([q["question"] for q in qs], stopwords="en", show_progress=False), k=TOPK, show_progress=False)
    t_q = time.perf_counter() - t0
    save_run(name, {q["qid"]: [int(ids[i]) for i in docs[k]] for k, q in enumerate(qs)},
             {q["qid"]: [round(float(s), 4) for s in scores[k]] for k, q in enumerate(qs)},
             {"method": "bm25", "model": None, "chunker": chunker, "library": library, "searched": len(ids),
              "index_seconds": t_index, "query_ms": t_q / len(qs) * 1000})
    print(f"[search {name}] done")


def fuse(runs, weights, k=60):
    """Reciprocal rank fusion: each list gives 1/(k + rank); weighted sum decides the new order."""
    out = {}
    for qid in runs[0]["results"]:
        s = defaultdict(float)
        for run, w in zip(runs, weights):
            for rank, cid in enumerate(run["results"][qid], 1):
                s[cid] += w / (k + rank)
        best = sorted(s.items(), key=lambda x: -x[1])[:TOPK]
        out[qid] = ([c for c, _ in best], [round(v, 6) for _, v in best])
    return out


def rerank(reranker_key, base_run):
    """Re-ranker: a second model reads the question and each of the top 30 chunks together and re-orders them."""
    from sentence_transformers import CrossEncoder
    import torch
    torch.set_num_threads(8)
    base = json.loads((RES / "runs" / f"{base_run}.json").read_text(encoding="utf-8"))
    name = f"rerank__{reranker_key}__{base_run}"
    if (RES / "runs" / f"{name}.json").exists():
        print(f"[rerank {name}] already done")
        return
    chunks, qs = load_chunks(base["chunker"]), {q["qid"]: q for q in load_questions()}
    ce = CrossEncoder(RERANKERS[reranker_key][0], device="cpu", max_length=512)
    results, scores, t0 = {}, {}, time.perf_counter()
    for n, (qid, ids) in enumerate(base["results"].items(), 1):
        top = ids[:30]
        sc = ce.predict([(qs[qid]["question"], chunks[i]["text"]) for i in top], batch_size=16, show_progress_bar=False)
        order = sorted(range(len(top)), key=lambda j: -float(sc[j]))
        results[qid] = [top[j] for j in order] + ids[30:]
        scores[qid] = [round(float(sc[j]), 4) for j in order]
        if n % 20 == 0:
            print(f"  [rerank {reranker_key}] {n}/{len(base['results'])} questions", flush=True)
    secs = time.perf_counter() - t0
    save_run(name, results, scores, {"method": f"hybrid + {reranker_key}", "model": base["model"], "chunker": base["chunker"],
                                     "library": base.get("library", "test"),
                                     "reranker": reranker_key, "query_ms": base.get("query_ms", 0) + secs / len(qs) * 1000})
    print(f"[rerank {name}] done in {secs / 60:.1f} min")


# =====================================================================================
# 7. STORAGE (3d): the same vectors in each free vector database
# =====================================================================================
STORES = {
    "numpy": "Plain matrix in memory, exact search (baseline, no database)",
    "faiss-flat": "FAISS (Meta), exact search index",
    "faiss-hnsw": "FAISS (Meta), HNSW graph index (fast, approximate)",
    "chroma": "ChromaDB, local database with HNSW index and metadata",
    "lancedb": "LanceDB, local column-store database",
    "qdrant": "Qdrant, local mode with HNSW index and metadata",
}


def dir_mb(p):
    return sum(f.stat().st_size for f in Path(p).rglob("*") if f.is_file()) / 1e6 if Path(p).exists() else 0.0


def storage_test(store, model_key, chunker):
    """Build the store, then time 100 single-question searches; compare top 10 with exact search."""
    import numpy as np
    name = f"store__{store}"
    if (RES / "runs" / f"{name}.json").exists():
        print(f"[store {store}] already done")
        return
    E, ids = load_emb(model_key, chunker, "full")               # the store holds the WHOLE library
    chunks, qs = load_chunks(chunker), load_questions()
    chunks = [chunks[i] for i in ids]
    m = load_model(model_key)
    Q = m.encode([MODELS[model_key][1] + q["question"] for q in qs], normalize_embeddings=True).astype(np.float32)
    meta = [{"file": c["file"], "course": c["course"], "paper": c["paper"], "pages": ",".join(map(str, c["pages"]))} for c in chunks]
    path = RES / "store" / store
    import shutil
    shutil.rmtree(path, ignore_errors=True)
    path.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()
    if store == "numpy":
        np.save(path / "vectors.npy", E)
        search = lambda q: list(np.argsort(-(E @ q))[:10])
    elif store.startswith("faiss"):
        import faiss
        idx = faiss.IndexFlatIP(E.shape[1]) if store == "faiss-flat" else faiss.IndexHNSWFlat(E.shape[1], 32, faiss.METRIC_INNER_PRODUCT)
        idx.add(E)
        faiss.write_index(idx, str(path / "index.faiss"))
        search = lambda q: [int(i) for i in idx.search(q[None, :], 10)[1][0]]
    elif store == "chroma":
        import chromadb
        cl = chromadb.PersistentClient(path=str(path))
        col = cl.create_collection("icai", metadata={"hnsw:space": "cosine"})
        for s in range(0, len(E), 4000):
            col.add(ids=[str(i) for i in range(s, min(s + 4000, len(E)))], embeddings=E[s:s + 4000].tolist(),
                    documents=[c["text"] for c in chunks[s:s + 4000]], metadatas=meta[s:s + 4000])
        search = lambda q: [int(i) for i in col.query(query_embeddings=[q.tolist()], n_results=10)["ids"][0]]
    elif store == "lancedb":
        import lancedb
        db = lancedb.connect(str(path))
        tbl = db.create_table("icai", data=[{"id": i, "vector": E[i].tolist(), "text": chunks[i]["text"], **meta[i]} for i in range(len(E))])
        search = lambda q: [int(r["id"]) for r in tbl.search(q.tolist()).metric("cosine").limit(10).to_list()]
    elif store == "qdrant":
        from qdrant_client import QdrantClient, models
        cl = QdrantClient(path=str(path))
        cl.create_collection("icai", vectors_config=models.VectorParams(size=E.shape[1], distance=models.Distance.COSINE))
        for s in range(0, len(E), 2000):
            cl.upsert("icai", points=[models.PointStruct(id=i, vector=E[i].tolist(), payload={**meta[i], "text": chunks[i]["text"]})
                                      for i in range(s, min(s + 2000, len(E)))])
        search = lambda q: [int(p.id) for p in cl.query_points("icai", query=q.tolist(), limit=10).points]
    build = time.perf_counter() - t0
    search(Q[0])                                            # warm-up
    t0, results = time.perf_counter(), {}
    for _ in range(3):
        for k, q in enumerate(qs):
            results[q["qid"]] = search(Q[k])
    q_ms = (time.perf_counter() - t0) / (3 * len(qs)) * 1000
    exact = {q["qid"]: list(np.argsort(-(E @ Q[k]))[:10]) for k, q in enumerate(qs)}
    agree = sum(len(set(results[q]) & set(map(int, exact[q]))) for q in results) / (10 * len(results))
    save_run(name, {q: [int(i) for i in v] for q, v in results.items()}, {}, {"method": "vector", "store": store,
             "model": model_key, "chunker": chunker, "build_seconds": build, "query_ms": q_ms, "disk_mb": dir_mb(path), "agreement": agree})
    print(f"[store {store}] build {build:.0f}s, {q_ms:.1f} ms/query, {dir_mb(path):.0f} MB, agreement {agree:.3f}")


# =====================================================================================
# 8. SCORING  - a retrieved chunk is RIGHT when it contains the answer quote (at least 60% of it, in order)
# =====================================================================================
KS = (1, 3, 5, 10)
_JUDGE = {}


def judge(run, chunks, qs):
    """Rank (1-10) of the first chunk that holds the answer, or None. Also: was the right PAGE in the top 5?"""
    out = {}
    for q in qs:
        ids = run["results"].get(q["qid"], [])[:10]
        rank = None
        for r, i in enumerate(ids, 1):
            key = (run["chunker"], q["qid"], i)
            if key not in _JUDGE:
                _JUDGE[key] = evidence_in(q["evidence"], chunks[i]["text"])
            if _JUDGE[key]:
                rank = r
                break
        page5 = any(chunks[i]["file"] == q["file"] and q["page"] in chunks[i]["pages"] for i in ids[:5])
        out[q["qid"]] = {"rank": rank, "page5": page5}
    return out


def metrics(j, qids):
    n = len(qids) or 1
    m = {f"r{k}": sum(1 for q in qids if j[q]["rank"] and j[q]["rank"] <= k) / n for k in KS}
    m["mrr"] = sum(1 / j[q]["rank"] for q in qids if j[q]["rank"]) / n
    m["page5"] = sum(j[q]["page5"] for q in qids) / n
    return m


def load_run(name):
    p = RES / "runs" / f"{name}.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def holm(ps):
    """Holm correction for many tests: the smallest p is multiplied by m, the next by m-1, ..."""
    order = sorted(range(len(ps)), key=lambda i: ps[i])
    adj, run = [0.0] * len(ps), 0.0
    for r, i in enumerate(order):
        run = max(run, min(1.0, (len(ps) - r) * ps[i]))
        adj[i] = run
    return adj


# =====================================================================================
# 9. RUNNING THE STEPS (one at a time, heavy ones inside .venv-rag)
# =====================================================================================
def run_step(*args):
    py = RAG_PY if RAG_PY.exists() else Path(sys.executable)
    print(f"\n=== {' '.join(args)} ===", flush=True)
    return subprocess.run([str(py), "-u", __file__, "--worker", *args], cwd=PROJECT).returncode


def worker(args):
    step = args[0]
    if step == "chunk":
        make_chunks(args[1], *args[2:])
    elif step == "embed":
        embed(args[1], args[2], *args[3:])
    elif step == "vsearch":
        vector_search(args[1], args[2], *args[3:])
    elif step == "bm25":
        bm25_search(args[1], *args[2:])
    elif step == "rerank":
        rerank(args[1], args[2])
    elif step == "store":
        storage_test(args[1], args[2], args[3])


def pick_best(names, qs, split="practice"):
    """Choose on the PRACTICE set (Recall@5, then MRR), so the exam set stays unseen."""
    qids = [q["qid"] for q in qs if q["split"] == split]
    best, best_m = None, None
    for n in names:
        run = load_run(n)
        if not run:
            continue
        m = metrics(judge(run, load_chunks_cached(run["chunker"]), qs), qids)
        if best is None or (m["r5"], m["mrr"]) > (best_m["r5"], best_m["mrr"]):
            best, best_m = n, m
    return best, best_m


_CHUNKS = {}


def load_chunks_cached(name):
    if name not in _CHUNKS:
        _CHUNKS[name] = load_chunks(name)
    return _CHUNKS[name]


def run_all():
    if not (QDIR / "questions.json").exists():
        sys.exit("No question set yet: data/icai_questions/questions.json")
    qs = load_questions()
    if os.name == "nt":                                      # keep Windows awake while this script runs
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)
    for c in CHUNKERS:                                       # 3a: cut the whole library four ways
        run_step("chunk", c)
    for c in CHUNKERS:                                       # keyword search needs no model
        run_step("bm25", c)
    # Stage 1 (3a): every chunking method with the two fast models -> best chunking (practice set)
    for mk in STAGE1_MODELS:
        for c in CHUNKERS:
            run_step("embed", mk, c)
            run_step("vsearch", mk, c)
    best_c = best_chunker(qs)
    print(f"\nStage 1 winner (chunking): {best_c}")
    # Stage 2 (3b): every embedding model on the winning chunking
    for mk in MODELS:
        run_step("embed", mk, best_c)
        run_step("vsearch", mk, best_c)
    best, bm = pick_best([f"vec__{mk}__{best_c}" for mk in MODELS], qs)
    _, mk, c = best.split("__")
    print(f"\nBest pair on the practice set: {mk} x {c}  (Recall@5 {bm['r5']:.2f}, MRR {bm['mrr']:.2f})")
    hyb = make_hybrids(mk, c, "")                            # 3c: hybrid, weight tuned on the practice set
    for rr in RERANKERS:
        run_step("rerank", rr, hyb)
    best_rr, _ = pick_best([f"rerank__{rr}__{hyb}" for rr in RERANKERS], qs)
    rr = best_rr.split("__")[1]
    # the winning setup on the WHOLE library (25,984 pages)
    if c == "semantic":
        run_step("chunk", "semantic", "full")
    run_step("embed", mk, c, "full")
    run_step("vsearch", mk, c, "full")
    run_step("bm25", c, "full")
    w = load_run(hyb)["vector_weight"]
    hyb_full = make_hybrids(mk, c, "__full", weights=(w,))
    run_step("rerank", rr, hyb_full)
    (RES / "selection.json").write_text(json.dumps({"best_pair": best, "model": mk, "chunker": c, "hybrid": hyb,
                                                    "reranker": rr, "hybrid_full": hyb_full}), encoding="utf-8")
    for s in STORES:                                         # 3d: storage of the whole library, one database at a time
        run_step("store", s, mk, c)


STAGE1_MODELS = ("minilm", "bge-small")


def best_chunker(qs):
    """Chunking method with the best average (Recall@5, MRR) over the stage-1 models, on the practice set."""
    qids = [q["qid"] for q in qs if q["split"] == "practice"]
    score = {}
    for c in CHUNKERS:
        ms = [metrics(judge(load_run(f"vec__{mk}__{c}"), load_chunks_cached(c), qs), qids) for mk in STAGE1_MODELS if load_run(f"vec__{mk}__{c}")]
        if ms:
            score[c] = (sum(m["r5"] for m in ms) / len(ms), sum(m["mrr"] for m in ms) / len(ms))
    return max(score, key=score.get)


def make_hybrids(mk, c, suffix, weights=(0.3, 0.5, 0.7)):
    """Hybrid = meaning search + keyword search merged by reciprocal rank fusion; best weight chosen on practice set."""
    vec, kw = load_run(f"vec__{mk}__{c}{suffix}"), load_run(f"bm25__{c}{suffix}")
    names = []
    for w in weights:
        name = f"hybrid{int(w * 10)}__{mk}__{c}{suffix}"
        fused = fuse([vec, kw], [w, 1 - w])
        save_run(name, {q: v[0] for q, v in fused.items()}, {q: v[1] for q, v in fused.items()},
                 {"method": "hybrid", "model": mk, "chunker": c, "vector_weight": w, "library": vec.get("library", "test"),
                  "query_ms": vec["query_ms"] + kw["query_ms"]})
        names.append(name)
    return pick_best(names, load_questions())[0]


# =====================================================================================
# 10. DASHBOARD
# =====================================================================================
MODEL_NAMES = {"minilm": "MiniLM-L6", "bge-small": "BGE small", "bge-base": "BGE base", "e5-base": "E5 base", "nomic": "Nomic embed"}
CHUNK_NAMES = {"fixed": "Fixed size", "paragraph": "Paragraph", "structure": "Structure", "semantic": "Semantic"}
RR_NAMES = {"ms-marco-minilm": "MS MARCO MiniLM", "bge-reranker-base": "BGE reranker"}
STORE_NAMES = {"numpy": "NumPy (exact)", "faiss-flat": "FAISS flat", "faiss-hnsw": "FAISS HNSW", "chroma": "ChromaDB", "lancedb": "LanceDB", "qdrant": "Qdrant"}


def label(run):
    c, m = CHUNK_NAMES.get(run["chunker"], run["chunker"]), MODEL_NAMES.get(run.get("model") or "", "")
    meth = run["method"]
    if meth == "vector":
        return f"Vector · {m} · {c}"
    if meth == "bm25":
        return f"Keyword BM25 · {c}"
    if meth == "hybrid":
        return f"Hybrid ({int(run['vector_weight'] * 100)}% vector) · {m} · {c}"
    return f"Hybrid + {RR_NAMES.get(run.get('reranker'), run.get('reranker'))} · {m} · {c}"


def score_payload():
    from icai_parsing import wilcoxon
    from invoice_parsing import mcnemar
    qs = load_questions()
    qids = {s: [q["qid"] for q in qs if s == "all" or q["split"] == s] for s in ("exam", "practice", "all")}
    sel = json.loads((RES / "selection.json").read_text(encoding="utf-8")) if (RES / "selection.json").exists() else {}
    runs, judged = {}, {}
    for p in sorted((RES / "runs").glob("*.json")) if (RES / "runs").exists() else []:
        r = json.loads(p.read_text(encoding="utf-8"))
        if r["name"].startswith("store__"):
            continue
        j = judge(r, load_chunks_cached(r["chunker"]), qs)
        judged[r["name"]] = j
        runs[r["name"]] = {"name": r["name"], "label": label(r), "method": r["method"], "model": r.get("model"), "chunker": r["chunker"],
                           "library": r.get("library", "test"), "searched": r.get("searched"), "query_ms": r.get("query_ms"),
                           "vector_weight": r.get("vector_weight"), "reranker": r.get("reranker"),
                           "m": {s: metrics(j, qids[s]) for s in qids}, "ranks": [j[q["qid"]]["rank"] for q in qs]}
    # hybrid / re-ranked runs search the same pieces as their vector run: copy the count across
    for r in runs.values():
        if not r["searched"]:
            base = next((v for v in runs.values() if v["method"] in ("vector", "bm25") and v["chunker"] == r["chunker"]
                         and v["library"] == r["library"] and v["searched"]), None)
            r["searched"] = base["searched"] if base else None
    # chunking and embedding costs
    chunk_meta = {c: json.loads((RES / "chunks" / f"{c}.meta.json").read_text()) for c in CHUNKERS if (RES / "chunks" / f"{c}.meta.json").exists()}
    emb_meta = {p.name.replace(".meta.json", ""): json.loads(p.read_text()) for p in (RES / "emb").glob("*.meta.json")} if (RES / "emb").exists() else {}
    stores = []
    for s in STORES:
        p = RES / "runs" / f"store__{s}.json"
        if p.exists():
            r = json.loads(p.read_text(encoding="utf-8"))
            j = judge(r, load_chunks_cached(r["chunker"]), qs)
            stores.append({"key": s, "name": STORE_NAMES[s], "note": STORES[s], "build_seconds": r["build_seconds"], "query_ms": r["query_ms"],
                           "disk_mb": r["disk_mb"], "agreement": r["agreement"], "m": metrics(j, qids["exam"])})
    # the final pipeline = best of the test-library runs on the PRACTICE set; it is compared with every other run on the EXAM set
    test_runs = [n for n in runs if runs[n]["library"] == "test"]
    final = max(test_runs, key=lambda n: (runs[n]["m"]["practice"]["r5"], runs[n]["m"]["practice"]["mrr"])) if test_runs else None
    tests = []
    if final:
        ex = qids["exam"]
        hit = lambda n: {q: bool(judged[n][q]["rank"] and judged[n][q]["rank"] <= 5) for q in ex}
        rr = lambda n: [1 / judged[n][q]["rank"] if judged[n][q]["rank"] else 0 for q in ex]
        for n in test_runs:
            if n == final:
                continue
            a, b = hit(final), hit(n)
            oa, ob, p = mcnemar(a, b)
            w = wilcoxon(rr(final), rr(n))
            tests.append({"other": n, "both": sum(a[q] and b[q] for q in ex), "only_final": oa, "only_other": ob,
                          "neither": sum(not a[q] and not b[q] for q in ex), "p_mcnemar": p, "p_wilcoxon": w["p"]})
        for key in ("p_mcnemar", "p_wilcoxon"):
            for t, adj in zip(tests, holm([t[key] for t in tests])):
                t[key + "_holm"] = adj
    # evidence: top 5 chunks per question for the key runs
    key_runs = [n for n in [final, sel.get("best_pair"), sel.get("hybrid"), f"bm25__{sel.get('chunker')}",
                            f"rerank__{sel.get('reranker')}__{sel.get('hybrid_full')}", f"vec__{sel.get('model')}__{sel.get('chunker')}__full"]
                if n in runs]
    key_runs = list(dict.fromkeys(key_runs))
    evidence = {}
    for n in key_runs:
        r = load_run(n)
        ch = load_chunks_cached(r["chunker"])
        evidence[n] = {q["qid"]: [{"cid": i, "ok": bool(evidence_in(q["evidence"], ch[i]["text"])),
                                   "src": f"{ch[i]['course'].split()[0]} · {Path(ch[i]['file']).stem[:60]} · p.{','.join(map(str, ch[i]['pages'][:3]))}",
                                   "text": ch[i]["text"][:700]} for i in r["results"][q["qid"]][:5]] for q in qs}
    return {"generated": datetime.now().strftime("%d %b %Y, %H:%M"), "questions": qs, "selection": sel, "final": final,
            "runs": runs, "tests": tests, "stores": stores, "chunk_meta": chunk_meta, "emb_meta": emb_meta,
            "chunkers": CHUNKERS, "chunk_names": CHUNK_NAMES, "models": {k: {"hf": v[0], "note": v[3], "name": MODEL_NAMES[k]} for k, v in MODELS.items()},
            "rerankers": {k: {"hf": v[0], "note": v[1], "name": RR_NAMES[k]} for k, v in RERANKERS.items()},
            "stage1": list(STAGE1_MODELS), "evidence": evidence, "key_runs": key_runs,
            "test_pages": 5643, "full_pages": 25984}


def build_dashboard(open_it=True):
    from invoice_parsing import CSS, JS_COMMON
    payload = score_payload()
    RES.mkdir(parents=True, exist_ok=True)
    slim = {k: v for k, v in payload.items() if k not in ("evidence",)}
    (RES / "retrieval_scores.json").write_text(json.dumps(slim, indent=1, ensure_ascii=False), encoding="utf-8")
    with open(RES / "per_question.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["qid", "split", "setup", "library", "rank_of_first_correct_chunk", "right_page_in_top5"])
        for n, r in payload["runs"].items():
            for q, rank in zip(payload["questions"], r["ranks"]):
                w.writerow([q["qid"], q["split"], r["label"], r["library"], rank or "", ""])
    html = TEMPLATE.replace("__CSS__", CSS).replace("__JS__", JS_COMMON).replace(
        "__DATA__", json.dumps(payload, ensure_ascii=False).replace("</", "<\\/"))
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(html, encoding="utf-8")
    print(f"\nDashboard: {REPORT}")
    try:                                    # keep the one front page (reports/index.html) current
        import build_hub
        build_hub.build()
    except Exception as err:
        print(f"  (hub not rebuilt: {err})")
    if open_it:
        webbrowser.open(REPORT.as_uri())


TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>ICAI Rule Book Search</title>
<style>__CSS__
.caution{border-left:3px solid var(--warn);padding:8px 12px;background:var(--surface-2);border-radius:6px;font-size:12.5px;color:var(--ink-2);margin-top:10px}
.res{display:grid;gap:8px}
.hit{border:1px solid var(--border);border-radius:8px;padding:8px 10px;font-size:12.5px}
.hit.ok{border-color:color-mix(in oklab,var(--good) 55%,transparent);background:color-mix(in oklab,var(--good) 7%,var(--surface))}
.hit .src{font-size:11.5px;color:var(--ink-2);margin-bottom:3px}
.qbox{border:1px solid var(--border);border-radius:10px;padding:10px 14px;background:var(--surface-2);font-size:13px;display:grid;gap:4px}
mark{background:color-mix(in oklab,var(--warn) 35%,transparent);color:inherit;border-radius:3px;padding:0 1px}
</style>
</head>
<body>
<header class="top">
  <div class="wrap">
    <div>
      <div class="crumb">S3 Rule book · Chunking, embedding, search, storage · Agentic Financial Statements</div>
      <h1>ICAI Rule Book Search Benchmark</h1>
      <div class="meta" id="meta"></div>
    </div>
    <div><span class="filterlabel">Questions</span><div class="seg" role="group" aria-label="Question set" id="seg"></div></div>
  </div>
</header>
<main class="wrap">
  <section class="card verdict" aria-label="Verdict"><div class="badge">✓</div><div id="verdict"></div></section>
  <section class="card"><div class="card-h"><div><h2>How we evaluated: five steps</h2><p>No number on this page is a guess. Each step is shown in full further down, so anyone can check it.</p></div></div><div class="steps" id="steps"></div></section>
  <section class="card" id="sec-metrics"><div class="card-h"><div><h2>Evaluation metrics used</h2><p>Every setup was judged on the same metrics and the same questions. Choices were made on the practice set; the scores below are from the exam set unless you switch the filter.</p></div></div><div class="card-b tw" id="metrics"></div></section>
  <section class="kpis" id="kpis" aria-label="Key figures"></section>
  <section class="card"><div class="card-h"><div><h2>3a · Chunking: how the text is cut</h2><p id="ch-sub"></p></div></div><div class="card-b tw" id="chunking"></div></section>
  <section class="card"><div class="card-h"><div><h2>3b · Embedding model: how meaning becomes numbers</h2><p id="em-sub"></p></div></div><div class="card-b tw" id="models"></div></section>
  <section class="card"><div class="card-h"><div><h2>3c · Search method</h2><p id="se-sub"></p></div></div><div class="card-b tw" id="search"></div></section>
  <section class="card"><div class="card-h"><div><h2>3d · Storage: the whole library in each free vector database</h2><p>Same vectors, same questions. Speed, size, and whether the database returns the same answers as exact search.</p></div></div><div class="card-b tw" id="stores"></div></section>
  <section class="card" id="sec-ev"><div class="card-h"><div><h2>Evidence 1 · Worked example: what each setup returned for a question</h2><p>Pick a question and a setup. You see the question, the answer quote from the ICAI page, and the top 5 pieces the setup returned, each checked for the quote.</p></div></div><div class="card-b" id="ev"></div></section>
  <section class="card" id="sec-stat"><div class="card-h"><div><h2>Evidence 2 · Is the winner's lead real? (McNemar + Wilcoxon, Holm-corrected)</h2><p id="stat-sub"></p></div></div><div class="card-b" id="stat"></div></section>
  <section class="card" id="sec-grid"><div class="card-h"><div><h2>Evidence 3 · Every question, every setup</h2><p>Rank of the first piece that holds the answer (1 = top result, – = not in the top 10). Search, sort, or download as CSV.</p></div></div><div class="card-b" id="grid"></div></section>
  <section class="card" id="sec-q"><div class="card-h"><div><h2>Evidence 4 · The answer key: all questions</h2><p>Each question with its ICAI page and the exact quote that answers it. Quotes were checked word for word against the page.</p></div></div><div class="card-b" id="qs"></div></section>
  <section class="card method"><div class="card-h"><div><h2>How this was measured</h2></div></div><div class="card-b" id="method"></div></section>
  <footer id="foot"></footer>
</main>
<div id="tip" hidden></div>
<script>
const D = __DATA__;
__JS__
const S = {split:"exam"};
const SPL = {exam:"Exam set", practice:"Practice set", all:"All questions"};
const R = D.runs, Q = D.questions, nQ = s => Q.filter(q=>s==="all"||q.split===s).length;
const M = (n,s) => R[n]?.m[s||S.split];
const sel = D.selection || {}, fin = D.final;
const scoreBg = v => cellBg(Math.max(0,Math.min(1,v)));
const cell = (v, d=0) => v==null ? `<td class="r">–</td>` : `<td class="sc ${v>0.55?"hi":""}" style="background:${scoreBg(v)};text-align:center">${pct(v,d)}</td>`;
const pv = p => p==null ? "–" : p<0.001 ? "< 0.001" : p.toFixed(3);
const runsWhere = f => Object.values(R).filter(f);
const cols = `<th class="r">Recall@1</th><th class="r">Recall@3</th><th style="text-align:center">Recall@5</th><th class="r">Recall@10</th><th class="r">MRR</th><th class="r">Right page@5</th>`;
const mcols = m => `<td class="r num">${pct(m.r1,0)}</td><td class="r num">${pct(m.r3,0)}</td>${cell(m.r5)}<td class="r num">${pct(m.r10,0)}</td><td class="r num">${m.mrr.toFixed(3)}</td><td class="r num">${pct(m.page5,0)}</td>`;

function header(){
  document.getElementById("meta").textContent = `${Q.length} questions (${nQ("exam")} exam, ${nQ("practice")} practice) · test library ${D.test_pages.toLocaleString()} pages (the 99 chapters holding the answers) · whole library ${D.full_pages.toLocaleString()} pages · updated ${D.generated}`;
  const seg = document.getElementById("seg");
  seg.innerHTML = Object.keys(SPL).map(s=>`<button type="button" data-s="${s}" aria-pressed="${s===S.split}">${SPL[s]}</button>`).join("");
  seg.onclick = e => { const b=e.target.closest("button"); if(!b) return; S.split=b.dataset.s; seg.querySelectorAll("button").forEach(x=>x.setAttribute("aria-pressed",x.dataset.s===S.split)); render(); };
}
function verdict(){
  const el = document.getElementById("verdict");
  if(!fin){ el.innerHTML = `<h2>Benchmark still running</h2><p class="note">${Object.keys(R).length} setups scored so far. The verdict appears when the search methods are done.</p>`; return; }
  const m = M(fin), full = Object.values(R).filter(r=>r.library==="full").sort((a,b)=>b.m.practice.r5-a.m.practice.r5)[0];
  const sigM = D.tests.filter(t=>t.p_mcnemar_holm<0.05 && t.only_final>t.only_other).length;
  const sigW = D.tests.filter(t=>t.p_wilcoxon_holm<0.05).length;
  const tied = D.tests.filter(t=>t.p_mcnemar_holm>=0.05 && t.p_wilcoxon_holm>=0.05).map(t=>R[t.other]).filter(r=>r&&r.query_ms!=null)
                 .filter(r=>r.query_ms < (R[fin].query_ms||0)/10)
                 .sort((a,b)=>b.m.practice.r5-a.m.practice.r5 || b.m.practice.mrr-a.m.practice.mrr);   // best of the much faster ties, chosen on practice
  const fast = tied[0];
  const st = bestStore();
  el.innerHTML = `<h2>Best setup: ${esc(R[fin].label)}. The right ICAI passage is in the top 5 for ${pct(m.r5,0)} of ${SPL[S.split].toLowerCase()} questions (MRR ${m.mrr.toFixed(2)}).</h2><ul>
    <li><b>Chunking:</b> ${esc(D.chunk_names[sel.chunker]||"–")} won stage 1. <b>Embedding:</b> ${esc(D.models[sel.model]?.name||"–")} won stage 2.</li>
    ${full?`<li><b>Whole library (${D.full_pages.toLocaleString()} pages):</b> ${esc(full.label)} finds the answer in the top 5 for ${pct(full.m[S.split].r5,0)} of questions.</li>`:""}
    <li><b>Statistics (exam set, Holm-corrected p &lt; 0.05):</b> finds the answer in the top 5 more often than ${sigM} of ${D.tests.length} other setups (McNemar), and ranks it higher than ${sigW} of ${D.tests.length} (Wilcoxon). Against the rest the gap is too small to prove with ${nQ("exam")} questions.</li>
    ${fast?`<li><b>Practical note:</b> ${esc(fast.label)} is statistically tied with the winner (${pct(fast.m[S.split].r5,0)} Recall@5) but answers in ${fast.query_ms.toFixed(0)} ms instead of ${(R[fin].query_ms/1000).toFixed(1)} s per question on this laptop.</li>`:""}
    ${st?`<li><b>Storage:</b> ${esc(st.name)} answered fastest (${st.query_ms.toFixed(1)} ms per question) while returning the same answers as exact search; faster stores (HNSW) lost some answers.</li>`:""}</ul>`;
}
function bestStore(){ return [...D.stores].filter(s=>s.agreement>=0.99).sort((a,b)=>a.query_ms-b.query_ms)[0]; }
function steps(){
  const S5 = [["Questions with known answers", `${Q.length} accounting questions, each linked to its ICAI page and the exact quote that answers it.`, "sec-q"],
    ["Cut the text (3a)", `Four ways to cut the library into pieces of about 250 words.`, "sec-ev"],
    ["Embed (3b)", `Five free models turn each piece into numbers that capture its meaning.`, "sec-ev"],
    ["Search (3c) and store (3d)", `Meaning, keyword, hybrid and re-ranked search; six ways to store the vectors.`, "sec-grid"],
    ["Score and test", `Is the answer quote in the top 5? Tuned on the practice set, scored on the exam set, then McNemar and Wilcoxon tests.`, "sec-stat"]];
  document.getElementById("steps").innerHTML = S5.map(([h,t,a])=>`<div class="step"><b>${h}</b>${t} <a href="#${a}">See evidence ↓</a></div>`).join("");
}
function metricsCard(){
  const m = fin ? M(fin) : null, f = fin ? R[fin] : null, best = fin ? `${esc(R[fin].label.split(" · ")[0])}` : "Winner";
  const st = bestStore();
  const rows = [
    ["Primary","<b>Recall@5</b>","Is a piece holding the answer among the top 5 results?","Questions where the answer quote is in one of the top 5 pieces ÷ questions","The AI agent will read about 5 pieces; if the answer is not there, it cannot use it.", m?`<b>${pct(m.r5)}</b>`:"–"],
    ["Primary","MRR <span class='note'>(mean reciprocal rank)</span>","How high the first right piece ranks.","Average of 1 ÷ rank of the first right piece (0 if not in top 10)","Rewards putting the answer first, not fifth.", m?m.mrr.toFixed(3):"–"],
    ["Supporting","Recall@1, @3, @10","Same as Recall@5 with a stricter or looser cut-off.","Questions with the answer in the top 1 / 3 / 10 ÷ questions","Shows the whole picture; the plan asks for Recall@3.", m?`${pct(m.r1,0)} · ${pct(m.r3,0)} · ${pct(m.r10,0)}`:"–"],
    ["Supporting","Right page@5","Is the right ICAI page among the top 5 results?","Questions whose source page appears in a top-5 piece ÷ questions","A looser check: the topic is found even if the exact sentence is cut off.", m?pct(m.page5):"–"],
    ["Supporting","Cost","Time to cut, embed and search on this laptop.","Minutes to cut and embed the library; milliseconds per question","The rule book must be rebuilt when ICAI updates its material.", f?`${f.query_ms?f.query_ms.toFixed(0)+" ms / question":"–"}`:"–"],
    ["Supporting","Storage","Database speed, size, and same answers as exact search.","Build seconds, ms per question, MB on disk, overlap of top 10 with exact search","The rule book is searched for every journal entry.", st?`${esc(st.name)}: ${st.query_ms.toFixed(1)} ms, ${st.disk_mb.toFixed(0)} MB, ${pct(st.agreement,0)} same as exact`:"–"],
    ["Statistical test","McNemar exact test","Is the winner right (answer in top 5) on more questions than each other setup by more than luck?","Paired yes/no per question; only questions where the two disagree count","Standard test for paired right/wrong results.","see Evidence 2"],
    ["Statistical test","Wilcoxon signed-rank + Holm","Does the winner rank the answer higher, question by question?","Paired test on 1 ÷ rank; all p-values Holm-corrected because many setups are compared","Holm keeps the overall chance of a false 'better' claim at 5%.","see Evidence 2"]];
  document.getElementById("metrics").innerHTML = `<table><thead><tr><th>Role</th><th>Metric</th><th>What it measures</th><th>How it is calculated</th><th>Why we use it</th><th class="r">${best}'s result · ${SPL[S.split]}</th></tr></thead><tbody>${
    rows.map(r=>`<tr><td><span class="pill ${r[0]==="Primary"?"ok":"pend"}">${r[0]}</span></td><td><b>${r[1]}</b></td><td>${r[2]}</td><td class="note">${r[3]}</td><td class="note">${r[4]}</td><td class="r num">${r[5]}</td></tr>`).join("")}</tbody></table>
    <p class="note" style="margin-top:8px"><b>When is a piece "right"?</b> It must contain at least 60% of the answer quote's words, in the same order. Being on the right topic is not enough; the piece must carry the answer itself.</p>`;
}
function kpis(){
  const tile = (lab,val,sub) => `<div class="card kpi"><div class="lab">${lab}</div><div class="val num">${val}</div><div class="sub">${sub}</div></div>`;
  const m = fin ? M(fin) : null;
  const nEmb = Object.keys(D.emb_meta).length;
  document.getElementById("kpis").innerHTML = [
    tile("Questions", Q.length, `${nQ("exam")} exam · ${nQ("practice")} practice`),
    tile("Setups tested", Object.keys(R).length, `${nEmb} embedding runs`),
    tile("Pieces in test library", (R[fin]?.searched||0).toLocaleString(), `${D.test_pages.toLocaleString()} pages`),
    tile("Best Recall@5", m?pct(m.r5,0):"–", SPL[S.split]),
    tile("Best MRR", m?m.mrr.toFixed(2):"–", "1 = always first"),
    tile("Stores tested", D.stores.length, "same vectors in each")].join("");
}
function chunking(){
  document.getElementById("ch-sub").textContent = `Stage 1: every chunking method with the two fast models (${D.stage1.map(k=>D.models[k].name).join(", ")}), meaning search, test library. ${SPL[S.split]}.`;
  const rows = Object.keys(D.chunkers).map(c=>{ const cm = D.chunk_meta[c];
    const per = D.stage1.map(mk=>R[`vec__${mk}__${c}`]);
    const avg = k => { const v = per.filter(Boolean).map(r=>r.m[S.split][k]); return v.length ? v.reduce((a,b)=>a+b,0)/v.length : null; };
    return `<tr class="${c===sel.chunker?"sel":""}"><td><b>${esc(D.chunk_names[c])}</b>${c===sel.chunker?` <span class="pill ok">Winner</span>`:""}<div class="fam">${esc(D.chunkers[c])}</div></td>
      <td class="r num">${cm?cm.chunks.toLocaleString()+(cm.library==="test"?`<div class="fam">test library only</div>`:""):"–"}</td><td class="r num">${cm?Math.round(cm.avg_words):"–"}</td><td class="r num">${cm?(cm.seconds/60).toFixed(1)+" min":"–"}</td>
      ${per.map(r=>r?cell(r.m[S.split].r5):`<td class="r note">running</td>`).join("")}${avg("r5")==null?`<td class="r">–</td>`:cell(avg("r5"))}<td class="r num">${avg("mrr")==null?"–":avg("mrr").toFixed(3)}</td></tr>`; }).join("");
  document.getElementById("chunking").innerHTML = `<table><thead><tr><th>Chunking method</th><th class="r">Pieces (whole library)</th><th class="r">Avg words</th><th class="r">Time to cut</th>${D.stage1.map(k=>`<th style="text-align:center">Recall@5 · ${esc(D.models[k].name)}</th>`).join("")}<th style="text-align:center">Recall@5 average</th><th class="r">MRR average</th></tr></thead><tbody>${rows}</tbody></table>`;
}
function models(){
  const c = sel.chunker;
  document.getElementById("em-sub").textContent = c ? `Stage 2: all five models on the winning chunking (${D.chunk_names[c]}), meaning search, test library. ${SPL[S.split]}.` : "Runs after stage 1.";
  const rows = Object.keys(D.models).map(mk=>{ const r = c && R[`vec__${mk}__${c}`], e = D.emb_meta[`${mk}__${c}__test`];
    return `<tr class="${mk===sel.model?"sel":""}"><td><b>${esc(D.models[mk].name)}</b>${mk===sel.model?` <span class="pill ok">Winner</span>`:""}<div class="fam">${esc(D.models[mk].hf)} · ${esc(D.models[mk].note)}</div></td>${r?mcols(r.m[S.split]):`<td colspan="6" class="note">waiting</td>`}<td class="r num">${e?e.ms_per_chunk.toFixed(0)+" ms":"–"}</td><td class="r num">${r?.query_ms?r.query_ms.toFixed(0)+" ms":"–"}</td></tr>`; }).join("");
  document.getElementById("models").innerHTML = `<table><thead><tr><th>Model</th>${cols}<th class="r">Embed time / piece</th><th class="r">Time / question</th></tr></thead><tbody>${rows}</tbody></table>`;
}
function search(){
  document.getElementById("se-sub").textContent = `Search methods on the winning chunking and model. The hybrid weight and the re-ranker were chosen on the practice set. ${SPL[S.split]}.`;
  const list = runsWhere(r=>sel.chunker && r.chunker===sel.chunker && (r.method!=="vector" || r.model===sel.model)).sort((a,b)=>(a.library>b.library)-(a.library<b.library) || b.m[S.split].r5-a.m[S.split].r5);
  const rows = list.map(r=>`<tr class="${r.name===fin?"sel":""}"><td><b>${esc(r.label)}</b>${r.name===fin?` <span class="pill ok">Winner</span>`:""}</td><td>${r.library==="full"?"Whole library":"Test library"}<div class="fam">${(r.searched||0).toLocaleString()} pieces</div></td>${mcols(r.m[S.split])}<td class="r num">${r.query_ms?r.query_ms.toFixed(0)+" ms":"–"}</td></tr>`).join("");
  document.getElementById("search").innerHTML = rows ? `<table><thead><tr><th>Setup</th><th>Searched</th>${cols}<th class="r">Time / question</th></tr></thead><tbody>${rows}</tbody></table>` : `<p class="note">Runs after stage 2.</p>`;
}
function stores(){
  const el = document.getElementById("stores");
  if(!D.stores.length){ el.innerHTML = `<p class="note">Runs last, on the whole library.</p>`; return; }
  el.innerHTML = `<table><thead><tr><th>Store</th><th class="r">Build time</th><th class="r">Time / question</th><th class="r">Size on disk</th><th class="r">Same top 10 as exact</th><th style="text-align:center">Recall@5 (exam)</th></tr></thead><tbody>${
    D.stores.map(s=>`<tr><td><b>${esc(s.name)}</b><div class="fam">${esc(s.note)}</div></td><td class="r num">${s.build_seconds<60?s.build_seconds.toFixed(0)+" s":(s.build_seconds/60).toFixed(1)+" min"}</td><td class="r num">${s.query_ms.toFixed(1)} ms</td><td class="r num">${s.disk_mb.toFixed(0)} MB</td><td class="r num">${pct(s.agreement,1)}</td>${cell(s.m.r5)}</tr>`).join("")}</tbody></table>`;
}
const ev = {q:0, run:null};
function hl(text, quote){
  const words = quote.toLowerCase().match(/[a-z0-9]+/g)||[]; const set = new Set(words.filter(w=>w.length>3));
  return esc(text).replace(/[A-Za-z0-9]+/g, w => set.has(w.toLowerCase()) ? `<mark>${w}</mark>` : w);
}
function evidence(){
  const el = document.getElementById("ev"), keys = D.key_runs.filter(n=>D.evidence[n]);
  if(!keys.length){ el.innerHTML = `<p class="note">Appears when the search methods are done.</p>`; return; }
  if(!ev.run || !keys.includes(ev.run)) ev.run = keys[0];
  const q = Q[ev.q], hits = D.evidence[ev.run][q.qid], r = R[ev.run], rank = r.ranks[ev.q];
  el.innerHTML = `<div class="ev-ctl"><label class="note">Question <select id="evq">${Q.map((x,i)=>`<option value="${i}" ${i===ev.q?"selected":""}>${x.qid} (${x.split}) · ${esc(x.question.slice(0,90))}</option>`).join("")}</select></label>
      <label class="note">Setup <select id="evr">${keys.map(n=>`<option value="${n}" ${n===ev.run?"selected":""}>${esc(R[n].label)} · ${R[n].library}</option>`).join("")}</select></label></div>
    <div class="grid2"><div class="qbox"><div><b>Step 1 · Question</b> <span class="note">(${q.type}, ${q.split} set)</span></div><div style="font-size:14px">${esc(q.question)}</div>
      <div><b>Step 2 · Answer key</b> <span class="note">${esc(q.course)} · ${esc(q.paper)} · ${esc(q.file.split("\\").pop())} · PDF page ${q.page}</span></div><div class="mono">"${esc(q.evidence)}"</div><div class="note">Short answer: ${esc(q.answer)}</div></div>
      <div class="calc"><div class="blk total"><h4>Step 4 · Score for this question</h4>
        <div class="ln"><span>First piece holding the answer quote</span><span class="res">${rank?`rank ${rank}`:"not in top 10"}</span></div>
        <div class="ln"><span>Recall@5 for this question</span><span class="res">${rank&&rank<=5?"1 (yes)":"0 (no)"}</span></div>
        <div class="ln"><span>Reciprocal rank = 1 ÷ ${rank||"∞"}</span><span class="res">${rank?(1/rank).toFixed(3):"0"}</span></div></div>
        <p class="note">Recall@5 and MRR in the tables are simply the averages of these two numbers over all questions.</p></div></div>
    <h3 class="evh" style="margin-top:14px">Step 3 · Top 5 pieces returned by ${esc(r.label)} <span class="note" style="text-transform:none;letter-spacing:0">(highlighted = words from the answer quote)</span></h3>
    <div class="res">${hits.map((h,i)=>`<div class="hit ${h.ok?"ok":""}"><div class="src"><b>#${i+1}</b> · ${esc(h.src)} · ${h.ok?`<span class="okm">✓ contains the answer quote</span>`:`<span class="badm">✗ answer quote not in this piece</span>`}</div><div>${hl(h.text, q.evidence)}${h.text.length>=700?" …":""}</div></div>`).join("")}</div>`;
  document.getElementById("evq").onchange = e => { ev.q = +e.target.value; evidence(); };
  document.getElementById("evr").onchange = e => { ev.run = e.target.value; evidence(); };
}
function stats(){
  const el = document.getElementById("stat");
  document.getElementById("stat-sub").textContent = fin ? `${R[fin].label} (chosen on the practice set) against every other setup, on the ${nQ("exam")} exam questions it was never tuned on.` : "";
  if(!D.tests.length){ el.innerHTML = `<p class="note">Appears when at least two setups are done.</p>`; return; }
  const W = esc(R[fin].label.split(" · ")[0]), t0 = [...D.tests].sort((a,b)=>R[b.other].m.exam.r5-R[a.other].m.exam.r5)[0], n = t0.only_final+t0.only_other, O = esc(R[t0.other].label);
  const rows = [...D.tests].sort((a,b)=>R[b.other].m.exam.r5-R[a.other].m.exam.r5).map(t=>`<tr><td>${esc(R[t.other].label)}</td><td class="r num">${pct(R[t.other].m.exam.r5,0)}</td><td class="r num">${t.both}</td><td class="r num">${t.only_final}</td><td class="r num">${t.only_other}</td><td class="r num">${t.neither}</td><td class="r num">${pv(t.p_mcnemar)}</td><td class="r num"><b>${pv(t.p_mcnemar_holm)}</b></td><td class="r num">${pv(t.p_wilcoxon_holm)}</td>
    <td>${t.p_mcnemar_holm<0.05 && t.only_final>t.only_other?`<span class="okm">✓ winner really better</span>`:t.p_mcnemar_holm<0.05?`<span class="badm">other better</span>`:t.p_wilcoxon_holm<0.05?`<span class="okm">✓ winner ranks the answer higher</span>`:`<span class="note">no real difference</span>`}</td></tr>`).join("");
  el.innerHTML = `<div class="grid2"><div><h3 class="evh">The working: winner vs the closest setup (${O})</h3><ol class="work">
      <li><span>For each of the <b>${nQ("exam")}</b> exam questions, mark whether each setup has the answer in its top 5.</span></li>
      <li><span>Both found it: <b>${t0.both}</b>. Neither: <b>${t0.neither}</b>. These say nothing about which is better and are set aside.</span></li>
      <li><span>They disagree on <b>${n}</b> questions: only the winner found it on <b>${t0.only_final}</b>, only the other on <b>${t0.only_other}</b>.</span></li>
      <li><span>If both were equally good, each disagreement would be a coin toss (about ${(n/2).toFixed(1)} each). McNemar p = <b>${pv(t0.p_mcnemar)}</b>.</span></li>
      <li><span>Because ${D.tests.length} comparisons are made, Holm correction raises p to <b>${pv(t0.p_mcnemar_holm)}</b>. ${t0.p_mcnemar_holm<0.05?"Still below 0.05: a real difference.":"Not below 0.05: the two are statistically tied; the plan's tie-break rule then prefers the faster or simpler setup."}</span></li></ol></div>
    <div><h3 class="evh">Why these tests</h3><p class="note">McNemar compares right/wrong (answer in top 5 or not) on the same questions. Wilcoxon compares how high the answer ranks (1 ÷ rank), question by question. Holm correction is applied because many setups are compared at once, as the research plan requires.</p>
      <p class="note">With ${nQ("exam")} exam questions, small gaps (a few questions) cannot be proven. Ties are reported honestly as "no real difference".</p></div></div>
    <h3 class="evh" style="margin-top:14px">Winner against every other setup · exam set</h3>
    <div class="tw"><table><thead><tr><th>Compared with</th><th class="r">Its Recall@5</th><th class="r">Both found</th><th class="r">Only winner</th><th class="r">Only other</th><th class="r">Neither</th><th class="r">McNemar p</th><th class="r">Holm p</th><th class="r">Wilcoxon Holm p</th><th>Verdict</th></tr></thead><tbody>${rows}</tbody></table></div>`;
}
const gd = {q:"", at:0, size:30};
function grid(){
  const el = document.getElementById("grid"), names = Object.keys(R).sort((a,b)=>R[b].m.practice.r5-R[a].m.practice.r5);
  if(!names.length){ el.innerHTML = `<p class="note">No setup scored yet.</p>`; return; }
  const idx = Q.map((q,i)=>i).filter(i=>(S.split==="all"||Q[i].split===S.split) && (!gd.q || `${Q[i].qid} ${Q[i].question} ${Q[i].paper}`.toLowerCase().includes(gd.q.toLowerCase())));
  const pages = Math.max(1, Math.ceil(idx.length/gd.size)); gd.at = Math.min(gd.at, pages-1);
  const body = idx.slice(gd.at*gd.size,(gd.at+1)*gd.size).map(i=>`<tr><td class="num"><span class="jump" data-q="${i}" title="Open the worked example">${Q[i].qid}</span></td><td style="min-width:260px">${esc(Q[i].question)}</td>${names.map(n=>{ const r = R[n].ranks[i];
      return r ? `<td class="sc ${r<=3?"hi":""}" style="background:${scoreBg(1/r)};text-align:center" data-tip="<b>${esc(R[n].label)}</b><br>${Q[i].qid}: answer at rank ${r}">${r}</td>` : `<td class="sc" style="text-align:center;color:var(--ink-3)" data-tip="<b>${esc(R[n].label)}</b><br>${Q[i].qid}: not in top 10">–</td>`; }).join("")}</tr>`).join("");
  el.innerHTML = `<div class="pager"><input id="gq" type="search" placeholder="Search questions" value="${esc(gd.q)}" aria-label="Search questions">
      <button class="btn" id="gp" ${gd.at?"":"disabled"}>‹ Prev</button><span class="note num">${gd.at+1} of ${pages} · ${idx.length} questions</span><button class="btn" id="gn" ${gd.at<pages-1?"":"disabled"}>Next ›</button>
      <button class="btn" id="gcsv">⬇ Download all ranks (CSV)</button></div>
    <div class="tw"><table class="pt"><thead><tr><th>Q</th><th>Question</th>${names.map(n=>`<th style="text-align:center;white-space:normal;min-width:84px">${esc(R[n].label)}${R[n].library==="full"?" (whole library)":""}</th>`).join("")}</tr></thead><tbody>${body}</tbody></table></div>
    <div class="scale"><span>rank 10</span><span class="ramp"></span><span>rank 1</span><span class="note">· setups ordered best to worst on the practice set</span></div>`;
  const q = document.getElementById("gq");
  q.oninput = () => { gd.q = q.value; gd.at = 0; grid(); const n = document.getElementById("gq"); n.focus(); n.setSelectionRange(n.value.length, n.value.length); };
  document.getElementById("gp").onclick = () => { gd.at--; grid(); };
  document.getElementById("gn").onclick = () => { gd.at++; grid(); };
  document.getElementById("gcsv").onclick = () => { const out = [["qid","split","setup","library","rank_of_first_correct_piece"]];
    Q.forEach((qq,i)=>names.forEach(n=>out.push([qq.qid,qq.split,`"${R[n].label}"`,R[n].library,R[n].ranks[i]||""])));
    const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob(["﻿"+out.map(r=>r.join(",")).join("\n")],{type:"text/csv"})); a.download="icai_retrieval_per_question.csv"; a.click(); setTimeout(()=>URL.revokeObjectURL(a.href),2000); };
  el.querySelectorAll(".jump").forEach(j=>j.onclick=()=>{ ev.q = +j.dataset.q; evidence(); document.getElementById("sec-ev").scrollIntoView({behavior:"smooth"}); });
}
function questions(){
  const list = Q.filter(q=>S.split==="all"||q.split===S.split);
  document.getElementById("qs").innerHTML = `<div class="tw"><table><thead><tr><th>Q</th><th>Set</th><th>Type</th><th>Source</th><th>Question</th><th>Answer quote (exact words from the page)</th></tr></thead><tbody>${
    list.map(q=>`<tr><td class="num">${q.qid}</td><td>${q.split}</td><td>${q.type}</td><td class="note">${esc(q.course.split(" ")[0])} · ${esc(q.paper)}<br>${esc(q.file.split("\\").pop())} · p.${q.page}</td><td>${esc(q.question)}</td><td class="mono">${esc(q.evidence)}</td></tr>`).join("")}</tbody></table></div>`;
}
function method(){
  document.getElementById("method").innerHTML = `<ol>
    <li><b>Answer key.</b> ${Q.length} questions written in everyday words (not copied from the book), spread over all ICAI courses with most weight on accounting, Ind AS and GST. Each has the ICAI page and an exact quote that answers it, checked word for word. Split at random (seed 42) into a practice set (${nQ("practice")}) used for every choice, and an exam set (${nQ("exam")}) used only for final scores.</li>
    <li><b>Text.</b> PyMuPDF text of every page (the S3 parsing winner). Running headers and the ICAI copyright line were removed the same way for every method.</li>
    <li><b>Test library.</b> The 3a and 3b comparisons search the 99 chapters that contain the answers (${D.test_pages.toLocaleString()} pages). The hardest wrong answers come from the same chapter, so this is a tough test. The winning setup is then rebuilt and tested on the whole library (${D.full_pages.toLocaleString()} pages).</li>
    <li><b>Two-stage design.</b> Stage 1 compares the four chunking methods with the two fast models; stage 2 compares all five models on the winning chunking. On this laptop (no graphics card) the full 4 × 5 grid would take several days; this design gives every chunking method and every model a fair test at a fraction of the cost.</li>
    <li><b>Same size pieces.</b> Every chunking method aims at about 250 words, so models that read 512 tokens see the whole piece. MiniLM reads only 256 tokens (its design limit), which is part of what is being compared.</li>
    <li><b>Hybrid</b> = reciprocal rank fusion of meaning and keyword results (weight chosen on the practice set). <b>Re-rankers</b> re-order the top 30 hybrid results.</li>
    <li><b>Evidence files:</b> questions <code>data/icai_questions/questions.json</code> (review sheet: <code>questions_for_review.csv</code>), pieces <code>results/rulebook/retrieval/chunks/</code>, every run's top 50 <code>results/rulebook/retrieval/runs/</code>, every question's rank <code>results/rulebook/retrieval/per_question.csv</code>. Re-run with <code>python scripts/icai_retrieval.py</code>.</li></ol>
    <div class="caution"><b>Fairness notes.</b> Questions were written by AI helpers from the ICAI pages and must be checked by the researcher (review sheet above). The questions avoid the book's wording, so keyword search gets no unfair help. ${nQ("exam")} exam questions are enough to show large differences; small ones are reported as ties.</div>`;
  document.getElementById("foot").textContent = `Generated by scripts/icai_retrieval.py · ${D.generated}`;
}
function render(){ verdict(); metricsCard(); kpis(); chunking(); models(); search(); stats(); grid(); questions(); }
header(); steps(); stores(); evidence(); method(); render();
</script>
</body>
</html>
"""


# =====================================================================================
# MAIN
# =====================================================================================
def main():
    ap = argparse.ArgumentParser(description="ICAI rule book benchmark: questions, chunking x embedding, search, storage, dashboard.")
    ap.add_argument("--dashboard", action="store_true", help="only rebuild and open the dashboard")
    ap.add_argument("--no-open", action="store_true", help="do not open the dashboard")
    ap.add_argument("--pick-pages", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--check-draft", help=argparse.SUPPRESS)
    ap.add_argument("--questions", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--worker", nargs="+", help=argparse.SUPPRESS)
    a = ap.parse_args()
    if a.worker:
        return worker(a.worker)
    if not a.dashboard and not (a.pick_pages or a.check_draft or a.questions):
        run_all()
        return build_dashboard(open_it=not a.no_open) if "build_dashboard" in globals() else None
    if a.dashboard:
        return build_dashboard(open_it=not a.no_open)
    if a.pick_pages:
        return pick_question_pages()
    if a.check_draft:
        return check_draft(a.check_draft)
    if a.questions:
        return build_question_set()


if __name__ == "__main__":
    main()
