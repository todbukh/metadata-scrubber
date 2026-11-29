# Metadata Scrubber

Public documents often leak more than their authors intend: author names and usernames in document properties, tracked changes and comments in Word files, hidden sheets and speaker notes in Excel and PowerPoint, GPS coordinates in embedded photos, cropped-out image regions, and "redactions" in PDFs that are just black boxes drawn over text.
This project:
- measures how common these leaks are by scanning a corpus of public PDFs and Office documents from .gov and .edu sites
- and provides a scrubber that removes the hidden content while keeping the visible document intact.
- The scrubber is then evaluated against existing tools such as mat2, exiftool, and Word's "Inspect Document".

## Layout

| Folder      | Contents                                                |
|-------------|---------------------------------------------------------|
| `scanner/`  | Detects hidden metadata and leak artifacts in documents |
| `scrubber/` | Removes the detected artifacts                          |
| `analysis/` | Statistics and charts built from scan results           |
| `corpus/`   | Downloaded documents                                    |
| `results/`  | Aggregated / redacted results                           |
| `samples/`  | Small hand-made sample files for demos and tests        |
| `tests/`    | Automated tests                                         |

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

brew install exiftool qpdf mat2
brew install --cask libreoffice   # provides `soffice` for headless use
```

## Installed versions

Recorded on 2026-11-15 (macOS 26, Apple Silicon).

| Tool / package | Version  |
|----------------|----------|
| Python         | 3.14.7   |
| lxml           | 6.1.3    |
| pikepdf        | 10.18.1  |
| PyMuPDF        | 2.1      |
| Pillow         | 13.0.0   |
| pandas         | 3.1.1    |
| matplotlib     | 3.11.2   |
| pytest         | 9.2.0    |
| exiftool       | 13.55    |
| mat2           | 0.15.0   |
| qpdf           | 12.4.2   |
| LibreOffice    | 26.8.3.1 |

## Running the scanner

```bash
python -m scanner corpus/ -o results/raw/scan.jsonl   # a file or a folder
python -m pytest                                      # unit tests
```

The scanner identifies each file by its first bytes (`PK` means Office/ZIP, `%PDF` means PDF), not by its extension.
It writes one JSON line per file to the output file.
Files it can't read (corrupt, encrypted, or an unknown type) go to `scan_errors.log` beside the output, and the run keeps going.

Each line contains:

| Field        | Contents                                                                   |
|--------------|----------------------------------------------------------------------------|
| `file`       | Path of the scanned file                                                   |
| `type`       | `office` or `pdf`                                                          |
| `size_bytes` | File size                                                                  |
| `metadata`   | Every metadata string the format scanner extracted (field name → value)    |
| `leaks`      | Format-specific leak counts (tracked changes, hidden sheets, ...)          |
| `patterns`   | Sensitive strings found in `metadata`: `windows_user_path` (with username), `unc_path`, `internal_hostname`, `intranet_url`, `private_ip`, `email` |

The output holds raw personal values, so it belongs in `results/raw/` (gitignored).

### Office leak counts

| Format | `leaks` keys (each one is a count) |
|--------|-----------------------------------|
| All    | `external_relationships`, `embedded_objects`, `printer_settings` |
| Word   | `word_insertions`, `word_deletions`, `word_moves_from`, `word_moves_to`, `word_format_changes`, `word_paragraph_changes`, `word_comments`, `word_resolved_comments`, `word_rsids` |
| Excel  | `excel_hidden_sheets`, `excel_very_hidden_sheets`, `excel_hidden_rows`, `excel_hidden_columns`, `excel_external_links`, `excel_pivot_caches`, `excel_defined_names` |
| PowerPoint | `pptx_slides_with_notes`, `pptx_hidden_slides` |

The matching values go in `metadata`: deleted text, change and comment authors, comment text, `people.xml` accounts, rsids, the attached template, hidden sheet names, defined names, printer names, speaker notes, and every `.rels` target.

### PDF leak counts

| `leaks` key | Value |
|-------------|-------|
| `pdf_revisions` | Number of saves: `%%EOF` markers in the raw bytes, minus one for linearized files and one per `/XRefStm` (Word's "hybrid" PDFs write two markers in a single save). More than 1 means earlier versions are still inside the file |
| `pdf_annotations`, `pdf_form_fields`, `pdf_attachments`, `pdf_optional_content`, `pdf_javascript`, `pdf_signatures` | `true` / `false` |
| `pdf_images_with_metadata` | Number of embedded images with their own XMP or EXIF |

The matching values go in `metadata`: the Info dictionary (`info:Author`, ...), every XMP value including the `xmpMM:History` entries and document IDs (`xmp:xmpMM:DocumentID`, ...), the trailer `/ID`, annotation authors and text, attachment file names, and image EXIF/GPS (`image#0:exif:Model`, ...).

## Running the survey

```bash
python analysis/survey.py
```

This scans `corpus/pdf/` and `corpus/office/files/`, writing the raw output to `results/raw/pdf_scan.jsonl` and `results/raw/office_scan.jsonl` (gitignored).
It then joins each file with its manifest (`results/pdf_sample_manifest.csv`, `results/office_manifest.csv`) to get the format, TLD and host.
The run stops if a manifest file has no result and no logged error.

The output is `results/survey_aggregate.csv`, which holds only counts.
There is one row per group (`format` = `pdf`, `docx`, `xlsx`, `pptx`, or `office`; `tld` = `all`, `gov`, or `edu`) and measure:

| Column    | Contents |
|-----------|----------|
| `measure` | `files`, `scan_error`, `leak:<key>`, `pattern:<category>`, `field:author` / `field:last_modified_by` / `field:company`, `any_leak`, `any_pattern` |
| `files`   | Files in the group that have the measure (`leak:pdf_revisions` counts files with more than one save) |
| `total`   | Files it is out of: scanned files, or all files for `files` and `scan_error` |
| `share`   | `files / total` |
| `hosts`   | Number of different websites those files came from |

It also writes `results/tool_leaks.csv`: for each Creator tool (PDF) or application (Office) with at least 20 files, the share of its files with each measure (columns `source`, `tool`, `measure`, `files`, `total`, `share`).

Latest run (2026-11-29): 2,375 files (2,000 PDF, 375 Office), 0 scan errors (error rate 0%).

## Charts and examples

```bash
python analysis/charts.py              # redraws every chart from results/survey_aggregate.csv
python analysis/show_leaks.py <file>   # what one file leaks, in plain text
```

`charts.py` reads only the aggregate CSVs, so it runs without the corpus. It writes these charts to `results/figures/`:

| File | Shows |
|------|-------|
| `leak_types.png` | % of files with each leak type, PDF and Office side by side |
| `leak_rate_by_format.png` | % of files with at least one leak, for PDF / DOCX / XLSX / PPTX |
| `tool_leaks.png` | For the 10 most common PDF Creator tools: % with an author name, company, image metadata, earlier versions (from `tool_leaks.csv`) |

`show_leaks.py` prints the file's non-zero leak counts, the sensitive strings it contains, and the leaked values (names, deleted text, comments, accounts, hidden sheet names, printer names, speaker notes, GPS, ...).

`results/leak_examples.md` describes five real leaks found in the corpus.

## Running the scrubber

```bash
python -m scrubber <input file> <output file>   # .docx / .xlsx / .pptx / .pdf
```

The scrubber writes a cleaned copy to the output file and leaves the input file unchanged.
It picks the PDF scrubber for `.pdf` files and the Office scrubber for everything else.

| Format | What gets removed |
|--------|-------------------|
| Office | Document properties (`core.xml` and `app.xml` emptied, `custom.xml` deleted), printer settings, ZIP entry dates (all set to 1980-01-01) |
| Word   | Tracked changes (all accepted, like "Accept All Changes"), comments and their anchors, `people.xml`, rsids, the attached template |
| PowerPoint | Speaker notes |
| PDF    | The Info dictionary, XMP metadata, annotations (links and form fields are kept), attached files, JavaScript and automatic actions (`/OpenAction`, `/AA`) |

Office files are edited as ZIP parts directly; when a part is removed, its relationships and its `[Content_Types].xml` entry are removed too, so Office doesn't ask to repair the file.
PDFs are saved in full with pikepdf, which leaves out earlier versions (incremental updates) and any objects nothing points to anymore.
The trailer `/ID` is replaced by one computed from the cleaned content, so it shares nothing with the original.

The scrubber does not yet remove EXIF/XMP inside embedded images, Excel hidden sheets, form fields, signatures, or PDF layers.
Running the scanner on a cleaned file shows what is left.

On all 2,000 corpus PDFs (2026-11-29), every file was scrubbed without errors and rescanned with one revision, no annotations, attachments or JavaScript, and no metadata except the new `/ID`.
Page counts and first pages render the same, except on 12 files whose first page had visible annotations (mostly FreeText boxes and stamps) that the scrubber removed.
