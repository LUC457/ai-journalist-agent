from datetime import datetime, timezone
from enum import StrEnum
from typing import Annotated

from pydantic import AnyHttpUrl, BaseModel, Field

Score = Annotated[float, Field(ge=1, le=5)]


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
    FAILED = "failed"
    EMPTY = "empty"


class SearchPlan(BaseModel):
    queries: list[str] = Field(min_length=1, max_length=6)


class SearchResult(BaseModel):
    title: str
    url: AnyHttpUrl
    snippet: str = ""
    query: str
    rank: int = Field(ge=1)


class SourceDocument(BaseModel):
    url: AnyHttpUrl
    title: str = ""
    domain: str = ""
    text: str = ""
    authors: list[str] = Field(default_factory=list)
    published_at: datetime | None = None
    fetched_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    status: SourceStatus
    error: str | None = None


class ResearchBundle(BaseModel):
    topic: str
    category: EditorialCategory
    queries: list[str] = Field(default_factory=list)
    search_results: list[SearchResult] = Field(default_factory=list)
    sources: list[SourceDocument] = Field(default_factory=list)
    issues: list[str] = Field(default_factory=list)


class ArticleClaim(BaseModel):
    claim: str
    source_urls: list[AnyHttpUrl] = Field(default_factory=list)
    verified: bool = False
    verification_note: str = ""


class DraftSection(BaseModel):
    heading: str
    content: str


class ArticleDraft(BaseModel):
    format: EditorialFormat
    category: EditorialCategory
    tone: EditorialTone
    target_word_count: int = Field(ge=300, le=1200)
    headline: str
    summary: str
    sections: list[DraftSection] = Field(default_factory=list)
    claims: list[ArticleClaim] = Field(default_factory=list)
    editorial_notes: list[str] = Field(default_factory=list)

    @property
    def word_count(self) -> int:
        text = " ".join(
            [self.headline, self.summary]
            + [section.content for section in self.sections]
        )
        return len(text.split())

    @property
    def full_text(self) -> str:
        parts = [f"# {self.headline}", self.summary]
        for section in self.sections:
            parts.extend([f"## {section.heading}", section.content])
        return "\n\n".join(part for part in parts if part)


class JudgeScores(BaseModel):
    factual_grounding: Score
    readability_structure: Score
    factual_rationale: str
    readability_rationale: str


class QualityScores(BaseModel):
    factual_grounding: Score
    citation_coverage: Score
    readability_structure: Score


class EvaluationReport(BaseModel):
    run_id: str
    evaluated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    format: EditorialFormat
    scores: QualityScores
    citation_coverage_percent: float = Field(ge=0, le=100)
    word_count: int = Field(ge=0)
    latency_ms: float = Field(ge=0)
    judge_used: bool = False
    judge_error: str | None = None
    rationales: dict[str, str] = Field(default_factory=dict)
    deterministic_checks: dict[str, bool | int | float] = Field(default_factory=dict)
