"""Report of what the scrubber removed and what it only flagged.

Some things are risky to remove automatically (hidden sheets, rows and columns,
hidden slides, external links, pivot caches, cropped images, signatures, fake
redactions, ...), because removing them could change what the document shows
or how it works. The scrubber leaves them in and this report flags them.

The report is built with the scanner: scan the original, scan the cleaned copy,
and compare the leak counts.
- removed: found in the original, gone (or fewer) in the cleaned copy
- flagged: still in the cleaned copy, for the user to check by hand
"""

from scanner.core import scan_file

SIGNATURE_WARNING = ("The original file is digitally signed. "
                     "Cleaning changes the file, so the signature is no longer valid.")


def make_report(source, destination):
    original = scan_file(source)
    cleaned = scan_file(destination)
    before, after = original["leaks"], cleaned["leaks"]

    removed = {}
    # Author, dates, comments, deleted text, EXIF values, ... (every value the scanner extracts)
    gone = [key for key in original["metadata"] if key not in cleaned["metadata"]]
    if gone:
        removed["metadata_values"] = len(gone)
    flagged = {}
    for leak, count in before.items():
        left = after.get(leak, 0)
        if count and left != count:
            removed[leak] = count
        # One revision is what every PDF has, so it is not a leak.
        if left and not (leak == "pdf_revisions" and left == 1):
            flagged[leak] = left

    warnings = []
    if before.get("pdf_signatures") or before.get("office_signatures"):
        warnings.append(SIGNATURE_WARNING)

    return {"source": str(source), "destination": str(destination),
            "removed": removed, "flagged": flagged, "warnings": warnings}


def summary(report):
    """The report as text for the terminal."""
    lines = [f"Cleaned copy: {report['destination']}", "", "Removed"]
    lines += [f"  {leak}: {count}" for leak, count in report["removed"].items()] or ["  nothing"]
    lines += ["", "Flagged (left in the file, check by hand)"]
    lines += [f"  {leak}: {count}" for leak, count in report["flagged"].items()] or ["  nothing"]
    for warning in report["warnings"]:
        lines += ["", "WARNING: " + warning]
    return "\n".join(lines)
