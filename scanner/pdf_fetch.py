"""Download the PDFs listed in results/pdf_sample_manifest.csv into corpus/pdf/.

Each corpus zip is ~1-3 GB and a random sample touches thousands of them, so zips are
never downloaded whole. Instead the zip's central directory and only the wanted
members are fetched with HTTP Range requests.

Safety: the PDFs are untrusted. Bytes are written straight to
corpus/pdf/<7-digit id>.pdf under a name taken from the manifest (validated against a
strict pattern), never from the zip, so archive entry names cannot influence paths.
Nothing is opened in a viewer or executed. Each file's SHA-256 is checked against the
corpus's recorded digest, and a mismatching file is discarded.

Resumable: files that already exist and verify are skipped.

Usage:
    python scanner/pdf_fetch.py [--workers 8]
"""

import argparse
import csv
import hashlib
import io
import re
import sys
import time
import urllib.request
import zipfile
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "results" / "pdf_sample_manifest.csv"
OUT_DIR = ROOT / "corpus" / "pdf"
BASE = "https://downloads.digitalcorpora.org/corpora/files/CC-MAIN-2021-31-PDF-UNTRUNCATED/zipfiles"
ID_RE = re.compile(r"^\d{7}$")
ZIP_RE = re.compile(r"^\d{4}\.zip$")
BLOCK = 128 * 1024


def zip_url(zip_name: str) -> str:
    lo = int(zip_name[:4]) // 1000 * 1000
    return f"{BASE}/{lo:04d}-{lo + 999:04d}/{zip_name}"


class RangeFile(io.RawIOBase):
    """Read-only seekable file backed by HTTP Range requests (what zipfile needs)."""

    def __init__(self, url: str):
        self.url, self.pos = url, 0
        self._block_start, self._block = -1, b""
        req = urllib.request.Request(url, headers={"Range": "bytes=0-0", "User-Agent": "metadata-scrubber-research"})
        with urllib.request.urlopen(req, timeout=60) as r:
            self.size = int(r.headers["Content-Range"].split("/")[1])
            self.url = r.geturl()  # resolved once, so later reads skip the redirect

    def _get(self, start: int, length: int) -> bytes:
        end = min(start + length, self.size) - 1
        for attempt in range(4):
            try:
                req = urllib.request.Request(self.url, headers={"Range": f"bytes={start}-{end}", "User-Agent": "metadata-scrubber-research"})
                with urllib.request.urlopen(req, timeout=120) as r:
                    return r.read()
            except Exception:
                if attempt == 3:
                    raise
                time.sleep(2 ** attempt)

    def readable(self): return True
    def seekable(self): return True
    def tell(self): return self.pos

    def seek(self, offset, whence=io.SEEK_SET):
        self.pos = {io.SEEK_SET: offset, io.SEEK_CUR: self.pos + offset, io.SEEK_END: self.size + offset}[whence]
        return self.pos

    def read(self, n=-1):
        if n < 0:
            n = self.size - self.pos
        n = min(n, self.size - self.pos)
        if n <= 0:
            return b""
        if n >= BLOCK:  # large reads (PDF bodies) go straight to the network
            data = self._get(self.pos, n)
        else:  # small reads (headers, central directory) share an aligned block cache
            start = self.pos // BLOCK * BLOCK
            if start != self._block_start or self.pos + n > start + len(self._block):
                self._block_start, self._block = start, self._get(start, BLOCK * 2)
            off = self.pos - self._block_start
            data = self._block[off:off + n]
            if len(data) < n:
                data = self._get(self.pos, n)
        self.pos += len(data)
        return data

    def readinto(self, b):
        data = self.read(len(b))
        b[:len(data)] = data
        return len(data)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch_zip(zip_name: str, rows: list) -> dict:
    """Fetch the wanted members of one zip. Returns counts by outcome."""
    stats = {"ok": 0, "skipped": 0, "bad_hash": 0, "missing": 0, "error": 0}
    todo = []
    for r in rows:
        dest = OUT_DIR / f"{r['file_id']}.pdf"
        if dest.exists() and sha256(dest) == r["sha256"]:
            stats["skipped"] += 1
        else:
            todo.append(r)
    if not todo:
        return stats
    try:
        with zipfile.ZipFile(RangeFile(zip_url(zip_name))) as z:
            names = set(z.namelist())
            for r in todo:
                member = f"{r['file_id']}.pdf"
                dest = OUT_DIR / member
                if member not in names:
                    stats["missing"] += 1
                    continue
                data = z.read(member)
                if hashlib.sha256(data).hexdigest() != r["sha256"]:
                    stats["bad_hash"] += 1
                    continue
                tmp = dest.with_suffix(".part")  # write then rename, so an interrupted run never leaves a truncated PDF
                tmp.write_bytes(data)
                tmp.replace(dest)
                stats["ok"] += 1
    except Exception as e:
        print(f"  {zip_name}: {type(e).__name__}: {e}", file=sys.stderr)
        stats["error"] += len(todo) - stats["ok"]
    return stats


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()

    by_zip = defaultdict(list)
    with open(MANIFEST, encoding="utf-8", newline="") as fh:
        for r in csv.DictReader(fh):
            if not (ID_RE.match(r["file_id"]) and ZIP_RE.match(r["zip"])):
                sys.exit(f"refusing malformed manifest row: {r['file_id']!r} {r['zip']!r}")
            by_zip[r["zip"]].append(r)
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    total = defaultdict(int)
    done = 0
    with ThreadPoolExecutor(args.workers) as pool:
        futures = {pool.submit(fetch_zip, z, rows): z for z, rows in by_zip.items()}
        for fut in as_completed(futures):
            for k, v in fut.result().items():
                total[k] += v
            done += 1
            if done % 100 == 0 or done == len(by_zip):
                print(f"zips {done}/{len(by_zip)}  {dict(total)}", file=sys.stderr)
    print(dict(total))
    return 0 if not (total["bad_hash"] or total["missing"] or total["error"]) else 1


if __name__ == "__main__":
    sys.exit(main())
