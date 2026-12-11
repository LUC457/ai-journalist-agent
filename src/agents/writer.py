import json

from src.agents.common import build_agent, parse_structured_response
from src.config import Settings, with_rate_limit_retry
from src.schemas import (
    ArticleDraft,
    EditorialFormat,
    EditorialTone,
    ResearchBundle,
    SourceStatus,
)


class EditorialWriter:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def draft(
        self,
        research: ResearchBundle,
        editorial_format: EditorialFormat,
        target_word_count: int,
        tone: EditorialTone,
    ) -> ArticleDraft:
        sources = [
            {
                "url": str(source.url),
                "title": source.title,
                "text": source.text[:8000],
            }
            for source in research.sources
            if source.status == SourceStatus.SCRAPED
        ]
        if not sources:
            raise RuntimeError(
                "No readable sources are available; refusing to draft unsupported coverage."
            )

        agent = build_agent(
            name="Editorial Desk Writer",
            instructions=[
                "Write original, publication-ready journalism using only the supplied source material.",
                f"Category/beat: {research.category.value}.",
                f"Required editorial format: {editorial_format.value}.",
                f"Required tone: {tone.value}.",
                f"Target approximately {target_word_count} words; prioritize accuracy over padding.",
                "Return a structured article with a clear headline, concise summary, and organized sections.",
                "Represent every material factual claim, statistic, named entity, date, and quotation in the claims list.",
                "Attach exact source URLs from the supplied sources to supported claims.",
                "Include inline Markdown links beside factual statements, using only supplied source URLs.",
                "Set unsupported or conflicting claims to verified=false and explain what remains unverified.",
                "Do not use facts from memory, invent quotations, or turn allegations into established facts.",
                "Attribute claims to sources and preserve uncertainty where reporting is incomplete.",
            ],
            settings=self.settings,
            output_schema=ArticleDraft,
            structured_outputs=True,
            markdown=False,
        )
        request = {
            "topic_or_story_angle": research.topic,
            "category": research.category.value,
            "format": editorial_format.value,
            "tone": tone.value,
            "target_word_count": target_word_count,
            "usable_sources": sources,
        }
        response = with_rate_limit_retry(
            lambda: agent.run(
                json.dumps(request, ensure_ascii=False),
                output_schema=ArticleDraft,
                stream=False,
            ),
            self.settings,
        )
        draft = parse_structured_response(response, ArticleDraft)
        return draft.model_copy(
            update={
                "format": editorial_format,
                "category": research.category,
                "tone": tone,
                "target_word_count": target_word_count,
            }
        )
