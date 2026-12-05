"""Office (.docx / .xlsx / .pptx) scanner.

An Office file is a ZIP of XML "parts". We open the ZIP, parse the parts we
care about with lxml and look for specific elements.

"metadata" gets every extracted string (property values, deleted text, comment
text, speaker notes, link targets, ...) so the patterns in patterns.py run over
them. "leaks" gets one count per leak type, e.g. {"word_deletions": 3}.

Tags are mostly matched as "{*}name", which means "name in any namespace", so we
don't have to spell out the long namespace URLs. The exception is Word's tracked
changes: drawings inside a document also have a "moveTo" element (a:moveTo).
"""

import io
import posixpath
import zipfile

from lxml import etree
from PIL import ExifTags, Image

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

PROPERTY_PARTS = ["docProps/core.xml", "docProps/app.xml", "docProps/custom.xml"]

# Word elements that mark a tracked change, and the leak name we count them under.
TRACKED_CHANGES = {
    "ins": "word_insertions",
    "del": "word_deletions",
    "moveFrom": "word_moves_from",
    "moveTo": "word_moves_to",
    "rPrChange": "word_format_changes",
    "pPrChange": "word_paragraph_changes",
}

# Don't expand entities: a malicious file could otherwise pull in local files.
PARSER = etree.XMLParser(resolve_entities=False)


def parse(z, part):
    return etree.fromstring(z.read(part), PARSER)


def local_name(element):
    """'{namespace}creator' -> 'creator'."""
    return etree.QName(element).localname


def attr(element, name):
    """Attribute value by local name, ignoring its namespace (w:author -> author)."""
    for key, value in element.attrib.items():
        if etree.QName(key).localname == name:
            return value
    return None


def is_true(value):
    return value in ("1", "true")


def scan(path):
    metadata = {}
    leaks = {}
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        if "[Content_Types].xml" not in names:
            raise ValueError("ZIP file is not an Office document")

        scan_properties(z, names, metadata)
        scan_relationships(z, names, metadata, leaks)
        scan_common(z, names, metadata, leaks)
        scan_media(z, names, metadata, leaks)
        if "word/document.xml" in names:
            scan_word(z, names, metadata, leaks)
        if "xl/workbook.xml" in names:
            scan_excel(z, names, metadata, leaks)
        if "ppt/presentation.xml" in names:
            scan_powerpoint(z, names, metadata, leaks)

    return {"metadata": metadata, "leaks": leaks}


def scan_properties(z, names, metadata):
    """Every property with a text value, e.g. "core.xml:creator" -> "Jane Doe".

    core.xml: author, last modified by, created/modified, revision, title, ...
    app.xml: company, manager, total editing time, application, template, ...
    custom.xml: any custom fields; each value is wrapped in a typed child,
    so the field name comes from the parent's name attribute.
    """
    for part in PROPERTY_PARTS:
        if part not in names:
            continue
        short = part.split("/")[-1]
        for el in parse(z, part).iter("{*}*"):
            text = (el.text or "").strip()
            if not text or len(el) > 0:
                continue
            parent = el.getparent()
            if parent is not None and parent.get("name"):
                key = f"{short}:{parent.get('name')}"
            else:
                key = f"{short}:{local_name(el)}"
            # Lists (like the sheet names in app.xml) repeat the same tag.
            if key in metadata:
                metadata[key] += "; " + text
            else:
                metadata[key] = text


def scan_relationships(z, names, metadata, leaks):
    """Targets of every relationship (hyperlinks, templates, images, external
    links), which is where file paths and internal links usually show up."""
    external = 0
    for part in names:
        if not part.endswith(".rels"):
            continue
        for i, rel in enumerate(parse(z, part).iter("{*}Relationship")):
            target = rel.get("Target")
            if target:
                metadata[f"{part}#{i}"] = target
            if rel.get("TargetMode") == "External":
                external += 1
    leaks["external_relationships"] = external


def scan_common(z, names, metadata, leaks):
    """Parts that can appear in any of the three formats."""
    # Embedded objects: other files (spreadsheets, PDFs, OLE objects) stored inside.
    embedded = [n for n in names if "/embeddings/" in n]
    for i, name in enumerate(embedded):
        metadata[f"embedded#{i}"] = name
    leaks["embedded_objects"] = len(embedded)

    # Printer settings are a Windows DEVMODE structure. It starts with the
    # printer name as 32 UTF-16 characters, padded with zeros.
    printers = [n for n in names if "/printerSettings/" in n]
    for i, name in enumerate(printers):
        printer = z.read(name)[:64].decode("utf-16-le", errors="ignore").split("\0")[0]
        if printer:
            metadata[f"printer#{i}"] = printer
    leaks["printer_settings"] = len(printers)

    # Digital signatures are stored in the _xmlsignatures/ folder.
    leaks["office_signatures"] = any(n.startswith("_xmlsignatures/") for n in names)


def scan_media(z, names, metadata, leaks):
    """Images in */media/: their EXIF (camera, GPS, dates, software, thumbnail)
    and whether they are cropped. Cropping only hides part of the picture on
    screen; the full original image is still stored in the file."""
    images = [n for n in names if "/media/" in n]
    cropped = find_cropped(z, names)
    with_exif = 0
    with_gps = 0
    for name in images:
        metadata[f"media:{name}:cropped"] = "yes" if name in cropped else "no"
        try:
            exif = Image.open(io.BytesIO(z.read(name))).getexif()
        except Exception:  # not an image Pillow can read (e.g. .emf, .wmf)
            continue
        if not exif:
            continue
        with_exif += 1
        for tag, value in exif.items():
            metadata[f"media:{name}:exif:{ExifTags.TAGS.get(tag, tag)}"] = str(value)
        # Dates are in the Exif sub-IFD, GPS in its own IFD, and the thumbnail in IFD1.
        for tag, value in exif.get_ifd(ExifTags.IFD.Exif).items():
            metadata[f"media:{name}:exif:{ExifTags.TAGS.get(tag, tag)}"] = str(value)
        gps = exif.get_ifd(ExifTags.IFD.GPSInfo)
        if gps:
            with_gps += 1
            for tag, value in gps.items():
                metadata[f"media:{name}:gps:{ExifTags.GPSTAGS.get(tag, tag)}"] = str(value)
        if exif.get_ifd(ExifTags.IFD.IFD1):
            metadata[f"media:{name}:exif:thumbnail"] = "yes"
    leaks["office_images_with_exif"] = with_exif
    leaks["office_images_with_gps"] = with_gps
    leaks["office_cropped_images"] = sum(1 for n in images if n in cropped)


def find_cropped(z, names):
    """Image files shown with a crop. A crop is an <a:srcRect> with a non-zero
    l/t/r/b; next to it, <a:blip r:embed="rId5"> names the image through the
    part's relationships file (word/document.xml -> word/_rels/document.xml.rels)."""
    cropped = set()
    for part in names:
        if not part.endswith(".xml"):
            continue
        folder, file = posixpath.split(part)
        rels_part = f"{folder}/_rels/{file}.rels"
        if rels_part not in names:
            continue
        crops = [r for r in parse(z, part).iter("{*}srcRect")
                 if any(r.get(side, "0") != "0" for side in "ltrb")]
        if not crops:
            continue
        targets = {rel.get("Id"): rel.get("Target") for rel in parse(z, rels_part).iter("{*}Relationship")}
        for rect in crops:
            blip = rect.getparent().find("{*}blip")
            target = targets.get(attr(blip, "embed")) if blip is not None else None
            if target:
                # Targets are relative to the part's folder, e.g. "../media/image1.png".
                cropped.add(posixpath.normpath(posixpath.join(folder, target)))
    return cropped


def scan_word(z, names, metadata, leaks):
    # Tracked changes can be in the body, headers, footers, footnotes, ...
    word_parts = [n for n in names if n.startswith("word/") and n.count("/") == 1 and n.endswith(".xml")]
    counts = {leak: 0 for leak in TRACKED_CHANGES.values()}
    authors = set()
    deleted = []
    for part in word_parts:
        root = parse(z, part)
        for tag, leak in TRACKED_CHANGES.items():
            for el in root.iter(W + tag):
                counts[leak] += 1
                if attr(el, "author"):
                    authors.add(attr(el, "author"))
                if tag == "del":
                    text = "".join(t.text or "" for t in el.iter(W + "delText"))
                    if text.strip():
                        deleted.append(text)
    leaks.update(counts)
    for i, text in enumerate(deleted):
        metadata[f"word:deleted_text#{i}"] = text
    if authors:
        metadata["word:change_authors"] = "; ".join(sorted(authors))

    # Comments: who wrote them and what they say.
    comments = 0
    if "word/comments.xml" in names:
        comment_authors = set()
        for i, c in enumerate(parse(z, "word/comments.xml").iter("{*}comment")):
            comments += 1
            if attr(c, "author"):
                comment_authors.add(attr(c, "author"))
            metadata[f"word:comment#{i}"] = "".join(t.text or "" for t in c.iter(W + "t"))
        if comment_authors:
            metadata["word:comment_authors"] = "; ".join(sorted(comment_authors))
    leaks["word_comments"] = comments

    # commentsExtended.xml marks which comments were resolved ("done").
    resolved = 0
    if "word/commentsExtended.xml" in names:
        for c in parse(z, "word/commentsExtended.xml").iter("{*}commentEx"):
            if is_true(attr(c, "done")):
                resolved += 1
    leaks["word_resolved_comments"] = resolved

    # people.xml links each comment author to an account (often an email or AD id).
    if "word/people.xml" in names:
        for i, person in enumerate(parse(z, "word/people.xml").iter("{*}person")):
            info = person.find("{*}presenceInfo")
            account = attr(info, "userId") if info is not None else ""
            metadata[f"word:person#{i}"] = f"{attr(person, 'author')} ({account})"

    # settings.xml: the rsid list (one id per editing session) and the template.
    rsids = set()
    if "word/settings.xml" in names:
        settings = parse(z, "word/settings.xml")
        for r in settings.iter("{*}rsid", "{*}rsidRoot"):
            rsids.add(attr(r, "val"))
        if settings.find("{*}attachedTemplate") is not None and "word/_rels/settings.xml.rels" in names:
            for rel in parse(z, "word/_rels/settings.xml.rels").iter("{*}Relationship"):
                if rel.get("Type", "").endswith("/attachedTemplate"):
                    metadata["word:attached_template"] = rel.get("Target")
    rsids.discard(None)
    if rsids:
        metadata["word:rsids"] = " ".join(sorted(rsids))
    leaks["word_rsids"] = len(rsids)


def scan_excel(z, names, metadata, leaks):
    workbook = parse(z, "xl/workbook.xml")

    # Sheets: "hidden" can be unhidden from the menu, "veryHidden" only from VBA.
    hidden = 0
    very_hidden = 0
    for sheet in workbook.iter("{*}sheet"):
        state = sheet.get("state")
        if state == "hidden":
            hidden += 1
        elif state == "veryHidden":
            very_hidden += 1
        else:
            continue
        metadata[f"excel:{state}_sheet:{sheet.get('name')}"] = sheet.get("name")
    leaks["excel_hidden_sheets"] = hidden
    leaks["excel_very_hidden_sheets"] = very_hidden

    # Defined names, e.g. "Budget" -> 'Sheet1'!$A$1:$D$20, or a path to another file.
    defined = 0
    for d in workbook.iter("{*}definedName"):
        defined += 1
        metadata[f"excel:defined_name:{d.get('name')}"] = d.text or ""
    leaks["excel_defined_names"] = defined

    # Hidden rows and columns in every worksheet.
    hidden_rows = 0
    hidden_cols = 0
    for part in names:
        if part.startswith("xl/worksheets/") and part.endswith(".xml"):
            root = parse(z, part)
            hidden_rows += sum(1 for r in root.iter("{*}row") if is_true(r.get("hidden")))
            hidden_cols += sum(1 for c in root.iter("{*}col") if is_true(c.get("hidden")))
    leaks["excel_hidden_rows"] = hidden_rows
    leaks["excel_hidden_columns"] = hidden_cols

    # External links point to other workbooks (their paths are in the .rels files).
    # Pivot caches keep a copy of the source data, even if that data was deleted.
    leaks["excel_external_links"] = count_parts(names, "xl/externalLinks/externalLink")
    leaks["excel_pivot_caches"] = count_parts(names, "xl/pivotCache/pivotCacheDefinition")


def scan_powerpoint(z, names, metadata, leaks):
    # Speaker notes: all text except fields (the slide number placeholder).
    notes = 0
    for part in names:
        if part.startswith("ppt/notesSlides/") and part.endswith(".xml"):
            texts = [t.text for t in parse(z, part).iter("{*}t")
                     if t.text and local_name(t.getparent()) != "fld"]
            text = " ".join(texts).strip()
            if text:
                notes += 1
                metadata[f"pptx:notes:{part.split('/')[-1]}"] = text
    leaks["pptx_slides_with_notes"] = notes

    # Hidden slides have show="0" on the root element.
    hidden = 0
    for part in names:
        if part.startswith("ppt/slides/") and part.endswith(".xml"):
            if parse(z, part).get("show") in ("0", "false"):
                hidden += 1
    leaks["pptx_hidden_slides"] = hidden


def count_parts(names, prefix):
    return sum(1 for n in names if n.startswith(prefix) and n.endswith(".xml"))
