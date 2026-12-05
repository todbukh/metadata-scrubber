# Metadata Scrubber

**Author:** Todd Burged
**Computing ID:** jfx8vc
**Course:** CS 4501: Privacy in the Internet Age

Published documents often contain more information than what is visible: author names and Windows usernames in document properties, tracked changes and comments in Word files, hidden sheets in Excel, speaker notes in PowerPoint, camera and GPS data in embedded photos, and earlier versions of a PDF saved inside the same file.

## Goals

1. **Measure** how common these leaks are in documents published by .gov and .edu sites.
2. **Build a scrubber** that removes the hidden content while keeping the visible document intact.
3. **Evaluate** the scrubber against existing tools (mat2, exiftool, Word's "Inspect Document").

## Status (in progress)

| Part | State |
|------|-------|
| Corpus: 2,000 PDFs (Common Crawl sample) and 375 Office files (crawled) | Done |
| Scanner: Office and PDF metadata, hidden content, sensitive strings | Done |
| Survey, charts, leak examples | Done |
| Scrubber: Office properties, comments, tracked changes, rsids, notes, printers | Done |
| Scrubber: PDF metadata, annotations, attachments, JavaScript, old revisions | Done |
| Scrubber: image EXIF, flag-only report for risky items | To do |
| Fake-redaction detection in PDFs, Office image EXIF and crops | Done |
| Scanner validation on hand-labeled files | Labels to fill in |
| Verification and comparison with mat2 / exiftool | To do |

## First results

From 2,375 documents (run of 2026-11-29, 0 scan errors):

| | PDF | DOCX | XLSX | PPTX |
|---|---|---|---|---|
| Files | 2,000 | 166 | 146 | 63 |
| At least one leak | 30% | 100% | 85% | 48% |
| Author name in properties | 56% | 93% | 64% | 92% |
| Sensitive string (user path, internal server, email, ...) | 1% | 15% | 42% | 19% |

Other findings: 12% of PDFs still contain earlier versions of themselves, 12% contain images with their own EXIF or XMP metadata, 65% of spreadsheets name the printer they were last printed on (often an internal print server), and 41% of slide decks contain speaker notes.
`results/leak_examples.md` describes five real cases, and the charts are in `results/figures/`.

## Documents

- [USER_MANUAL.md](USER_MANUAL.md): installing and using the scanner, scrubber and analysis tools
- [DESIGN.md](DESIGN.md): how the system is built and why
