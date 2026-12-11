import requests

from src.agents.scraper import scrape_url
from src.schemas import SourceStatus


class FakeResponse:
    def __init__(self, status_code: int, text: str = ""):
        self.status_code = status_code
        self.text = text


def test_scraper_reports_paywalled_status():
    result = scrape_url(
        "https://news.example/story",
        fetcher=lambda *args, **kwargs: FakeResponse(403),
    )

    assert result.status == SourceStatus.PAYWALLED
    assert "HTTP 403" in result.error


def test_scraper_reports_network_failure_without_raising():
    def fail_request(*args, **kwargs):
        raise requests.Timeout()

    result = scrape_url("https://news.example/story", fetcher=fail_request)

    assert result.status == SourceStatus.FAILED
    assert "Timeout" in result.error


def test_scraper_flags_empty_article_text(monkeypatch):
    class EmptyArticle:
        title = "Story with no extractable text"
        authors = []
        publish_date = None
        text = ""

        def __init__(self, url):
            self.url = url

        def download(self, input_html):
            pass

        def parse(self):
            pass

    monkeypatch.setattr("src.agents.scraper.Article", EmptyArticle)
    result = scrape_url(
        "https://news.example/story",
        fetcher=lambda *args, **kwargs: FakeResponse(200, "<html></html>"),
    )

    assert result.status == SourceStatus.EMPTY
    assert result.title == "Story with no extractable text"
