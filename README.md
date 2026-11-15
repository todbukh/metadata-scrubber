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
