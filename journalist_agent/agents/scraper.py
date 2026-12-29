"""Fetch a web page safely and pull the article out of it."""

import ipaddress
import re
import socket
from collections.abc import Callable
from datetime import UTC
from urllib.parse import urljoin, urlsplit

import httpx

from journalist_agent import __version__
from journalist_agent.schemas import SourceDocument, SourceStatus

USER_AGENT = f"AIJournalistAgent/{__version__}"
MAX_BYTES = 3_000_000
MAX_REDIRECTS = 5
MAX_TEXT = 12_000
PAYWALL_MARKERS = (
    "subscribe to continue",
    "subscribe to read",
    "sign in to read",
    "subscriber-only",
    "subscribers only",
    "you have reached your limit",
    "already a subscriber",
)
# A page this short that also mentions subscribing is a teaser, not an article.
TEASER_WORDS = 150

Resolver = Callable[[str, int], list[str]]


class UnsafeAddress(Exception):
    """The URL points somewhere other than the public web."""


def resolve_host(host: str, port: int) -> list[str]:
    return [str(info[4][0]) for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)]


def public_address(url: str, resolver: Resolver = resolve_host) -> str:
    """Return a public IP for the URL, or refuse.

    Search results and pasted links are untrusted: without this, one could make the app read
    a router page or a cloud metadata service on the machine's own network.
    """
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise UnsafeAddress("Only http and https links can be read.")
    port = parts.port or (443 if parts.scheme == "https" else 80)
    if port not in {80, 443}:
        raise UnsafeAddress("Links to unusual ports are not read.")
    addresses = resolver(parts.hostname, port)
    if not addresses or any(not ipaddress.ip_address(a.split("%")[0]).is_global for a in addresses):
        raise UnsafeAddress("The link points to a private network address.")
    return sorted(addresses, key=lambda a: ":" in a)[0]


class _Page:
    def __init__(self, status: int, content_type: str, body: str, too_large: bool = False) -> None:
        self.status = status
        self.content_type = content_type
        self.body = body
        self.too_large = too_large


def fetch_page(
    url: str,
    *,
    timeout_seconds: int = 15,
    resolver: Resolver = resolve_host,
    transport: httpx.BaseTransport | None = None,
) -> _Page:
    with httpx.Client(timeout=timeout_seconds, follow_redirects=False, transport=transport) as client:
        for _ in range(MAX_REDIRECTS + 1):
            address = public_address(url, resolver)
            parts = urlsplit(url)
            # Connect to the address that was checked, so DNS cannot change in between.
            target = httpx.URL(url).copy_with(host=address, fragment=None)
            request = client.build_request(
                "GET",
                target,
                headers={
                    "Host": parts.netloc.rpartition("@")[2],
                    "User-Agent": USER_AGENT,
                    "Accept": "text/html,application/xhtml+xml",
                    "Accept-Language": "en,*;q=0.5",
                },
                extensions={"sni_hostname": parts.hostname},
            )
            response = client.send(request, stream=True)
            try:
                location = response.headers.get("location")
                if response.is_redirect and location:
                    url = urljoin(url, location)
                    continue
                content_type = response.headers.get("content-type", "text/html").lower()
                if response.status_code >= 400 or "html" not in content_type:
                    return _Page(response.status_code, content_type, "")
                body = bytearray()
                for chunk in response.iter_bytes():
                    body.extend(chunk)
                    if len(body) > MAX_BYTES:
                        return _Page(response.status_code, content_type, "", too_large=True)
                encoding = response.charset_encoding or _declared_charset(bytes(body[:2048]))
                return _Page(response.status_code, content_type, _decode(bytes(body), encoding))
            finally:
                response.close()
    raise UnsafeAddress("The link redirects too many times.")


def _declared_charset(head: bytes) -> str:
    match = re.search(rb"charset=[\"']?([\w-]+)", head, re.IGNORECASE)
    return match.group(1).decode("ascii", "ignore") if match else "utf-8"


def _decode(body: bytes, encoding: str) -> str:
    try:
        return body.decode(encoding, "replace")
    except LookupError:
        return body.decode("utf-8", "replace")


def scrape_url(
    url: str,
    *,
    timeout_seconds: int = 15,
    fetch: Callable[..., _Page] = fetch_page,
) -> SourceDocument:
    domain = (urlsplit(url).hostname or "").removeprefix("www.")

    def unreadable(status: SourceStatus, reason: str, title: str = "") -> SourceDocument:
        return SourceDocument(url=url, domain=domain, title=title, status=status, error=reason)

    try:
        page = fetch(url, timeout_seconds=timeout_seconds)
    except UnsafeAddress as error:
        return unreadable(SourceStatus.FAILED, str(error))
    except httpx.TimeoutException:
        return unreadable(SourceStatus.FAILED, "The page took too long to load.")
    except (httpx.HTTPError, httpx.InvalidURL, OSError, ValueError):
        return unreadable(SourceStatus.FAILED, "The page could not be reached.")

    if page.status in {401, 402}:
        return unreadable(SourceStatus.PAYWALLED, "The page needs a subscription or sign-in.")
    if page.status in {403, 429, 451}:
        return unreadable(SourceStatus.BLOCKED, "The site does not allow automated reading.")
    if page.status >= 400:
        return unreadable(SourceStatus.FAILED, f"The page returned an error (code {page.status}).")
    if page.too_large:
        return unreadable(SourceStatus.FAILED, "The page is too large to read.")
    if "html" not in page.content_type:
        return unreadable(SourceStatus.FAILED, "Not a web page. PDFs and other files are not read.")

    from newspaper import Article  # Slow to import, so only when first needed.

    try:
        article = Article(url)
        article.download(input_html=page.body)
        article.parse()
    except Exception:  # The parser raises many types on malformed pages.
        return unreadable(SourceStatus.FAILED, "The article text could not be extracted.")

    title = (article.title or "").strip()
    text = (article.text or "").strip()
    is_teaser = len(text.split()) < TEASER_WORDS and any(
        marker in page.body.lower() for marker in PAYWALL_MARKERS
    )
    if is_teaser:
        return unreadable(SourceStatus.PAYWALLED, "Only a preview is free to read.", title)
    if len(text.split()) < 25:
        return unreadable(SourceStatus.EMPTY, "No article text was found on the page.", title)

    published = article.publish_date
    if published and published.tzinfo is None:
        published = published.replace(tzinfo=UTC)
    return SourceDocument(
        url=url,
        title=title or domain,
        domain=domain,
        text=text[:MAX_TEXT],
        authors=[str(author) for author in (article.authors or [])][:5],
        published_at=published or None,
        status=SourceStatus.SCRAPED,
    )
