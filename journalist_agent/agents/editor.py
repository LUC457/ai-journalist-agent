"""Fact-check the draft against the sources and correct what is wrong."""

from journalist_agent.agents.writer import UNTRUSTED, clean_text, source_payload, to_claim
from journalist_agent.llm import LanguageModel
from journalist_agent.schemas import (
    CITATION,
    ArticleDraft,
    Correction,
    EditorReview,
    Evidence,
    ResearchBundle,
)
from journalist_agent.textmatch import find_span


class Editor:
    def __init__(self, model: LanguageModel) -> None:
        self.model = model

    def review(self, draft: ArticleDraft, research: ResearchBundle) -> ArticleDraft:
        valid_ids = {source.id for source in research.readable}
        review = self.model.generate(
            task="check",
            instructions=[
                "You are the fact-checking editor. Compare the article with `sources`. Use no other "
                "knowledge.",
                UNTRUSTED,
                "Return one verdict for every claim id. `supported` is true only when a source states "
                "the claim, including its figures, dates, names and degree of certainty.",
                "For a supported claim, copy the passage that proves it, exactly, into evidence.",
                "For an unsupported claim, say in `comment` what is missing or different, in one plain "
                "sentence a reporter can act on.",
                "Use `corrections` for sentences the sources contradict or overstate. `before` is the "
                "sentence copied exactly from the article. `after` is the fixed sentence, keeping "
                "its citations. Change as little as possible. Do not restyle.",
                "Use `missed_claims` for factual statements in the article that `claims` left out.",
            ],
            payload={
                "article": {
                    "headline": draft.headline,
                    "summary": draft.summary,
                    "body": draft.body_markdown,
                },
                "claims": [
                    {"claim_id": c.id, "claim": c.claim, "excerpt": c.excerpt} for c in draft.claims
                ],
                "sources": source_payload(research),
            },
            schema=EditorReview,
        )
        result = draft.model_copy(deep=True)
        verdicts = {verdict.claim_id.strip(): verdict for verdict in review.verdicts}
        for claim in result.claims:
            verdict = verdicts.get(claim.id)
            if verdict is None:
                claim.note = "The editor did not return a verdict for this statement."
                continue
            claim.editor_supported = verdict.supported
            claim.note = verdict.comment.strip()
            evidence = [
                Evidence(source_id=item.source_id.strip(), quote=item.quote.strip())
                for item in verdict.evidence
                if item.source_id.strip() in valid_ids
            ]
            claim.evidence = evidence or claim.evidence

        next_id = len(result.claims) + 1
        for offset, missed in enumerate(review.missed_claims):
            result.claims.append(to_claim(missed, f"c{next_id + offset}", valid_ids))
            result.claims[-1].note = "Found by the editor. The writer had not listed it."
            result.claims[-1].editor_supported = bool(result.claims[-1].evidence)

        for correction in review.corrections:
            after = clean_text(correction.after, valid_ids)
            if after and _replace(result, correction, after):
                result.corrections.append(
                    Correction(before=correction.before, after=after, reason=correction.reason)
                )
        result.fact_checked = True
        return result


def _replace(draft: ArticleDraft, correction: Correction, after: str) -> bool:
    """Swap one passage, and move the claims that pointed at it."""
    before = correction.before

    def swap(text: str) -> str | None:
        span = find_span(text, before)
        return text[: span[0]] + after + text[span[1] :] if span else None

    changed = False
    summary = swap(draft.summary)
    if summary is not None:
        draft.summary, changed = summary, True
    for section in draft.sections:
        content = swap(section.content)
        if content is not None:
            section.content, changed = content, True
    if not changed:
        return False
    for claim in draft.claims:
        if claim.excerpt and (find_span(before, claim.excerpt) or find_span(claim.excerpt, before)):
            # The verdict was about the old wording. The new wording stands on the evidence the
            # editor supplied, which verification.py then confirms against the source text.
            claim.excerpt = after
            claim.claim = CITATION.sub("", after).strip()
            claim.editor_supported = bool(claim.evidence)
            claim.note = f"Corrected by the editor. {correction.reason}".strip()
    return True
