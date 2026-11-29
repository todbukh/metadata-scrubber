"""Command line entry point.

Usage:
    python -m scanner <file-or-folder> -o results/raw/scan.jsonl

Errors go to a log next to the output (scan.jsonl -> scan_errors.log).
"""

import argparse

from scanner.core import scan_all


def main():
    parser = argparse.ArgumentParser(description="Scan PDF and Office files for hidden metadata.")
    parser.add_argument("target", help="a file or a folder to scan (folders are searched recursively)")
    parser.add_argument("-o", "--output", default="results/raw/scan.jsonl", help="JSONL output file")
    args = parser.parse_args()

    error_log = args.output.removesuffix(".jsonl") + "_errors.log"
    scanned, errors = scan_all(args.target, args.output, error_log)
    print(f"Scanned {scanned} files, {errors} errors")
    print(f"Results: {args.output}")
    print(f"Errors:  {error_log}")


if __name__ == "__main__":
    main()
