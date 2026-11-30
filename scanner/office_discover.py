"""Discover links to current DOCX / XLSX / PPTX files on .gov and .edu sites.

Starts from the seed pages in scanner/office_seeds.txt and does a small, polite,
same-site crawl from each one, recording every link to an Office file hosted on a
.gov or .edu domain. Only HTML pages are crawled; Office files are not downloaded here
(scanner/office_fetch.py does that).

Politeness: robots.txt is honoured for every host, there is a delay between requests to
the same host, and each site is limited to --max-pages HTML pages and --max-depth link hops
from its seed.

Output: corpus/office/candidates.csv (gitignored; regenerable) with one row per unique
Office URL: url, ext, host, tld, found_on.

Usage:
    python scanner/office_discover.py [--max-pages 30] [--max-depth 2]
"""

import argparse
import csv
import re
import sys
import threading
import time
import urllib.parse
import urllib.request
import urllib.robotparser
from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEEDS = Path(__file__).with_name("office_seeds.txt")
OUT = ROOT / "corpus" / "office" / "candidates.csv"

USER_AGENT = "metadata-scrubber-research/0.1 (academic survey of document metadata)"
OFFICE_EXTS = ("docx", "xlsx", "pptx")
OFFICE_RE = re.compile(r"\.(docx|xlsx|pptx)$", re.I)
SKIP_RE = re.compile(r"\.(pdf|zip|jpe?g|png|gif|svg|mp[34]|mov|avi|css|js|ico|xml|json|csv|txt|docm|xlsm|doc|xls|ppt|potx|dotx)$", re.I)
# Links whose URL or text contains one of these words are crawled first.
PRIORITY_RE = re.compile(r"form|template|download|document|data|report|resource|meeting|slide|present|librar|table|fact", re.I)
HOST_DELAY = 1.0  # seconds between requests to one host
TIMEOUT = 30


class LinkParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links, self._href, self._text = [], None, []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self._href = dict(attrs).get("href")
            self._text = []

    def handle_data(self, data):
        if self._href is not None:
            self._text.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self._href is not None:
            self.links.append((self._href, " ".join(self._text).strip()))
            self._href = None


def host_tld(url: str):
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    return host, host.rsplit(".", 1)[-1]


def office_ext(url: str):
    m = OFFICE_RE.search(urllib.parse.urlsplit(url).path)
    return m.group(1).lower() if m else None


class Polite:
    """robots.txt cache and per-host rate limiting, shared by all crawler threads."""

    def __init__(self):
        self.robots, self.last, self.lock = {}, defaultdict(float), threading.Lock()
        self.host_locks = defaultdict(threading.Lock)

    def allowed(self, url: str) -> bool:
        parts = urllib.parse.urlsplit(url)
        base = f"{parts.scheme}://{parts.netloc}"
        with self.lock:
            rp = self.robots.get(base)
        if rp is None:
            rp = urllib.robotparser.RobotFileParser()
            try:
                req = urllib.request.Request(base + "/robots.txt", headers={"User-Agent": USER_AGENT})
                with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                    rp.parse(r.read().decode("utf-8", "replace").splitlines())
            except urllib.error.HTTPError as e:
                rp.parse([] if e.code in (404, 410) else ["User-agent: *", "Disallow: /"])
            except Exception:
                rp.parse([])  # unreachable robots.txt: treat as no restrictions
            with self.lock:
                self.robots[base] = rp
        return rp.can_fetch(USER_AGENT, url)

    def wait_turn(self, host: str):
        """Sleep until HOST_DELAY seconds have passed since the last request to host.
        Call it while holding host_locks[host], so threads take turns per host."""
        wait = self.last[host] + HOST_DELAY - time.time()
        if wait > 0:
            time.sleep(wait)
        self.last[host] = time.time()

    def get_html(self, url: str):
        host = urllib.parse.urlsplit(url).netloc
        with self.host_locks[host]:
            self.wait_turn(host)
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "text/html"})
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                if "html" not in r.headers.get("Content-Type", ""):
                    return None, r.geturl()
                return r.read(3_000_000).decode("utf-8", "replace"), r.geturl()


def crawl(seed: str, polite: Polite, max_pages: int, max_depth: int):
    """Crawl one seed's site. Returns {office_url: page_it_was_found_on}."""
    seed_host = urllib.parse.urlsplit(seed).netloc
    found, seen = {}, {seed}
    queue = deque([(seed, 0)])
    pages = 0
    while queue and pages < max_pages:
        url, depth = queue.popleft()
        if not polite.allowed(url):
            continue
        try:
            html, final = polite.get_html(url)
        except Exception as e:
            if depth == 0:
                print(f"  seed failed {seed}: {e}", file=sys.stderr)
            continue
        pages += 1
        if html is None:
            continue
        parser = LinkParser()
        try:
            parser.feed(html)
        except Exception:
            continue
        nxt_hi, nxt_lo = [], []
        for href, text in parser.links:
            link = urllib.parse.urljoin(final, href.replace("&amp;", "&")).split("#")[0]
            if not link.startswith(("http://", "https://")):
                continue
            host, tld = host_tld(link)
            if office_ext(link):
                if tld in ("gov", "edu"):
                    found.setdefault(link, final)
                continue
            if depth >= max_depth or link in seen or urllib.parse.urlsplit(link).netloc != seed_host:
                continue
            if SKIP_RE.search(urllib.parse.urlsplit(link).path):
                continue
            seen.add(link)
            (nxt_hi if PRIORITY_RE.search(link + " " + text) else nxt_lo).append((link, depth + 1))
        queue.extend(nxt_hi + nxt_lo)
    print(f"  {seed_host}: {pages} pages, {len(found)} office links", file=sys.stderr)
    return found


def load_seeds() -> list:
    return [l.strip() for l in SEEDS.read_text().splitlines() if l.strip() and not l.startswith("#")]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--max-pages", type=int, default=30)
    ap.add_argument("--max-depth", type=int, default=2)
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()

    polite, found = Polite(), {}
    with ThreadPoolExecutor(args.workers) as pool:
        for result in pool.map(lambda s: crawl(s, polite, args.max_pages, args.max_depth), load_seeds()):
            for url, page in result.items():
                found.setdefault(url, page)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["url", "ext", "host", "tld", "found_on"])
        for url in sorted(found):
            host, tld = host_tld(url)
            w.writerow([url, office_ext(url), host, tld, found[url]])

    by_ext = defaultdict(int)
    for url in found:
        by_ext[office_ext(url)] += 1
    print(f"{len(found)} office URLs {dict(by_ext)} -> {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
