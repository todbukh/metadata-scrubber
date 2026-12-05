# User Manual

Metadata Scrubber has three tools:

| Tool | Command | Use it to |
|------|---------|-----------|
| Scanner | `python -m scanner` | find hidden metadata in files |
| Leak report | `python analysis/show_leaks.py` | see what one file leaks, in plain text |
| Scrubber | `python -m scrubber` | write a cleaned copy of a file |

Supported formats: `.docx`, `.xlsx`, `.pptx` and `.pdf`.
Old binary Office files (`.doc`, `.xls`, `.ppt`) and password-protected files are not supported.

## Installation

Developed and tested with Python 3.14 on macOS.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Optional, only for the LibreOffice test and the planned tool comparison:

```bash
brew install exiftool qpdf mat2
brew install --cask libreoffice
```

Versions used (2026-11-15): lxml 6.1.3, pikepdf 10.18.1, PyMuPDF 2.1, Pillow 13.0.0, matplotlib 3.11.2, pytest 9.2.0, exiftool 13.55, mat2 0.15.0, qpdf 12.4.2, LibreOffice 26.8.3.1.

Run every command below from the project folder with the virtual environment active.

## Check one file

```bash
python analysis/show_leaks.py report.docx
```

Example output (shortened), for a synthetic test file:

```
report.docx  (office, 3,351 bytes)

Leak counts
  external_relationships: 2
  word_deletions: 2
  word_comments: 2
  word_rsids: 2
  ...

Sensitive strings
  unc_path: \\fileserver\templates  (in word/_rels/settings.xml.rels#0 and 1 more)
  intranet_url: http://intranet/sites/hr  (in word/_rels/document.xml.rels#0)
  email: alice@agency.gov  (in word:person#0)
  ...

Leaked values
  core.xml:creator = Jane Doe
  app.xml:Company = Example Agency
  word:deleted_text#0 = the secret plan
  word:comment#1 = Remove before publishing
  word:person#0 = Alice (alice@agency.gov)
  word:attached_template = file:///\\fileserver\templates\Memo.dotx
  ...
```

It has three sections:
- **Leak counts:** the hidden items found, by type.
- **Sensitive strings:** usernames, internal servers, private IPs and emails.
- **Leaked values:** the actual names, comments, deleted text and so on.

## Clean a file

```bash
python -m scrubber report.docx -o report-clean.docx --report report.json
```

The scrubber writes a cleaned copy and never changes the original file.
It picks the PDF scrubber for `.pdf` files and the Office scrubber for everything else.
It then prints what was removed and what was only flagged (`--report` is optional and also saves this as JSON):

```
Removed
  metadata_values: 24
  word_rsids: 40

Flagged (left in the file, check by hand)
  external_relationships: 1
```

Flagged items are left in because removing them could change what the document shows or how it works:
hidden sheets, rows and columns, hidden slides, external links, pivot caches, hyperlinks, cropped images, signatures and fake redactions.
If the original file is digitally signed, the report warns that cleaning breaks the signature.

To see what is left, run `show_leaks.py` on the cleaned copy. For the example above:

```
Leak counts
  external_relationships: 1
  embedded_objects: 1

Sensitive strings
  intranet_url: http://intranet/sites/hr  (in word/_rels/document.xml.rels#0)
  ...
```

The hyperlink and the embedded spreadsheet are part of the visible document, so they are kept.

What gets removed:

| Format | Removed |
|--------|---------|
| All Office | Document properties (author, company, dates, ...), custom properties, printer settings, ZIP timestamps, EXIF / XMP / thumbnails in JPEG and PNG images |
| Word | Tracked changes (accepted, as with "Accept All Changes"), comments, reviewer accounts, rsids, attached template |
| PowerPoint | Speaker notes |
| PDF | Info dictionary, XMP metadata, the document ID, comments and other annotations, attached files, JavaScript, actions that run on opening, earlier saved versions |

What is kept: all visible content, including hyperlinks, embedded objects, and links and form fields in PDFs.

Not removed yet:
- Excel and PowerPoint comments
- PDF form field values and layers
- metadata inside images in PDFs

## Scan many files

```bash
python -m scanner <file-or-folder> -o results/raw/scan.jsonl
```

Folders are scanned recursively.
Each file's type is identified from its first bytes, so the extension doesn't matter.
The scanner writes one JSON line per file to the output file.
Files it can't read are listed in `scan_errors.log` next to the output, and the run continues.

**The output contains real personal data.** Keep it in `results/raw/`, which git ignores.

Each line has these fields:

| Field | Contents |
|-------|----------|
| `file`, `type`, `size_bytes` | The file, `office` or `pdf`, and its size |
| `metadata` | Every hidden string found (field name → value) |
| `leaks` | Count (or true/false) for each leak type, listed below |
| `patterns` | Sensitive strings found in `metadata`, by category |

### Leak types

| Format | Keys |
|--------|------|
| All Office | `external_relationships`, `embedded_objects`, `printer_settings`, `office_signatures`, `office_images_with_exif`, `office_images_with_gps`, `office_cropped_images` |
| Word | `word_insertions`, `word_deletions`, `word_moves_from`, `word_moves_to`, `word_format_changes`, `word_paragraph_changes`, `word_comments`, `word_resolved_comments`, `word_rsids` |
| Excel | `excel_hidden_sheets`, `excel_very_hidden_sheets`, `excel_hidden_rows`, `excel_hidden_columns`, `excel_external_links`, `excel_pivot_caches`, `excel_defined_names` |
| PowerPoint | `pptx_slides_with_notes`, `pptx_hidden_slides` |
| PDF | `pdf_revisions` (number of saves; more than 1 means earlier versions are inside), `pdf_annotations`, `pdf_form_fields`, `pdf_attachments`, `pdf_optional_content`, `pdf_javascript`, `pdf_signatures`, `pdf_images_with_metadata`, `pdf_fake_redactions` (dark boxes with text still under them) |

### Pattern categories

| Category | Example |
|----------|---------|
| `windows_user_path` | `C:\Users\jdoe\...` (the username is extracted) |
| `unc_path` | `\\fileserver\share\...` |
| `internal_hostname` | `fileserver`, `intranet.corp` |
| `intranet_url` | `https://agency.sharepoint.com/...`, `http://intranet/...` |
| `private_ip` | `10.1.2.3`, `192.168.0.15` |
| `email` | `jdoe@agency.gov` |

## Reproduce the survey

The downloaded corpus is not in the repository.
Rebuilding it takes several hours of downloading, but the steps are:

```bash
# PDFs: needs the CC-MAIN-2021-31-PDF-UNTRUNCATED metadata tables in corpus/metadata/
python scanner/pdf_sample.py            # choose 2,000 PDFs -> results/pdf_sample_manifest.csv
python scanner/pdf_fetch.py             # download them     -> corpus/pdf/

# Office files
python scanner/office_discover.py       # crawl seed pages  -> corpus/office/candidates.csv
python scanner/office_fetch.py          # download          -> corpus/office/files/, results/office_manifest.csv

# Results
python analysis/survey.py               # scan everything   -> results/survey_aggregate.csv, results/tool_leaks.csv
python analysis/charts.py               # charts            -> results/figures/
```

`pdf_sample.py --verify` checks that the PDF sample can be rebuilt exactly.
`charts.py` only reads the committed CSV files, so it works without the corpus.

The committed `results/` files hold only counts, no personal data.
`survey_aggregate.csv` has one row per group and measure: `format` (pdf, docx, xlsx, pptx, office), `tld` (all, gov, edu), `measure`, `files`, `total`, `share`, `hosts`.

## Run the tests

```bash
python -m pytest
```

The tests build small synthetic files, so they don't need the corpus.
The LibreOffice test is skipped if `soffice` isn't installed.
