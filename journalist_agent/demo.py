"""A complete run with invented material, for trying the product without API keys.

The town, people, publications and figures are fictional. The model's and search engine's answers
are written below. Everything else is the real pipeline: page selection, corrections, the evidence
checks, scoring and storage. Two mistakes are left in on purpose, so the checks have work to do.
"""

import time
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel

from journalist_agent.pipeline import Services
from journalist_agent.schemas import (
    ClaimVerdict,
    Correction,
    EditorialCategory,
    EditorialFormat,
    EditorialTone,
    EditorReview,
    JudgeScores,
    PlannedQueries,
    SourceDocument,
    SourceStatus,
    StoryBrief,
    WrittenArticle,
    WrittenClaim,
    WrittenEvidence,
    WrittenSection,
)

BRIEF = StoryBrief(
    topic="Why Port Ellery is replacing its diesel ferries, and who disagrees",
    notes="For local readers. Explain the cost and the objections fairly.",
    category=EditorialCategory.GENERAL_NEWS,
    format=EditorialFormat.ANALYTICAL_EXPLAINER,
    tone=EditorialTone.NEUTRAL_WIRE,
    target_word_count=300,
)

COUNCIL = "https://portellery-council.example/minutes/ferry-renewal"
POST = "https://harbourpost.example/news/ferry-vote-splits-council"
LAB = "https://coastalairlab.example/reports/harbour-front-2025"
UNION = "https://ellerymariners.example/statements/ferry-renewal"
PAYWALLED = "https://tradewindsdaily.example/battery-ferries"
GALLERY = "https://portelleryphotos.example/harbour-at-dawn"

PAGES: dict[str, dict[str, Any]] = {
    COUNCIL: {
        "title": "Council minutes: Harbour Ferry Renewal Programme",
        "day": 4,
        "text": "The council voted 9 to 4 on Tuesday 3 March 2026 to approve the Harbour Ferry Renewal "
        "Programme. The programme replaces all five diesel ferries with battery-electric vessels by the "
        "end of 2029. The approved budget is 62 million crowns, of which 40 million crowns is borrowed "
        "against future fare income. The first two vessels are due to enter service in autumn 2027.\n\n"
        "Councillor Ines Dahl, who chairs the transport committee, told the meeting: “We are replacing "
        "boats that should have retired ten years ago.” The committee noted that the oldest vessel, the "
        "Marguerite, was built in 1981 and was out of service for 97 days last year.",
    },
    POST: {
        "title": "Ferry vote splits council over debt",
        "day": 5,
        "text": "Four councillors opposed the ferry plan on Tuesday, arguing that borrowing 40 million "
        "crowns would leave little room for repairs to the sea wall. “The sea wall will not wait for the "
        "ferries,” said Councillor Tomas Reyes, who voted against.\n\nFerry ridership has fallen since "
        "2019, when the service carried 2.1 million passengers. Last year it carried 1.7 million. The "
        "council says more reliable boats will bring passengers back, but it has not published a forecast.",
    },
    LAB: {
        "title": "Harbour front air quality 2025",
        "day": 12,
        "month": 1,
        "text": "Ferries produced 34 percent of the nitrogen dioxide measured at the harbour front station "
        "in 2025. Road traffic produced 41 percent, and the remainder came from cargo handling and heating. "
        "The laboratory cautions that the station covers only the eastern quay and that results should not "
        "be applied to the whole town.",
    },
    UNION: {
        "title": "Our position on the ferry renewal",
        "day": 6,
        "text": "The Ellery Mariners' Union represents 118 ferry workers. The union supports the change to "
        "electric vessels provided that crews are retrained on full pay. “We have a promise, not yet a "
        "contract,” said union secretary Maud Okafor. Talks with the council are due to resume on 14 April.",
    },
}

QUERIES = {
    "Port Ellery ferry vote electric March 2026": [
        (POST, "Ferry vote splits council over debt"),
        (PAYWALLED, "Small ports bet on battery ferries"),
    ],
    "Port Ellery council Harbour Ferry Renewal Programme minutes": [
        (COUNCIL, "Council minutes: Harbour Ferry Renewal Programme"),
        (LAB, "Harbour front air quality 2025"),
    ],
    "Port Ellery ferry crews union sea wall objections": [
        (UNION, "Our position on the ferry renewal"),
        (GALLERY, "Port Ellery harbour at dawn: photo gallery"),
    ],
}


def _claim(claim: str, source: str, quote: str) -> WrittenClaim:
    return WrittenClaim(
        claim=claim, excerpt=claim, evidence=[WrittenEvidence(source_id=source, quote=quote)]
    )


ARTICLE = WrittenArticle(
    headline="Port Ellery will replace its diesel ferries, and borrow to do it",
    summary="The council has approved a 62 million crown plan to run every harbour ferry on batteries "
    "by the end of 2029 [S2]. Opponents say the debt will crowd out repairs to the sea wall [S1].",
    sections=[
        WrittenSection(
            heading="What the council approved",
            paragraphs=[
                "Councillors voted 9 to 4 on 3 March to approve the Harbour Ferry Renewal Programme [S2]. "
                "It replaces all five diesel ferries with battery-electric vessels, and the first two are "
                "due to enter service in autumn 2027 [S2].",
                "The committee's case rests largely on age. The oldest vessel, the Marguerite, was built "
                "in 1981 and spent 97 days out of service last year [S2]. “We are replacing boats that "
                "should have retired ten years ago,” said Councillor Ines Dahl, who chairs the transport "
                "committee [S2].",
            ],
        ),
        WrittenSection(
            heading="Why four councillors said no",
            paragraphs=[
                "Of the budget, 40 million crowns will be borrowed against future fare income [S2]. That "
                "worries opponents, because fewer people are travelling. The service carried 2.1 million "
                "passengers in 2019 and 1.7 million last year [S1].",
                "“The sea wall cannot wait for the ferries,” said Councillor Tomas Reyes, who voted "
                "against the plan [S1]. The council says more reliable boats will bring passengers back, "
                "but it has not published a forecast [S1].",
            ],
        ),
        WrittenSection(
            heading="What it could mean for the air",
            paragraphs=[
                "Ferries produced 38 percent of the nitrogen dioxide measured at the harbour front in "
                "2025, according to the Coastal Air Laboratory [S4]. Road traffic produced 41 percent "
                "[S4]. The laboratory cautions that its station covers only the eastern quay, so the "
                "figures do not describe the whole town [S4].",
                "Replacing the ferries will halve pollution along the waterfront [S4].",
            ],
        ),
        WrittenSection(
            heading="What happens next",
            paragraphs=[
                "The Ellery Mariners' Union, which represents 118 ferry workers, supports the change if "
                "crews are retrained on full pay [S3]. “We have a promise, not yet a contract,” said its "
                "secretary, Maud Okafor [S3]. Talks with the council are due to resume on 14 April [S3].",
                "Two questions remain open. The council has not said how fares would change if passenger "
                "numbers keep falling, and none of the documents reviewed sets out a timetable for the "
                "sea wall.",
            ],
        ),
    ],
    claims=[
        _claim("Councillors voted 9 to 4 on 3 March to approve the Harbour Ferry Renewal Programme",
               "S2", "The council voted 9 to 4 on Tuesday 3 March 2026 to approve the Harbour Ferry Renewal Programme"),
        _claim("It replaces all five diesel ferries with battery-electric vessels, and the first two are "
               "due to enter service in autumn 2027", "S2",
               "The first two vessels are due to enter service in autumn 2027"),
        _claim("The oldest vessel, the Marguerite, was built in 1981 and spent 97 days out of service last year",
               "S2", "the Marguerite, was built in 1981 and was out of service for 97 days last year"),
        _claim("“We are replacing boats that should have retired ten years ago,” said Councillor Ines Dahl, "
               "who chairs the transport committee", "S2",
               "Councillor Ines Dahl, who chairs the transport committee, told the meeting"),
        _claim("Of the budget, 40 million crowns will be borrowed against future fare income", "S2",
               "40 million crowns is borrowed against future fare income"),
        _claim("The service carried 2.1 million passengers in 2019 and 1.7 million last year", "S1",
               "2019, when the service carried 2.1 million passengers. Last year it carried 1.7 million"),
        _claim("“The sea wall cannot wait for the ferries,” said Councillor Tomas Reyes, who voted against the plan",
               "S1", "said Councillor Tomas Reyes, who voted against"),
        _claim("Ferries produced 38 percent of the nitrogen dioxide measured at the harbour front in 2025, "
               "according to the Coastal Air Laboratory", "S4",
               "of the nitrogen dioxide measured at the harbour front station in 2025"),
        _claim("Road traffic produced 41 percent", "S4", "Road traffic produced 41 percent"),
        _claim("Replacing the ferries will halve pollution along the waterfront", "S4", ""),
        _claim("The Ellery Mariners' Union, which represents 118 ferry workers, supports the change if crews "
               "are retrained on full pay", "S3", "provided that crews are retrained on full pay"),
        _claim("“We have a promise, not yet a contract,” said its secretary, Maud Okafor", "S3",
               "said union secretary Maud Okafor"),
        _claim("Talks with the council are due to resume on 14 April", "S3",
               "Talks with the council are due to resume on 14 April"),
    ],
    editorial_notes=[
        "The air quality figures come from one monitoring station and should not be applied to the whole town.",
        "No independent estimate of the programme's running costs was found.",
    ],
)

UNSUPPORTED = "c10"
WRONG_FIGURE = "c8"


def _review() -> EditorReview:
    verdicts = [
        ClaimVerdict(claim_id=f"c{n}", supported=True, comment="", evidence=claim.evidence)
        for n, claim in enumerate(ARTICLE.claims, start=1)
        if f"c{n}" not in {UNSUPPORTED, WRONG_FIGURE}
    ]
    verdicts += [
        ClaimVerdict(
            claim_id=WRONG_FIGURE, supported=False, comment="The report says 34 percent, not 38.",
            evidence=[WrittenEvidence(source_id="S4", quote="Ferries produced 34 percent of the nitrogen "
                                      "dioxide measured at the harbour front station in 2025")],
        ),
        ClaimVerdict(
            claim_id=UNSUPPORTED, supported=False, evidence=[],
            comment="The report measures current pollution. It makes no prediction about the new ferries.",
        ),
    ]
    wrong = ARTICLE.claims[7].excerpt
    return EditorReview(
        verdicts=verdicts,
        corrections=[
            Correction(before=wrong, after=wrong.replace("38", "34") + " [S4].",
                       reason="The report says 34 percent, not 38."),
        ],
        missed_claims=[],
    )


ANSWERS: dict[str, BaseModel] = {
    "plan": PlannedQueries(queries=list(QUERIES)),
    "write": ARTICLE,
    "check": _review(),
    "score": JudgeScores(
        factual_grounding=4.0,
        readability_structure=4.5,
        factual_rationale="Most statements match the sources closely. The prediction that pollution will "
        "halve has no basis in the air quality report.",
        readability_rationale="Clear order from decision to objections to effects. The final section covers "
        "two separate subjects.",
    ),
}


class DemoModel:
    def __init__(self, delay: float) -> None:
        self.delay = delay

    def generate(self, *, task: str, instructions, payload, schema):
        time.sleep(self.delay)
        return ANSWERS[task].model_copy(deep=True)


class DemoSearch:
    def __init__(self, delay: float) -> None:
        self.delay = delay

    def search(self, query: str) -> list[dict[str, Any]]:
        time.sleep(self.delay / 3)
        return [{"link": url, "title": title} for url, title in QUERIES[query]]


def demo_scraper(url: str, **_: Any) -> SourceDocument:
    domain = url.split("/")[2]
    page = PAGES.get(url)
    if page:
        return SourceDocument(
            url=url, domain=domain, title=page["title"], text=page["text"], status=SourceStatus.SCRAPED,
            published_at=datetime(2026, page.get("month", 3), page["day"], tzinfo=UTC),
        )
    if url == PAYWALLED:
        return SourceDocument(url=url, domain=domain, title="Small ports bet on battery ferries",
                              status=SourceStatus.PAYWALLED, error="Only a preview is free to read.")
    return SourceDocument(url=url, domain=domain, title="Port Ellery harbour at dawn: photo gallery",
                          status=SourceStatus.EMPTY, error="No article text was found on the page.")


def demo_services(delay: float = 1.5) -> Services:
    return Services(DemoModel(delay), DemoSearch(delay), demo_scraper)
