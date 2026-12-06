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
| Office image EXIF and crop detection | Done |
| Scrubber: image EXIF, flag-only report for risky items | Done |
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

## Out of scope: badly redacted PDFs

A common PDF leak is a "redaction" that only draws a black box over text, leaving the text in the file where it can be copied out.
We tried to detect this and dropped it, because a PDF has no idea what a redaction is: the box is just a dark filled rectangle, drawn the same way as a banner, a table header, a chart bar or a dark page background.
Checking which text lies under a dark rectangle flagged 180 of the 2,000 PDFs, but nearly all of that text was white text on dark backgrounds or text drawn on top of the box, so it was visible anyway.
Telling it apart means rendering each page to see what is actually covered. Even after that, every remaining case we looked at was a layout element, not a redaction.
Boxes that are part of an image, or pages that are scanned images, cannot be checked this way at all.
Fixing a bad redaction would also mean deleting text from the page, which goes against the scrubber's rule of never changing the visible document.

## Documents

- [USER_MANUAL.md](USER_MANUAL.md): installing and using the scanner, scrubber and analysis tools
- [DESIGN.md](DESIGN.md): how the system is built and why
