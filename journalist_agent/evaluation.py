"""Score a finished story. Counts come from code; the opinion comes from a second model call."""

import math
from pathlib import Path

from journalist_agent.agents.writer import UNTRUSTED, source_payload
from journalist_agent.errors import AgentError
from journalist_agent.llm import LanguageModel
from journalist_agent.schemas import (
    ArticleDraft,
    EvaluationReport,
    JudgeScores,
    QualityScores,
    ResearchBundle,
    StoryBrief,
)


def _clamp(score: float) -> float:
    return round(max(1.0, min(5.0, score)), 1)


def _share(part: int, whole: int) -> float:
    return part / whole if whole else 0.0


def _fraction_score(fraction: float) -> float:
    return float(max(1, min(5, math.floor(1 + 4 * fraction + 0.5))))


def structure_checks(draft: ArticleDraft, target: int) -> dict[str, bool | int | float]:
    return {
        "headline_length": 3 <= len(draft.headline.split()) <= 16,
        "summary_present": len(draft.summary.split()) >= 8,
        "has_sections": len(draft.sections) >= 2,
        "length_on_target": 0.8 * target <= draft.word_count <= 1.2 * target,
        "word_count": draft.word_count,
        "target_word_count": target,
    }


def _judge(model: LanguageModel, brief: StoryBrief, draft: ArticleDraft, research: ResearchBundle) -> JudgeScores:
    return model.generate(
        task="score",
        instructions=[
            "You are a strict standards editor who did not work on this article.",
            UNTRUSTED,
            "`factual_grounding`: 1 to 5. 5 means every fact is in the sources with the same meaning "
            "and certainty. 3 means minor overstatement. 1 means important facts are not in the sources.",
            f"`readability_structure`: 1 to 5, judged as a {brief.format.value.lower()}.",
            "Give each rationale in one or two plain sentences that name the weakest passage.",
        ],
        payload={
            "article": {"headline": draft.headline, "summary": draft.summary, "body": draft.body_markdown},
            "sources": source_payload(research),
        },
        schema=JudgeScores,
    )


def evaluate(
    brief: StoryBrief,
    draft: ArticleDraft,
    research: ResearchBundle,
    *,
    run_id: str,
    latency_ms: float = 0,
    model: LanguageModel | None = None,
) -> EvaluationReport:
    total = len(draft.claims)
    supported = sum(claim.supported for claim in draft.claims)
    ids = {source.id for source in research.readable}
    cited = sum(any(item.source_id in ids for item in claim.evidence) for claim in draft.claims)
    checks = structure_checks(draft, brief.target_word_count)
    passed = sum(value is True for value in checks.values())

    grounding = _fraction_score(_share(supported, total))
    readability = _fraction_score(passed / 4)
    rationales: dict[str, str] = {}
    judge_error = None
    judge_used = False
    if model:
        try:
            verdict = _judge(model, brief, draft, research)
        except AgentError as error:
            judge_error = error.message
        else:
            judge_used = True
            grounding = _clamp(verdict.factual_grounding)
            readability = _clamp(verdict.readability_structure)
            rationales = {
                "factual_grounding": verdict.factual_rationale.strip(),
                "readability_structure": verdict.readability_rationale.strip(),
            }

    coverage = _share(cited, total)
    return EvaluationReport(
        run_id=run_id,
        format=brief.format,
        category=brief.category,
        scores=QualityScores(
            factual_grounding=grounding,
            citation_coverage=_fraction_score(coverage),
            readability_structure=readability,
        ),
        citation_coverage_percent=round(100 * coverage, 1),
        claims_total=total,
        claims_supported=supported,
        word_count=draft.word_count,
        latency_ms=max(0.0, latency_ms),
        judge_used=judge_used,
        judge_error=judge_error,
        rationales=rationales,
        deterministic_checks=checks,
    )


def load_legacy_runs(path: Path) -> list[EvaluationReport]:
    """Read the runs.jsonl log written by version 1, skipping damaged lines."""
    if not path.exists():
        return []
    reports = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            reports.append(EvaluationReport.model_validate_json(line))
        except ValueError:
            continue
    return reports
