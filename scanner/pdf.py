"""PDF scanner.

"metadata" gets every extracted string: Info dictionary, XMP (including the
xmpMM:History editing log), the trailer /ID, annotation authors and text,
attachment names, and metadata found inside embedded images.

"leaks" gets:
  pdf_revisions             how many times the file was saved (incremental updates)
  pdf_annotations           yes/no: comments, highlights, sticky notes, ...
  pdf_form_fields           yes/no
  pdf_attachments           yes/no: files embedded inside the PDF
  pdf_optional_content      yes/no: layers, which can hide content
  pdf_javascript            yes/no
  pdf_signatures            yes/no
  pdf_images_with_metadata  count of images that carry EXIF or XMP
  pdf_fake_redactions       count of dark filled boxes with readable text under them
"""

import io
import logging
import warnings

import pikepdf
import pymupdf
from lxml import etree
from PIL import ExifTags, Image

# pikepdf logs a warning for every slightly malformed XMP packet; keep the output readable.
logging.getLogger("pikepdf").setLevel(logging.ERROR)
# Pillow warns about corrupt EXIF and very large images; we only read the EXIF.
warnings.filterwarnings("ignore", module="PIL")

RDF = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"

# Don't expand entities: a malicious file could otherwise pull in local files.
PARSER = etree.XMLParser(resolve_entities=False, recover=True)

# Annotation types that are not really "annotations" from a privacy point of view:
# links, form field widgets, and the pop-up window that belongs to a comment.
IGNORED_ANNOTATIONS = {"/Link", "/Widget", "/Popup"}


def scan(path):
    metadata = {}
    leaks = {}
    # Raises pikepdf.PasswordError for encrypted PDFs; the core logs it and moves on.
    with pikepdf.open(path) as doc:
        for key, value in doc.docinfo.items():
            metadata[f"info:{key.lstrip('/')}"] = str(value)

        if "/Metadata" in doc.Root:
            read_xmp(doc.Root.Metadata.read_bytes(), "xmp:", metadata)

        if "/ID" in doc.trailer:
            ids = [bytes(part).hex() for part in doc.trailer.ID]
            metadata["trailer:ID"] = " ".join(ids)

        leaks["pdf_revisions"] = count_revisions(path, doc)
        leaks["pdf_annotations"] = scan_annotations(doc, metadata)
        leaks["pdf_form_fields"] = len(doc.Root.get("/AcroForm", {}).get("/Fields", [])) > 0
        leaks["pdf_optional_content"] = "/OCProperties" in doc.Root

        for i, name in enumerate(doc.attachments):
            metadata[f"attachment#{i}"] = name

        scan_objects(doc, metadata, leaks)

    leaks["pdf_fake_redactions"] = find_fake_redactions(path, metadata)
    return {"metadata": metadata, "leaks": leaks}


def count_revisions(path, doc):
    """Each save adds an "%%EOF" marker at the end of the file, and an
    incremental save keeps the old version in front of it. A linearized
    ("fast web view") file has one extra marker without being edited.

    Word's "Save as PDF" writes a "hybrid" file: a normal section, then a small
    second section whose trailer has /XRefStm. Both are written in the same save,
    so each /XRefStm takes one marker off the count."""
    with open(path, "rb") as f:
        data = f.read()
    revisions = data.count(b"%%EOF") - data.count(b"/XRefStm")
    if doc.is_linearized:
        revisions -= 1
    return max(revisions, 1)


def read_xmp(data, prefix, metadata):
    """Every XMP value, e.g. "xmp:xmpMM:DocumentID" -> "uuid:...".

    XMP can store a value as an element (<pdf:Producer>Word</pdf:Producer>)
    or as an attribute (<rdf:Description pdf:Producer="Word"/>), so we read both.
    Repeated names (like the entries of xmpMM:History) are joined with "; ".
    """
    data = data.strip(b"\0 \r\n\t")
    if not data:
        return
    root = etree.fromstring(data, PARSER)
    if root is None:
        return
    for el in root.iter("{*}*"):
        for attribute, value in el.attrib.items():
            name = xmp_name(el, attribute)
            if name:
                add(metadata, prefix + name, value)
        text = (el.text or "").strip()
        name = xmp_name(el, el.tag)
        if text and len(el) == 0 and name:
            add(metadata, prefix + name, text)


def xmp_name(el, tag):
    """'{http://ns.adobe.com/xap/1.0/mm/}DocumentID' -> 'xmpMM:DocumentID'.

    Returns None for RDF's own structure (rdf:li, rdf:about, ...), which holds
    no values. If a file forgot to declare a prefix, lxml keeps the name as
    written ('xmp:MetadataDate'), so we use it as it is.
    """
    if not tag.startswith("{"):
        return tag
    namespace, local = tag[1:].split("}")
    if namespace == RDF:
        return None
    prefixes = {uri: p for p, uri in el.nsmap.items()}
    return f"{prefixes.get(namespace, '')}:{local}"


def add(metadata, key, value):
    if key in metadata:
        metadata[key] += "; " + value
    else:
        metadata[key] = value


def scan_annotations(doc, metadata):
    """Comments and markup: who wrote them (/T) and what they say (/Contents)."""
    found = False
    authors = set()
    for page_number, page in enumerate(doc.pages, start=1):
        for i, annot in enumerate(page.obj.get("/Annots", [])):
            if not isinstance(annot, pikepdf.Dictionary) or annot.get("/Subtype") in IGNORED_ANNOTATIONS:
                continue
            found = True
            if "/T" in annot:
                authors.add(str(annot.T))
            if "/Contents" in annot:
                metadata[f"annotation:page{page_number}#{i}"] = str(annot.Contents)
    if authors:
        metadata["annotation:authors"] = "; ".join(sorted(authors))
    return found


def scan_objects(doc, metadata, leaks):
    """Go through every object in the file once. JavaScript, signatures and
    attached files can be hidden in many places, so this is simpler than
    following each possible path from the document root."""
    javascript = False
    signatures = False
    attachments = False
    images = 0
    for obj in (d for top in doc.objects for d in dictionaries_in(top)):
        if obj.get("/S") == "/JavaScript" or "/JS" in obj:
            javascript = True
        if obj.get("/FT") == "/Sig" or obj.get("/Type") == "/Sig":
            signatures = True
        if obj.get("/Type") == "/EmbeddedFile":
            attachments = True
        if isinstance(obj, pikepdf.Stream) and obj.get("/Subtype") == "/Image":
            if scan_image(obj, f"image#{images}:", metadata):
                images += 1
    leaks["pdf_javascript"] = javascript
    leaks["pdf_signatures"] = signatures
    leaks["pdf_attachments"] = attachments
    leaks["pdf_images_with_metadata"] = images


def dictionaries_in(obj):
    """obj itself (if it is a dictionary) and every dictionary nested inside it.

    doc.objects only lists objects stored on their own ("indirect" objects).
    Smaller ones, like a JavaScript action, are often written straight inside
    another dictionary, so we look inside too. We don't follow references to
    other indirect objects: doc.objects already gives us those."""
    if isinstance(obj, pikepdf.Array):
        children = list(obj)
    elif isinstance(obj, (pikepdf.Dictionary, pikepdf.Stream)):
        yield obj
        children = obj.values()
    else:
        return
    for child in children:
        if isinstance(child, (pikepdf.Array, pikepdf.Dictionary)) and not child.is_indirect:
            yield from dictionaries_in(child)


def scan_image(image, prefix, metadata):
    """Metadata inside one embedded image: its own XMP stream, and EXIF if it is
    a JPEG (PDFs store JPEGs unchanged, so camera EXIF and GPS often survive).
    Returns True if anything was found."""
    before = len(metadata)

    if "/Metadata" in image:
        read_xmp(image.Metadata.read_bytes(), prefix + "xmp:", metadata)

    raw = image.read_raw_bytes()
    if raw.startswith(b"\xff\xd8"):  # JPEG start marker
        try:
            exif = Image.open(io.BytesIO(raw)).getexif()
        except OSError:  # damaged JPEG: skip this image, not the whole file
            exif = {}
        for tag, value in exif.items():
            metadata[prefix + "exif:" + ExifTags.TAGS.get(tag, str(tag))] = str(value)
        if exif:
            gps = exif.get_ifd(ExifTags.IFD.GPSInfo)
            if gps:
                metadata[prefix + "exif:GPS"] = str(dict(gps))

    return len(metadata) > before


def find_fake_redactions(path, metadata):
    """A "fake redaction" is a black box drawn over text that is still in the
    file, so it can be copied or extracted. For every dark filled rectangle we
    check whether any text can still be extracted from under it.

    Only the page, position and number of characters are recorded, never the
    hidden text itself. Known limitation: dark table borders, bars and
    backgrounds with (white) text on them are also counted."""
    found = 0
    with pymupdf.open(path) as doc:
        for page in doc:
            # Filled rectangles that are dark (black, or nearly black).
            boxes = [d["rect"] for d in page.get_drawings()
                     if d.get("fill") and max(d["fill"]) <= 0.2]
            if not boxes:
                continue
            # The center of every character on the page that can be extracted.
            centers = [pymupdf.Point((ch["bbox"][0] + ch["bbox"][2]) / 2, (ch["bbox"][1] + ch["bbox"][3]) / 2)
                       for block in page.get_text("rawdict")["blocks"]
                       for line in block.get("lines", [])
                       for span in line["spans"]
                       for ch in span["chars"] if not ch["c"].isspace()]
            for rect in boxes:
                # A character is "under" the box if its center is inside it. This
                # ignores thin lines (underlines, rules) that only touch the text.
                chars = sum(1 for c in centers if c in rect)
                if chars:
                    x0, y0, x1, y1 = (round(v) for v in rect)
                    metadata[f"fake_redaction#{found}"] = (
                        f"page {page.number + 1}, box ({x0}, {y0}, {x1}, {y1}), {chars} characters")
                    found += 1
    return found
