"""Run the scanner over the whole corpus and write aggregate counts.

Steps:
  1. Scan corpus/pdf and corpus/office/files (raw output -> results/raw/, gitignored).
  2. Join each result with its manifest row (source, format, TLD, host).
  3. Count, for each group of files, how many have each leak.
     Writes results/survey_aggregate.csv, which holds counts only, no raw values.

Groups: format (pdf, docx, xlsx, pptx, or office = all three) x tld (all, gov, edu).

Columns of survey_aggregate.csv:
  format, tld   the group
  measure       what is counted (see below)
  files         number of files in the group with that measure
  total         number of files it is out of (scanned files; all files for scan_error)
  share         files / total
  hosts         number of different websites those files came from

Measures:
  files               every file in the group (scanned or not)
  scan_error          files the scanner could not read (listed in the error log)
  leak:<key>          leak count > 0 (or true); for pdf_revisions, more than 1 save
  pattern:<category>  at least one sensitive string from patterns.py
  field:<name>        a non-empty author / last_modified_by / company field
  any_leak            at least one leak:* measure
  any_pattern         at least one pattern:* measure

Also writes results/tool_leaks.csv: the same measures for the files made by each
creator tool (PDF Creator / Office Application) with at least MIN_TOOL_FILES files.

Usage:
    python analysis/survey.py
"""

import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

from pdf_producers import family  # same name clean-up as the earlier producer analysis

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from scanner.core import scan_all  # noqa: E402

RAW = ROOT / "results" / "raw"
OUT = ROOT / "results" / "survey_aggregate.csv"
TOOL_OUT = ROOT / "results" / "tool_leaks.csv"
MIN_TOOL_FILES = 20  # tool_leaks.csv only lists tools that made at least this many files

# source name -> (folder to scan, manifest, manifest column that matches the file name)
SOURCES = {
    "pdf": (ROOT / "corpus" / "pdf", ROOT / "results" / "pdf_sample_manifest.csv", "file_id"),
    "office": (ROOT / "corpus" / "office" / "files", ROOT / "results" / "office_manifest.csv", "sha256"),
}

# Metadata fields that name a person or organization.
IDENTITY_FIELDS = {
    "author": ["info:Author", "xmp:dc:creator", "core.xml:creator"],
    "last_modified_by": ["core.xml:lastModifiedBy"],
    "company": ["info:Company", "app.xml:Company"],
}


def read_manifest(path, key):
    with open(path, newline="", encoding="utf-8") as f:
        return {row[key]: row for row in csv.DictReader(f)}


def read_errors(path):
    """Error log lines are '<file>\t<error>'. Returns the list of file paths."""
    with open(path, encoding="utf-8") as f:
        return [line.split("\t")[0] for line in f if line.strip()]


def measures(row):
    """Every measure one scanned file has, e.g. {"leak:word_comments", "field:author"}."""
    found = set()
    for key, value in row["leaks"].items():
        if key == "pdf_revisions":
            value = value > 1  # 1 save is normal; more means older versions are still inside
        if value:
            found.add(f"leak:{key}")
    for category, matches in row["patterns"].items():
        if matches:
            found.add(f"pattern:{category}")

    metadata = row["metadata"]
    for name, fields in IDENTITY_FIELDS.items():
        if any(metadata.get(f, "").strip() for f in fields):
            found.add(f"field:{name}")

    if any(m.startswith("leak:") for m in found):
        found.add("any_leak")
    if any(m.startswith("pattern:") for m in found):
        found.add("any_pattern")
    return found


def creator_tool(row):
    """Program that made the file: PDF Creator (version numbers removed) or Office Application."""
    metadata = row["metadata"]
    if row["type"] == "pdf":
        return family(metadata.get("info:Creator", ""))
    return metadata.get("app.xml:Application", "").strip() or "(empty)"


def groups(file_format, tld):
    """Every group one file belongs to."""
    formats = [file_format] if file_format == "pdf" else [file_format, "office"]
    return [(f, t) for f in formats for t in ("all", tld)]


def main():
    RAW.mkdir(parents=True, exist_ok=True)

    # files[group][measure] = set of file names; hosts[group][measure] = set of hosts
    files = defaultdict(lambda: defaultdict(set))
    hosts = defaultdict(lambda: defaultdict(set))
    # by_tool[(source, tool)] = list of measure sets, one per file made by that tool
    by_tool = defaultdict(list)
    errors_total = 0
    files_total = 0

    for source, (folder, manifest_path, key) in SOURCES.items():
        output = RAW / f"{source}_scan.jsonl"
        error_log = RAW / f"{source}_scan_errors.log"
        scanned, errors = scan_all(folder, output, error_log)
        print(f"{source}: scanned {scanned}, errors {errors}")

        manifest = read_manifest(manifest_path, key)
        results = {}
        tool_of = {}  # file name -> creator tool (scanned files only)
        with open(output, encoding="utf-8") as f:
            for line in f:
                row = json.loads(line)
                name = Path(row["file"]).stem
                results[name] = measures(row)
                tool_of[name] = creator_tool(row)
        for path in read_errors(error_log):
            results[Path(path).stem] = {"scan_error"}

        # Every manifest file must have a result or a logged error, and nothing extra.
        missing = manifest.keys() - results.keys()
        extra = results.keys() - manifest.keys()
        if missing or extra:
            sys.exit(f"{source}: {len(missing)} manifest files without a result, "
                     f"{len(extra)} scanned files not in the manifest")

        for name, found in results.items():
            info = manifest[name]
            file_format = "pdf" if source == "pdf" else info["file_type"]
            for group in groups(file_format, info["tld"]):
                for measure in found | {"files"}:
                    files[group][measure].add(name)
                    hosts[group][measure].add(info["host"])
            if name in tool_of:
                by_tool[(source, tool_of[name])].append(found)
        files_total += len(manifest)
        errors_total += errors

    rows = []
    for group in sorted(files):
        counts = files[group]
        everything = len(counts["files"])
        scanned = everything - len(counts["scan_error"])
        for measure in sorted(counts):
            total = everything if measure in ("files", "scan_error") else scanned
            rows.append(make_row(group, measure, len(counts[measure]), total, len(hosts[group][measure])))
        if "scan_error" not in counts:  # always report the error rate, even when it is 0
            rows.append(make_row(group, "scan_error", 0, everything, 0))

    with open(OUT, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["format", "tld", "measure", "files", "total", "share", "hosts"])
        writer.writeheader()
        writer.writerows(rows)

    write_tool_leaks(by_tool)

    print(f"Total: {files_total} files, {errors_total} errors "
          f"(error rate {errors_total / files_total:.2%})")
    print(f"Wrote {OUT}")


def write_tool_leaks(by_tool):
    """Leak rates for each creator tool with at least MIN_TOOL_FILES files.
    Answers questions like "do PDFs made by PDFMaker leak the author more often?"."""
    rows = []
    for (source, tool), found_sets in sorted(by_tool.items()):
        total = len(found_sets)
        if total < MIN_TOOL_FILES:
            continue  # too few files for a meaningful percentage
        counts = defaultdict(int)
        for found in found_sets:
            for measure in found:
                counts[measure] += 1
        for measure in sorted(counts):
            rows.append({
                "source": source,
                "tool": tool,
                "measure": measure,
                "files": counts[measure],
                "total": total,
                "share": round(counts[measure] / total, 4),
            })
    with open(TOOL_OUT, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["source", "tool", "measure", "files", "total", "share"])
        writer.writeheader()
        writer.writerows(rows)
    print(f"Wrote {TOOL_OUT}")


def make_row(group, measure, n, total, host_count):
    file_format, tld = group
    return {
        "format": file_format,
        "tld": tld,
        "measure": measure,
        "files": n,
        "total": total,
        "share": round(n / total, 4) if total else 0,
        "hosts": host_count,
    }


if __name__ == "__main__":
    main()
