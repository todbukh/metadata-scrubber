"""Scan one file and print what it leaks, in plain text.

Prints three sections:
  1. Leak counts that are not zero (tracked changes, hidden sheets, ...)
  2. Sensitive strings found by patterns.py (usernames, UNC paths, emails, ...)
  3. The leaked values themselves: author fields, deleted text, comments,
     accounts, hidden sheet names, printer names, speaker notes, GPS, ...

Usage:
    python analysis/show_leaks.py <file>
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from scanner.core import scan_file  # noqa: E402

MAX_LENGTH = 200  # long values (rsids, speaker notes) are cut to this many characters

# Metadata fields worth showing. Everything else (dates, page counts, image sizes)
# is left out so the output stays short.
NAME_FIELDS = [
    "core.xml:creator", "core.xml:lastModifiedBy", "app.xml:Company", "app.xml:Template",
    "info:Author", "info:Creator", "info:Producer", "info:Company", "xmp:dc:creator",
]
# Field names that start with one of these (word:comment#0, printer#2, ...).
LEAK_PREFIXES = (
    "word:", "excel:", "pptx:", "printer#", "embedded#", "attachment#", "annotation:",
)
# Image fields: camera model and GPS position.
IMAGE_WORDS = ("GPS", "Make", "Model", "Artist", "SerialNumber")


def is_leak_field(name, value):
    if name in NAME_FIELDS or name.startswith(LEAK_PREFIXES):
        return True
    if name.startswith("image#"):
        return any(word in name for word in IMAGE_WORDS)
    if name == "xmp:xmpMM:History":
        return True
    if ".rels#" in name:  # relationship targets: only links that leave the file
        return "://" in value or value.startswith("\\\\")
    return False


def short(value):
    value = " ".join(value.split())  # one line
    if len(value) > MAX_LENGTH:
        return value[:MAX_LENGTH] + f"... ({len(value)} characters)"
    return value


def main():
    if len(sys.argv) != 2:
        sys.exit("Usage: python analysis/show_leaks.py <file>")
    row = scan_file(sys.argv[1])

    print(f"{row['file']}  ({row['type']}, {row['size_bytes']:,} bytes)")

    print("\nLeak counts")
    leaks = {k: v for k, v in row["leaks"].items() if v}
    if "pdf_revisions" in leaks and leaks["pdf_revisions"] <= 1:
        del leaks["pdf_revisions"]  # 1 save is normal
    for key, value in leaks.items():
        print(f"  {key}: {value}")
    if not leaks:
        print("  (none)")

    print("\nSensitive strings")
    # The same string often shows up in many fields (one per printer, ...): print it once.
    fields = {}  # (category, match) -> fields it was found in
    for category, matches in row["patterns"].items():
        for m in matches:
            fields.setdefault((category, m["match"]), []).append(m["field"])
    for (category, match), where in fields.items():
        more = f" and {len(where) - 1} more" if len(where) > 1 else ""
        print(f"  {category}: {match}  (in {where[0]}{more})")
    if not fields:
        print("  (none)")

    print("\nLeaked values")
    found = False
    for name, value in row["metadata"].items():
        if is_leak_field(name, value) and value.strip():
            print(f"  {name} = {short(value)}")
            found = True
    if not found:
        print("  (none)")


if __name__ == "__main__":
    main()
