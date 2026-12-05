"""Check the scanner against hand-labeled files.

Step 1: pick a sample and write an empty labels file:

    python analysis/validate.py --make-labels

This writes results/scanner_labels.csv with one row per (file, leak type).
Open each file (Word, Excel, PowerPoint, Acrobat, an EXIF viewer, ...) and fill
the "expected" column with yes or no. Leave a row blank to skip it.

Step 2: compare the scanner with the labels:

    python analysis/validate.py

This scans every labeled file again and writes results/scanner_validation.md:
per-type accuracy (labeled rows the scanner got right), the rows it got
wrong, and the known limitations.
"""

import csv
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from scanner.core import scan_file  # noqa: E402

LABELS = Path("results/scanner_labels.csv")
REPORT = Path("results/scanner_validation.md")

# How many files of each format to label, and which leak types to check for each.
# The names are the scanner's "leaks" keys, or a pattern name from patterns.py.
SAMPLE = {
    "pdf": (6, ["pdf_revisions", "pdf_annotations", "pdf_attachments",
                "pdf_images_with_metadata", "pdf_fake_redactions", "email"]),
    "docx": (4, ["word_insertions", "word_deletions", "word_comments",
                 "office_images_with_exif", "office_cropped_images", "email"]),
    "xlsx": (4, ["excel_hidden_sheets", "excel_hidden_rows", "excel_hidden_columns",
                 "printer_settings", "email"]),
    "pptx": (4, ["pptx_slides_with_notes", "pptx_hidden_slides",
                 "office_images_with_exif", "office_cropped_images", "email"]),
}

LIMITATIONS = [
    "`pdf_revisions` counts `%%EOF` markers. Here \"yes\" means more than one save.",
    "Fake-redaction detection also flags dark table borders, bars and dark backgrounds "
    "with text on them. Boxes drawn as images or as non-rectangular paths are missed.",
    "Office EXIF is read only from formats Pillow can open (JPEG, PNG, TIFF, ...); "
    "EMF/WMF images are skipped.",
    "A crop is detected from `<a:srcRect>` only. Pictures cropped another way "
    "(e.g. VML in old .doc-converted files) are missed.",
    "Excel and PowerPoint comments are not detected.",
    "The sample is small (~18 files), so the accuracy numbers are rough.",
]


def make_labels():
    random.seed(0)
    rows = []
    for fmt, (count, types) in SAMPLE.items():
        folder = Path("corpus/pdf" if fmt == "pdf" else "corpus/office/files")
        files = sorted(folder.glob(f"*.{fmt}"))
        for path in random.sample(files, count):
            for leak_type in types:
                rows.append({"file": str(path), "leak_type": leak_type, "expected": ""})
    with open(LABELS, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["file", "leak_type", "expected"])
        writer.writeheader()
        writer.writerows(rows)
    print(f"Wrote {len(rows)} rows to {LABELS}; fill in the 'expected' column.")


def scanner_says_yes(row, leak_type):
    if leak_type in row["patterns"]:
        return len(row["patterns"][leak_type]) > 0
    value = row["leaks"].get(leak_type, 0)
    if leak_type == "pdf_revisions":
        return value > 1  # one save is normal
    return bool(value)


def validate():
    with open(LABELS, newline="") as f:
        labels = [r for r in csv.DictReader(f) if r["expected"].strip()]

    scans = {}
    totals = {}  # leak type -> [labeled, correct]
    wrong = []
    for label in labels:
        if label["file"] not in scans:
            scans[label["file"]] = scan_file(label["file"])
        expected = label["expected"].strip().lower() == "yes"
        got = scanner_says_yes(scans[label["file"]], label["leak_type"])
        counts = totals.setdefault(label["leak_type"], [0, 0])
        counts[0] += 1
        if got == expected:
            counts[1] += 1
        else:
            wrong.append((label["file"], label["leak_type"], expected, got))

    lines = ["# Scanner validation", "",
             f"{len(scans)} hand-labeled files, {len(labels)} labels.", "",
             "| Leak type | Labeled | Correct | Accuracy |", "|---|---|---|---|"]
    for leak_type, (labeled, correct) in sorted(totals.items()):
        lines.append(f"| {leak_type} | {labeled} | {correct} | {correct / labeled:.0%} |")
    lines += ["", "## Mistakes", ""]
    if not wrong:
        lines.append("None.")
    for file, leak_type, expected, got in wrong:
        kind = "false positive" if got else "missed"
        lines.append(f"- `{file}` {leak_type}: {kind}")
    lines += ["", "## Known limitations", ""]
    lines += [f"- {item}" for item in LIMITATIONS]
    REPORT.write_text("\n".join(lines) + "\n")
    print(f"Wrote {REPORT}")


if __name__ == "__main__":
    if "--make-labels" in sys.argv:
        make_labels()
    else:
        validate()
