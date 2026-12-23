# Agentic AI for Automated Financial Statement Preparation

MBA research project: an agentic AI system that turns business documents into a verified P&L and Balance Sheet, with every step's tools compared and scored. Free tools only.

Design: [docs/architecture.html](docs/architecture.html)

## Folders

| Folder | What is inside |
|---|---|
| `configs/` | Editable descriptions of synthetic businesses |
| `scripts/` | Programs we run |
| `data/icai_study_material/` | 472 ICAI study PDFs (private, for research only) + `catalog.csv` |
| `data/synthetic/<business>/` | Generated invoices (digital / scanned / photo) + `answer_key/` |
| `docs/` | Design documents |

## One-time setup (Windows, already done on this laptop)

```
py -3.12 -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt
```

## The two scripts you run

| Script | What it does |
|---|---|
| `scripts/invoice_parsing.py` | Invoice parsing benchmark (S1): runs every tool, scores, opens the dashboard |
| `scripts/icai_parsing.py` | ICAI study material parsing benchmark (S3): picks test pages, runs every tool, scores, opens the dashboard |
| `scripts/icai_retrieval.py` | ICAI rule book search benchmark (S3): 4 chunkers, 5 embedding models, keyword / hybrid / re-rank search, 6 vector stores; resumes after interruptions, then dashboard |

```
.venv/Scripts/python scripts/invoice_parsing.py               # everything (skips finished work), then dashboard
.venv/Scripts/python scripts/invoice_parsing.py --dashboard   # only open the dashboard
.venv/Scripts/python scripts/icai_parsing.py                  # everything (skips finished work), then dashboard
.venv/Scripts/python scripts/icai_parsing.py --dashboard      # only open the dashboard
```

Both accept `--tools marker docling` (only some tools) and `--help`.

The other two scripts only make data, and the two scripts above call them automatically when the data is missing:
`make_synthetic_business.py` (synthetic invoices + answer key) and `download_icai.py` (ICAI PDFs).

**Start here: `reports/index.html`** — one front page for all evaluations (the six steps, each winner with its evidence, the method, every metric). Each dashboard opens inside it or in a new tab. Rebuilt automatically by every benchmark script, or by hand with `python scripts/build_hub.py`.

Dashboards: `reports/parsing_dashboard.html` · `reports/icai_parsing_dashboard.html` · `reports/icai_retrieval_dashboard.html`
Each dashboard shows its full evaluation as evidence: the five evaluation steps, worked examples (original document, answer key, tool output, step-by-step score), the statistical test worked out against every tool, and every document's raw score with a CSV download. The same per-item scores are saved as `results/parsing/per_document.csv` and `results/rulebook/icai_parse_per_page.csv`.

## Progress

- [x] Stage 0: setup
- [x] Stage 1 (draft): synthetic business generator, sample trading business. Waiting for review.
- [ ] Stage 1: ICAI solved cases collected as answer keys
- [x] Stage 2: S1 invoice parsing: 12 tools tested one at a time. Winner: Marker (99.5%), then Docling (95.1%)
- [ ] Stage 3: S3 rule book
  - [x] ICAI parsing: 12 tools on 999 test pages. Winner: PyMuPDF (99.7% overall, 100% table rows, 0.07 s/page; beats every other tool, Wilcoxon p < 0.001). Dashboard shows the full evaluation evidence (worked examples, test working, every page's score: `results/rulebook/icai_parse_per_page.csv`)
  - [x] chunking, embedding, search, storage (`scripts/icai_retrieval.py`, 99 questions with ICAI answer quotes, 67 exam / 32 practice). Winners: Structure chunking, E5 base embedding, Hybrid (70% vector) + BGE re-ranker: answer in top 5 for 82% of exam questions (MRR 0.70); 81% on the whole 25,984-page library. Statistically tied with plain Hybrid (79%, 24 ms vs 11 s per question). Storage: FAISS flat (6.3 ms, exact). Dashboard: `reports/icai_retrieval_dashboard.html`
- [ ] Stage 4: S2 journal entries (`scripts/classification.py`; data with `--data`): 412 transactions this year (invoices, credit/debit notes, 12 months of bank statement lines, petty cash) + 124-transaction hard set + last year's 410 entries to learn from. Methods: accountant's rules, TF-IDF + logistic regression, nearest past entry (BGE small, E5 base), 6 local AI models via Ollama (zero-shot; best two also with past examples and with the ICAI rule book). Dashboard: `reports/classification_dashboard.html`. Done: winner Qwen 2.5 7B with 5 past examples (100% exam, 74% hard set; accountant's rules 98% exam but 36% hard). The four 7-8B example runs ran on a free Kaggle GPU (`scripts/s2_kaggle.py`; same models and settings, hardware check in `results/classification/kaggle_hardware_check.json`).
