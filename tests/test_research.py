import httpx
import pytest

from journalist_agent.agents.researcher import Researcher, canonical_url
from journalist_agent.agents.scraper import (
    UnsafeAddress,
    _Page,
    fetch_page,
    public_address,
    scrape_url,
)
from journalist_agent.errors import AgentError
from journalist_agent.schemas import PlannedQueries, SourceDocument, SourceStatus, StoryBrief
from journalist_agent.search import SerpApiSearch

WORDS = "This is a readable public article with plenty of ordinary words in every line. " * 20


def html(body, extra=""):
    return f"<html><head><title>A story</title></head><body>{extra}<article><p>{body}</p></article></body></html>"


class Planner:
    def generate(self, **_):
        return PlannedQueries(queries=["q1", "q2", "q3"])


class Search:
    def __init__(self, results):
        self.results, self.ran = results, []

    def search(self, query):
        self.ran.append(query)
        found = self.results(query)
        if isinstance(found, Exception):
            raise found
        return found


def readable(url, **_):
    return SourceDocument(url=url, domain=httpx.URL(url).host, text=WORDS, status=SourceStatus.SCRAPED)


def run(settings, results, scraper=readable, **brief):
    search = Search(results) if results else None
    researcher = Researcher(settings, Planner(), search, scraper)
    return researcher.research(StoryBrief(topic="ferry electrification", **brief), lambda *_: None), search


def test_all_three_queries_run_and_share_the_places(settings):
    bundle, search = run(settings, lambda q: [
        {"link": f"https://{q}-{i}.example/a", "title": "T"} for i in range(10)])
    assert search.ran == ["q1", "q2", "q3"]
    assert {s.domain.split("-")[0] for s in bundle.sources} == {"q1", "q2", "q3"}
    assert [s.id for s in bundle.sources] == [f"S{n}" for n in range(1, 9)]


def test_duplicates_social_sites_and_one_domain_floods_are_limited(settings):
    bundle, _ = run(settings, lambda q: [
        {"link": "https://news.example/a?utm_source=x", "title": "T"},
        {"link": "https://news.example/a#top", "title": "T"},
        {"link": "https://news.example/b", "title": "T"},
        {"link": "https://news.example/c", "title": "T"},
        {"link": "https://www.youtube.com/watch?v=1", "title": "T"},
        {"link": "javascript:alert(1)", "title": "T"},
    ])
    assert len(bundle.sources) == 2


def test_reads_further_down_when_pages_are_blocked(settings):
    def scraper(url, **_):
        if int(httpx.URL(url).path[1:]) < 3:
            return SourceDocument(url=url, status=SourceStatus.BLOCKED, error="no")
        return readable(url)
    bundle, _ = run(settings, lambda q: [
        {"link": f"https://{q}{i}.example/{i}", "title": "T"} for i in range(5)], scraper)
    assert len(bundle.readable) >= 4


def test_rejected_search_key_is_reported_not_hidden(settings):
    with pytest.raises(AgentError) as caught:
        run(settings, lambda q: AgentError("invalid_key", "SerpAPI rejected the search key."))
    assert caught.value.kind == "invalid_key"


def test_users_links_carry_on_when_search_fails(settings):
    bundle, _ = run(settings, lambda q: AgentError("quota", "None left."), source_urls=["https://mine.example/x"])
    assert bundle.sources[0].provided_by_user and bundle.sources[0].id == "S1"
    assert any("None left." in issue for issue in bundle.issues)


def test_works_from_links_without_a_search_key(settings):
    bundle, _ = run(settings, None, source_urls=["https://mine.example/x"])
    assert bundle.queries == [] and len(bundle.readable) == 1


def test_canonical_url():
    assert canonical_url("https://A.example/x/?utm_medium=1&id=2#y") == "https://a.example/x?id=2"


# --- Reading pages


@pytest.mark.parametrize("address", ["127.0.0.1", "10.0.0.5", "169.254.169.254", "192.168.1.1", "::1", "fd00::1", "0.0.0.0"])
def test_private_addresses_are_refused(address):
    with pytest.raises(UnsafeAddress):
        public_address("http://site.example/", lambda *_: [address])


def test_mixed_public_and_private_answers_are_refused():
    with pytest.raises(UnsafeAddress):
        public_address("http://site.example/", lambda *_: ["93.184.216.34", "10.0.0.1"])


@pytest.mark.parametrize("url", ["file:///etc/passwd", "http://site.example:8080/", "ftp://site.example/"])
def test_other_schemes_and_ports_are_refused(url):
    with pytest.raises(UnsafeAddress):
        public_address(url, lambda *_: ["93.184.216.34"])


def test_redirect_to_a_private_address_is_refused():
    def resolver(host, _):
        return ["10.0.0.1"] if host == "inside.example" else ["93.184.216.34"]
    transport = httpx.MockTransport(lambda r: httpx.Response(302, headers={"location": "http://inside.example/"}))
    with pytest.raises(UnsafeAddress):
        fetch_page("http://site.example/", resolver=resolver, transport=transport)


def test_connects_to_the_checked_address_with_the_real_host_name():
    seen = {}

    def answer(request):
        seen.update(host=request.url.host, header=request.headers["host"], sni=request.extensions["sni_hostname"])
        return httpx.Response(200, headers={"content-type": "text/html; charset=utf-8"}, text="café")
    page = fetch_page("https://site.example/a", resolver=lambda *_: ["93.184.216.34"], transport=httpx.MockTransport(answer))
    assert seen == {"host": "93.184.216.34", "header": "site.example", "sni": "site.example"}
    assert page.body == "café"


def test_oversized_page_is_dropped():
    transport = httpx.MockTransport(lambda r: httpx.Response(200, headers={"content-type": "text/html"}, content=b"x" * 3_100_000))
    assert fetch_page("http://a.example/", resolver=lambda *_: ["93.184.216.34"], transport=transport).too_large


def page(status=200, body="", kind="text/html"):
    return lambda *_, **__: _Page(status, kind, body)


def test_open_article_that_mentions_subscribing_is_still_read():
    result = scrape_url("https://a.example/x", fetch=page(body=html(WORDS, "<script>'subscribe to continue'</script>")))
    assert result.status == SourceStatus.SCRAPED and result.title == "A story"


@pytest.mark.parametrize(("fetch", "status"), [
    (page(401), SourceStatus.PAYWALLED),
    (page(403), SourceStatus.BLOCKED),
    (page(500), SourceStatus.FAILED),
    (page(kind="application/pdf"), SourceStatus.FAILED),
    (page(body="<html></html>"), SourceStatus.EMPTY),
    (page(body=html("The first lines are free to read here. " * 6 + "Subscribe to continue.")), SourceStatus.PAYWALLED),
])
def test_unreadable_pages_are_labelled(fetch, status):
    result = scrape_url("https://a.example/x", fetch=fetch)
    assert result.status == status and result.error and not result.text


def test_network_failure_does_not_raise():
    def fail(*_, **__):
        raise httpx.ConnectError("secret detail")
    result = scrape_url("https://a.example/x", fetch=fail)
    assert result.status == SourceStatus.FAILED and "secret" not in result.error


# --- SerpAPI


def serp(settings, handler):
    return SerpApiSearch(settings, transport=httpx.MockTransport(handler))


def test_search_sends_key_and_query(settings):
    def answer(request):
        assert dict(request.url.params) == {"engine": "google", "q": "ferries", "api_key": "test-serp"}
        return httpx.Response(200, json={"organic_results": [{"link": "https://a.example", "title": "A"}]})
    assert len(serp(settings, answer).search("ferries")) == 1


def test_no_results_is_not_an_error(settings):
    body = {"error": "Google hasn't returned any results for this query."}
    assert serp(settings, lambda r: httpx.Response(200, json=body)).search("x") == []


@pytest.mark.parametrize(("status", "body", "kind", "calls"), [
    (401, {"error": "Invalid API key."}, "invalid_key", 1),
    (429, {"error": "Your account has run out of searches."}, "quota", 1),
    (429, {"error": "Too many"}, "quota", 4),
    (503, {}, "unavailable", 4),
])
def test_search_failures_are_explained_and_retried_only_when_useful(settings, status, body, kind, calls):
    count = []

    def answer(_):
        count.append(1)
        return httpx.Response(status, json=body)
    with pytest.raises(AgentError) as caught:
        serp(settings, answer).search("x")
    assert caught.value.kind == kind and len(count) == calls


def test_search_connection_error_never_reveals_the_key(settings):
    def fail(request):
        raise httpx.ConnectError(f"failed {request.url}")
    with pytest.raises(AgentError) as caught:
        serp(settings, fail).search("x")
    assert "test-serp" not in str(caught.value) and caught.value.__cause__ is None
