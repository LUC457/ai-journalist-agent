import json
import re

from src.agents.common import build_agent, parse_structured_response
from src.config import Settings, with_rate_limit_retry
from src.schemas import ArticleDraft, ResearchBundle, SourceStatus

MARKDOWN_LINK = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")


class EditorialEditor:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def edit(self, draft: ArticleDraft, research: ResearchBundle) -> ArticleDraft:
        usable_sources = [
            source for source in research.sources if source.status == SourceStatus.SCRAPED
        ]
        source_context = [
            {
                "url": str(source.url),
                "title": source.title,
                "text": source.text[:8000],
            }
            for source in usable_sources
        ]
        agent = build_agent(
            name="Editorial Fact Checker",
            instructions=[
                "Fact-check every material claim against the supplied source text; do not use outside knowledge.",
                "Preserve exact figures, dates, names, and quotations only when a source directly supports them.",
                "Every material factual claim must cite one or more supplied source URLs.",
                "Preserve inline Markdown citations in article sections and keep them limited to supplied source URLs.",
                "Mark a claim verified only when its wording is supported by cited source text.",
                "Mark unsupported or conflicting claims verified=false and explain the limitation.",
                "Do not manufacture citations, quotations, or certainty.",
                "Edit for clear, concise, original editorial style while preserving the requested format and tone.",
            ],
            settings=self.settings,
            output_schema=ArticleDraft,
            structured_outputs=True,
            markdown=False,
        )
        response = with_rate_limit_retry(
            lambda: agent.run(
                json.dumps(
                    {
                        "draft": draft.model_dump(mode="json"),
                        "sources": source_context,
                    },
                    ensure_ascii=False,
                ),
                output_schema=ArticleDraft,
                stream=False,
            ),
            self.settings,
        )
        reviewed = parse_structured_response(response, ArticleDraft)
        valid_urls = {str(source.url) for source in usable_sources}

        def allowlisted_markdown_links(text: str) -> str:
            return MARKDOWN_LINK.sub(
                lambda match: match.group(0) if match.group(2) in valid_urls else match.group(1),
                text,
            )

        reviewed_sections = [
            section.model_copy(
                update={"content": allowlisted_markdown_links(section.content)}
            )
            for section in reviewed.sections
        ]
        reviewed_claims = []
        for claim in reviewed.claims:
            citations = [url for url in claim.source_urls if str(url) in valid_urls]
            verified = claim.verified and bool(citations)
            reviewed_claims.append(
                claim.model_copy(
                    update={
                        "source_urls": citations,
                        "verified": verified,
                        "verification_note": (
                            claim.verification_note
                            if verified
                            else claim.verification_note
                            or "No verified citation from a readable source."
                        ),
                    }
                )
            )
        return reviewed.model_copy(
            update={
                "format": draft.format,
                "category": draft.category,
                "tone": draft.tone,
                "target_word_count": draft.target_word_count,
                "sections": reviewed_sections,
                "claims": reviewed_claims,
            }
        )
