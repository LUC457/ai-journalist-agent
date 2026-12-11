from urllib.parse import urlparse

from serpapi import GoogleSearch

from src.agents.common import build_agent, parse_structured_response
from src.agents.scraper import scrape_url
from src.config import Settings, with_rate_limit_retry
from src.schemas import EditorialCategory, ResearchBundle, SearchPlan, SearchResult, SourceStatus


class EditorialResearcher:
    def __init__(
        self,
        settings: Settings,
        *,
        search_factory=GoogleSearch,
        scraper=scrape_url,
    ) -> None:
        self.settings = settings
        self.search_factory = search_factory
        self.scraper = scraper

    @staticmethod
    def fallback_queries(topic: str, category: EditorialCategory) -> list[str]:
        subject = f"{topic} {category.value}".strip()
        return [
            f"{subject} latest reliable reporting",
            f"{topic} primary sources data official statements",
            f"{topic} background timeline independent expert analysis",
        ]

    def _plan_agent(self):
        from agno.tools.newspaper4k import Newspaper4kTools
        from agno.tools.serpapi import SerpApiTools

        return build_agent(
            name="Editorial Research Planner",
            instructions=[
                "Expand the supplied story angle into three distinct, precise web search queries.",
                "Prioritize primary documents, reputable reporting, relevant data, and attributed expert sources.",
                "Search across perspectives when a topic is contested; include context and chronology.",
                "Do not make factual claims or execute searches; return only a structured SearchPlan.",
            ],
            settings=self.settings,
            tools=[
                SerpApiTools(api_key=self.settings.serpapi_api_key),
                Newspaper4kTools(),
            ],
            output_schema=SearchPlan,
            structured_outputs=True,
        )

    def _queries(
        self,
        topic: str,
        category: EditorialCategory,
        issues: list[str],
    ) -> list[str]:
        try:
            response = with_rate_limit_retry(
                lambda: self._plan_agent().run(
                    f"Category: {category.value}\nTopic or story angle: {topic}",
                    output_schema=SearchPlan,
                    stream=False,
                ),
                self.settings,
            )
            plan = parse_structured_response(response, SearchPlan)
            queries = [query.strip() for query in plan.queries if query.strip()][:3]
            return queries or self.fallback_queries(topic, category)
        except Exception as error:
            issues.append(
                f"Gemini query expansion unavailable ({type(error).__name__}); using general research queries."
            )
            return self.fallback_queries(topic, category)

    def _search(self, query: str) -> list[dict]:
        params = {
            "engine": "google",
            "q": query,
            "api_key": self.settings.serpapi_api_key,
            "num": self.settings.max_search_results,
        }
        response = with_rate_limit_retry(
            lambda: self.search_factory(params).get_dict(),
            self.settings,
        )
        if response.get("error"):
            raise RuntimeError(f"SerpAPI returned an error: {response['error']}")
        return response.get("organic_results", [])

    def research(
        self,
        topic: str,
        category: EditorialCategory,
    ) -> ResearchBundle:
        if not self.settings.serpapi_api_key:
            raise RuntimeError("Set SERPAPI_API_KEY to search for source material.")

        issues: list[str] = []
        queries = self._queries(topic, category, issues)
        results: list[SearchResult] = []
        seen_urls: set[str] = set()

        for query in queries:
            try:
                organic_results = self._search(query)
            except Exception as error:
                issues.append(f"Search failed for one query ({type(error).__name__}).")
                continue
            for item in organic_results:
                url = item.get("link")
                title = (item.get("title") or "").strip()
                if not url or not title or url in seen_urls:
                    continue
                if urlparse(url).scheme not in {"http", "https"}:
                    continue
                seen_urls.add(url)
                try:
                    results.append(
                        SearchResult(
                            title=title,
                            url=url,
                            snippet=item.get("snippet", ""),
                            query=query,
                            rank=len(results) + 1,
                        )
                    )
                except ValueError:
                    issues.append("Skipped a search result with an invalid URL.")
                if len(results) >= self.settings.max_search_results:
                    break
            if len(results) >= self.settings.max_search_results:
                break

        if not results:
            issues.append("SerpAPI returned no usable organic search results.")
        sources = [
            self.scraper(
                str(result.url),
                timeout_seconds=self.settings.request_timeout_seconds,
            )
            for result in results
        ]
        for source in sources:
            if source.status != SourceStatus.SCRAPED:
                issues.append(
                    f"Source unavailable ({source.status.value}): {source.error or source.url}"
                )

        return ResearchBundle(
            topic=topic,
            category=category,
            queries=queries,
            search_results=results,
            sources=sources,
            issues=issues,
        )
