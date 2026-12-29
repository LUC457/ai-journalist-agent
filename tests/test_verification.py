from datetime import UTC, datetime

import pytest

from journalist_agent.schemas import (
    ArticleClaim,
    ArticleDraft,
    DraftSection,
    EditorialCategory,
    Evidence,
    ResearchBundle,
    SourceDocument,
    SourceStatus,
)
from journalist_agent.textmatch import (
    contains,
    figures,
    find_span,
    missing_figures,
    quotations,
    sentences,
)
from journalist_agent.verification import verify

SOURCE = (
    "The river rose 1.2 million litres. Mayor Ana Ruiz said: “We will rebuild every bridge in this "
    "valley.” Three crews worked overnight. Repairs cost $4,500 in 2025."
)


def research(text=SOURCE):
    return ResearchBundle(
        topic="t", category=EditorialCategory.GENERAL_NEWS,
        sources=[SourceDocument(id="S1", url="https://a.example/1", text=text, status=SourceStatus.SCRAPED)],
    )


def check(sentence, *, claim=None, quote="Repairs cost $4,500 in 2025", editor=True):
    claims = []
    if claim is not None:
        claims = [ArticleClaim(id="c1", claim=claim, excerpt=sentence, editor_supported=editor,
                               evidence=[Evidence(source_id="S1", quote=quote)])]
    draft = ArticleDraft(headline="h", sections=[DraftSection(content=sentence)], claims=claims)
    return verify(draft, research()).claims


def test_claim_with_matching_passage_and_figures_is_supported():
    claim = check("Repairs cost $4,500 [S1].", claim="Repairs cost $4,500")[0]
    assert claim.supported and claim.evidence[0].found


def test_invented_supporting_passage_is_caught_even_when_the_model_says_supported():
    claim = check("Repairs were quick [S1].", claim="Repairs were quick", quote="repairs were very quick")[0]
    assert not claim.supported
    assert "passage was not found" in claim.reasons[0]


def test_wrong_figure_is_caught():
    claim = check("Repairs cost $5,400 [S1].", claim="Repairs cost $5,400")[0]
    assert not claim.supported and "5,400" in claim.reasons[0]


def test_figure_left_out_of_the_paraphrase_is_still_checked():
    claim = check("Repairs cost $9,999 [S1].", claim="Repairs cost money")[0]
    assert not claim.supported and "9,999" in claim.reasons[0]


def test_misquote_is_caught_and_the_real_words_are_shown():
    text = "“We will rebuild each bridge in this valley,” said Ana Ruiz [S1]."
    claim = check(text, claim="Ruiz promised to rebuild")[0]
    assert "The source has “We will rebuild every bridge in this valley”" in claim.reasons[0]


def test_editor_rejection_always_wins():
    assert not check("Repairs cost $4,500 [S1].", claim="Repairs cost $4,500", editor=False)[0].supported


def test_figure_nobody_listed_is_raised_by_code():
    found = check("Some 800 homes flooded.")
    assert [c.origin for c in found] == ["check"]
    assert "cites no source" in found[0].reasons[0]


def test_figure_in_the_uncovered_half_of_a_sentence_is_raised():
    draft = ArticleDraft(
        headline="h", sections=[DraftSection(content="Repairs cost $4,500, and 800 homes flooded [S1].")],
        claims=[ArticleClaim(id="c1", claim="Repairs cost $4,500", excerpt="Repairs cost $4,500",
                             editor_supported=True,
                             evidence=[Evidence(source_id="S1", quote="Repairs cost $4,500")])],
    )
    claims = verify(draft, research()).claims
    assert claims[0].supported
    assert any(c.origin == "check" and "800" in c.reasons[0] for c in claims)


def test_editing_a_checked_sentence_withdraws_its_check():
    draft = ArticleDraft(
        headline="h", sections=[DraftSection(content="Repairs cost $4,500 [S1].")],
        claims=[ArticleClaim(id="c1", claim="Repairs cost $4,500", excerpt="Repairs cost $4,500 [S1].",
                             editor_supported=True, reviewed=True,
                             evidence=[Evidence(source_id="S1", quote="Repairs cost $4,500")])],
    )
    draft.sections[0].content = "Repairs cost a great deal [S1]."
    edited = verify(draft, research(), after_edit=True)
    assert edited.claims[0].state == "changed"
    draft.sections[0].content = "Repairs cost $4,500 [S1]."
    assert verify(draft, research(), after_edit=True).claims[0].state != "changed"


@pytest.mark.parametrize(("quote", "expected"), [
    ("We will rebuild every bridge", True),
    ('"WE WILL rebuild every   bridge"', True),
    ("The river rose ... Three crews worked", True),
    ("Three crews worked ... The river rose", False),
    ("We will rebuild every road", False),
    ("", False),
])
def test_contains(quote, expected):
    assert contains(SOURCE, quote) is expected


def test_figures_compare_by_value():
    assert missing_figures("1,200,000 litres and 3 crews in 2025", [SOURCE]) == []
    assert missing_figures("1.3 million litres", [SOURCE]) == ["1.3 million"]
    assert figures("Source [S12] says 5") == {"5": 5.0}


def test_find_span_ignores_citations_and_covers_the_full_stop():
    text = "First. Costs “rose” [S1, S2] fast [S1]. Last."
    start, end = find_span(text, 'costs "rose" fast')
    assert text[start:end] == "Costs “rose” [S1, S2] fast [S1]."


def test_sentences_survive_abbreviations_and_citations():
    assert sentences("Dr. A. Cole of the U.S. agency agreed [S1]. It cost 1.5 million. Why? No reason.") == [
        "Dr. A. Cole of the U.S. agency agreed [S1].", "It cost 1.5 million.", "Why?", "No reason.",
    ]


def test_short_quoted_terms_are_not_treated_as_quotations():
    assert quotations("The “green belt” plan") == []


def test_publication_date_counts_as_part_of_the_source():
    bundle = research()
    bundle.sources[0].published_at = datetime(2024, 7, 9, tzinfo=UTC)
    draft = ArticleDraft(headline="h", sections=[DraftSection(content="As of July 2024, work went on [S1].")])
    assert verify(draft, bundle).claims == []
    assert verify(draft, research()).claims != []
