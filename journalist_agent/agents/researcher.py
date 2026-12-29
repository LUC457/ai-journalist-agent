"""Plan searches, choose results across them, and read the pages."""

from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from itertools import zip_longest
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from journalist_agent.config import Settings
from journalist_agent.errors import AgentError
from journalist_agent.llm import LanguageModel
from journalist_agent.schemas import (
    PlannedQueries,
    ResearchBundle,
    SearchResult,
    SourceDocument,
    SourceStatus,
    Stage,
    StoryBrief,
    utcnow,
)
from journalist_agent.search import SearchEngine

Emit = Callable[[Stage, str], None]
Scraper = Callable[..., SourceDocument]

MAX_PER_DOMAIN = 2
ENOUGH_SOURCES = 4
FATAL = {"invalid_key", "quota", "missing_key", "bad_model"}
# Pages without article text, or whose text is not reporting.
SKIPPED_DOMAINS = (
    "youtube.com", "facebook.com", "instagram.com", "tiktok.com", "x.com", "twitter.com",
    "pinterest.com", "linkedin.com", "reddit.com",
)

PLAN_INSTRUCTIONS = [
    "You plan the research for a news story. Return exactly three web search queries.",
    "Query 1 finds the most recent reporting. Query 2 finds primary sources: official documents, "
    "data, statements or studies. Query 3 finds context, criticism or opposing views.",
    "Keep each query under 12 words, written the way an experienced researcher types into Google.",
    "Use today's date from the request to judge what is recent.",
    "Do not answer the topic or state facts.",
]


def canonical_url(url: str) -> str:
    """Drop fragments and tracking parameters so one page is not read twice."""
    parts = urlsplit(url)
    query = [(k, v) for k, v in parse_qsl(parts.query) if not k.lower().startswith(("utm_", "fbclid", "gclid"))]
    path = parts.path.rstrip("/") or "/"
    return urlunsplit((parts.scheme, parts.netloc.lower(), path, urlencode(query), ""))


def _domain(url: str) -> str:
    return (urlsplit(url).hostname or "").removeprefix("www.").lower()


def _skipped(domain: str) -> bool:
    return any(domain == item or domain.endswith("." + item) for item in SKIPPED_DOMAINS)


class Researcher:
    def __init__(
        self,
        settings: Settings,
        model: LanguageModel,
        search: SearchEngine | None,
        scraper: Scraper,
    ) -> None:
        self.settings = settings
        self.model = model
        self.search = search
        self.scraper = scraper

    @staticmethod
    def fallback_queries(topic: str) -> list[str]:
        return [f"{topic} latest news", f"{topic} official report data", f"{topic} analysis criticism"]

    def plan(self, brief: StoryBrief, issues: list[str]) -> list[str]:
        try:
            plan = self.model.generate(
                task="plan",
                instructions=PLAN_INSTRUCTIONS,
                payload={
                    "today": utcnow().date().isoformat(),
                    "topic": brief.topic,
                    "category": brief.category.value,
                    "notes_from_the_user": brief.notes,
                },
                schema=PlannedQueries,
            )
        except AgentError as error:
            if error.kind in FATAL:
                raise
            issues.append("Gemini could not plan the searches, so general queries were used.")
            return self.fallback_queries(brief.topic)
        queries = list(dict.fromkeys(q.strip() for q in plan.queries if q.strip()))[:3]
        return queries or self.fallback_queries(brief.topic)

    def find(self, queries: list[str], issues: list[str]) -> list[SearchResult]:
        """Search every query, then take results in turn so each angle is represented."""
        assert self.search is not None
        found: list[list[SearchResult]] = []
        failure: AgentError | None = None
        for query in queries:
            try:
                items = self.search.search(query)
            except AgentError as error:
                failure = error
                issues.append(f"A search failed: {error.message}")
                if error.kind in FATAL:
                    break
                continue
            results = []
            for rank, item in enumerate(items, start=1):
                url, title = str(item.get("link") or ""), str(item.get("title") or "").strip()
                if not title or urlsplit(url).scheme not in {"http", "https"}:
                    continue
                try:
                    results.append(
                        SearchResult(
                            title=title, url=url, snippet=str(item.get("snippet") or ""),
                            query=query, rank=rank,
                        )
                    )
                except ValueError:
                    continue
            found.append(results)
        if failure and not any(found):
            raise failure

        chosen: list[SearchResult] = []
        seen: set[str] = set()
        per_domain: dict[str, int] = {}
        for result in _interleave(found):
            key, domain = canonical_url(str(result.url)), _domain(str(result.url))
            if key in seen or _skipped(domain) or per_domain.get(domain, 0) >= MAX_PER_DOMAIN:
                continue
            seen.add(key)
            per_domain[domain] = per_domain.get(domain, 0) + 1
            chosen.append(result)
        return chosen

    def read(self, urls: list[str], provided: bool = False) -> list[SourceDocument]:
        def one(url: str) -> SourceDocument:
            source = self.scraper(url, timeout_seconds=self.settings.request_timeout_seconds)
            return source.model_copy(update={"provided_by_user": provided})

        if not urls:
            return []
        with ThreadPoolExecutor(max_workers=6) as pool:
            return list(pool.map(one, urls))

    def research(self, brief: StoryBrief, emit: Emit) -> ResearchBundle:
        issues: list[str] = []
        provided = list(dict.fromkeys(str(url) for url in brief.source_urls))
        queries: list[str] = []
        results: list[SearchResult] = []

        if self.search:
            emit(Stage.PLAN, "Planning three searches: latest news, primary sources, other views")
            queries = self.plan(brief, issues)
            emit(Stage.SEARCH, "Searching: " + " / ".join(queries))
            try:
                results = self.find(queries, issues)
            except AgentError:
                if not provided:
                    raise
            emit(Stage.SEARCH, f"Found {len(results)} pages worth reading")
        else:
            issues.append("No web search was run. The story uses only the links in the brief.")

        limit = self.settings.max_search_results
        emit(Stage.READ, "Reading the pages")
        sources = self.read(provided, provided=True)
        already = {canonical_url(url) for url in provided}
        queue = [str(r.url) for r in results if canonical_url(str(r.url)) not in already]
        batch, queue = queue[:limit], queue[limit:]
        sources += self.read(batch)
        # Paywalls are common. If too few pages opened, go further down the results, once.
        if sum(s.status == SourceStatus.SCRAPED for s in sources) < ENOUGH_SOURCES and queue:
            emit(Stage.READ, "Several pages could not be opened, so reading a few more")
            sources += self.read(queue[:limit])

        readable = 0
        for source in sources:
            if source.status == SourceStatus.SCRAPED:
                readable += 1
                source.id = f"S{readable}"
        emit(Stage.READ, f"Read {readable} of {len(sources)} pages")

        if readable == 1:
            issues.append("Only one source could be read, so nothing could be cross-checked.")
        elif readable and len({s.domain for s in sources if s.id}) == 1:
            issues.append("Every readable source comes from the same website.")
        return ResearchBundle(
            topic=brief.topic, category=brief.category, queries=queries,
            search_results=results, sources=sources, issues=issues,
        )


def _interleave(groups: list[list[SearchResult]]) -> Iterable[SearchResult]:
    for row in zip_longest(*groups):
        yield from (item for item in row if item is not None)
