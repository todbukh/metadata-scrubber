"""PDF scrubber.

We open the file with pikepdf, remove what leaks, and save a new file.
pikepdf always does a full save: it writes only the objects that are still
used, in one revision. That drops the incremental updates (older versions of
the document kept in the file) and anything we disconnected below.

What gets removed:
- the Info dictionary (author, title, creator, producer, dates, ...)
- the XMP metadata stream (including the xmpMM:History editing log)
- the trailer /ID (the save writes a new one, computed from the cleaned content;
  without deleting the old one, qpdf would keep its first half)
- annotations: comments, highlights, sticky notes, ... (links and form fields stay)
- attached files
- JavaScript and actions that run automatically (OpenAction, AA)
"""

import pikepdf

from scanner.pdf import dictionaries_in

# Annotations we keep: links, and the widgets that make up form fields.
KEPT_ANNOTATIONS = {"/Link", "/Widget"}


def scrub(source, destination):
    with pikepdf.open(source) as doc:
        remove_metadata(doc)
        remove_annotations(doc)
        remove_attachments(doc)
        remove_javascript(doc)
        # The old /ID was deleted, so the save writes a new one. deterministic_id
        # computes it from the cleaned content (instead of the time), so the same
        # input always gives the same output file.
        doc.save(destination, deterministic_id=True)


def remove_metadata(doc):
    """The Info dictionary and /ID live in the trailer, XMP in the document root."""
    for key in ["/Info", "/ID"]:
        if key in doc.trailer:
            del doc.trailer[key]
    if "/Metadata" in doc.Root:
        del doc.Root["/Metadata"]


def remove_annotations(doc):
    for page in doc.pages:
        if "/Annots" not in page.obj:
            continue
        kept = [a for a in page.obj.Annots
                if isinstance(a, pikepdf.Dictionary) and a.get("/Subtype") in KEPT_ANNOTATIONS]
        page.obj.Annots = pikepdf.Array(kept)


def remove_attachments(doc):
    """Attached files are listed in the /EmbeddedFiles name tree, and newer files
    also list them in /AF ("associated files") in the root. Once both are gone
    nothing points to the files, so the save leaves them out. (Attachments shown as
    a paperclip on a page are annotations; remove_annotations() takes care of those.)"""
    names = doc.Root.get("/Names", {})
    if "/EmbeddedFiles" in names:
        del names["/EmbeddedFiles"]
    if "/AF" in doc.Root:
        del doc.Root["/AF"]


def remove_javascript(doc):
    """Document-level scripts are in the /JavaScript name tree. Scripts can also
    be attached to links, form fields and pages, so we go through every object
    (like the scanner does) and remove:
      /OpenAction  what runs when the file is opened
      /AA          "additional actions": what runs on page open, mouse over, ...
      /JS          the script itself, and the /S /JavaScript that marks a script action
    """
    names = doc.Root.get("/Names", {})
    if "/JavaScript" in names:
        del names["/JavaScript"]

    for obj in [d for top in doc.objects for d in dictionaries_in(top)]:
        for key in ["/OpenAction", "/AA", "/JS"]:
            if key in obj:
                del obj[key]
        if obj.get("/S") == "/JavaScript":
            del obj["/S"]
