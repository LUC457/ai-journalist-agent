import pytest
from pydantic import ValidationError

from src.schemas import (
    ArticleClaim,
    ArticleDraft,
    DraftSection,
    EditorialCategory,
    EditorialFormat,
    EditorialTone,
)


def make_draft() -> ArticleDraft:
    return ArticleDraft(
        format=EditorialFormat.ANALYTICAL_EXPLAINER,
        category=EditorialCategory.TECHNOLOGY_AI,
        tone=EditorialTone.ACCESSIBLE_EXPLAINER,
        target_word_count=600,
        headline="The changing semiconductor supply chain",
        summary="A concise overview of global manufacturing and policy changes.",
        sections=[
            DraftSection(
                heading="Recent shifts",
                content="Companies are reviewing suppliers and manufacturing plans.",
            )
        ],
    )


def test_draft_word_count_and_markdown_rendering():
    draft = make_draft()

    assert draft.word_count == 21
    assert draft.full_text.startswith("# The changing semiconductor supply chain")
    assert "## Recent shifts" in draft.full_text


def test_claim_citations_are_typed_urls():
    claim = ArticleClaim(
        claim="The report estimates a 12% change.",
        source_urls=["https://research.example/report"],
    )

    assert str(claim.source_urls[0]).startswith("https://research.example")


@pytest.mark.parametrize("word_count", [299, 1201])
def test_target_word_count_is_bounded(word_count):
    payload = make_draft().model_dump()
    payload["target_word_count"] = word_count
    with pytest.raises(ValidationError):
        ArticleDraft.model_validate(payload)
