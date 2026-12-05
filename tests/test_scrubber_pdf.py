import pikepdf
import pymupdf
from pikepdf import Array, Dictionary, Name

from scanner.pdf import scan
from scrubber.pdf import scrub
from tests.test_pdf import XMP, new_pdf, save_incrementally


def page_with_drawing(doc):
    """Give the first page something visible: a filled square."""
    doc.pages[0].Contents = doc.make_stream(b"0 0 1 rg 100 100 200 200 re f")


def dirty_pdf(path):
    """A PDF with every leak the scrubber removes, saved twice."""
    doc = new_pdf()
    page_with_drawing(doc)
    doc.docinfo["/Author"] = "Jane Doe"
    doc.docinfo["/Title"] = "Draft budget"
    doc.Root.Metadata = doc.make_stream(XMP)
    doc.pages[0].Annots = Array([
        Dictionary(Type=Name.Annot, Subtype=Name.Text, Rect=[0, 0, 10, 10],
                   T="Alice", Contents="remove this before publishing"),
        Dictionary(Type=Name.Annot, Subtype=Name.Link, Rect=[0, 0, 10, 10],
                   A=Dictionary(S=Name.JavaScript, JS="app.alert('link')")),
    ])
    doc.attachments["salaries.xlsx"] = b"secret data"
    doc.Root.OpenAction = Dictionary(S=Name.JavaScript, JS="app.alert('hi')")
    doc.Root.Names.JavaScript = Dictionary(Names=Array([
        pikepdf.String("init"), Dictionary(S=Name.JavaScript, JS="app.alert('init')")]))
    doc.save(path)
    save_incrementally(path, "Edited")
    return path


def test_scrubbed_pdf_scans_clean(tmp_path):
    source = dirty_pdf(tmp_path / "a.pdf")
    before = scan(source)
    assert before["leaks"]["pdf_revisions"] == 2

    scrub(source, tmp_path / "clean.pdf")
    after = scan(tmp_path / "clean.pdf")

    assert after["leaks"] == {
        "pdf_revisions": 1,
        "pdf_annotations": False,
        "pdf_form_fields": False,
        "pdf_optional_content": False,
        "pdf_javascript": False,
        "pdf_signatures": False,
        "pdf_attachments": False,
        "pdf_images_with_metadata": 0,
        "pdf_fake_redactions": 0,
    }
    assert list(after["metadata"]) == ["trailer:ID"]  # a new one, see the next test


def test_trailer_id_is_replaced(tmp_path):
    new_pdf().save(tmp_path / "a.pdf")
    scrub(tmp_path / "a.pdf", tmp_path / "clean.pdf")

    old = scan(tmp_path / "a.pdf")["metadata"]["trailer:ID"].split()
    new = scan(tmp_path / "clean.pdf")["metadata"]["trailer:ID"].split()
    assert not set(old) & set(new)


def test_links_are_kept(tmp_path):
    scrub(dirty_pdf(tmp_path / "a.pdf"), tmp_path / "clean.pdf")
    with pikepdf.open(tmp_path / "clean.pdf") as doc:
        assert [a.Subtype for a in doc.pages[0].Annots] == [Name.Link]


def test_pages_render_the_same(tmp_path):
    doc = new_pdf()
    page_with_drawing(doc)
    doc.docinfo["/Author"] = "Jane Doe"
    doc.Root.Metadata = doc.make_stream(XMP)
    doc.save(tmp_path / "a.pdf")

    scrub(tmp_path / "a.pdf", tmp_path / "clean.pdf")

    def pixels(path):
        with pymupdf.open(path) as pdf:
            return pdf[0].get_pixmap().samples
    assert pixels(tmp_path / "clean.pdf") == pixels(tmp_path / "a.pdf")
