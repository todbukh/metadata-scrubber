"""Build a reproducible random sample of PDFs from CC-MAIN-2021-31-PDF-UNTRUNCATED.

The sample is drawn from the corpus metadata tables only; no PDF is opened here.

Selection (fully deterministic given the metadata files, --seed and --n):
  1. take every URL in cc-hosts whose TLD is in --tlds (default: gov, edu);
  2. join cc-provenance and keep URLs whose file was actually obtained
     (fetched_status ADDED_TO_REPOSITORY / REFETCHED_SUCCESS), non-empty, and no
     larger than --max-bytes;
  3. collapse duplicates: one row per PDF (file_name), keeping the lowest url_id,
     because the same PDF can come from several URLs;
  4. rank PDFs by sha256("<seed>:<file_name>") and keep the first --n.

Step 4 uses a hash rather than random.sample so the result does not depend on the
Python version's RNG implementation.

Usage:
    python scanner/pdf_sample.py                  # writes results/pdf_sample_manifest.csv
    python scanner/pdf_sample.py --verify         # rebuild and compare to the committed manifest
"""

import argparse
import csv
import gzip
import hashlib
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
META = ROOT / "corpus" / "metadata"
MANIFEST = ROOT / "results" / "pdf_sample_manifest.csv"

HOSTS = "cc-hosts-20230303.csv.gz"
PROVENANCE = "cc-provenance-20230303.csv.gz"

DEFAULT_SEED = 202131
DEFAULT_N = 2000
DEFAULT_MAX_BYTES = 50 * 1024 * 1024
OK_STATUSES = {"ADDED_TO_REPOSITORY", "REFETCHED_SUCCESS"}
FIELDS = ["file_id", "url_id", "source_url", "host", "tld", "zip", "sha256", "size_bytes"]
FILE_NAME_RE = re.compile(r"^\d{7}\.pdf$")

csv.field_size_limit(sys.maxsize)


def read_csv(path: Path):
    with gzip.open(path, "rt", encoding="utf-8", newline="") as fh:
        yield from csv.DictReader(fh)


def zip_name(file_name: str) -> str:
    return file_name[:4] + ".zip"


def rank_key(seed: int, file_name: str) -> str:
    return hashlib.sha256(f"{seed}:{file_name}".encode()).hexdigest()


def build(seed: int, n: int, tlds: set, max_bytes: int) -> list:
    # Step 1: gov/edu URLs. url_id -> (file_name, host, tld)
    wanted = {}
    for row in read_csv(META / HOSTS):
        if row["tld"].lower() in tlds and FILE_NAME_RE.match(row["file_name"]):
            wanted[row["url_id"]] = (row["file_name"], row["host"], row["tld"].lower())
    print(f"hosts: {len(wanted):,} URLs in TLDs {sorted(tlds)}", file=sys.stderr)

    # Steps 2-3: fetched files only; one row per PDF, lowest url_id wins.
    best = {}
    for row in read_csv(META / PROVENANCE):
        uid = row["url_id"]
        if uid not in wanted or row["fetched_status"] not in OK_STATUSES:
            continue
        try:
            size = int(row["fetched_length"])
        except ValueError:
            continue
        if not 0 < size <= max_bytes or not row["fetched_digest"]:
            continue
        file_name, host, tld = wanted[uid]
        if file_name in best and int(best[file_name]["url_id"]) <= int(uid):
            continue
        best[file_name] = {
            "file_id": file_name[:-4], "url_id": uid, "source_url": row["url"],
            "host": host, "tld": tld, "zip": zip_name(file_name),
            "sha256": row["fetched_digest"], "size_bytes": size,
        }
    print(f"candidates: {len(best):,} unique PDFs", file=sys.stderr)

    # Step 4: deterministic pick.
    chosen = sorted(best, key=lambda f: (rank_key(seed, f), f))[:n]
    return [best[f] for f in sorted(chosen)]


def write_manifest(rows: list, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seed", type=int, default=DEFAULT_SEED)
    ap.add_argument("--n", type=int, default=DEFAULT_N)
    ap.add_argument("--tlds", default="gov,edu")
    ap.add_argument("--max-bytes", type=int, default=DEFAULT_MAX_BYTES)
    ap.add_argument("--out", type=Path, default=MANIFEST)
    ap.add_argument("--verify", action="store_true", help="rebuild and compare against --out instead of writing")
    args = ap.parse_args()

    rows = build(args.seed, args.n, {t.strip().lower() for t in args.tlds.split(",")}, args.max_bytes)
    if args.verify:
        tmp = args.out.with_suffix(".rebuilt.csv")
        write_manifest(rows, tmp)
        same = tmp.read_bytes() == args.out.read_bytes()
        tmp.unlink()
        print("manifest reproduced exactly" if same else "MISMATCH: rebuilt manifest differs")
        return 0 if same else 1
    write_manifest(rows, args.out)
    print(f"wrote {len(rows):,} rows to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
