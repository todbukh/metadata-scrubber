"""Command line entry point.

Usage:
    python -m scrubber <input file> <output file>
"""

import argparse
from pathlib import Path

from scrubber import office, pdf


def main():
    parser = argparse.ArgumentParser(description="Remove hidden metadata from an Office or PDF file.")
    parser.add_argument("source", help="the .docx / .xlsx / .pptx / .pdf file to clean")
    parser.add_argument("destination", help="where to write the cleaned copy")
    args = parser.parse_args()

    if Path(args.source).suffix.lower() == ".pdf":
        pdf.scrub(args.source, args.destination)
    else:
        office.scrub(args.source, args.destination)
    print(f"Cleaned copy: {args.destination}")


if __name__ == "__main__":
    main()
