import io
import zipfile

from PIL import ExifTags, Image

from scanner.office import scan

# Namespace declarations shared by the fixture XML below.
W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
W15 = 'xmlns:w15="http://schemas.microsoft.com/office/word/2012/wordml"'
X = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
P = 'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"'
A = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
RELS = 'xmlns="http://schemas.openxmlformats.org/package/2006/relationships"'


def make_office(path, parts):
    """Write a ZIP with [Content_Types].xml plus the given {name: content} parts."""
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        for name, content in parts.items():
            z.writestr(name, content)
    return path


# Document properties

CORE = """<cp:coreProperties
    xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
    xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/">
  <dc:creator>Jane Doe</dc:creator>
  <cp:lastModifiedBy>John Smith</cp:lastModifiedBy>
  <dcterms:created>2020-01-02T03:04:05Z</dcterms:created>
  <cp:revision>7</cp:revision>
  <cp:keywords>budget; draft</cp:keywords>
</cp:coreProperties>"""

APP = """<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"
    xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">
  <Template>Normal.dotm</Template>
  <TotalTime>42</TotalTime>
  <Company>Example Agency</Company>
  <Manager>Pat Boss</Manager>
  <Application>Microsoft Office Word</Application>
  <TitlesOfParts><vt:vector><vt:lpstr>Sheet1</vt:lpstr><vt:lpstr>Secret</vt:lpstr></vt:vector></TitlesOfParts>
</Properties>"""

CUSTOM = """<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/custom-properties"
    xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">
  <property name="MSIP_Label_Name"><vt:lpwstr>Internal Only</vt:lpwstr></property>
  <property name="ContentTypeId"><vt:lpwstr>0x0101ABC</vt:lpwstr></property>
</Properties>"""


def test_document_properties(tmp_path):
    path = make_office(tmp_path / "a.docx", {
        "docProps/core.xml": CORE, "docProps/app.xml": APP, "docProps/custom.xml": CUSTOM,
    })
    m = scan(path)["metadata"]
    assert m["core.xml:creator"] == "Jane Doe"
    assert m["core.xml:lastModifiedBy"] == "John Smith"
    assert m["core.xml:created"] == "2020-01-02T03:04:05Z"
    assert m["core.xml:revision"] == "7"
    assert m["core.xml:keywords"] == "budget; draft"
    assert m["app.xml:Company"] == "Example Agency"
    assert m["app.xml:Manager"] == "Pat Boss"
    assert m["app.xml:TotalTime"] == "42"
    assert m["app.xml:Template"] == "Normal.dotm"
    assert m["app.xml:lpstr"] == "Sheet1; Secret"  # repeated tags are kept, not overwritten
    assert m["custom.xml:MSIP_Label_Name"] == "Internal Only"
    assert m["custom.xml:ContentTypeId"] == "0x0101ABC"


# Word

DOCUMENT = f"""<w:document {W} {A}><w:body>
  <w:p>
    <w:ins w:author="Alice"><w:r><w:t>new text</w:t></w:r></w:ins>
    <w:del w:author="Bob"><w:r><w:delText>the secret plan</w:delText></w:r></w:del>
    <w:moveFrom w:author="Alice"><w:r><w:t>moved</w:t></w:r></w:moveFrom>
    <w:moveTo w:author="Alice"><w:r><w:t>moved</w:t></w:r></w:moveTo>
    <w:r><w:rPr><w:b/><w:rPrChange w:author="Carol"><w:rPr/></w:rPrChange></w:rPr></w:r>
  </w:p>
  <w:p><w:pPr><w:pPrChange w:author="Carol"><w:pPr/></w:pPrChange></w:pPr></w:p>
  <a:path><a:moveTo/></a:path>
</w:body></w:document>"""

FOOTER = f"""<w:ftr {W}><w:p>
  <w:del w:author="Dave"><w:r><w:delText>old footer</w:delText></w:r></w:del>
</w:p></w:ftr>"""

COMMENTS = f"""<w:comments {W}>
  <w:comment w:id="0" w:author="Alice"><w:p><w:r><w:t>Is this number right?</w:t></w:r></w:p></w:comment>
  <w:comment w:id="1" w:author="Bob"><w:p><w:r><w:t>Remove before publishing</w:t></w:r></w:p></w:comment>
</w:comments>"""

COMMENTS_EXTENDED = f"""<w15:commentsEx {W15}>
  <w15:commentEx w15:paraId="1" w15:done="1"/>
  <w15:commentEx w15:paraId="2" w15:done="0"/>
</w15:commentsEx>"""

PEOPLE = f"""<w15:people {W15}>
  <w15:person w15:author="Alice">
    <w15:presenceInfo w15:providerId="AD" w15:userId="alice@agency.gov"/>
  </w15:person>
</w15:people>"""

SETTINGS = f"""<w:settings {W} xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
  <w:attachedTemplate r:id="rId1"/>
  <w:rsids><w:rsidRoot w:val="00A1B2C3"/><w:rsid w:val="00A1B2C3"/><w:rsid w:val="00D4E5F6"/></w:rsids>
</w:settings>"""

SETTINGS_RELS = f"""<Relationships {RELS}>
  <Relationship Id="rId1"
      Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/attachedTemplate"
      Target="file:///\\\\fileserver\\templates\\Memo.dotx" TargetMode="External"/>
</Relationships>"""

DOCUMENT_RELS = f"""<Relationships {RELS}>
  <Relationship Id="rId5" Type="hyperlink" Target="http://intranet/sites/hr" TargetMode="External"/>
  <Relationship Id="rId6" Type="styles" Target="styles.xml"/>
</Relationships>"""


def make_docx(path):
    return make_office(path, {
        "word/document.xml": DOCUMENT,
        "word/footer1.xml": FOOTER,
        "word/comments.xml": COMMENTS,
        "word/commentsExtended.xml": COMMENTS_EXTENDED,
        "word/people.xml": PEOPLE,
        "word/settings.xml": SETTINGS,
        "word/_rels/settings.xml.rels": SETTINGS_RELS,
        "word/_rels/document.xml.rels": DOCUMENT_RELS,
        "word/embeddings/Microsoft_Excel_Worksheet.xlsx": b"PK",
    })


def test_word_tracked_changes(tmp_path):
    found = scan(make_docx(tmp_path / "a.docx"))
    leaks, m = found["leaks"], found["metadata"]
    assert leaks["word_insertions"] == 1
    assert leaks["word_deletions"] == 2  # one in the body, one in the footer
    assert leaks["word_moves_from"] == 1
    assert leaks["word_moves_to"] == 1  # the drawing's a:moveTo is not counted
    assert leaks["word_format_changes"] == 1
    assert leaks["word_paragraph_changes"] == 1
    assert sorted(v for k, v in m.items() if k.startswith("word:deleted_text")) == ["old footer", "the secret plan"]
    assert m["word:change_authors"] == "Alice; Bob; Carol; Dave"


def test_word_comments_and_people(tmp_path):
    found = scan(make_docx(tmp_path / "a.docx"))
    leaks, m = found["leaks"], found["metadata"]
    assert leaks["word_comments"] == 2
    assert leaks["word_resolved_comments"] == 1
    assert m["word:comment_authors"] == "Alice; Bob"
    assert m["word:comment#1"] == "Remove before publishing"
    assert m["word:person#0"] == "Alice (alice@agency.gov)"


def test_word_rsids_template_and_links(tmp_path):
    found = scan(make_docx(tmp_path / "a.docx"))
    leaks, m = found["leaks"], found["metadata"]
    assert m["word:rsids"] == "00A1B2C3 00D4E5F6"
    assert leaks["word_rsids"] == 2
    assert m["word:attached_template"] == "file:///\\\\fileserver\\templates\\Memo.dotx"
    assert "http://intranet/sites/hr" in m.values()
    assert leaks["external_relationships"] == 2
    assert leaks["embedded_objects"] == 1


def test_clean_word_file_has_zero_counts(tmp_path):
    path = make_office(tmp_path / "clean.docx", {"word/document.xml": f"<w:document {W}/>"})
    leaks = scan(path)["leaks"]
    assert leaks["word_deletions"] == 0
    assert leaks["word_comments"] == 0
    assert leaks["embedded_objects"] == 0


# Excel

WORKBOOK = f"""<workbook {X}>
  <sheets>
    <sheet name="Summary" sheetId="1"/>
    <sheet name="Old data" sheetId="2" state="hidden"/>
    <sheet name="Lookup" sheetId="3" state="veryHidden"/>
  </sheets>
  <definedNames><definedName name="Budget">'Old data'!$A$1:$D$20</definedName></definedNames>
</workbook>"""

SHEET = f"""<worksheet {X}>
  <cols><col min="2" max="2" hidden="1"/><col min="3" max="3"/></cols>
  <sheetData>
    <row r="1"/><row r="2" hidden="1"/><row r="3" hidden="true"/>
  </sheetData>
</worksheet>"""


def printer_settings(name):
    """The start of a DEVMODE structure: the printer name as 32 UTF-16 chars."""
    return name.encode("utf-16-le").ljust(64, b"\0") + b"\x01\x04" * 20


def test_excel_hidden_content(tmp_path):
    path = make_office(tmp_path / "a.xlsx", {
        "xl/workbook.xml": WORKBOOK,
        "xl/worksheets/sheet1.xml": SHEET,
        "xl/externalLinks/externalLink1.xml": "<externalLink/>",
        "xl/pivotCache/pivotCacheDefinition1.xml": "<pivotCacheDefinition/>",
        "xl/printerSettings/printerSettings1.bin": printer_settings("\\\\printsrv\\HP-Floor3"),
    })
    found = scan(path)
    leaks, m = found["leaks"], found["metadata"]
    assert leaks["excel_hidden_sheets"] == 1
    assert leaks["excel_very_hidden_sheets"] == 1
    assert m["excel:hidden_sheet:Old data"] == "Old data"
    assert m["excel:veryHidden_sheet:Lookup"] == "Lookup"
    assert leaks["excel_hidden_rows"] == 2
    assert leaks["excel_hidden_columns"] == 1
    assert leaks["excel_external_links"] == 1
    assert leaks["excel_pivot_caches"] == 1
    assert leaks["excel_defined_names"] == 1
    assert m["excel:defined_name:Budget"] == "'Old data'!$A$1:$D$20"
    assert leaks["printer_settings"] == 1
    assert m["printer#0"] == "\\\\printsrv\\HP-Floor3"


# PowerPoint

NOTES = f"""<p:notes {P} {A}><p:cSld><p:spTree>
  <p:sp><p:txBody><a:p><a:r><a:t>Don't mention the layoffs</a:t></a:r></a:p></p:txBody></p:sp>
  <p:sp><p:txBody><a:p><a:fld type="slidenum"><a:t>1</a:t></a:fld></a:p></p:txBody></p:sp>
</p:spTree></p:cSld></p:notes>"""

EMPTY_NOTES = f"""<p:notes {P} {A}><p:cSld><p:spTree>
  <p:sp><p:txBody><a:p><a:fld type="slidenum"><a:t>2</a:t></a:fld></a:p></p:txBody></p:sp>
</p:spTree></p:cSld></p:notes>"""


def test_powerpoint_notes_and_hidden_slides(tmp_path):
    path = make_office(tmp_path / "a.pptx", {
        "ppt/presentation.xml": f"<p:presentation {P}/>",
        "ppt/slides/slide1.xml": f"<p:sld {P}/>",
        "ppt/slides/slide2.xml": f'<p:sld {P} show="0"/>',
        "ppt/notesSlides/notesSlide1.xml": NOTES,
        "ppt/notesSlides/notesSlide2.xml": EMPTY_NOTES,
    })
    found = scan(path)
    leaks, m = found["leaks"], found["metadata"]
    assert leaks["pptx_hidden_slides"] == 1
    assert leaks["pptx_slides_with_notes"] == 1  # a slide number alone is not a note
    assert m["pptx:notes:notesSlide1.xml"] == "Don't mention the layoffs"


# Embedded media

def jpeg_with_gps():
    exif = Image.Exif()
    exif[0x010F] = "Canon"  # Make
    exif[0x0131] = "Photoshop"  # Software
    exif.get_ifd(ExifTags.IFD.GPSInfo)[2] = (38.0, 2.0, 0.0)  # GPSLatitude
    buf = io.BytesIO()
    Image.new("RGB", (4, 4)).save(buf, "JPEG", exif=exif)
    return buf.getvalue()


def test_media_exif_gps(tmp_path):
    path = make_office(tmp_path / "a.docx", {"word/media/image1.jpeg": jpeg_with_gps()})
    result = scan(path)
    m = result["metadata"]
    assert m["media:word/media/image1.jpeg:exif:Make"] == "Canon"
    assert m["media:word/media/image1.jpeg:exif:Software"] == "Photoshop"
    assert "media:word/media/image1.jpeg:gps:GPSLatitude" in m
    assert result["leaks"]["office_images_with_exif"] == 1
    assert result["leaks"]["office_images_with_gps"] == 1


SLIDE_WITH_PICTURES = f"""<p:sld {P} {A}
    xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
  <p:blipFill><a:blip r:embed="rId1"/><a:srcRect l="10000" r="5000"/></p:blipFill>
  <p:blipFill><a:blip r:embed="rId2"/><a:srcRect/></p:blipFill>
</p:sld>"""

SLIDE_RELS = f"""<Relationships {RELS}>
  <Relationship Id="rId1" Target="../media/image1.png"/>
  <Relationship Id="rId2" Target="../media/image2.png"/>
</Relationships>"""


def test_media_cropped(tmp_path):
    png = io.BytesIO()
    Image.new("RGB", (4, 4)).save(png, "PNG")
    path = make_office(tmp_path / "a.pptx", {
        "ppt/slides/slide1.xml": SLIDE_WITH_PICTURES,
        "ppt/slides/_rels/slide1.xml.rels": SLIDE_RELS,
        "ppt/media/image1.png": png.getvalue(),
        "ppt/media/image2.png": png.getvalue(),
    })
    result = scan(path)
    assert result["metadata"]["media:ppt/media/image1.png:cropped"] == "yes"
    assert result["metadata"]["media:ppt/media/image2.png:cropped"] == "no"
    assert result["leaks"]["office_cropped_images"] == 1
