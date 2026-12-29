"""Run one story from brief to scored article."""

from collections.abc import Callable
from dataclasses import dataclass
from time import perf_counter

from journalist_agent.agents.editor import Editor
from journalist_agent.agents.researcher import Researcher, Scraper
from journalist_agent.agents.scraper import scrape_url
from journalist_agent.agents.writer import Writer
from journalist_agent.config import Settings
from journalist_agent.errors import AgentError, RunCancelled
from journalist_agent.evaluation import evaluate
from journalist_agent.llm import GeminiModel, LanguageModel
from journalist_agent.schemas import (
    ArticleDraft,
    EvaluationReport,
    ResearchBundle,
    Stage,
    StoryBrief,
)
from journalist_agent.search import SearchEngine, SerpApiSearch
from journalist_agent.verification import verify


@dataclass
class Services:
    """Everything outside the app. Demo mode and the tests supply their own."""

    model: LanguageModel
    search: SearchEngine | None
    scraper: Scraper


@dataclass
class StoryResult:
    research: ResearchBundle
    draft: ArticleDraft
    evaluation: EvaluationReport


def live_services(brief: StoryBrief, settings: Settings) -> Services:
    model = GeminiModel(settings)
    if not settings.serpapi_api_key and brief.source_urls:
        return Services(model, None, scrape_url)
    return Services(model, SerpApiSearch(settings), scrape_url)


def run_story(
    brief: StoryBrief,
    settings: Settings,
    services: Services,
    *,
    run_id: str,
    emit: Callable[[Stage, str], None],
    cancelled: Callable[[], bool] = lambda: False,
    save_research: Callable[[ResearchBundle], None] = lambda research: None,
) -> StoryResult:
    started = perf_counter()

    def step(stage: Stage, message: str) -> None:
        if cancelled():
            raise RunCancelled
        emit(stage, message)

    research = Researcher(settings, services.model, services.search, services.scraper).research(
        brief, step
    )
    save_research(research)
    if not research.readable:
        reason = (
            "The search found no pages for this topic."
            if not research.sources
            else "None of the pages found could be read. They were behind paywalls or blocked."
        )
        raise AgentError(
            "no_sources", reason,
            "Try broader wording, or paste links to articles you already have into the brief.",
        )

    step(Stage.WRITE, f"Writing from {len(research.readable)} sources")
    draft = Writer(services.model).draft(brief, research)
    if not draft.sections:
        raise AgentError(
            "bad_output", "Gemini returned an empty article.",
            "Run the story again, or choose a stronger model in Settings.",
        )

    step(Stage.CHECK, f"Checking {len(draft.claims)} statements against the sources")
    try:
        draft = Editor(services.model).review(draft, research)
    except AgentError as error:
        # The article exists, so keep it. Nothing in it is marked as supported.
        research.issues.append(f"The fact-check did not finish: {error.message}")
    draft = verify(draft, research)
    supported = sum(claim.supported for claim in draft.claims)
    step(Stage.CHECK, f"{supported} of {len(draft.claims)} statements are backed by a source")

    step(Stage.SCORE, "Scoring the article")
    evaluation = evaluate(
        brief, draft, research, run_id=run_id,
        latency_ms=(perf_counter() - started) * 1000, model=services.model,
    )
    evaluation.latency_ms = (perf_counter() - started) * 1000
    emit(Stage.SCORE, "Done")
    return StoryResult(research, draft, evaluation)
