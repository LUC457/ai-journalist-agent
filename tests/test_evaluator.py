from src.config import Settings
from src.evals.evaluator import Evaluator, citation_coverage_percent, load_evaluation_runs
from src.schemas import (
    ArticleClaim,
    ArticleDraft,
    DraftSection,
    EditorialCategory,
    EditorialFormat,
    EditorialTone,
    ResearchBundle,
    SourceDocument,
    SourceStatus,
)


def make_research() -> ResearchBundle:
    return ResearchBundle(
        topic="City air quality proposal",
        category=EditorialCategory.GENERAL_NEWS,
        sources=[
            SourceDocument(
                url="https://city.example/data",
                title="City air quality data",
                domain="city.example",
                text="The annual report records a 12% change.",
                status=SourceStatus.SCRAPED,
            )
        ],
    )


def make_draft() -> ArticleDraft:
    return ArticleDraft(
        format=EditorialFormat.ANALYTICAL_EXPLAINER,
        category=EditorialCategory.GENERAL_NEWS,
        tone=EditorialTone.ANALYTICAL,
        target_word_count=600,
        headline="What the city air data shows",
        summary="The report points to a measurable shift in local air quality.",
        sections=[
            DraftSection(
                heading=f"Section {index}",
                content="The report records a change and describes the measurement process.",
            )
            for index in range(3)
        ],
        claims=[
            ArticleClaim(
                claim="The report records a 12% change.",
                source_urls=["https://city.example/data"],
                verified=True,
            ),
            ArticleClaim(claim="The change is expected to continue next year."),
        ],
    )


def test_citation_coverage_uses_only_scraped_source_urls():
    assert citation_coverage_percent(make_draft(), make_research()) == 50.0


def test_evaluator_scores_and_persists_report(tmp_path):
    path = tmp_path / "runs.jsonl"
    report = Evaluator(Settings(_env_file=None), log_path=path).evaluate(
        make_draft(),
        make_research(),
        latency_ms=125,
        run_id="test-run",
    )
    reports, issues = load_evaluation_runs(path)

    assert issues == []
    assert report.scores.citation_coverage == 3.0
    assert report.citation_coverage_percent == 50.0
    assert report.latency_ms >= 125
    assert [item.run_id for item in reports] == ["test-run"]
