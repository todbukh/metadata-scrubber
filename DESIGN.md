# Design

This document explains how the system is built, how the parts connect, and why it was built that way.
For how to run things, see [USER_MANUAL.md](USER_MANUAL.md).

## 1. Overview

The system has four parts.
Data collection builds a corpus, the scanner finds leaks, the analysis scripts count them, and the scrubber removes them.
The scanner is also used to check the scrubber: a cleaned file should rescan clean.

```
Survey (run once, in this order)

  1. Collect   pdf_sample.py → pdf_fetch.py              → corpus/pdf/
               office_discover.py → office_fetch.py      → corpus/office/files/
                                   │
                                   ▼
  2. Scan      scanner                                   → results/raw/*.jsonl
                                   │                       (real values, gitignored)
                                   ▼
  3. Count     survey.py (+ the two manifests)           → survey_aggregate.csv
                                   │                       tool_leaks.csv (counts only)
                                   ▼
  4. Draw      charts.py                                 → results/figures/*.png


Cleaning one file

  report.docx ──► scrubber ──► report-clean.docx ──► scanner (should find nothing)
```

| Folder | Contents |
|--------|----------|
| `scanner/` | `core.py`, `office.py`, `pdf.py`, `patterns.py` (the scanner) and four data-collection scripts |
| `scrubber/` | `office.py`, `pdf.py`, `report.py` |
| `analysis/` | `survey.py`, `charts.py`, `show_leaks.py`, `pdf_producers.py` |
| `results/` | Manifests, aggregate CSVs, figures, `leak_examples.md`. `results/raw/` is gitignored |
| `corpus/` | Downloaded files (gitignored) |
| `tests/` | pytest tests that build small synthetic files |

The scrubber imports a few helpers from the scanner (the XML parser, the Word namespace, `dictionaries_in`).
No other parts import each other; they communicate through files.

## 2. Background: the two file formats

### Office files (OOXML)

A `.docx`, `.xlsx` or `.pptx` is a ZIP archive of XML files called **parts**.
Parts are linked by **relationships**, which are stored in `.rels` parts.
`[Content_Types].xml` lists the type of every part.

```
report.docx                          (a ZIP file)
├── [Content_Types].xml              type of every part
├── _rels/.rels                      links from the package to its main parts
├── docProps/
│   ├── core.xml                     author, last modified by, dates
│   └── app.xml                      company, template, editing time
└── word/
    ├── document.xml                 the text, tracked changes, rsids
    ├── _rels/document.xml.rels      document.xml's relationships, e.g.
    │                                  rId4 → comments.xml
    │                                  rId5 → people.xml
    │                                  rId9 → http://intranet/hr   (external)
    ├── comments.xml                 comment text and authors
    ├── people.xml                   reviewer accounts
    └── settings.xml                 rsid list, attached template
```

A part's relationships live at `<folder>/_rels/<name>.rels`, for example `word/_rels/document.xml.rels`.
Inside a part, XML refers to a relationship by its id (`r:id="rId3"`).
If a part is deleted but a relationship or content-type entry still names it, Office reports the file as damaged and offers to repair it.

Where Office files leak:
- **Properties:** `core.xml`, `app.xml` and `custom.xml`.
- **Tracked changes:** `<w:ins>`, `<w:del>` (which holds the deleted text), `<w:moveFrom>` / `<w:moveTo>`, and `*PrChange` elements (which keep the old formatting).
- **rsids:** a random id for each editing session, stamped on paragraphs and runs. They show which text was written in the same session, and that can link documents to each other.
- **Excel:** hidden sheets (`state="hidden"` or `"veryHidden"`) and pivot caches, which keep a copy of their source data.
- **PowerPoint:** speaker notes (`ppt/notesSlides/`).
- **Printer settings:** a binary Windows DEVMODE structure that starts with the printer name.

### PDF

A PDF is a set of numbered objects (dictionaries, arrays, streams), followed by a cross-reference table and a **trailer**.
The trailer points to the document **root** (`/Root`), the **Info dictionary** (`/Info`) and the **document ID** (`/ID`).

```
trailer
├── /Root                    the document catalog
│   ├── /Pages               → each page → /Annots (comments, links, form widgets)
│   ├── /Metadata            XMP stream
│   ├── /Names               → /EmbeddedFiles (attached files), /JavaScript
│   ├── /AcroForm            form fields
│   └── /OpenAction          what runs when the file is opened
├── /Info                    Author, Creator, Producer, dates
└── /ID                      two ids identifying the file
```

An **incremental update** saves changes by appending new objects and a new trailer after the old file.
The old version stays in the file unchanged:

```
%PDF-1.7
  objects of version 1          ← the original, still readable
  xref + trailer
%%EOF
  changed objects of version 2  ← appended by the edit
  xref + trailer (/Prev → earlier xref)
%%EOF
```

Where PDFs leak:
- **Document metadata:** the Info dictionary, the XMP stream (`/Root/Metadata`, including the `xmpMM:History` editing log) and the `/ID`.
- **Earlier versions**, kept by incremental updates.
- **Annotations:** comments, highlights and sticky notes, with the author's name in `/T`.
- **Attached files:** the `/EmbeddedFiles` name tree.
- **JavaScript and automatic actions:** `/JS`, `/OpenAction`, `/AA`.
- **Embedded images:** JPEGs are stored as-is, so camera EXIF and GPS data often survive.

## 3. Scanner

```
python -m scanner <file or folder>
└─ core.scan_all()
   for each file from list_files():
   ├─ detect_type()                 first bytes: "PK" → office, "%PDF" → pdf
   ├─ office.scan() or pdf.scan()   → {"metadata": {...}, "leaks": {...}}
   ├─ patterns.find_patterns()      → {"email": [...], "unc_path": [...], ...}
   └─ write one JSON line           (if anything fails: one line in the error log)
```

### `core.py`

- `detect_type` looks at the first bytes: `PK\x03\x04` is a ZIP (Office) and `%PDF` is a PDF. An OLE header means a legacy or encrypted Office file, which raises `ScanError`. Extensions are ignored, because files on the web are often misnamed.
- `SCANNERS` maps each type to its module. Each module provides `scan(path)`, which returns `metadata` and `leaks`.
- `scan_all` catches every exception per file and writes it to the error log, so one bad file never stops a 2,000-file run.

### The format scanners split their output in two

- `metadata` holds **every string found** (field name → value). It's the input to `patterns.py` and to `show_leaks.py`.
- `leaks` holds **one count (or true/false) per leak type**. It's what the survey aggregates.

### `office.py`

`scan` opens the ZIP once and calls a function for each area.

| Function | Reads |
|----------|-------|
| `scan_properties` | Every text value in `core.xml`, `app.xml` and `custom.xml` |
| `scan_relationships` | The target of every relationship in every `.rels` part; counts the external ones |
| `scan_common` | Embedded objects, and printer names (the first 64 bytes of each DEVMODE, decoded as UTF-16) |
| `scan_media` / `find_cropped` | EXIF (camera, dates, software, GPS, thumbnail) of every image in `*/media/`, and which images are cropped: an `<a:srcRect>` with a non-zero side, matched to the image file through the part's `.rels` |
| `scan_word` | Tracked changes in every top-level `word/*.xml` part, deleted text, comments and their authors, resolved comments, `people.xml` accounts, rsids, the attached template |
| `scan_excel` | Hidden and very hidden sheets, defined names, hidden rows and columns, external links, pivot caches |
| `scan_powerpoint` | Speaker-note text (without slide-number fields), hidden slides (`show="0"`) |

Most tags are matched as `{*}name` (any namespace) to keep the code short.
Tracked changes use the exact Word namespace, because drawings have their own unrelated `a:moveTo` element.

### `pdf.py`

| Function | Does |
|----------|------|
| `scan` | Reads the Info dictionary, XMP and trailer `/ID`, then form fields, layers and attachment names |
| `count_revisions` | Counts `%%EOF` markers, minus 1 for a linearized file and 1 per `/XRefStm` (Word writes two markers in one save) |
| `read_xmp` / `xmp_name` | Every XMP value, whether it's written as an element or an attribute, named `prefix:name` |
| `scan_annotations` | Annotation authors and text, except links, form widgets and popups |
| `scan_objects` | One pass over every object, looking for JavaScript, signatures, embedded files and images |
| `dictionaries_in` | Yields an object and every dictionary written directly inside it |
| `scan_image` | An image's own XMP, plus EXIF and GPS if it's a JPEG (read with Pillow) |
| `find_fake_redactions` | With PyMuPDF: dark filled rectangles that have extractable characters under them (character center inside the box). Records page, box and character count, never the text |

`scan_objects` checks every object instead of following the specific paths where JavaScript can be stored.
It's simpler, and it can't miss a location.
`doc.objects` only lists top-level ("indirect") objects, so `dictionaries_in` also looks inside them.
It doesn't follow references, because each referenced object is already in `doc.objects`.

### `patterns.py`

This module runs regexes over the **metadata values only**, never over the visible text, because the goal is to find what the author didn't mean to publish.

| Category | Rule |
|----------|------|
| `windows_user_path` | `X:\Users\<name>` or `Documents and Settings`; the username is captured |
| `unc_path` | `\\server\share`; the server also counts as an `internal_hostname` |
| `internal_hostname` | A URL host with no dot, or one ending in `.local`, `.corp`, ... |
| `intranet_url` | A SharePoint URL, or a URL whose host is internal or a private IP |
| `private_ip` | 10/8, 172.16/12 or 192.168/16, but not addresses ending in `.0` (in metadata these are usually version numbers like `10.0.0.0`) |
| `email` | A standard email regex |

## 4. Analysis

### `survey.py`

1. Scans each source with `scan_all`. The raw output goes to `results/raw/`.
2. Converts each result to a set of **measures** (`measures()`): `leak:<key>` if the count is above 0 (above 1 for `pdf_revisions`), `pattern:<category>`, `field:author|last_modified_by|company`, `any_leak` and `any_pattern`.
3. Joins each result to its manifest row by file name, to get the format, TLD and host. It stops if any manifest file has neither a result nor a logged error, so no file goes missing without being noticed.
4. Adds each file to every group it belongs to (`groups()`). For example, a gov DOCX counts toward (docx, all), (docx, gov), (office, all) and (office, gov).
5. Writes counts only: `files`, `total`, `share`, and `hosts` (the number of distinct sites).

`hosts` matters because one site can publish many similar files.
For example, 95 spreadsheets naming a printer could all come from 14 websites.

It also writes `tool_leaks.csv`, which gives the same measures grouped by the program that made each file.
Only programs with at least 20 files are included.

### Other scripts

- `charts.py` draws three PNGs from the aggregate CSVs only, so it runs without the corpus.
- `show_leaks.py` is a single-file report built on `scan_file`, used for demos and for `leak_examples.md`.
- `pdf_producers.py` is an early analysis of the corpus's own metadata tables. `survey.py` reuses its `family()` function, which removes version numbers from tool names.

## 5. Scrubber

`__main__.py` picks the PDF scrubber for `.pdf` files and the Office scrubber for everything else.
Both write a new file and never modify the input.
Then `report.py` scans the original and the cleaned copy with the scanner and compares them:
leaks that went down are "removed", leaks still in the cleaned copy are "flagged".
Risky items (hidden sheets, hidden slides, cropped images, signatures, fake redactions, ...) are never deleted, so they always end up flagged.

### `office.py`

The whole package is read into a dict `{part name: bytes}`.
Parts are changed or removed in the dict, and then a new ZIP is written.

```
scrub(source, destination)
├─ read_package()           ZIP → {part name: bytes}
├─ clear_properties()       empty core.xml and app.xml, remove custom.xml
├─ remove_part() on         comments, people.xml, notes slides, printer settings
├─ remove_template()        <w:attachedTemplate> and its relationship
├─ for each word/*.xml:
│  ├─ accept_changes()
│  └─ strip_rsids()
├─ strip_image_metadata()   JPEG: drop the EXIF / XMP / IPTC segments (no recompression)
│                           PNG: re-save without metadata (lossless)
└─ write_package()          {part name: bytes} → ZIP
                            [Content_Types].xml first, every date 1980-01-01
```

Every part is deleted with `remove_part`, which removes everything that still names the part:

```
remove_part(parts, "xl/printerSettings/printerSettings1.bin")

 1. the part itself        xl/printerSettings/printerSettings1.bin           deleted
 2. its own .rels          xl/printerSettings/_rels/printerSettings1.bin.rels
                             deleted, if it exists
 3. relationships to it    in xl/worksheets/_rels/sheet1.xml.rels:
                             <Relationship Id="rId1" Target="../printerSettings/...">  deleted
 4. uses of that id        in xl/worksheets/sheet1.xml:
                             <pageSetup r:id="rId1"/>  becomes  <pageSetup/>
 5. its content type       in [Content_Types].xml:
                             <Override PartName="/xl/printerSettings/...">  deleted
```

- `rels_of`, `owner_of` and `target_of` convert between a part, its `.rels` file and a relationship target. Targets are relative to the owner's folder, which is why `target_of` needs `owner_of`.
- `accept_changes` works like "Accept All Changes": it deletes `del`, `moveFrom`, the `*Change` elements and comment anchors, then unwraps `ins` and `moveTo`, keeping their content.
- `strip_rsids` removes every `w:rsid*` attribute and the `<w:rsids>` list.

The package is edited directly instead of through python-docx or openpyxl.
Those libraries load the document into their own model and save it back, which can drop content they don't support.
Editing the parts directly changes only what the scrubber targets.

### `pdf.py`

```
scrub(source, destination)
├─ pikepdf.open()
├─ remove_metadata()        trailer /Info and /ID, root /Metadata (XMP)
├─ remove_annotations()     keep only /Link and /Widget
├─ remove_attachments()     /Names/EmbeddedFiles and /AF
├─ remove_javascript()      /Names/JavaScript, then in every object:
│                           /OpenAction, /AA, /JS, and /S /JavaScript
└─ save()                   full rewrite: one revision, unreachable objects left out
```

The scrubber relies on how pikepdf saves.
pikepdf always writes a **full** save, containing only the objects still reachable from the trailer, in one revision.
So the scrubber only needs to disconnect things:
- removing the `/EmbeddedFiles` entry drops the attached files;
- the full save drops the earlier versions.

The old `/ID` must be deleted explicitly. Otherwise qpdf keeps its first half in the new ID.
`deterministic_id=True` computes the new ID from the content, so the same input always produces the same output.

## 6. Data collection

| Script | Design |
|--------|--------|
| `pdf_sample.py` | Picks 2,000 gov/edu PDFs from the metadata of the CC-MAIN-2021-31 PDF corpus (Common Crawl). Files are ranked by `sha256(seed:file_name)` instead of `random`, so the sample can be rebuilt exactly (`--verify`) |
| `pdf_fetch.py` | The corpus ZIPs are 1–3 GB each. `RangeFile` is a file-like object that `zipfile` can read, where every `read()` is an HTTP Range request. Only each ZIP's central directory and the wanted PDFs are downloaded. Every file's SHA-256 is checked against the corpus |
| `office_discover.py` | Polite crawler: starts from `office_seeds.txt`, stays on the seed's site, at most 30 pages and 2 hops, obeys robots.txt, one request per host per second (`Polite`). Only records links to Office files |
| `office_fetch.py` | Downloads at most 12 files per host per format, so one big site doesn't dominate. The file type is identified from `[Content_Types].xml`. Files are stored by SHA-256 to remove duplicates, and every attempt is logged so runs can resume |

Safety: downloaded files are untrusted.
Files are saved under names the scripts generate (a manifest id or a hash), never under a name taken from the archive or URL.
Nothing is opened in a viewer.
The XML parsers have entity expansion turned off (`resolve_entities=False`).

## 7. Privacy of the results

The scan output contains real names, accounts and comments, so it stays in `results/raw/`, which is gitignored along with `corpus/`.
Committed results hold only counts.
`leak_examples.md` quotes a few real values on purpose, as evidence; all of them come from files that are publicly available.

## 8. Tests

The tests build small synthetic files in code; they never use the corpus.

| File | Tests |
|------|-------|
| `test_core.py` | Type detection by bytes, encrypted files, a folder scan writing JSONL and the error log |
| `test_patterns.py` | Each pattern, including cases that must not match |
| `test_office.py`, `test_pdf.py` | Each leak type is detected |
| `test_scrubber_office.py` | The package round trip, `remove_part` cleanup, a cleaned file scans clean, Accept All Changes gives the expected text, image EXIF is removed with identical pixels, the report's removed / flagged / signature warning, LibreOffice opens the cleaned file |
| `test_scrubber_pdf.py` | A cleaned PDF scans clean, gets a new `/ID`, keeps its links, and renders the same pixels |

## 9. Known limitations

- Accept All Changes handles changes to text, not changes to whole table rows or paragraph marks: a deleted table row is left empty, and paragraphs whose break was deleted are not joined.
- Excel and PowerPoint comments are neither detected nor removed.
- The scrubber doesn't remove PDF form values or layers, or metadata in images inside PDFs.
- The scanner identifies the format from the file's bytes, but the scrubber uses the extension.
- `pdf_revisions` is a heuristic based on counting `%%EOF` markers.
- Fake-redaction detection also flags dark banners, table cells and backgrounds with white text on them (13 of the first 200 corpus PDFs were flagged, mostly like this). It misses boxes drawn as images or non-rectangular paths. It adds about 0.5 s per PDF.
- Office image EXIF is only read from formats Pillow can open, so EMF/WMF images are skipped.
