"""PDF scanner.

Starter version for the core framework (#7): it only extracts the Info
dictionary and XMP metadata. Revisions, annotations, attachments etc. are
added in #12.
"""

import logging

import pikepdf

# pikepdf logs a warning for every slightly malformed XMP packet; keep the output readable.
logging.getLogger("pikepdf").setLevel(logging.ERROR)


def scan(path):
    metadata = {}
    # Raises pikepdf.PasswordError for encrypted PDFs; the core logs it and moves on.
    with pikepdf.open(path) as doc:
        for key, value in doc.docinfo.items():
            metadata[f"info:{key.lstrip('/')}"] = str(value)

        for key, value in doc.open_metadata().items():
            metadata[f"xmp:{key}"] = str(value)

    return {"metadata": metadata, "leaks": {}}
