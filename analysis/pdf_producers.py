"""Early analysis of PDF Creator / Producer fields straight from the corpus CSVs.

Reads cc-hosts (for the TLD) and pdfinfo (Creator / Producer from the Document
Information dictionary) and writes aggregate counts to results/. No PDF is opened.

Note: the corpus tables have no Author column. pdfinfo exposes only creator and producer
(and the Tika table adds xmp_creator_tool / pdf_producer), so Author has to come from
the PDFs themselves in the scanner.

Usage:
    python analysis/pdf_producers.py
"""

import csv
import gzip
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
META = ROOT / "corpus" / "metadata"
OUT = ROOT / "results" / "pdf_creator_producer_summary.csv"
GROUPS = ["all", "gov", "edu"]
TOP = 40

csv.field_size_limit(sys.maxsize)


def rows(path: Path):
    with gzip.open(path, "rt", encoding="utf-8", newline="") as fh:
        yield from csv.DictReader(fh)


def family(value: str) -> str:
    """Collapse a Creator/Producer string to a product family.

    'Acrobat PDFMaker 25 for Word' and 'Acrobat PDFMaker 11 for Word' -> 'acrobat pdfmaker for word'.
    Multiple producers are joined with '|x|' in pdfinfo; only the first is kept.
    """
    value = value.split("|x|")[0].lower()
    value = re.sub(r"\(.*?\)", " ", value)          # platform notes like (Macintosh)
    value = re.sub(r"[®™©]", "", value)
    value = re.sub(r"\bv?\d+([._]\d+)*\b", " ", value)  # version numbers
    return re.sub(r"\s+", " ", value).strip(" -,;:") or "(empty)"


def main() -> None:
    tld_of = {}
    for r in rows(META / "cc-hosts-20230303.csv.gz"):
        tld_of[r["url_id"]] = r["tld"].lower()

    counts = {(g, f): Counter() for g in GROUPS for f in ("creator", "producer")}
    totals = Counter()
    for r in rows(META / "pdfinfo-20230315.csv.gz"):
        tld = tld_of.get(r["url_id"], "")
        for g in GROUPS:
            if g != "all" and tld != g:
                continue
            totals[g] += 1
            for f in ("creator", "producer"):
                counts[(g, f)][family(r[f] or "")] += 1

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["group", "field", "rank", "family", "pdfs", "share"])
        for (g, f), c in counts.items():
            for rank, (fam, n) in enumerate(c.most_common(TOP), 1):
                w.writerow([g, f, rank, fam, n, f"{n / totals[g]:.4f}"])

    for g in GROUPS:
        print(f"\n== {g}: {totals[g]:,} pdfinfo rows")
        for f in ("creator", "producer"):
            c = counts[(g, f)]
            print(f"  {f}: {len(c):,} distinct families; empty {c['(empty)'] / totals[g]:.1%}")
            for fam, n in c.most_common(8):
                print(f"    {n / totals[g]:6.1%}  {fam[:70]}")
    print(f"\nwrote {OUT}")


if __name__ == "__main__":
    main()
