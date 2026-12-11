from dataclasses import dataclass
from time import perf_counter
from uuid import uuid4

from src.agents.editor import EditorialEditor
from src.agents.researcher import EditorialResearcher
from src.agents.writer import EditorialWriter
from src.config import Settings
from src.evals.evaluator import Evaluator
from src.schemas import (
    ArticleDraft,
    EditorialCategory,
    EditorialFormat,
    EditorialTone,
    EvaluationReport,
    ResearchBundle,
    SourceStatus,
)


class WorkflowError(RuntimeError):
    """A user-actionable failure in the research and writing workflow."""


@dataclass
class WorkflowResult:
    research: ResearchBundle
    draft: ArticleDraft
    evaluation: EvaluationReport


def run_workflow(
    *,
    topic: str,
    category: EditorialCategory,
    editorial_format: EditorialFormat,
    target_word_count: int,
    tone: EditorialTone,
    settings: Settings,
) -> WorkflowResult:
    if not settings.google_api_key:
        raise WorkflowError("Add a valid GOOGLE_API_KEY in the sidebar or .env file.")
    if not settings.serpapi_api_key:
        raise WorkflowError("Add a valid SERPAPI_API_KEY in the sidebar or .env file.")
    if not topic.strip():
        raise WorkflowError("Enter a topic or story angle to continue.")

    started = perf_counter()
    run_id = str(uuid4())
    research = EditorialResearcher(settings).research(topic.strip(), category)
    readable_sources = [
        source for source in research.sources if source.status == SourceStatus.SCRAPED
    ]
    if not readable_sources:
        detail = " ".join(research.issues[-3:])
        raise WorkflowError(
            "No readable source articles were found. Try another story angle or review search access. "
            + detail
        )

    draft = EditorialWriter(settings).draft(
        research,
        editorial_format,
        target_word_count,
        tone,
    )
    final_draft = EditorialEditor(settings).edit(draft, research)
    generation_latency_ms = (perf_counter() - started) * 1000
    evaluation = Evaluator(settings).evaluate(
        final_draft,
        research,
        latency_ms=generation_latency_ms,
        run_id=run_id,
    )
    return WorkflowResult(
        research=research,
        draft=final_draft,
        evaluation=evaluation,
    )
