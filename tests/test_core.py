import json
import zipfile

import pikepdf
import pytest

from scanner.core import ScanError, detect_type, scan_all, scan_file

CORE_XML = """<?xml version="1.0" encoding="UTF-8"?>
<cp:coreProperties
    xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
    xmlns:dc="http://purl.org/dc/elements/1.1/">
  <dc:creator>Jane Doe</dc:creator>
  <cp:lastModifiedBy>jdoe@agency.gov</cp:lastModifiedBy>
</cp:coreProperties>"""

SETTINGS_RELS = """<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="attachedTemplate"
      Target="file:///C:\\Users\\jdoe\\AppData\\Roaming\\Microsoft\\Templates\\Normal.dotm"
      TargetMode="External"/>
</Relationships>"""


def make_docx(path):
    """A tiny fake .docx: just enough parts for the scanner."""
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("docProps/core.xml", CORE_XML)
        z.writestr("word/_rels/settings.xml.rels", SETTINGS_RELS)


def make_pdf(path, author="Jane Doe"):
    doc = pikepdf.new()
    doc.add_blank_page()
    doc.docinfo["/Author"] = author
    doc.save(path)


# File type detection

def test_detect_type_uses_bytes_not_extension(tmp_path):
    make_pdf(tmp_path / "really_a_pdf.docx")
    make_docx(tmp_path / "really_a_docx.pdf")
    assert detect_type(tmp_path / "really_a_pdf.docx") == "pdf"
    assert detect_type(tmp_path / "really_a_docx.pdf") == "office"


def test_detect_type_rejects_unknown_and_ole(tmp_path):
    (tmp_path / "notes.txt").write_text("hello")
    (tmp_path / "old.doc").write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 100)
    with pytest.raises(ScanError):
        detect_type(tmp_path / "notes.txt")
    with pytest.raises(ScanError, match="OLE"):
        detect_type(tmp_path / "old.doc")


# Scanning single files

def test_scan_docx_extracts_metadata_and_runs_patterns(tmp_path):
    make_docx(tmp_path / "a.docx")
    row = scan_file(tmp_path / "a.docx")
    assert row["type"] == "office"
    assert row["metadata"]["core.xml:creator"] == "Jane Doe"
    assert row["patterns"]["email"][0]["match"] == "jdoe@agency.gov"
    assert row["patterns"]["windows_user_path"][0]["username"] == "jdoe"


def test_scan_pdf_extracts_metadata_and_runs_patterns(tmp_path):
    make_pdf(tmp_path / "a.pdf", author="bob@example.edu")
    row = scan_file(tmp_path / "a.pdf")
    assert row["type"] == "pdf"
    assert row["metadata"]["info:Author"] == "bob@example.edu"
    assert row["patterns"]["email"][0]["match"] == "bob@example.edu"


def test_encrypted_pdf_raises(tmp_path):
    doc = pikepdf.new()
    doc.add_blank_page()
    doc.save(tmp_path / "locked.pdf", encryption=pikepdf.Encryption(user="secret", owner="secret"))
    with pytest.raises(pikepdf.PasswordError):
        scan_file(tmp_path / "locked.pdf")


# Scanning a folder of mixed files

def test_scan_folder_writes_jsonl_and_error_log(tmp_path):
    files = tmp_path / "files"
    files.mkdir()
    make_docx(files / "good.docx")
    make_pdf(files / "good.pdf")
    (files / "corrupt.pdf").write_bytes(b"%PDF-1.7\nthis is not really a pdf")
    (files / "notes.txt").write_text("not a document")
    with zipfile.ZipFile(files / "photos.zip", "w") as z:  # a ZIP but not Office
        z.writestr("cat.jpg", "")

    out = tmp_path / "scan.jsonl"
    log = tmp_path / "scan_errors.log"
    scanned, errors = scan_all(files, out, log)

    assert (scanned, errors) == (2, 3)
    rows = [json.loads(line) for line in out.read_text().splitlines()]
    assert sorted(r["file"].split("/")[-1] for r in rows) == ["good.docx", "good.pdf"]
    logged = log.read_text()
    assert "corrupt.pdf" in logged and "notes.txt" in logged and "photos.zip" in logged
