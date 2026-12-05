import io
import shutil
import subprocess
import zipfile

import pytest
from lxml import etree
from PIL import Image

from scanner.office import scan
from scrubber.office import read_package, remove_part, scrub, write_package
from scrubber.report import make_report
from tests.test_office import (APP, CORE, CUSTOM, NOTES, P, RELS, SHEET, SLIDE_RELS,
                               SLIDE_WITH_PICTURES, W, WORKBOOK, jpeg_with_gps,
                               make_docx, make_office, printer_settings)

TYPES = 'xmlns="http://schemas.openxmlformats.org/package/2006/content-types"'
R = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'


def visible_text(path):
    """The text Word would show: every w:t in document.xml."""
    with zipfile.ZipFile(path) as z:
        root = etree.fromstring(z.read("word/document.xml"))
    return "".join(root.itertext("{*}t"))


# Package handling


def test_round_trip_without_changes(tmp_path):
    source = make_docx(tmp_path / "a.docx")
    write_package(read_package(source), tmp_path / "b.docx")
    with zipfile.ZipFile(source) as a, zipfile.ZipFile(tmp_path / "b.docx") as b:
        assert b.namelist()[0] == "[Content_Types].xml"
        assert b.namelist() == a.namelist()
        for name in a.namelist():
            assert a.read(name) == b.read(name)


def test_remove_part_removes_relationships_and_content_type(tmp_path):
    path = make_office(tmp_path / "a.xlsx", {
        "xl/worksheets/sheet1.xml": f'<worksheet {R}><pageSetup r:id="rId1"/></worksheet>',
        "xl/worksheets/_rels/sheet1.xml.rels": f"""<Relationships {RELS}>
            <Relationship Id="rId1" Type="printerSettings" Target="../printerSettings/printerSettings1.bin"/>
        </Relationships>""",
        "xl/printerSettings/printerSettings1.bin": printer_settings("HP"),
    })
    parts = read_package(path)
    parts["[Content_Types].xml"] = f"""<Types {TYPES}>
        <Default Extension="bin" ContentType="printer"/>
        <Override PartName="/xl/printerSettings/printerSettings1.bin" ContentType="printer"/>
    </Types>""".encode()

    remove_part(parts, "xl/printerSettings/printerSettings1.bin")

    assert "xl/printerSettings/printerSettings1.bin" not in parts
    assert b"Relationship " not in parts["xl/worksheets/_rels/sheet1.xml.rels"]
    assert b"r:id" not in parts["xl/worksheets/sheet1.xml"]
    assert b"Override" not in parts["[Content_Types].xml"]
    assert b"Default" in parts["[Content_Types].xml"]


# Cleaning: the scanner should find nothing afterwards


def test_scrubbed_word_file_scans_clean(tmp_path):
    source = make_docx(tmp_path / "a.docx")
    parts = read_package(source)
    parts.update({"docProps/core.xml": CORE, "docProps/app.xml": APP, "docProps/custom.xml": CUSTOM})
    write_package(parts, source)

    scrub(source, tmp_path / "clean.docx")
    found = scan(tmp_path / "clean.docx")
    leaks, m = found["leaks"], found["metadata"]

    for leak in ["word_insertions", "word_deletions", "word_moves_from", "word_moves_to",
                 "word_format_changes", "word_paragraph_changes", "word_comments",
                 "word_resolved_comments", "word_rsids"]:
        assert leaks[leak] == 0, leak
    assert not [k for k in m if k.startswith(("core.xml", "app.xml", "custom.xml"))]
    assert not [k for k in m if k.startswith(("word:comment", "word:person", "word:deleted"))]
    assert "word:attached_template" not in m
    assert not [v for v in m.values() if "fileserver" in v]  # template relationship is gone


def test_accept_all_changes(tmp_path):
    document = f"""<w:document {W}><w:body>
      <w:p w:rsidR="00A1B2C3">
        <w:r><w:t>The </w:t></w:r>
        <w:del w:author="Bob"><w:r><w:delText>old </w:delText></w:r></w:del>
        <w:ins w:author="Alice"><w:r><w:t>new </w:t></w:r></w:ins>
        <w:r><w:t>plan. </w:t></w:r>
        <w:moveFromRangeStart w:id="1" w:name="move1"/>
        <w:moveFrom w:author="Alice"><w:r><w:t>Moved. </w:t></w:r></w:moveFrom>
        <w:moveFromRangeEnd w:id="1"/>
        <w:commentRangeStart w:id="0"/><w:r><w:t>End.</w:t></w:r><w:commentRangeEnd w:id="0"/>
        <w:r><w:commentReference w:id="0"/></w:r>
        <w:moveToRangeStart w:id="2" w:name="move1"/>
        <w:moveTo w:author="Alice"><w:r><w:t> Moved.</w:t></w:r></w:moveTo>
        <w:moveToRangeEnd w:id="2"/>
      </w:p>
    </w:body></w:document>"""
    source = make_office(tmp_path / "a.docx", {
        "word/document.xml": document,
        "word/header1.xml": f'<w:hdr {W}><w:p><w:del><w:r><w:delText>x</w:delText></w:r></w:del></w:p></w:hdr>',
    })

    scrub(source, tmp_path / "clean.docx")

    # What Word shows after "Accept All Changes".
    assert visible_text(tmp_path / "clean.docx") == "The new plan. End. Moved."
    parts = read_package(tmp_path / "clean.docx")
    for tag in [b"w:del", b"w:ins", b"w:move", b"w:comment", b"rsid"]:
        assert tag not in parts["word/document.xml"]
    assert b"w:del" not in parts["word/header1.xml"]


def test_scrubbed_powerpoint_has_no_notes(tmp_path):
    source = make_office(tmp_path / "a.pptx", {
        "ppt/presentation.xml": f"<p:presentation {P}/>",
        "ppt/slides/slide1.xml": f"<p:sld {P}/>",
        "ppt/slides/_rels/slide1.xml.rels": f"""<Relationships {RELS}>
            <Relationship Id="rId2" Type="notesSlide" Target="../notesSlides/notesSlide1.xml"/>
        </Relationships>""",
        "ppt/notesSlides/notesSlide1.xml": NOTES,
        "ppt/notesSlides/_rels/notesSlide1.xml.rels": f"<Relationships {RELS}/>",
    })

    scrub(source, tmp_path / "clean.pptx")

    parts = read_package(tmp_path / "clean.pptx")
    assert not [n for n in parts if "notesSlide" in n]
    assert b"notesSlide" not in parts["ppt/slides/_rels/slide1.xml.rels"]
    assert scan(tmp_path / "clean.pptx")["leaks"]["pptx_slides_with_notes"] == 0


def test_scrubbed_excel_has_no_printer_settings(tmp_path):
    source = make_office(tmp_path / "a.xlsx", {
        "xl/workbook.xml": WORKBOOK,
        "xl/worksheets/sheet1.xml": SHEET,
        "xl/printerSettings/printerSettings1.bin": printer_settings("\\\\printsrv\\HP-Floor3"),
    })

    scrub(source, tmp_path / "clean.xlsx")

    found = scan(tmp_path / "clean.xlsx")
    assert found["leaks"]["printer_settings"] == 0
    assert "printer#0" not in found["metadata"]


def test_image_exif_removed_and_cropped_image_flagged(tmp_path):
    png = io.BytesIO()
    Image.new("RGB", (4, 4), "red").save(png, "PNG")
    source = make_office(tmp_path / "a.pptx", {
        "ppt/slides/slide1.xml": SLIDE_WITH_PICTURES,
        "ppt/slides/_rels/slide1.xml.rels": SLIDE_RELS,
        "ppt/media/image1.png": png.getvalue(),
        "ppt/media/image2.png": jpeg_with_gps(),  # a JPEG, despite the name
    })

    scrub(source, tmp_path / "clean.pptx")

    leaks = scan(tmp_path / "clean.pptx")["leaks"]
    assert leaks["office_images_with_exif"] == 0
    assert leaks["office_cropped_images"] == 1  # flagged, not re-cropped
    # The pictures look the same.
    before, after = read_package(source), read_package(tmp_path / "clean.pptx")
    for name in ["ppt/media/image1.png", "ppt/media/image2.png"]:
        a = Image.open(io.BytesIO(before[name]))
        b = Image.open(io.BytesIO(after[name]))
        assert a.size == b.size
        assert a.tobytes() == b.tobytes()

    report = make_report(source, tmp_path / "clean.pptx")
    assert report["removed"]["office_images_with_exif"] == 1
    assert report["flagged"]["office_cropped_images"] == 1
    assert report["warnings"] == []


def test_report_flags_hidden_sheet_and_warns_about_signature(tmp_path):
    source = make_office(tmp_path / "a.xlsx", {
        "xl/workbook.xml": WORKBOOK,
        "xl/worksheets/sheet1.xml": SHEET,
        "xl/printerSettings/printerSettings1.bin": printer_settings("HP"),
        "_xmlsignatures/sig1.xml": "<Signature/>",
    })
    scrub(source, tmp_path / "clean.xlsx")

    report = make_report(source, tmp_path / "clean.xlsx")

    assert report["removed"]["printer_settings"] == 1
    assert "printer_settings" not in report["flagged"]
    assert report["flagged"]["excel_hidden_sheets"] == 1
    assert "office_signatures" in report["flagged"]
    assert "digitally signed" in report["warnings"][0]


# The cleaned file must still open


@pytest.mark.skipif(shutil.which("soffice") is None, reason="LibreOffice is not installed")
def test_libreoffice_opens_cleaned_file(tmp_path):
    """Make a real .docx with LibreOffice, clean it, and have LibreOffice convert
    the cleaned copy to PDF. A broken file would fail to convert."""
    (tmp_path / "a.txt").write_text("Hello from the scrubber test")
    def convert(file, to):
        subprocess.run(["soffice", "--headless", "--convert-to", to, "--outdir", str(tmp_path), str(file)],
                       check=True, capture_output=True)

    convert(tmp_path / "a.txt", "docx")
    scrub(tmp_path / "a.docx", tmp_path / "clean.docx")
    convert(tmp_path / "clean.docx", "pdf")

    assert (tmp_path / "clean.pdf").stat().st_size > 0
    assert visible_text(tmp_path / "clean.docx") == "Hello from the scrubber test"
