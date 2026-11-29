"""Command line entry point.

Usage:
    python -m scrubber <input file> <output file>
"""

import argparse

from scrubber import office


def main():
    parser = argparse.ArgumentParser(description="Remove hidden metadata from an Office file.")
    parser.add_argument("source", help="the .docx / .xlsx / .pptx file to clean")
    parser.add_argument("destination", help="where to write the cleaned copy")
    args = parser.parse_args()

    office.scrub(args.source, args.destination)
    print(f"Cleaned copy: {args.destination}")


if __name__ == "__main__":
    main()
