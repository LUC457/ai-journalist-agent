import pytest

from journalist_agent import demo
from journalist_agent.agents.writer import clean_text
from journalist_agent.errors import AgentError, RunCancelled
from journalist_agent.evaluation import load_legacy_runs
from journalist_agent.pipeline import Services, run_story
from journalist_agent.schemas import SourceDocument, SourceStatus, Stage


class FailingAt(demo.DemoModel):
    def __init__(self, task, kind="unavailable"):
        super().__init__(0)
        self.task, self.kind = task, kind

    def generate(self, *, task, **rest):
        if task == self.task:
            raise AgentError(self.kind, "Gemini is not responding right now.")
        return super().generate(task=task, **rest)


def run(settings, model=None, scraper=demo.demo_scraper, **options):
    events = []
    services = Services(model or demo.DemoModel(0), demo.DemoSearch(0), scraper)
    result = run_story(demo.BRIEF, settings, services, run_id="r",
                       emit=lambda stage, message: events.append(stage), **options)
    return result, events


def test_complete_run_finds_the_two_planted_problems(settings):
    result, events = run(settings)
    assert list(dict.fromkeys(events)) == list(Stage)
    assert [c.id for c in result.draft.open_claims] == ["c7", "c10"]
    assert "will not wait" in result.draft.open_claims[0].reasons[0]
    assert len(result.research.readable) == 4 and len(result.research.sources) == 6


def test_editor_correction_reaches_the_article(settings):
    result, _ = run(settings)
    assert "34 percent" in result.draft.body_markdown and "38 percent" not in result.draft.body_markdown
    assert result.draft.corrections[0].reason
    assert next(c for c in result.draft.claims if c.id == "c8").supported


def test_scores_count_what_code_confirmed(settings):
    evaluation = run(settings)[0].evaluation
    assert (evaluation.claims_supported, evaluation.claims_total) == (11, 13)
    assert evaluation.judge_used and evaluation.scores.factual_grounding == 4.0


def test_failed_fact_check_keeps_the_draft_but_trusts_nothing(settings):
    result, _ = run(settings, FailingAt("check"))
    assert result.draft.sections and not result.draft.fact_checked
    assert not any(claim.supported for claim in result.draft.claims)
    assert any("fact-check did not finish" in issue for issue in result.research.issues)


def test_failed_judge_does_not_lose_the_article(settings):
    evaluation = run(settings, FailingAt("score"))[0].evaluation
    assert not evaluation.judge_used and evaluation.judge_error


def test_failed_writer_stops_the_run(settings):
    with pytest.raises(AgentError):
        run(settings, FailingAt("write"))


def test_bad_key_is_reported_at_the_first_step(settings):
    with pytest.raises(AgentError) as caught:
        run(settings, FailingAt("plan", "invalid_key"))
    assert caught.value.kind == "invalid_key"


def test_nothing_is_written_without_a_readable_source(settings):
    def blocked(url, **_):
        return SourceDocument(url=url, status=SourceStatus.BLOCKED, error="x")
    with pytest.raises(AgentError) as caught:
        run(settings, scraper=blocked)
    assert caught.value.kind == "no_sources"


def test_stopping(settings):
    answers = iter([False, False, False, True])
    with pytest.raises(RunCancelled):
        run(settings, cancelled=lambda: next(answers))


def test_model_cannot_introduce_links_or_unknown_sources():
    text = "Fact [S1, S9]. More [S7]. See [here](https://evil.example/x) or https://evil.example/y."
    cleaned = clean_text(text, {"S1"})
    assert cleaned.startswith("Fact [S1]. More.") and "evil" not in cleaned and "S9" not in cleaned


def test_version_1_log_can_still_be_read(tmp_path):
    line = (
        '{"run_id":"a","evaluated_at":"2026-01-01T00:00:00Z","format":"Executive Briefing","scores":'
        '{"factual_grounding":4,"citation_coverage":5,"readability_structure":3},'
        '"citation_coverage_percent":90,"word_count":500,"latency_ms":1000}'
    )
    path = tmp_path / "runs.jsonl"
    path.write_text(line + "\nnot json\n", encoding="utf-8")
    assert [r.run_id for r in load_legacy_runs(path)] == ["a"]
