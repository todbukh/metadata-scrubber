import io

import pikepdf
import pymupdf
from PIL import Image
from pikepdf import Array, Dictionary, Name

from scanner.pdf import scan

XMP = b"""<x:xmpmeta xmlns:x="adobe:ns:meta/">
<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
  <rdf:Description rdf:about="" xmlns:pdf="http://ns.adobe.com/pdf/1.3/"
      xmlns:xmpMM="http://ns.adobe.com/xap/1.0/mm/"
      xmlns:stEvt="http://ns.adobe.com/xap/1.0/sType/ResourceEvent#"
      pdf:Producer="Acrobat Distiller">
    <xmpMM:DocumentID>uuid:1111</xmpMM:DocumentID>
    <xmpMM:InstanceID>uuid:2222</xmpMM:InstanceID>
    <xmpMM:History><rdf:Seq>
      <rdf:li rdf:parseType="Resource">
        <stEvt:action>saved</stEvt:action>
        <stEvt:softwareAgent>Adobe Photoshop</stEvt:softwareAgent>
      </rdf:li>
      <rdf:li rdf:parseType="Resource">
        <stEvt:action>converted</stEvt:action>
        <stEvt:softwareAgent>Acrobat</stEvt:softwareAgent>
      </rdf:li>
    </rdf:Seq></xmpMM:History>
  </rdf:Description>
</rdf:RDF>
</x:xmpmeta>"""


def new_pdf():
    doc = pikepdf.new()
    doc.add_blank_page()
    return doc


def save_incrementally(path, title):
    """Append an incremental update by hand, like Acrobat does when you save:
    a new Info object, a small xref section and a trailer pointing back (/Prev)
    to the previous one. The original bytes stay untouched."""
    with pikepdf.open(path) as doc:
        size = int(doc.trailer.Size)
        root = doc.Root.objgen[0]
    data = path.read_bytes()
    prev = data.rsplit(b"startxref", 1)[1].split()[0].decode()

    obj = f"{size} 0 obj\n<< /Title ({title}) >>\nendobj\n".encode()
    xref_at = len(data) + len(obj)
    xref = (f"xref\n0 1\n0000000000 65535 f \n{size} 1\n{len(data):010d} 00000 n \n"
            f"trailer\n<< /Size {size + 1} /Root {root} 0 R /Info {size} 0 R /Prev {prev} >>\n"
            f"startxref\n{xref_at}\n%%EOF\n").encode()
    path.write_bytes(data + obj + xref)


def test_info_dictionary(tmp_path):
    doc = new_pdf()
    doc.docinfo["/Author"] = "Jane Doe"
    doc.docinfo["/Creator"] = "Microsoft Word"
    doc.docinfo["/Producer"] = "macOS Quartz PDFContext"
    doc.docinfo["/Title"] = "Draft budget"
    doc.docinfo["/CreationDate"] = "D:20200102030405Z"
    doc.save(tmp_path / "a.pdf")

    m = scan(tmp_path / "a.pdf")["metadata"]
    assert m["info:Author"] == "Jane Doe"
    assert m["info:Creator"] == "Microsoft Word"
    assert m["info:Producer"] == "macOS Quartz PDFContext"
    assert m["info:Title"] == "Draft budget"
    assert m["info:CreationDate"] == "D:20200102030405Z"


def test_xmp_with_history(tmp_path):
    doc = new_pdf()
    doc.Root.Metadata = doc.make_stream(XMP)
    doc.save(tmp_path / "a.pdf")

    m = scan(tmp_path / "a.pdf")["metadata"]
    assert m["xmp:pdf:Producer"] == "Acrobat Distiller"  # stored as an attribute
    assert m["xmp:xmpMM:DocumentID"] == "uuid:1111"
    assert m["xmp:xmpMM:InstanceID"] == "uuid:2222"
    assert m["xmp:stEvt:action"] == "saved; converted"
    assert m["xmp:stEvt:softwareAgent"] == "Adobe Photoshop; Acrobat"


def test_trailer_id(tmp_path):
    new_pdf().save(tmp_path / "a.pdf")
    trailer_id = scan(tmp_path / "a.pdf")["metadata"]["trailer:ID"]
    assert len(trailer_id.split()) == 2  # two hex strings: original and current


def test_single_revision(tmp_path):
    new_pdf().save(tmp_path / "a.pdf")
    assert scan(tmp_path / "a.pdf")["leaks"]["pdf_revisions"] == 1


def test_linearized_file_is_one_revision(tmp_path):
    new_pdf().save(tmp_path / "a.pdf", linearize=True)
    assert scan(tmp_path / "a.pdf")["leaks"]["pdf_revisions"] == 1


def test_word_hybrid_file_is_one_revision(tmp_path):
    # Word writes two %%EOF in one save; the second trailer has /XRefStm.
    path = tmp_path / "a.pdf"
    new_pdf().save(path)
    with open(path, "ab") as f:
        f.write(b"trailer\n<< /Size 1 /Prev 0 /XRefStm 0 >>\nstartxref\n0\n%%EOF\n")
    assert scan(path)["leaks"]["pdf_revisions"] == 1


def test_incremental_update_is_detected(tmp_path):
    path = tmp_path / "a.pdf"
    doc = new_pdf()
    doc.docinfo["/Title"] = "Original"
    doc.save(path)
    save_incrementally(path, "Edited")

    result = scan(path)
    assert result["leaks"]["pdf_revisions"] == 2
    assert result["metadata"]["info:Title"] == "Edited"  # pikepdf reads the newest version


def test_clean_pdf_has_no_leaks(tmp_path):
    new_pdf().save(tmp_path / "a.pdf")
    leaks = scan(tmp_path / "a.pdf")["leaks"]
    assert leaks == {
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


def test_annotations_with_authors(tmp_path):
    doc = new_pdf()
    doc.pages[0].Annots = doc.make_indirect(Array([
        Dictionary(Type=Name.Annot, Subtype=Name.Text, Rect=[0, 0, 10, 10],
                   T="Alice", Contents="remove this before publishing"),
        Dictionary(Type=Name.Annot, Subtype=Name.Link, Rect=[0, 0, 10, 10]),
    ]))
    doc.save(tmp_path / "a.pdf")

    result = scan(tmp_path / "a.pdf")
    assert result["leaks"]["pdf_annotations"] is True
    assert result["metadata"]["annotation:authors"] == "Alice"
    assert result["metadata"]["annotation:page1#0"] == "remove this before publishing"


def test_links_alone_are_not_annotations(tmp_path):
    doc = new_pdf()
    doc.pages[0].Annots = Array([Dictionary(Type=Name.Annot, Subtype=Name.Link, Rect=[0, 0, 10, 10])])
    doc.save(tmp_path / "a.pdf")
    assert scan(tmp_path / "a.pdf")["leaks"]["pdf_annotations"] is False


def test_form_fields_and_signatures(tmp_path):
    doc = new_pdf()
    field = doc.make_indirect(Dictionary(FT=Name.Sig, T="Signature1"))
    doc.Root.AcroForm = Dictionary(Fields=Array([field]))
    doc.save(tmp_path / "a.pdf")

    leaks = scan(tmp_path / "a.pdf")["leaks"]
    assert leaks["pdf_form_fields"] is True
    assert leaks["pdf_signatures"] is True


def test_attachments(tmp_path):
    doc = new_pdf()
    doc.attachments["salaries.xlsx"] = b"secret data"
    doc.save(tmp_path / "a.pdf")

    result = scan(tmp_path / "a.pdf")
    assert result["leaks"]["pdf_attachments"] is True
    assert result["metadata"]["attachment#0"] == "salaries.xlsx"


def test_optional_content_and_javascript(tmp_path):
    doc = new_pdf()
    doc.Root.OCProperties = Dictionary(OCGs=Array([]), D=Dictionary())
    doc.Root.OpenAction = Dictionary(S=Name.JavaScript, JS="app.alert('hi')")
    doc.save(tmp_path / "a.pdf")

    leaks = scan(tmp_path / "a.pdf")["leaks"]
    assert leaks["pdf_optional_content"] is True
    assert leaks["pdf_javascript"] is True


def test_image_exif_and_gps(tmp_path):
    exif = Image.Exif()
    exif[0x0110] = "Pixel 9"   # Model
    exif[0x0131] = "Snapseed"  # Software
    exif.get_ifd(0x8825)[2] = (40.0, 26.0, 46.0)  # GPSLatitude
    jpeg = io.BytesIO()
    Image.new("RGB", (4, 4)).save(jpeg, "JPEG", exif=exif)

    doc = new_pdf()
    image = doc.make_stream(jpeg.getvalue(), Type=Name.XObject, Subtype=Name.Image,
                            Width=4, Height=4, ColorSpace=Name.DeviceRGB,
                            BitsPerComponent=8, Filter=Name.DCTDecode)
    doc.pages[0].Resources = Dictionary(XObject=Dictionary(Im0=image))
    doc.save(tmp_path / "a.pdf")

    result = scan(tmp_path / "a.pdf")
    assert result["leaks"]["pdf_images_with_metadata"] == 1
    assert result["metadata"]["image#0:exif:Model"] == "Pixel 9"
    assert result["metadata"]["image#0:exif:Software"] == "Snapseed"
    assert "40.0" in result["metadata"]["image#0:exif:GPS"]


def test_xmp_with_undeclared_prefix(tmp_path):
    """Some real files use a prefix without declaring its namespace."""
    doc = new_pdf()
    doc.Root.Metadata = doc.make_stream(
        b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><xmp:MetadataDate>2021-05-01</xmp:MetadataDate></x:xmpmeta>')
    doc.save(tmp_path / "a.pdf", fix_metadata_version=False)  # otherwise pikepdf rewrites the XMP
    assert scan(tmp_path / "a.pdf")["metadata"]["xmp:xmp:MetadataDate"] == "2021-05-01"


def test_fake_redaction(tmp_path):
    """A black box drawn over text: the text is still there."""
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 100), "Social Security Number 123-45-6789")
    page.draw_rect(pymupdf.Rect(60, 85, 350, 105), color=(0, 0, 0), fill=(0, 0, 0))
    doc.save(tmp_path / "fake.pdf")
    result = scan(tmp_path / "fake.pdf")
    assert result["leaks"]["pdf_fake_redactions"] == 1
    assert result["metadata"]["fake_redaction#0"].startswith("page 1, box (60, 85, 350, 105)")
    assert "123-45" not in str(result["metadata"])  # the hidden text is not stored


def test_real_redaction_not_flagged(tmp_path):
    """A real redaction removes the text and then draws the black box."""
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 100), "Social Security Number 123-45-6789")
    page.add_redact_annot(pymupdf.Rect(60, 85, 350, 105), fill=(0, 0, 0))
    page.apply_redactions()
    doc.save(tmp_path / "real.pdf")
    assert scan(tmp_path / "real.pdf")["leaks"]["pdf_fake_redactions"] == 0
