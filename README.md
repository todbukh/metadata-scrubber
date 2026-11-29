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
