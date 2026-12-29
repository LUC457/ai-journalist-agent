"""Data shared by the agents, the database and the web interface."""

import re
from datetime import UTC, datetime
from enum import StrEnum
from typing import Literal

from pydantic import AnyHttpUrl, BaseModel, Field, field_validator

CITATION = re.compile(r"\s*\[(S\d{1,2}(?:\s*[,;]\s*S\d{1,2})*)\]")


def utcnow() -> datetime:
    return datetime.now(UTC)


def count_words(text: str) -> int:
    return len(CITATION.sub("", text).split())


class EditorialCategory(StrEnum):
    GENERAL_NEWS = "General News"
    TECHNOLOGY_AI = "Technology & AI"
    BUSINESS_ECONOMY = "Business & Economy"
    SCIENCE_HEALTH = "Science & Health"
    POLICY_WORLD = "Policy & World Affairs"
    CULTURE = "Culture"


class EditorialFormat(StrEnum):
    BREAKING_NEWS = "Breaking News Brief"
    INVESTIGATIVE_FEATURE = "Investigative Feature"
    ANALYTICAL_EXPLAINER = "Analytical Explainer"
    EXECUTIVE_BRIEFING = "Executive Briefing"


class EditorialTone(StrEnum):
    NEUTRAL_WIRE = "Neutral Wire Style"
    ANALYTICAL = "Analytical"
    ACCESSIBLE_EXPLAINER = "Accessible Explainer"


class SourceStatus(StrEnum):
    SCRAPED = "scraped"
    PAYWALLED = "paywalled"
    BLOCKED = "blocked"
    FAILED = "failed"
    EMPTY = "empty"


class StoryBrief(BaseModel):
    """What the user asks for."""

    topic: str = Field(max_length=300)
    notes: str = Field(default="", max_length=1500)
    category: EditorialCategory = EditorialCategory.GENERAL_NEWS
    format: EditorialFormat = EditorialFormat.ANALYTICAL_EXPLAINER
    tone: EditorialTone = EditorialTone.NEUTRAL_WIRE
    target_word_count: int = Field(default=700, ge=300, le=1200)
    source_urls: list[AnyHttpUrl] = Field(default_factory=list, max_length=5)

    @field_validator("topic")
    @classmethod
    def topic_is_usable(cls, value: str) -> str:
        text = " ".join(value.split())
        if not text:
            raise ValueError("Enter a topic or question.")
        # Languages written without spaces count by letters instead of words.
        words = re.findall(r"[^\W\d_]{2,}", text)
        if len(words) < 2 and not (words and not text.isascii() and len(words[0]) >= 4):
            raise ValueError("Add a little more detail: at least two words.")
        return text

    @field_validator("notes")
    @classmethod
    def tidy_notes(cls, value: str) -> str:
        return value.strip()


class SearchResult(BaseModel):
    title: str
    url: AnyHttpUrl
    snippet: str = ""
    query: str
    rank: int = Field(ge=1)


class SourceDocument(BaseModel):
    id: str = ""  # "S1", "S2"... Only readable sources get one, so only they can be cited.
    url: AnyHttpUrl
    title: str = ""
    domain: str = ""
    text: str = ""
    authors: list[str] = Field(default_factory=list)
    published_at: datetime | None = None
    fetched_at: datetime = Field(default_factory=utcnow)
    status: SourceStatus
    error: str | None = None
    provided_by_user: bool = False


class ResearchBundle(BaseModel):
    topic: str
    category: EditorialCategory
    queries: list[str] = Field(default_factory=list)
    search_results: list[SearchResult] = Field(default_factory=list)
    sources: list[SourceDocument] = Field(default_factory=list)
    issues: list[str] = Field(default_factory=list)

    @property
    def readable(self) -> list[SourceDocument]:
        return [source for source in self.sources if source.status == SourceStatus.SCRAPED]


class Evidence(BaseModel):
    source_id: str
    quote: str = ""
    found: bool = False  # Set by code: the quote appears word for word in the source.


class ArticleClaim(BaseModel):
    id: str = ""
    claim: str
    excerpt: str = ""  # The passage in the article that makes the claim.
    evidence: list[Evidence] = Field(default_factory=list)
    supported: bool = False
    reasons: list[str] = Field(default_factory=list)  # Why it still needs checking.
    note: str = ""  # The editor's comment.
    editor_supported: bool = False
    origin: Literal["agent", "check"] = "agent"  # "check" means code raised it, not the model.
    reviewed: bool = False  # A person has confirmed it.
    changed: bool = False  # The passage was edited after the fact-check.

    @property
    def state(self) -> Literal["reviewed", "changed", "supported", "open"]:
        if self.reviewed:
            return "reviewed"
        if self.changed:
            return "changed"
        return "supported" if self.supported else "open"


class DraftSection(BaseModel):
    heading: str = ""
    content: str


class Correction(BaseModel):
    before: str
    after: str
    reason: str = ""


class ArticleDraft(BaseModel):
    headline: str
    summary: str = ""
    sections: list[DraftSection] = Field(default_factory=list)
    claims: list[ArticleClaim] = Field(default_factory=list)
    editorial_notes: list[str] = Field(default_factory=list)
    corrections: list[Correction] = Field(default_factory=list)
    fact_checked: bool = False  # False when the editor could not finish.

    @property
    def word_count(self) -> int:
        return count_words(" ".join([self.summary, *(section.content for section in self.sections)]))

    @property
    def body_markdown(self) -> str:
        parts: list[str] = []
        for section in self.sections:
            if section.heading:
                parts.append(f"## {section.heading}")
            if section.content:
                parts.append(section.content)
        return "\n\n".join(parts)

    @property
    def open_claims(self) -> list[ArticleClaim]:
        return [claim for claim in self.claims if claim.state in {"open", "changed"}]


class QualityScores(BaseModel):
    factual_grounding: float = Field(ge=1, le=5)
    citation_coverage: float = Field(ge=1, le=5)
    readability_structure: float = Field(ge=1, le=5)


class EvaluationReport(BaseModel):
    run_id: str
    evaluated_at: datetime = Field(default_factory=utcnow)
    format: EditorialFormat
    category: EditorialCategory | None = None
    scores: QualityScores
    citation_coverage_percent: float = Field(ge=0, le=100)
    claims_total: int = 0
    claims_supported: int = 0
    word_count: int = Field(ge=0)
    latency_ms: float = Field(ge=0)
    judge_used: bool = False
    judge_error: str | None = None
    rationales: dict[str, str] = Field(default_factory=dict)
    deterministic_checks: dict[str, bool | int | float] = Field(default_factory=dict)


class Stage(StrEnum):
    PLAN = "plan"
    SEARCH = "search"
    READ = "read"
    WRITE = "write"
    CHECK = "check"
    SCORE = "score"


class ProgressEvent(BaseModel):
    stage: Stage
    message: str
    at: datetime = Field(default_factory=utcnow)


class StoryError(BaseModel):
    kind: str
    message: str
    hint: str = ""


StoryStatus = Literal["running", "complete", "failed", "cancelled"]


class Story(BaseModel):
    id: str
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)
    mode: Literal["live", "demo"] = "live"
    status: StoryStatus = "running"
    brief: StoryBrief
    model_id: str = ""
    events: list[ProgressEvent] = Field(default_factory=list)
    research: ResearchBundle | None = None
    draft: ArticleDraft | None = None
    original_draft: ArticleDraft | None = None
    evaluation: EvaluationReport | None = None
    error: StoryError | None = None

    @property
    def title(self) -> str:
        return self.draft.headline if self.draft else self.brief.topic


# --- What the model is asked to return. Every field is required and unconstrained on purpose:
# --- limits are enforced afterwards in code, where a bad value can be repaired.


class PlannedQueries(BaseModel):
    queries: list[str]


class WrittenEvidence(BaseModel):
    source_id: str
    quote: str


class WrittenSection(BaseModel):
    heading: str
    paragraphs: list[str]


class WrittenClaim(BaseModel):
    claim: str
    excerpt: str
    evidence: list[WrittenEvidence]


class WrittenArticle(BaseModel):
    headline: str
    summary: str
    sections: list[WrittenSection]
    claims: list[WrittenClaim]
    editorial_notes: list[str]


class ClaimVerdict(BaseModel):
    claim_id: str
    supported: bool
    comment: str
    evidence: list[WrittenEvidence]


class EditorReview(BaseModel):
    verdicts: list[ClaimVerdict]
    corrections: list[Correction]
    missed_claims: list[WrittenClaim]


class JudgeScores(BaseModel):
    factual_grounding: float
    readability_structure: float
    factual_rationale: str
    readability_rationale: str
