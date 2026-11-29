"""Scanner core: find files, detect their type, run the right format scanner,
apply the sensitive-string patterns, and write one JSON line per file.

Output schema (one JSON object per line in the .jsonl file):

    {
      "file":       "corpus/pdf/0002949.pdf",
      "type":       "pdf" | "office",
      "size_bytes": 123456,
      "metadata":   {"<field name>": "<value>", ...},   # every extracted string
      "leaks":      {"<leak type>": <count or true/false>, ...},
      "patterns":   {"windows_user_path": [...], "unc_path": [...],
                     "internal_hostname": [...], "intranet_url": [...],
                     "private_ip": [...], "email": [...]}
    }

"metadata" and "leaks" are filled in by the format scanners (office.py, pdf.py).
"patterns" is filled in here, by running patterns.py over every metadata value,
so it is reported as its own category, separate from the format-specific leaks.

Files that cannot be scanned (corrupt, encrypted, unknown type) are written to
the error log instead, and the run continues with the next file.
"""

import json
from pathlib import Path

from scanner import office, pdf
from scanner.patterns import find_patterns

# Which module handles each file type. Each module has scan(path) that returns
# {"metadata": {...}, "leaks": {...}}.
SCANNERS = {
    "office": office,
    "pdf": pdf,
}


class ScanError(Exception):
    """A file we know we cannot scan (reported in the error log)."""


def detect_type(path):
    """Look at the first bytes of the file, not the extension."""
    with open(path, "rb") as f:
        head = f.read(1024)
    if head.startswith(b"PK\x03\x04"):
        return "office"  # ZIP container (.docx/.xlsx/.pptx)
    if b"%PDF" in head:
        return "pdf"  # the PDF spec allows some junk before %PDF
    if head.startswith(b"\xd0\xcf\x11\xe0"):
        # OLE container: old .doc/.xls/.ppt, or a password-protected .docx/.xlsx/.pptx
        raise ScanError("OLE file (legacy or encrypted Office document), not supported")
    raise ScanError("unknown file type")


def scan_file(path):
    """Scan one file and return its result row. May raise any exception."""
    path = Path(path)
    file_type = detect_type(path)
    found = SCANNERS[file_type].scan(path)
    return {
        "file": str(path),
        "type": file_type,
        "size_bytes": path.stat().st_size,
        "metadata": found["metadata"],
        "leaks": found["leaks"],
        "patterns": find_patterns(found["metadata"]),
    }


def list_files(target):
    """A single file, or every file under a folder (hidden files skipped)."""
    target = Path(target)
    if target.is_file():
        return [target]
    return sorted(p for p in target.rglob("*") if p.is_file() and not p.name.startswith("."))


def scan_all(target, output, error_log):
    """Scan everything under target. Returns (number scanned, number of errors)."""
    output = Path(output)
    error_log = Path(error_log)
    output.parent.mkdir(parents=True, exist_ok=True)

    scanned = 0
    errors = 0
    with open(output, "w", encoding="utf-8") as out, open(error_log, "w", encoding="utf-8") as err:
        for path in list_files(target):
            try:
                row = scan_file(path)
            except Exception as e:  # one bad file must never stop the run
                err.write(f"{path}\t{type(e).__name__}: {e}\n")
                errors += 1
                continue
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
            scanned += 1
    return scanned, errors
