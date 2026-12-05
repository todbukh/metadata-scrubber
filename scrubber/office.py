"""Office (.docx / .xlsx / .pptx) scrubber.

An Office file is a ZIP of "parts". We read every part into a dict
{name: bytes}, change or remove parts, and write a new ZIP. We never use
openpyxl or python-docx: they rewrite the whole file and can drop content.

Parts point to each other through relationships (the ".rels" parts) and every
part is listed in [Content_Types].xml. When a part is removed, those entries
must go too, otherwise Word / Excel / PowerPoint asks to "repair" the file.
remove_part() takes care of that.

What gets removed:
- document properties (core.xml, app.xml cleared; custom.xml removed)
- Word comments, people.xml and the comment anchors in the text
- PowerPoint speaker notes
- Word rsids (editing session ids)
- the attached Word template
- printer settings
- Word tracked changes (all accepted, like Word's "Accept All Changes")
- EXIF / XMP / thumbnails in embedded JPEG and PNG images (the pictures are not recompressed)
  (cropped images are only flagged in the report, not re-cropped)
"""

import io
import posixpath
import zipfile

from lxml import etree
from PIL import Image

from scanner.office import PARSER, W

R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
CONTENT_TYPES = "[Content_Types].xml"

WORD_COMMENT_PARTS = [
    "word/comments.xml",
    "word/commentsExtended.xml",
    "word/commentsIds.xml",
    "word/commentsExtensible.xml",
    "word/people.xml",
]

# Tracked changes. Accepting a change means: keep inserted content, drop deleted content.
UNWRAP = ["ins", "moveTo"]  # keep what's inside, remove the wrapper
REMOVE = [
    "del", "moveFrom",  # deleted / moved-away content
    "moveFromRangeStart", "moveFromRangeEnd", "moveToRangeStart", "moveToRangeEnd",
    # Old formatting kept so a change can be rejected.
    "rPrChange", "pPrChange", "sectPrChange", "tblPrChange", "tblPrExChange",
    "trPrChange", "tcPrChange", "tblGridChange", "numberingChange",
    # Comment anchors in the text.
    "commentRangeStart", "commentRangeEnd", "commentReference",
]


def scrub(source, destination):
    parts = read_package(source)

    clear_properties(parts)
    for name in WORD_COMMENT_PARTS:
        remove_part(parts, name)
    for name in list(parts):
        if name.startswith("ppt/notesSlides/") or "/printerSettings/" in name:
            remove_part(parts, name)
    remove_template(parts)
    for name in word_parts(parts):
        root = read_xml(parts, name)
        accept_changes(root)
        strip_rsids(root)
        write_xml(parts, name, root)
    for name in parts:
        if "/media/" in name:
            parts[name] = strip_image_metadata(parts[name])

    write_package(parts, destination)


# Package handling


def read_package(path):
    """Every part of the ZIP as {name: bytes}, in the original order."""
    with zipfile.ZipFile(path) as z:
        if CONTENT_TYPES not in z.namelist():
            raise ValueError("ZIP file is not an Office document")
        return {name: z.read(name) for name in z.namelist()}


def write_package(parts, path):
    """Write a new ZIP. [Content_Types].xml goes first, as Office expects.
    Every entry gets the same fixed date, so the ZIP doesn't leak edit times."""
    names = [CONTENT_TYPES] + [n for n in parts if n != CONTENT_TYPES]
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name in names:
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            z.writestr(info, parts[name], zipfile.ZIP_DEFLATED)


def read_xml(parts, name):
    return etree.fromstring(parts[name], PARSER)


def write_xml(parts, name, root):
    parts[name] = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


def word_parts(parts):
    """document.xml, headers, footers, footnotes, endnotes, settings, ..."""
    return [n for n in parts if n.startswith("word/") and n.count("/") == 1 and n.endswith(".xml")]


def rels_of(part):
    """word/document.xml -> word/_rels/document.xml.rels"""
    folder, name = posixpath.split(part)
    return posixpath.join(folder, "_rels", name + ".rels")


def owner_of(rels):
    """word/_rels/document.xml.rels -> word/document.xml (and _rels/.rels -> "")"""
    folder = posixpath.dirname(posixpath.dirname(rels))
    return posixpath.join(folder, posixpath.basename(rels).removesuffix(".rels"))


def target_of(rels, rel):
    """The part a relationship points to. Targets are relative to the owner's folder."""
    target = rel.get("Target", "")
    if target.startswith("/"):
        return target[1:]
    return posixpath.normpath(posixpath.join(posixpath.dirname(owner_of(rels)), target))


def remove_part(parts, name):
    """Remove a part, its own .rels, every relationship pointing to it, and
    its entry in [Content_Types].xml."""
    if name not in parts:
        return
    del parts[name]
    parts.pop(rels_of(name), None)

    for rels in [n for n in parts if n.endswith(".rels")]:
        remove_relationships(parts, rels, lambda rel: rel.get("TargetMode") != "External"
                             and target_of(rels, rel) == name)

    types = read_xml(parts, CONTENT_TYPES)
    for override in types.findall("{*}Override"):
        if override.get("PartName") == "/" + name:
            types.remove(override)
    write_xml(parts, CONTENT_TYPES, types)


def remove_relationships(parts, rels, matches):
    """Remove the relationships in one .rels part for which matches(rel) is true.
    The owner part may refer to them with r:id="..." attributes (for example
    Excel's <pageSetup r:id="rId1"/>); those attributes are removed as well."""
    root = read_xml(parts, rels)
    removed = set()
    for rel in root.findall("{*}Relationship"):
        if matches(rel):
            removed.add(rel.get("Id"))
            root.remove(rel)
    if not removed:
        return
    write_xml(parts, rels, root)

    owner = owner_of(rels)
    if owner.endswith(".xml") and owner in parts:
        root = read_xml(parts, owner)
        for el in root.iter():
            for key in list(el.attrib):
                if key.startswith(R) and el.get(key) in removed:
                    del el.attrib[key]
        write_xml(parts, owner, root)


# What gets cleaned


def clear_properties(parts):
    """Empty core.xml (author, dates, revision, ...) and app.xml (company,
    manager, template, editing time, ...); remove custom.xml completely."""
    for name in ["docProps/core.xml", "docProps/app.xml"]:
        if name in parts:
            root = read_xml(parts, name)
            for child in list(root):
                root.remove(child)
            write_xml(parts, name, root)
    remove_part(parts, "docProps/custom.xml")


def remove_template(parts):
    """The attached template is a <w:attachedTemplate> in settings.xml plus an
    external relationship with the template's path."""
    if "word/settings.xml" not in parts:
        return
    root = read_xml(parts, "word/settings.xml")
    for el in root.findall(W + "attachedTemplate"):
        root.remove(el)
    write_xml(parts, "word/settings.xml", root)

    rels = rels_of("word/settings.xml")
    if rels in parts:
        remove_relationships(parts, rels, lambda rel: rel.get("Type", "").endswith("/attachedTemplate"))


def accept_changes(root):
    """Accept every tracked change and remove comment anchors in one Word part."""
    for tag in REMOVE:
        for el in list(root.iter(W + tag)):
            el.getparent().remove(el)
    for tag in UNWRAP:
        for el in list(root.iter(W + tag)):
            parent = el.getparent()
            i = parent.index(el)
            parent[i:i + 1] = list(el)


def strip_rsids(root):
    """Remove every w:rsid* attribute and the <w:rsids> list in settings.xml."""
    for el in root.iter():
        for key in list(el.attrib):
            if key.startswith(W + "rsid"):
                del el.attrib[key]
    for el in root.findall(W + "rsids"):
        root.remove(el)


def strip_image_metadata(data):
    """Remove EXIF / XMP / thumbnails from a JPEG or PNG. Other formats
    (.emf, .gif, ...) are returned unchanged."""
    if data.startswith(b"\xff\xd8"):
        return strip_jpeg(data)
    try:
        image = Image.open(io.BytesIO(data))
    except Exception:  # not an image Pillow can read
        return data
    if image.format != "PNG":
        return data
    # PNG is lossless, so re-saving gives the same pixels. Pillow only writes
    # EXIF and text chunks when asked to; the color profile is kept.
    out = io.BytesIO()
    image.save(out, "PNG", icc_profile=image.info.get("icc_profile"))
    return out.getvalue()


# JPEG segments that hold metadata: APP1 (EXIF with its thumbnail, and XMP),
# APP13 (Photoshop / IPTC) and COM (comments).
JPEG_METADATA = {0xE1, 0xED, 0xFE}


def strip_jpeg(data):
    """A JPEG is a list of segments: 0xFF, a marker byte, a 2-byte length, then
    the content. We copy every segment except the metadata ones, up to the
    start of the image data (marker 0xDA), and then the rest unchanged.
    Re-saving with Pillow would compress the picture again and change pixels;
    this way the picture itself is not touched."""
    out = bytearray(data[:2])
    i = 2
    while i + 4 <= len(data) and data[i] == 0xFF:
        marker = data[i + 1]
        if marker == 0xDA:  # start of the image data
            break
        end = i + 2 + int.from_bytes(data[i + 2:i + 4], "big")
        if marker not in JPEG_METADATA:
            out += data[i:end]
        i = end
    return bytes(out + data[i:])
