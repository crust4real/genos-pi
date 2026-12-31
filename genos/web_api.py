"""Gen Browser back end: web search and a reader view, fetched by the server.

Most sites refuse to be shown inside another page, so the server fetches
search results (DuckDuckGo's plain HTML page, Wikipedia as a fallback) and
turns web pages into clean text, headings, links and images. The page never
runs a site's own scripts. No API keys are used.
"""
import gzip
import html
import ssl
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
import zlib
from html.parser import HTMLParser

try:
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "VERSION"), encoding="utf-8") as _fh:
        _VERSION = _fh.read().strip()
except OSError:
    _VERSION = "dev"
UA = f"Mozilla/5.0 (X11; Linux aarch64) AppleWebKit/537.36 (KHTML, like Gecko) GenOS/{_VERSION}"
MAX_BYTES = 4 * 1024 * 1024
TIMEOUT = 12

# Certificate checks always stay on. Use the certifi bundle when it is installed
# (it is often fresher than a system's store); otherwise the system's own.
try:
    import certifi
    SSL_CTX = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    SSL_CTX = ssl.create_default_context()


def _fetch(url, data=None):
    req = urllib.request.Request(url, data=data, headers={
        "User-Agent": UA, "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.5",
        "Accept-Language": "en", "Accept-Encoding": "gzip, deflate"})
    with urllib.request.urlopen(req, timeout=TIMEOUT, context=SSL_CTX) as r:
        raw = r.read(MAX_BYTES + 1)[:MAX_BYTES]
        enc = (r.headers.get("Content-Encoding") or "").lower()
        if enc == "gzip":
            raw = gzip.decompress(raw)
        elif enc == "deflate":
            raw = zlib.decompress(raw, -zlib.MAX_WBITS)
        ctype = r.headers.get("Content-Type") or ""
        charset = r.headers.get_content_charset()
        if not charset:
            m = re.search(rb'<meta[^>]+charset=["\']?([\w-]+)', raw[:4000], re.I)
            charset = m.group(1).decode() if m else "utf-8"
        try:
            text = raw.decode(charset, "replace")
        except LookupError:
            text = raw.decode("utf-8", "replace")
        return r.geturl(), ctype, text


def _host(url):
    return urllib.parse.urlparse(url).netloc.removeprefix("www.")


# ---------------------------------------------------------------- search

class _DDG(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.results, self.cur, self.field = [], None, None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = a.get("class", "")
        if tag == "a" and "result__a" in cls:
            href = a.get("href", "")
            q = urllib.parse.parse_qs(urllib.parse.urlparse(href).query)
            url = q.get("uddg", [href])[0]
            if url.startswith("//"):
                url = "https:" + url
            self.cur = {"title": "", "url": url, "snippet": ""}
            self.results.append(self.cur)
            self.field = "title"
        elif tag in ("a", "div") and "result__snippet" in cls and self.cur:
            self.field = "snippet"

    def handle_endtag(self, tag):
        if tag in ("a", "div"):
            self.field = None

    def handle_data(self, data):
        if self.cur and self.field:
            self.cur[self.field] += data


def search(query):
    query = query.strip()[:300]
    if not query:
        return {"results": [], "source": None}
    try:
        _, _, page = _fetch("https://html.duckduckgo.com/html/", urllib.parse.urlencode({"q": query}).encode())
        p = _DDG()
        p.feed(page)
        results = []
        for r in p.results:
            # skip DuckDuckGo's own ads, which route through y.js
            if not r["url"].startswith("http") or "duckduckgo.com/y.js" in r["url"]:
                continue
            results.append({"title": " ".join(r["title"].split()), "url": r["url"],
                            "snippet": " ".join(r["snippet"].split()), "host": _host(r["url"])})
        if results:
            return {"results": results[:20], "source": "DuckDuckGo"}
    except (urllib.error.URLError, OSError, ValueError):
        pass
    # Fallback: Wikipedia's public search API.
    try:
        api = "https://en.wikipedia.org/w/api.php?" + urllib.parse.urlencode(
            {"action": "query", "list": "search", "srsearch": query, "format": "json", "srlimit": 10})
        _, _, body = _fetch(api)
        hits = json.loads(body)["query"]["search"]
        return {"source": "Wikipedia", "results": [{
            "title": h["title"],
            "url": "https://en.wikipedia.org/wiki/" + urllib.parse.quote(h["title"].replace(" ", "_")),
            "snippet": html.unescape(re.sub(r"<[^>]+>", "", h.get("snippet", ""))),
            "host": "en.wikipedia.org"} for h in hits]}
    except (urllib.error.URLError, OSError, ValueError, KeyError) as exc:
        raise ConnectionError(f"Search isn't reachable ({exc.__class__.__name__}). Is the Pi online?") from exc


# ---------------------------------------------------------------- reader

SKIP = {"script", "style", "noscript", "svg", "nav", "footer", "header", "aside", "form", "button",
        "select", "textarea", "iframe", "template", "dialog", "menu", "figcaption"}
BLOCK = {"p": "p", "h1": "h1", "h2": "h2", "h3": "h3", "h4": "h3", "li": "li", "pre": "pre",
         "blockquote": "quote", "td": "p", "dd": "p", "dt": "p"}
NOISE = {"cookie", "cookies", "consent", "banner", "share", "sharing", "social", "related", "comments", "comment", "promo",
         "advert", "advertisement", "ad", "ads", "newsletter", "subscribe", "sidebar", "breadcrumb", "breadcrumbs", "popup",
         "modal", "navbox", "reflist", "editsection", "toc", "skip", "masthead"}


def _noisy(*names):
    # Whole words only: "layout__2-sidebars-inline" is a page wrapper, not a sidebar.
    for name in names:
        for token in (name or "").lower().split():
            if any(part in NOISE for part in re.split(r"[-_]+", token)):
                return True
    return False


class _Reader(HTMLParser):
    def __init__(self, base):
        super().__init__(convert_charrefs=True)
        self.base = base
        self.title = ""
        self.in_title = False
        self.skip = 0
        self.stack = []          # open tags we track for skipping
        self.main_depth = 0      # inside <article>/<main>
        self.blocks = []         # {"type", "runs": [{"t","href"}], "main"}
        self.cur = None
        self.href = None
        self.desc = ""

    def stack_has(self, tag):
        return any(t == tag for t, _, _ in self.stack)

    def _open_block(self, kind):
        self._close_block()
        self.cur = {"type": kind, "runs": [], "main": self.main_depth > 0}

    def _close_block(self):
        if self.cur:
            text = "".join(r["t"] for r in self.cur["runs"]).strip()
            if text:
                self.blocks.append(self.cur)
        self.cur = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "title" and not self.title and not self.skip and not self.stack_has("svg"):
            self.in_title = True
        if tag == "meta" and a.get("name", "").lower() == "description":
            self.desc = a.get("content", "")[:300]
        if tag in ("br", "img", "hr", "meta", "link", "input", "source", "wbr"):
            if tag == "img" and not self.skip and len(self.blocks) < 600:
                src = a.get("src") or a.get("data-src") or ""
                if src and not src.startswith("data:"):
                    w = a.get("width", "")
                    if not (w.isdigit() and int(w) < 80):
                        self._close_block()
                        self.blocks.append({"type": "img", "src": urllib.parse.urljoin(self.base, src),
                                            "alt": a.get("alt", "")[:200], "main": self.main_depth > 0})
            if tag == "br" and self.cur:
                self.cur["runs"].append({"t": "\n", "href": None})
            return
        hidden = "hidden" in a or a.get("aria-hidden") == "true" or "display:none" in a.get("style", "").replace(" ", "")
        noisy = _noisy(a.get("class"), a.get("id"), a.get("role"))
        skipping = tag in SKIP or hidden or (noisy and tag in ("div", "section", "ul", "table", "span", "ol"))
        self.stack.append((tag, skipping, tag in ("article", "main")))
        if skipping:
            self.skip += 1
            return
        if tag in ("article", "main"):
            self.main_depth += 1
        if self.skip:
            return
        if tag in BLOCK:
            self._open_block(BLOCK[tag])
        elif tag == "a":
            href = a.get("href", "")
            self.href = urllib.parse.urljoin(self.base, href) if href and not href.startswith(("javascript:", "#", "mailto:")) else None

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False
        # pop to the matching tag (HTML is often badly nested)
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                for t, skipping, is_main in self.stack[i:]:
                    if skipping:
                        self.skip -= 1
                    elif is_main:
                        self.main_depth -= 1
                del self.stack[i:]
                break
        if tag in BLOCK:
            self._close_block()
        elif tag == "a":
            self.href = None

    def handle_data(self, data):
        if self.in_title:
            self.title += data
            return
        if self.skip:
            return
        if self.cur is None:
            if not data.strip():
                return
            self._open_block("p")
        kind = self.cur["type"]
        text = data if kind == "pre" else re.sub(r"\s+", " ", data)
        if text:
            self.cur["runs"].append({"t": text, "href": self.href if self.href and self.href.startswith("http") else None})


def read(url):
    if not url.startswith(("http://", "https://")):
        raise ValueError("Not a web address")
    final, ctype, page = _fetch(url)
    if "html" not in ctype and "xml" not in ctype:
        return {"url": final, "title": final, "blocks": [], "notice": "This isn't a web page Gen Browser can show."}
    p = _Reader(final)
    try:
        p.feed(page)
        p.close()
    except Exception:  # noqa: BLE001 - keep whatever was parsed
        pass
    p._close_block()
    blocks = p.blocks
    main = [b for b in blocks if b.get("main")]
    if sum(len("".join(r["t"] for r in b.get("runs", []))) for b in main) > 400:
        blocks = main
    out, chars = [], 0
    for b in blocks:
        if b["type"] == "img":
            if len([x for x in out if x["type"] == "img"]) < 12:
                out.append({"type": "img", "src": b["src"], "alt": b["alt"]})
            continue
        runs = []
        for r in b["runs"]:  # merge neighbouring runs with the same link
            if runs and runs[-1]["href"] == r["href"]:
                runs[-1]["t"] += r["t"]
            else:
                runs.append(dict(r))
        text = "".join(r["t"] for r in runs).strip()
        if b["type"] == "p" and len(text) < 25 and all(r["href"] for r in runs):
            continue  # stray menu links
        out.append({"type": b["type"], "runs": runs})
        chars += len(text)
        if chars > 120_000 or len(out) > 800:
            break
    out = _drop_menus(out)
    title = " ".join(p.title.split()) or _host(final)
    notice = ""
    if chars < 300:
        notice = "This page needs its own scripts to show its content. Open it in the full browser to see it."
    return {"url": final, "title": title, "host": _host(final), "description": p.desc, "blocks": out, "notice": notice}


def _is_link_only(block):
    runs = [r for r in block.get("runs", []) if r["t"].strip()]
    return bool(runs) and all(r["href"] for r in runs)


def _drop_menus(blocks):
    """Remove navigation: lists made of short links, and link clutter before the first heading."""
    cleaned, i = [], 0
    while i < len(blocks):
        b = blocks[i]
        if b["type"] == "li":
            j = i
            while j < len(blocks) and blocks[j]["type"] == "li":
                j += 1
            group = blocks[i:j]
            links = sum(1 for g in group if _is_link_only(g) and len("".join(r["t"] for r in g["runs"]).strip()) < 60)
            if len(group) < 3 or links / len(group) < 0.6:
                cleaned.extend(group)
            i = j
            continue
        cleaned.append(b)
        i += 1
    first_h1 = next((k for k, b in enumerate(cleaned) if b["type"] == "h1"), None)
    if first_h1:
        before = cleaned[:first_h1]
        text_blocks = [b for b in before if b["type"] != "img"]
        chars = sum(len("".join(r["t"] for r in b["runs"]).strip()) for b in text_blocks)
        links = sum(1 for b in text_blocks if _is_link_only(b))
        # An article starts at its main heading: drop short site chrome above it.
        if text_blocks and (chars < 1500 or links / len(text_blocks) > 0.5):
            cleaned = cleaned[first_h1:]
    return cleaned

