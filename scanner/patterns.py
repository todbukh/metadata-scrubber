"""Regexes for sensitive strings hidden in document metadata.

These run over the metadata values extracted by the format scanners
(office.py, pdf.py), never over the visible body text.

Categories (each one is a key in the "patterns" field of the output):
  windows_user_path   C:\\Users\\<name>\\...         -> also extracts the username
  unc_path            \\\\server\\share\\...          -> server and share
  internal_hostname   servers from UNC paths, and URL hosts with no dot
                      (http://intranet/) or an internal suffix (.local, .corp, ...)
  intranet_url        SharePoint / OneDrive URLs and URLs to internal hosts
  private_ip          10.x.x.x, 172.16-31.x.x, 192.168.x.x (not ending in .0)
  email               name@example.org
"""

import ipaddress
import re
from urllib.parse import urlsplit

CATEGORIES = [
    "windows_user_path",
    "unc_path",
    "internal_hostname",
    "intranet_url",
    "private_ip",
    "email",
]

# Drive letter, then Users (or the old XP folder), then the username.
# Accepts \ or / because paths in URLs and XML often use forward slashes.
WINDOWS_USER_PATH = re.compile(
    r"[A-Za-z]:[\\/]+(?:Users|Documents and Settings)[\\/]+([^\\/:*?\"<>|\r\n]+)",
    re.IGNORECASE,
)

# Two backslashes (not part of a longer run), a server name, one backslash, a share name.
UNC_PATH = re.compile(r"(?<!\\)\\\\([A-Za-z0-9._$-]+)\\([^\\/:*?\"<>|\r\n]+)")

URL = re.compile(r"https?://[^\s\"'<>]+", re.IGNORECASE)

IPV4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")

EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")

# Hostname endings that only exist inside an organization's network.
INTERNAL_SUFFIXES = (".local", ".corp", ".internal", ".intranet", ".lan", ".localdomain", ".ad", ".lcl")


def is_private_ip(text):
    """True for 10/8, 172.16/12 and 192.168/16 addresses.

    Addresses ending in .0 are skipped: they name a network, not a machine, and
    in metadata they are almost always version numbers ("Reporting Services 10.0.0.0").
    """
    try:
        ip = ipaddress.IPv4Address(text)
    except ValueError:  # e.g. 999.1.1.1
        return False
    if text.endswith(".0"):
        return False
    return ip in ipaddress.IPv4Network("10.0.0.0/8") \
        or ip in ipaddress.IPv4Network("172.16.0.0/12") \
        or ip in ipaddress.IPv4Network("192.168.0.0/16")


def is_internal_hostname(host):
    """True for single-label names (no dot) or names with an internal suffix."""
    host = host.lower()
    if host == "localhost":
        return False
    return "." not in host or host.endswith(INTERNAL_SUFFIXES)


def find_in_text(field, text):
    """Return a list of (category, finding) pairs found in one metadata string."""
    found = []

    for m in WINDOWS_USER_PATH.finditer(text):
        found.append(("windows_user_path", {"field": field, "match": m.group(0), "username": m.group(1)}))

    for m in UNC_PATH.finditer(text):
        server = m.group(1)
        found.append(("unc_path", {"field": field, "match": m.group(0), "server": server, "share": m.group(2)}))
        found.append(("internal_hostname", {"field": field, "match": server}))

    for m in URL.finditer(text):
        url = m.group(0)
        try:
            host = urlsplit(url).hostname or ""
        except ValueError:  # malformed URL
            continue
        if not host:
            continue
        if "sharepoint.com" in host or is_internal_hostname(host) or is_private_ip(host):
            found.append(("intranet_url", {"field": field, "match": url, "host": host}))
        if is_internal_hostname(host):
            found.append(("internal_hostname", {"field": field, "match": host}))

    for m in IPV4.finditer(text):
        if is_private_ip(m.group(0)):
            found.append(("private_ip", {"field": field, "match": m.group(0)}))

    for m in EMAIL.finditer(text):
        found.append(("email", {"field": field, "match": m.group(0)}))

    return found


def find_patterns(metadata):
    """Run every pattern over every metadata field.

    metadata: dict of field name -> string value
    returns:  dict of category -> list of findings (every category is present)
    """
    results = {category: [] for category in CATEGORIES}
    for field, value in metadata.items():
        for category, finding in find_in_text(field, str(value)):
            results[category].append(finding)
    return results
