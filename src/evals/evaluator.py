import json
import math
import threading
import time
from pathlib import Path
from uuid import uuid4

from src.agents.common import build_agent, parse_structured_response
from src.config import Settings, with_rate_limit_retry
from src.schemas import (
    ArticleDraft,
    EvaluationReport,
    JudgeScores,
    QualityScores,
    ResearchBundle,
    SourceStatus,
)

DEFAULT_LOG_PATH = Path(__file__).resolve().parents[2] / "eval_results" / "runs.jsonl"
_write_lock = threading.Lock()


def _fraction_score(fraction: float) -> float:
    return float(max(1, min(5, math.floor(1 + 4 * fraction + 0.5))))


def citation_coverage_percent(draft: ArticleDraft, research: ResearchBundle) -> float:
    if not draft.claims:
        return 0.0
    valid_urls = {
        str(source.url)
        for source in research.sources
        if source.status == SourceStatus.SCRAPED
    }
    cited_claims = sum(
        any(str(url) in valid_urls for url in claim.source_urls)
        for claim in draft.claims
    )
    return round(100 * cited_claims / len(draft.claims), 2)


def deterministic_grounding_score(draft: ArticleDraft) -> float:
    if not draft.claims:
        return 1.0
    verified = sum(claim.verified for claim in draft.claims)
    return _fraction_score(verified / len(draft.claims))


def deterministic_readability_score(draft: ArticleDraft) -> tuple[float, dict[str, bool | int]]:
    headline_words = len(draft.headline.split())
    lower_word_target = int(draft.target_word_count * 0.8)
    upper_word_target = int(draft.target_word_count * 1.2)
    checks: dict[str, bool | int] = {
        "headline_clear": bool(draft.headline.strip()) and 3 <= headline_words <= 16,
        "summary_present": len(draft.summary.split()) >= 8,
        "structure_present": len(draft.sections) >= 2,
        "word_count_compliant": lower_word_target <= draft.word_count <= upper_word_target,
        "word_count": draft.word_count,
        "target_word_count": draft.target_word_count,
    }
    passed = sum(
        bool(value)
        for key, value in checks.items()
        if key != "word_count"
    )
    return _fraction_score(passed / 4), checks


class Evaluator:
    def __init__(self, settings: Settings, log_path: Path = DEFAULT_LOG_PATH) -> None:
        self.settings = settings
        self.log_path = Path(log_path)

    def _llm_judge(
        self,
        draft: ArticleDraft,
        research: ResearchBundle,
    ) -> JudgeScores:
        sources = [
            {"url": str(source.url), "title": source.title, "text": source.text[:5000]}
            for source in research.sources
            if source.status == SourceStatus.SCRAPED
        ]
        agent = build_agent(
            name="Editorial Quality Judge",
            instructions=[
                "Evaluate the supplied article only against the supplied source excerpts.",
                "Score factual grounding from 1 to 5; reward specific claims supported by cited excerpts.",
                "Score readability and structure from 1 to 5 for the requested editorial format.",
                "Do not reward fluent unsupported claims. Explain each score briefly.",
                "Return a separate factual_rationale and readability_rationale.",
            ],
            settings=self.settings,
            output_schema=JudgeScores,
            structured_outputs=True,
        )
        response = with_rate_limit_retry(
            lambda: agent.run(
                json.dumps(
                    {
                        "draft": draft.model_dump(mode="json"),
                        "sources": sources,
                    },
                    ensure_ascii=False,
                ),
                output_schema=JudgeScores,
                stream=False,
            ),
            self.settings,
        )
        return parse_structured_response(response, JudgeScores)

    def evaluate(
        self,
        draft: ArticleDraft,
        research: ResearchBundle,
        *,
        latency_ms: float = 0,
        run_id: str | None = None,
    ) -> EvaluationReport:
        evaluation_started = time.perf_counter()
        citation_percent = citation_coverage_percent(draft, research)
        citation_score = _fraction_score(citation_percent / 100)
        fallback_grounding = deterministic_grounding_score(draft)
        fallback_readability, checks = deterministic_readability_score(draft)
        judge_error = None
        judge_used = False
        grounding_score = fallback_grounding
        readability_score = fallback_readability
        rationales = {
            "factual_grounding": "Deterministic share of claims marked verified by the editor.",
            "citation_coverage": "Share of claims citing at least one successfully scraped source URL.",
            "readability_structure": "Deterministic headline, summary, format structure, and length checks.",
        }

        if self.settings.google_api_key:
            try:
                judge = self._llm_judge(draft, research)
                grounding_score = judge.factual_grounding
                readability_score = judge.readability_structure
                rationales["factual_grounding"] = judge.factual_rationale
                rationales["readability_structure"] = judge.readability_rationale
                judge_used = True
            except Exception as error:
                judge_error = type(error).__name__
                rationales["llm_judge"] = (
                    "LLM judge unavailable; deterministic scores were retained."
                )
        else:
            judge_error = "GOOGLE_API_KEY not configured"

        report = EvaluationReport(
            run_id=run_id or str(uuid4()),
            format=draft.format,
            scores=QualityScores(
                factual_grounding=grounding_score,
                citation_coverage=citation_score,
                readability_structure=readability_score,
            ),
            citation_coverage_percent=citation_percent,
            word_count=draft.word_count,
            latency_ms=max(0.0, latency_ms)
            + (time.perf_counter() - evaluation_started) * 1000,
            judge_used=judge_used,
            judge_error=judge_error,
            rationales=rationales,
            deterministic_checks=checks,
        )
        self.append_report(report)
        return report

    def append_report(self, report: EvaluationReport) -> None:
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with _write_lock, self.log_path.open("a", encoding="utf-8") as log_file:
            log_file.write(report.model_dump_json() + "\n")


def load_evaluation_runs(
    path: Path = DEFAULT_LOG_PATH,
) -> tuple[list[EvaluationReport], list[str]]:
    log_path = Path(path)
    if not log_path.exists():
        return [], []
    reports: list[EvaluationReport] = []
    issues: list[str] = []
    with log_path.open(encoding="utf-8") as log_file:
        for line_number, line in enumerate(log_file, start=1):
            if not line.strip():
                continue
            try:
                reports.append(EvaluationReport.model_validate_json(line))
            except ValueError:
                issues.append(f"Skipped malformed evaluation log line {line_number}.")
    return reports, issues
