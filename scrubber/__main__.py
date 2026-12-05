"""Command line entry point.

Usage:
    python -m scrubber <input file> -o <output file> [--report report.json]

Prints what was removed and what was only flagged. --report also saves that
as JSON.
"""

import argparse
import json
from pathlib import Path

from scrubber import office, pdf
from scrubber.report import make_report, summary


def main():
    parser = argparse.ArgumentParser(description="Remove hidden metadata from an Office or PDF file.")
    parser.add_argument("source", help="the .docx / .xlsx / .pptx / .pdf file to clean")
    parser.add_argument("-o", "--output", required=True, help="where to write the cleaned copy")
    parser.add_argument("--report", help="also save the report as JSON to this file")
    args = parser.parse_args()

    if Path(args.source).suffix.lower() == ".pdf":
        pdf.scrub(args.source, args.output)
    else:
        office.scrub(args.source, args.output)

    report = make_report(args.source, args.output)
    print(summary(report))
    if args.report:
        Path(args.report).write_text(json.dumps(report, indent=2))
        print(f"\nReport: {args.report}")


if __name__ == "__main__":
    main()
