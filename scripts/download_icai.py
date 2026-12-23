"""
download_icai.py - Download ICAI study material PDFs (Foundation, Intermediate, Final).

What it does (in simple words):
  1. Opens the ICAI "Study Material" page.
  2. Follows the links:  Course  ->  Paper  ->  Exam-version page.
  3. Downloads every PDF it finds into  data/icai_study_material/
  4. Writes catalog.csv - one row per PDF: course, paper, chapter name, web address, local file.

How to run (open a terminal in the project folder):
  python scripts/download_icai.py --dry-run       only LIST what would be downloaded (fast, nothing saved except a preview list)
  python scripts/download_icai.py --latest-only   download only the newest exam version of each paper (recommended)
  python scripts/download_icai.py                 download every version (older + newer; about double the size)

You can stop it any time (Ctrl+C) and run it again: files already downloaded are skipped.
Uses only Python's built-in tools - nothing to install.

Note: ICAI material is copyrighted. Use it for your own study and research only; do not re-share it.
"""

import argparse
import csv
import re
import sys
import time
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote, urljoin, urlparse
from urllib.request import Request, urlopen

# ---------------- Settings ----------------
START_URL = "https://www.icai.org/post/study-material-nset"
PROJECT_DIR = Path(__file__).resolve().parent.parent
OUT_DIR = PROJECT_DIR / "data" / "icai_study_material"
USER_AGENT = "Mozilla/5.0 (academic research downloader)"
DELAY_SECONDS = 1.5          # polite pause between requests, so we don't overload ICAI's server
SKIP_WORDS = ("hindi", "archive")   # skip Hindi-medium copies and old archives
MAX_DEPTH = 5                # safety limit on how many link-levels deep we go


# ---------------- Small helpers ----------------
class LinkCollector(HTMLParser):
    """Reads HTML and collects every link as (address, visible text)."""

    def __init__(self):
        super().__init__()
        self.links = []
        self._href = None
        self._text = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self._href = dict(attrs).get("href")
            self._text = []

    def handle_data(self, data):
        if self._href is not None:
            self._text.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self._href is not None:
            text = " ".join("".join(self._text).split())
            self.links.append((self._href.strip(), text))
            self._href = None


def fetch(url, retries=3):
    """Download a web address and return its bytes. Tries again on network errors."""
    url = quote(url, safe=":/?=&%#")   # some ICAI file names contain spaces; encode them as %20
    for attempt in range(1, retries + 1):
        try:
            with urlopen(Request(url, headers={"User-Agent": USER_AGENT}), timeout=120) as resp:
                return resp.read()
        except OSError as err:
            if attempt == retries:
                raise
            print(f"      network problem ({err}); retrying in {5 * attempt}s...")
            time.sleep(5 * attempt)


def main_content(page_html):
    """Keep only the middle part of the page (skip the site menu and footer links)."""
    start = page_html.find('aria-label="breadcrumb"')
    if start == -1:
        return ""
    end = page_html.find("IPR Notice", start)
    if end == -1:
        end = page_html.find("Other Important Websites", start)
    return page_html[start:end if end != -1 else None]


def safe_name(text, limit):
    """Make text safe to use as a Windows file/folder name, and keep it short."""
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", text)
    text = " ".join(text.split()).strip(" .")
    return text[:limit].strip(" .") or "untitled"


# ---------------- Step 1: find all PDFs ----------------
def crawl(latest_only):
    pdfs, visited, seen_pdf = [], set(), set()

    def visit(url, depth, folders):
        if url in visited or depth > MAX_DEPTH:
            return
        visited.add(url)
        print("  " * depth + f"Reading page: {url}")
        try:
            page = fetch(url).decode("utf-8", "replace")
        except OSError as err:
            print("  " * depth + f"  !! could not open page: {err}")
            return
        time.sleep(DELAY_SECONDS)

        collector = LinkCollector()
        collector.feed(main_content(page))

        sub_pages, n = [], 0
        for href, text in collector.links:
            full = urljoin(url, href)
            low = full.lower()
            if urlparse(full).path.lower().endswith(".pdf"):
                if full in seen_pdf:
                    continue
                seen_pdf.add(full)
                n += 1
                code = Path(urlparse(full).path).stem.split("-")[-1]   # e.g. "ch4u1" = chapter 4 unit 1
                filename = f"{n:03d} - {safe_name(text, 50)} [{safe_name(code, 12)}].pdf"
                pdfs.append({
                    "course": folders[0] if len(folders) > 0 else "",
                    "paper": folders[1] if len(folders) > 1 else "",
                    "source_page": url,
                    "link_text": text,
                    "url": full,
                    "local_file": str(OUT_DIR.joinpath(*folders, filename)),
                })
            elif urlparse(full).netloc == "www.icai.org" and "/post" in urlparse(full).path:
                if any(w in low or w in text.lower() for w in SKIP_WORDS):
                    continue
                if depth == 0 and "course" not in text.lower():
                    continue   # on the first page, follow only Foundation / Intermediate / Final
                sub_pages.append((full, text))

        # Paper pages list exam versions newest-first; --latest-only keeps just the first one.
        if latest_only and depth == 2 and sub_pages:
            sub_pages = sub_pages[:1]

        for sub_url, text in sub_pages:
            slug = urlparse(sub_url).path.rstrip("/").split("/")[-1]
            # Course and paper folders use the readable link text; deeper folders use the short
            # web name (e.g. "bos-int-p1-may2026-exam") so versions stay distinct and paths stay short.
            # With --latest-only there is just one version per paper, so no version folder is needed.
            name = safe_name(text, 40) if depth < 2 else safe_name(slug, 40)
            keep_folder = depth < 2 or not latest_only
            visit(sub_url, depth + 1, folders + [name] if keep_folder else folders)

    visit(START_URL, 0, [])
    return pdfs


# ---------------- Step 2: download them ----------------
def download_all(pdfs):
    failed = []
    total = len(pdfs)
    for i, item in enumerate(pdfs, 1):
        target = Path(item["local_file"])
        if target.exists() and target.stat().st_size > 0:
            item["status"] = "already had"
            item["size_mb"] = round(target.stat().st_size / 1e6, 2)
            continue
        print(f"[{i}/{total}] {item['course']} > {item['paper']} > {item['link_text']}")
        try:
            data = fetch(item["url"])
            target.parent.mkdir(parents=True, exist_ok=True)
            part = target.with_suffix(".part")
            part.write_bytes(data)
            part.replace(target)          # only becomes a .pdf once fully downloaded
            item["status"] = "downloaded"
            item["size_mb"] = round(len(data) / 1e6, 2)
            print(f"      saved ({item['size_mb']} MB)")
        except Exception as err:          # one bad file must never stop the whole download
            item["status"] = f"FAILED: {err}"
            item["size_mb"] = ""
            failed.append(item)
            print(f"      !! failed: {err}")
        time.sleep(DELAY_SECONDS)
    return failed


def write_catalog(pdfs, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    cols = ["course", "paper", "link_text", "url", "source_page", "local_file", "status", "size_mb"]
    with open(path, "w", newline="", encoding="utf-8-sig") as f:   # utf-8-sig opens cleanly in Excel
        writer = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        writer.writeheader()
        for row in pdfs:
            writer.writerow({c: row.get(c, "") for c in cols})
    print(f"\nList of files written to: {path}")


def main():
    parser = argparse.ArgumentParser(description="Download ICAI study material PDFs.")
    parser.add_argument("--dry-run", action="store_true", help="only list the PDFs, do not download")
    parser.add_argument("--latest-only", action="store_true", help="only the newest exam version of each paper")
    args = parser.parse_args()

    print("Step 1: finding all study-material PDFs on the ICAI website...\n")
    pdfs = crawl(args.latest_only)

    counts = {}
    for p in pdfs:
        counts[p["course"] or "(main page)"] = counts.get(p["course"] or "(main page)", 0) + 1
    print(f"\nFound {len(pdfs)} PDFs:")
    for course, n in counts.items():
        print(f"   {course}: {n}")

    if args.dry_run:
        write_catalog(pdfs, OUT_DIR / "catalog_preview.csv")
        print("Dry run only - nothing downloaded. Open catalog_preview.csv in Excel to check the list.")
        return

    print("\nStep 2: downloading (you can stop with Ctrl+C and resume later)...\n")
    try:
        failed = download_all(pdfs)
    finally:
        write_catalog(pdfs, OUT_DIR / "catalog.csv")

    print(f"\nDone. {len(pdfs) - len(failed)} of {len(pdfs)} PDFs are on disk in: {OUT_DIR}")
    if failed:
        print(f"{len(failed)} failed - just run the script again to retry them.")
        sys.exit(1)


if __name__ == "__main__":
    main()
