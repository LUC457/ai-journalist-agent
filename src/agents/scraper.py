from datetime import datetime, timezone
from urllib.parse import urlparse

import requests
from newspaper import Article

from src.schemas import SourceDocument, SourceStatus

PAYWALL_MARKERS = (
    "subscribe to continue",
    "subscribe to read",
    "sign in to read",
    "subscriber-only",
    "you have reached your limit",
)


def scrape_url(
    url: str,
    *,
    timeout_seconds: int = 15,
    fetcher=requests.get,
) -> SourceDocument:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return SourceDocument(
            url="https://invalid.local/",
            domain="",
            status=SourceStatus.FAILED,
            error="Source URL is not a valid HTTP(S) URL.",
        )

    try:
        response = fetcher(
            url,
            timeout=timeout_seconds,
            headers={"User-Agent": "EditorialIntelligence/1.0 (+source attribution)"},
        )
    except requests.RequestException as error:
        return SourceDocument(
            url=url,
            domain=parsed.netloc,
            status=SourceStatus.FAILED,
            error=f"Network error while fetching source: {type(error).__name__}.",
        )

    if response.status_code in {401, 402, 403, 429}:
        return SourceDocument(
            url=url,
            domain=parsed.netloc,
            status=SourceStatus.PAYWALLED,
            error=f"Source returned HTTP {response.status_code}; content may require access.",
        )
    if response.status_code >= 400:
        return SourceDocument(
            url=url,
            domain=parsed.netloc,
            status=SourceStatus.FAILED,
            error=f"Source returned HTTP {response.status_code}.",
        )

    page_text = response.text or ""
    normalized_page = page_text.lower()
    if any(marker in normalized_page for marker in PAYWALL_MARKERS):
        return SourceDocument(
            url=url,
            domain=parsed.netloc,
            status=SourceStatus.PAYWALLED,
            error="Page appears to require a subscription or sign-in.",
        )

    try:
        article = Article(url)
        article.download(input_html=page_text)
        article.parse()
    except Exception as error:
        return SourceDocument(
            url=url,
            domain=parsed.netloc,
            status=SourceStatus.FAILED,
            error=f"Newspaper parser could not extract the page: {type(error).__name__}.",
        )

    if not article.text.strip():
        return SourceDocument(
            url=url,
            title=article.title or "",
            domain=parsed.netloc,
            status=SourceStatus.EMPTY,
            error="No readable article text was extracted.",
        )

    published_at = article.publish_date
    if published_at and published_at.tzinfo is None:
        published_at = published_at.replace(tzinfo=timezone.utc)
    return SourceDocument(
        url=url,
        title=article.title or "",
        domain=parsed.netloc,
        text=article.text[:16000],
        authors=list(article.authors or []),
        published_at=published_at,
        status=SourceStatus.SCRAPED,
    )
