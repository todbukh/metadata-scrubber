"""Download the Office files found by office_discover.py and build results/office_manifest.csv.

Selection: candidates from corpus/office/candidates.csv, at most --per-host files of each
format per host (so one large site cannot dominate), chosen by sha256(url) order so the
pick is deterministic.

For every download this records the URL, UTC download time, SHA-256, size and the file
type. The type is detected from the package's [Content_Types].xml, not the URL
extension; files that are not a DOCX / XLSX / PPTX package (HTML error pages, macro or
template variants, broken zips) are logged and dropped.

Duplicates: files are stored by hash as corpus/office/files/<sha256>.<type>, so identical
files fetched from several URLs are kept once. The manifest lists each unique file once,
with its first source URL and a count of the other URLs that served the same bytes.

Safety: files are untrusted. They are written under a hash-derived name and only
[Content_Types].xml is read (size-capped) to identify them; nothing is opened in Office.

Resumable: every attempt is appended to corpus/office/fetch_log.csv. URLs with a final
outcome (ok / rejected / robots_disallowed) are not fetched again; errors are retried.

Usage:
    python scanner/office_fetch.py [--per-host 12] [--workers 8]
"""

import argparse
import csv
import hashlib
import io
import re
import sys
import threading
import time
import urllib.parse
import urllib.request
import zipfile
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from office_discover import USER_AGENT, Polite  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OFFICE = ROOT / "corpus" / "office"
CANDIDATES = OFFICE / "candidates.csv"
FILES = OFFICE / "files"
LOG = OFFICE / "fetch_log.csv"
MANIFEST = ROOT / "results" / "office_manifest.csv"

MAX_BYTES = 50 * 1024 * 1024
TIMEOUT = 60
LOG_FIELDS = ["url", "host", "tld", "found_on", "download_date", "status", "detail", "file_type", "sha256", "size_bytes"]
MANIFEST_FIELDS = ["sha256", "file_type", "source_url", "host", "tld", "found_on", "download_date", "size_bytes", "duplicate_urls"]

# Main-part content type -> file type. Macro-enabled and template variants are excluded.
MAIN_TYPES = {
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml": "docx",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml": "xlsx",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml": "pptx",
}

FINAL = {"ok", "rejected", "robots_disallowed"}  # outcomes not retried on a re-run

log_lock = threading.Lock()


def detect_type(data: bytes):
    """Return docx/xlsx/pptx from [Content_Types].xml, or None plus a reason."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            info = z.getinfo("[Content_Types].xml")
            if info.file_size > 1_000_000:
                return None, "oversized [Content_Types].xml"
            ct = z.read(info).decode("utf-8", "replace")
    except KeyError:
        return None, "zip without [Content_Types].xml"
    except zipfile.BadZipFile:
        return None, "not a zip (e.g. HTML page)"
    for override in re.findall(r'ContentType="([^"]+)"', ct):
        if override in MAIN_TYPES:
            return MAIN_TYPES[override], ""
    return None, "other OOXML type (macro-enabled, template, ...)"


def request_url(url: str) -> str:
    """Percent-encode characters (spaces, etc.) that urllib refuses to send, keeping existing escapes."""
    parts = urllib.parse.urlsplit(url)
    return urllib.parse.urlunsplit(parts._replace(
        path=urllib.parse.quote(parts.path, safe="/%:@!$&'()*+,;="),
        query=urllib.parse.quote(parts.query, safe="=&%/:?+,;@!$'()*"),
    ))


def download(url: str, polite: Polite):
    host = urllib.parse.urlsplit(url).netloc
    with polite.host_locks[host]:
        wait = polite.last[host] + 1.0 - time.time()
        if wait > 0:
            time.sleep(wait)
        polite.last[host] = time.time()
        req = urllib.request.Request(request_url(url), headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            data = r.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("larger than 50 MB")
    return data


def fetch_host(rows: list, polite: Polite, writer) -> None:
    for row in rows:
        rec = {k: row.get(k, "") for k in ("url", "host", "tld", "found_on")}
        rec["download_date"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        try:
            if not polite.allowed(request_url(row["url"])):
                rec.update(status="robots_disallowed")
            else:
                data = download(row["url"], polite)
                ftype, why = detect_type(data)
                if ftype is None:
                    rec.update(status="rejected", detail=why, size_bytes=len(data))
                else:
                    digest = hashlib.sha256(data).hexdigest()
                    dest = FILES / f"{digest}.{ftype}"
                    if not dest.exists():
                        tmp = dest.with_suffix(".part")
                        tmp.write_bytes(data)
                        tmp.replace(dest)
                    rec.update(status="ok", file_type=ftype, sha256=digest, size_bytes=len(data))
        except Exception as e:
            rec.update(status="error", detail=f"{type(e).__name__}: {e}"[:200])
        with log_lock:
            writer.writerow(rec)


def select(candidates: list, per_host: int) -> list:
    groups = defaultdict(list)
    for r in candidates:
        groups[(r["host"], r["ext"])].append(r)
    chosen = []
    for key in sorted(groups):
        ranked = sorted(groups[key], key=lambda r: hashlib.sha256(r["url"].encode()).hexdigest())
        chosen.extend(ranked[:per_host])
    return chosen


def build_manifest() -> tuple:
    with open(LOG, encoding="utf-8", newline="") as fh:
        ok = [r for r in csv.DictReader(fh) if r["status"] == "ok"]
    ok.sort(key=lambda r: (r["download_date"], r["url"]))
    first, dups = {}, defaultdict(int)
    for r in ok:
        if r["sha256"] in first:
            dups[r["sha256"]] += 1
        else:
            first[r["sha256"]] = r
    rows = sorted(first.values(), key=lambda r: (r["file_type"], r["sha256"]))
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    with open(MANIFEST, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=MANIFEST_FIELDS, lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({**{k: r[k] for k in MANIFEST_FIELDS if k in r}, "source_url": r["url"], "duplicate_urls": dups[r["sha256"]]})
    return Counter(r["file_type"] for r in rows), len(ok) - len(rows), len({r["host"] for r in rows})


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--per-host", type=int, default=12, help="max files per format per host")
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()

    with open(CANDIDATES, encoding="utf-8", newline="") as fh:
        candidates = list(csv.DictReader(fh))
    done = set()
    if LOG.exists():
        with open(LOG, encoding="utf-8", newline="") as fh:
            done = {r["url"] for r in csv.DictReader(fh) if r["status"] in FINAL}
    todo = [r for r in select(candidates, args.per_host) if r["url"] not in done]
    print(f"{len(candidates)} candidates, {len(todo)} to fetch ({len(done)} already in log)", file=sys.stderr)

    FILES.mkdir(parents=True, exist_ok=True)
    new_log = not LOG.exists()
    by_host = defaultdict(list)
    for r in todo:
        by_host[r["host"]].append(r)
    polite = Polite()
    with open(LOG, "a", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=LOG_FIELDS, lineterminator="\n")
        if new_log:
            writer.writeheader()
        with ThreadPoolExecutor(args.workers) as pool:
            list(pool.map(lambda rows: fetch_host(rows, polite, writer), by_host.values()))

    with open(LOG, encoding="utf-8", newline="") as fh:
        latest = {r["url"]: r["status"] for r in csv.DictReader(fh)}  # last attempt per URL
        print("outcomes (latest attempt per URL):", dict(Counter(latest.values())), file=sys.stderr)
    by_type, dup_count, hosts = build_manifest()
    print(f"manifest: {sum(by_type.values())} unique files {dict(by_type)} from {hosts} hosts; "
          f"{dup_count} duplicate downloads removed -> {MANIFEST}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
