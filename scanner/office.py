"""Office (.docx / .xlsx / .pptx) scanner.

Starter version for the core framework (#7): it only extracts document
properties and relationship targets. Word revisions, hidden sheets, speaker
notes etc. are added in #8.
"""

import zipfile

from lxml import etree

PROPERTY_PARTS = ["docProps/core.xml", "docProps/app.xml", "docProps/custom.xml"]


def local_name(element):
    """'{namespace}creator' -> 'creator'."""
    return etree.QName(element).localname


def scan(path):
    metadata = {}
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        if "[Content_Types].xml" not in names:
            raise ValueError("ZIP file is not an Office document")

        # Every property with a text value, e.g. "core.xml:creator" -> "Jane Doe".
        # custom.xml wraps each value in a typed child, so we use the name attribute.
        for part in PROPERTY_PARTS:
            if part not in names:
                continue
            root = etree.fromstring(z.read(part))
            short = part.split("/")[-1]
            for el in root.iter():
                text = (el.text or "").strip()
                if not text or len(el) > 0:
                    continue
                parent = el.getparent()
                if parent is not None and parent.get("name"):
                    key = f"{short}:{parent.get('name')}"
                else:
                    key = f"{short}:{local_name(el)}"
                metadata[key] = text

        # Targets of every relationship (hyperlinks, attached templates, images),
        # which is where file paths and internal links usually show up.
        for part in names:
            if not part.endswith(".rels"):
                continue
            root = etree.fromstring(z.read(part))
            for i, rel in enumerate(root):
                target = rel.get("Target")
                if target:
                    metadata[f"{part}#{i}"] = target

    return {"metadata": metadata, "leaks": {}}
