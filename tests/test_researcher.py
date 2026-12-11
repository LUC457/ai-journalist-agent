from src.agents.researcher import EditorialResearcher
from src.config import Settings
from src.schemas import EditorialCategory


class EmptySearch:
    def __init__(self, params):
        self.params = params

    def get_dict(self):
        return {"organic_results": []}


def test_empty_search_results_are_reported_as_issues():
    researcher = EditorialResearcher(
        Settings(_env_file=None, serpapi_api_key="test-key"),
        search_factory=EmptySearch,
    )
    researcher._queries = lambda topic, category, issues: ["global supply chain reporting"]

    bundle = researcher.research(
        "Global supply chain shifts",
        EditorialCategory.BUSINESS_ECONOMY,
    )

    assert bundle.search_results == []
    assert bundle.sources == []
    assert any("no usable organic search results" in issue for issue in bundle.issues)


def test_fallback_queries_cover_multiple_research_angles():
    queries = EditorialResearcher.fallback_queries(
        "Global supply chain shifts",
        EditorialCategory.BUSINESS_ECONOMY,
    )

    assert len(queries) == 3
    assert any("primary sources" in query for query in queries)
    assert any("timeline" in query for query in queries)
