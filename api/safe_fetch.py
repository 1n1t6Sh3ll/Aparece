"""Fetch one product page for the API: http(s) only, public IPs only (SSRF guard), robots.txt, timeout, size cap.
Rate limits: one retry honouring Retry-After (<= 10 s) inside the total deadline; successful pages are cached for
10 minutes and robots.txt for 1 hour per host. If a Shopify product page stays rate-limited, the store's public
/products/<handle>.json (robots permitting) is read instead and wrapped as schema.org JSON-LD. The User-Agent is
never changed. If the store still blocks or rate-limits us, the newest public Common Crawl copy of the page is used
(never the store itself) and labelled as an archive (ArchivedHtml.archive)."""
import html as htmllib
import ipaddress
import json
import re
import socket
import threading
import time
from contextlib import contextmanager
from urllib.parse import urljoin, urlsplit

import requests
import urllib3.util.connection

import commoncrawl
from fetch import USER_AGENT, robots_allows

TIMEOUT = 10  # total seconds for robots.txt + page + redirects
ARCHIVE_TIMEOUT = 30  # separate budget for the Common Crawl lookup (index answers take seconds)
MAX_BYTES = 3_000_000
MAX_REDIRECTS = 3
MAX_RETRY_AFTER = 10  # seconds; a longer Retry-After is not waited for
PAGE_TTL, ROBOTS_TTL = 600, 3600
LIMITED = (429, 503)
SHOPIFY_PRODUCT = re.compile(r"^(/(?:[a-z]{2}(?:-[a-z]{2})?/)?)(?:collections/[^/]+/)?products/([^/?#.]+)/?$", re.I)
_cache, _lock = {}, threading.Lock()
TEXT_TYPES = re.compile(r"text/|html|xml|json")
BINARY_MAGIC = (b"%PDF", b"\x89PNG", b"GIF8", b"\xff\xd8\xff", b"RIFF", b"PK\x03\x04")
AMAZON = re.compile(r"(?:^|\.)(?:amazon\.[a-z.]+|amzn\.[a-z]+|a\.co)$", re.I)
# Coded, user-facing reasons (the part before ":" is stable for clients).
NO_AMAZON = ("amazon_not_supported: Amazon's terms don't allow automated reading of its product pages, so we don't "
             "fetch them. Paste the title and bullet points as a draft instead.")
NO_HOST = "host_not_found: host does not resolve (DNS lookup failed). Check the URL."  # web/ matches "does not resolve"
NOT_HTML = "not_a_web_page: this link is a PDF, image or other file, not a web page. Link the product page instead."
NO_ACCESS = "This store blocks automated reading from our server. Paste the page HTML or text as a draft instead."
BLOCKED = "blocked_by_store: " + NO_ACCESS
NOT_FOUND = "page_not_found: the store says this page doesn't exist (HTTP {}). Check the URL; the product may be gone."
STORE_LIMITED = "store_rate_limited: upstream HTTP 429"  # the store rate-limits us (not our own 429)
STORE_LIMITED_HELP = STORE_LIMITED + ". " + NO_ACCESS
GONE = ("product_gone: the link redirected to the store's home or search page, so the product is probably no longer "
        "listed. Check the URL or paste the title and description instead.")
CHALLENGE_TITLE = re.compile(r"just a moment|attention required|access denied|captcha|robot or human|are you a robot"
                             r"|pardon our interruption|security check|verify you are (?:a )?human|bot protection", re.I)
CHALLENGE_BODY = re.compile(r"cf-chl|/cdn-cgi/challenge-platform/h/|px-captcha|captcha-delivery\.com|_Incapsula_Resource", re.I)


def is_challenge(html):
    """A bot-check / CAPTCHA / access-denied page: a telling <title>, or a small page carrying challenge scripts."""
    m = re.search(r"<title[^>]*>(.*?)</title>", html[:20000], re.S | re.I)
    if m and CHALLENGE_TITLE.search(m.group(1)):
        return True
    return len(html) < 60000 and bool(CHALLENGE_BODY.search(html)) and "ld+json" not in html


def went_home(url, final):
    """True if a product URL was redirected to the site's root or a search page."""
    a, b = urlsplit(url), urlsplit(final)
    return a.path.strip("/") != "" and (b.path.strip("/") == "" or ("search" in b.path.lower() and "search" not in a.path.lower()))


def cached(key):
    with _lock:
        hit = _cache.get(key)
        return hit[1] if hit and hit[0] > time.monotonic() else None


def remember(key, value, ttl):
    with _lock:
        if len(_cache) > 1000:
            _cache.clear()
        _cache[key] = (time.monotonic() + ttl, value)
    return value


def clear_cache():
    with _lock:
        _cache.clear()


def retry_after(headers):
    """Seconds to wait before the one retry: Retry-After in seconds (<= MAX_RETRY_AFTER), 1 s if absent or a date,
    None (no retry) if the store asks for longer."""
    v = (headers.get("retry-after") or "").strip()
    if not v.isdigit():
        return 1.0
    return float(v) if int(v) <= MAX_RETRY_AFTER else None


class FetchError(Exception):
    def __init__(self, status, detail):
        super().__init__(detail)
        self.status, self.detail = status, detail


# IPv6 ranges that carry an IPv4 address in their low 32 bits and can reach it (NAT64, deprecated v4-compatible).
EMBEDS_V4 = (ipaddress.ip_network("64:ff9b::/96"), ipaddress.ip_network("::/96"))


def public_ip(addr):
    ip = ipaddress.ip_address(addr.split("%")[0])
    if any(ip in n for n in EMBEDS_V4):
        ip = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    return ip.is_global and not ip.is_multicast


_pin = threading.local()
_connect = urllib3.util.connection.create_connection


def _checked_connect(address, *args, **kwargs):
    """Inside pinned(): refuse a socket whose peer is not public. DNS can change between check_url and the connect
    (rebinding), so the address actually connected to is checked too, before any request byte is sent."""
    sock = _connect(address, *args, **kwargs)
    if getattr(_pin, "on", False) and not public_ip(sock.getpeername()[0]):
        sock.close()
        raise OSError("connected to a non-public address")
    return sock


urllib3.util.connection.create_connection = _checked_connect  # urllib3 looks it up per connection


@contextmanager
def pinned():
    """Requests made in this block (this thread only) may connect to public IPs only."""
    _pin.on = True
    try:
        yield
    finally:
        _pin.on = False


def check_url(url):
    """Reject non-http(s) URLs, Amazon hosts, and hosts that resolve to private, loopback, link-local or reserved IPs.
    Runs before the first request and on every redirect hop."""
    p = urlsplit(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise FetchError(400, "only http(s) URLs are allowed")
    if AMAZON.search(p.hostname):
        raise FetchError(422, NO_AMAZON)
    try:
        infos = socket.getaddrinfo(p.hostname, p.port or (443 if p.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError):
        raise FetchError(400, NO_HOST)
    for info in infos:
        if not public_ip(info[4][0]):
            raise FetchError(400, "URL resolves to a non-public address")
    return p


def remaining(deadline):
    left = deadline - time.monotonic()
    if left <= 0:
        raise FetchError(504, "fetch deadline exceeded")
    return left


def get(url, deadline=None):
    """GET with manual redirects (each hop re-checked) under one total deadline. Returns (final_url, status, text).
    A 429/503 is retried once after Retry-After when that wait fits in the deadline."""
    deadline = deadline or time.monotonic() + TIMEOUT
    final, status, text, wait = get_once(url, deadline)
    if status in LIMITED and wait is not None and wait < remaining(deadline):
        time.sleep(wait)
        final, status, text, _ = get_once(url, deadline)
    return final, status, text


def get_once(url, deadline):
    for _ in range(MAX_REDIRECTS + 1):
        check_url(url)
        try:
            with pinned():
                r = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=remaining(deadline), stream=True,
                                 allow_redirects=False)
        except requests.RequestException as e:
            raise FetchError(502, f"fetch failed: {type(e).__name__}")
        with r:
            if r.is_redirect:
                if not r.headers.get("location"):
                    raise FetchError(400, "redirect without Location header")
                url = urljoin(url, r.headers["location"])
                continue
            ctype = r.headers.get("content-type")
            ctype = ctype.lower() if isinstance(ctype, str) else ""
            if r.status_code == 200 and ctype and not TEXT_TYPES.search(ctype):
                raise FetchError(415, NOT_HTML)
            body = b""
            for chunk in r.iter_content(65536):
                body += chunk
                remaining(deadline)
                if len(body) > MAX_BYTES:
                    raise FetchError(413, "page larger than size limit")
            if r.status_code == 200 and body.lstrip()[:8].startswith(BINARY_MAGIC):
                raise FetchError(415, NOT_HTML)
            wait = retry_after(r.headers) if r.status_code in LIMITED else None
            return url, r.status_code, decode(body, ctype), wait
    raise FetchError(502, "too many redirects")


def decode(body, ctype):
    """Charset from the Content-Type header, else <meta charset>, else UTF-8, else Windows-1252 (never the
    ISO-8859-1 default requests assumes for text/* without a charset, which garbles UTF-8 pages)."""
    m = re.search(r"charset=[\"']?([\w.:-]+)", ctype) or re.search(rb"<meta[^>]+charset=[\"']?([\w.:-]+)", body[:4096], re.I)
    names = [m.group(1).decode() if isinstance(m.group(1), bytes) else m.group(1)] if m else []
    for enc in names + ["utf-8"]:
        try:
            return body.decode(enc)
        except (LookupError, UnicodeDecodeError):
            continue
    return body.decode("cp1252", errors="replace")


def robots(p, deadline):
    """robots.txt text for the host ("" if none), cached 1 h. Raises STORE_LIMITED if it stays rate-limited:
    permission is unknown, so nothing else is fetched."""
    key = ("robots", p.scheme, p.netloc)
    hit = cached(key)
    if hit is not None:
        return hit
    _, status, text = get(f"{p.scheme}://{p.netloc}/robots.txt", deadline)
    if status == 429:
        raise FetchError(502, STORE_LIMITED + " (robots.txt)")
    if status >= 500:  # RFC 9309: server error = disallow for now; not cached
        raise FetchError(502, f"upstream HTTP {status} (robots.txt): store temporarily unavailable")
    return remember(key, text if status == 200 else "", ROBOTS_TTL)


def allowed(p, robots_txt, path):
    if robots_txt and not robots_allows(robots_txt, path):
        raise FetchError(403, "robots.txt disallows this URL")


def shopify_page(p, robots_txt, deadline):
    """A Shopify product's public JSON as a minimal page with schema.org Product JSON-LD, or None."""
    m = SHOPIFY_PRODUCT.match(p.path)
    if not m:
        return None
    path = f"{m.group(1)}products/{m.group(2)}.json"
    if robots_txt and not robots_allows(robots_txt, path):
        return None
    _, status, text = get(f"{p.scheme}://{p.netloc}{path}", deadline)
    if status != 200:
        return None
    try:
        prod = json.loads(text)["product"]
    except (ValueError, KeyError, TypeError):
        return None
    return shopify_html(prod, (m.group(1).strip("/") or None))


ES_WORDS = {"de", "con", "para", "y", "el", "la", "los", "las", "en", "algodón", "camiseta", "manga", "hombre", "mujer"}
EN_WORDS = {"the", "with", "for", "and", "of", "in", "cotton", "shirt", "sleeve", "men", "women", "our"}


def guess_language(text):
    """'es' or 'en' from common words when the JSON has no locale, else None (no guess)."""
    words = re.findall(r"[a-záéíóúñ]+", (text or "").lower())
    es, en = sum(w in ES_WORDS for w in words), sum(w in EN_WORDS for w in words)
    return "es" if es >= 3 and es > 2 * en else "en" if en >= 3 and en > 2 * es else None


def shopify_html(prod, lang=None):
    """Shopify product JSON as a minimal page: schema.org Product (name, description, brand, category, images,
    one Offer per priced variant) and <html lang> from the URL locale or, failing that, the text."""
    variants = [v for v in prod.get("variants") or [] if isinstance(v, dict)]
    desc = htmllib.unescape(re.sub(r"<[^>]+>", " ", prod.get("body_html") or ""))
    node = {"@context": "https://schema.org", "@type": "Product", "name": prod.get("title") or "",
            "description": re.sub(r"\s+", " ", desc).strip(), "brand": {"@type": "Brand", "name": prod.get("vendor") or ""},
            "category": prod.get("product_type") or "",
            "image": [i.get("src") for i in prod.get("images") or [] if isinstance(i, dict) and i.get("src")][:5],
            "offers": [{"@type": "Offer", "price": v.get("price"), "priceCurrency": v.get("price_currency"),
                        "sku": v.get("sku"), "gtin": v.get("barcode"), "name": v.get("title")}
                       for v in variants if v.get("price")]}
    for o in node["offers"]:
        for k in [k for k, v in o.items() if not v]:
            del o[k]
    ld = json.dumps(node, ensure_ascii=False).replace("</", "<\\/")
    t = htmllib.escape(node["name"])
    lang = lang or guess_language(f"{node['name']} {node['description']}")
    attr = f' lang="{htmllib.escape(lang)}"' if lang else ""
    return (f'<html{attr}><head><title>{t}</title><script type="application/ld+json">{ld}</script></head>'
            f'<body><h1>{t}</h1>{prod.get("body_html") or ""}</body></html>')


class ArchivedHtml(str):
    """HTML read from a Common Crawl copy. It carries its own label (.archive), so the label lives and dies with the
    page in the cache and cannot be separated from it. Live pages are plain str (getattr(page, "archive", None))."""
    archive = None


_archive_slots = threading.BoundedSemaphore(4)  # a lookup can hold a thread for ~30 s: at most 4 at once


def archived_page(url):
    """ArchivedHtml from Common Crawl for a blocked page, or None. Never Amazon; a captured bot-check page is refused.
    Busy, slow or failing (any exception) means None: the caller then raises its normal actionable error."""
    if not _archive_slots.acquire(blocking=False):
        return None
    try:
        a = commoncrawl.fetch_archived(url, ARCHIVE_TIMEOUT)
        if not a or is_challenge(a["html"]):
            return None
        page = ArchivedHtml(a["html"])
        page.archive = {"source": "common_crawl", **{k: a[k] for k in ("capture_date", "crawl_id", "warc_url")}}
        return page
    except Exception:
        return None
    finally:
        _archive_slots.release()


def fetch_page(url):
    """robots.txt check, then the page (cached 10 min). Returns (final_url, html); html is an ArchivedHtml (with .archive) if it came from Common Crawl. Amazon is never fetched. A
    rate-limited, blocked or product-less Shopify product page falls back to the store's public product JSON.
    Errors carry a coded reason: blocked_by_store, page_not_found, product_gone, not_a_web_page, host_not_found."""
    hit = cached(("page", url))
    if hit:
        return hit
    p = check_url(url)  # also refuses Amazon, here and on every redirect hop
    deadline = time.monotonic() + TIMEOUT
    robots_txt = robots(p, deadline)
    allowed(p, robots_txt, p.path + (f"?{p.query}" if p.query else ""))
    final, status, html = get(url, deadline)
    blocked = status in (401, 403) or (status in (200, 202) + LIMITED and is_challenge(html))
    no_product = status == 200 and "cdn.shopify.com" in html and not re.search(r'"@type"\s*:\s*"Product', html)
    if status in LIMITED or blocked or no_product:
        page = shopify_page(p, robots_txt, deadline)
        if page:
            return remember(("page", url), (url, page), PAGE_TTL)
    if blocked or status in LIMITED:  # still blocked after the retry and the Shopify JSON: last resort, an archive
        arch = archived_page(url)
        if arch is not None:
            return remember(("page", url), (url, arch), PAGE_TTL)
    if blocked:
        raise FetchError(403, BLOCKED)
    if status in (404, 410):
        raise FetchError(404, NOT_FOUND.format(status))
    if status == 429:
        raise FetchError(502, STORE_LIMITED_HELP)
    if status != 200:
        raise FetchError(502, f"upstream HTTP {status}")
    if went_home(url, final):
        raise FetchError(404, GONE)
    return remember(("page", url), (final, html), PAGE_TTL)
