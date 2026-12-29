"""Checks done in code, not by a model.

A model can say "verified" about something it made up. These checks cannot: a statement counts as
supported only when the quoted evidence and every figure are found in the text of the cited source.
They need no API key, so they also run again each time a person edits the article.
"""

import re

from journalist_agent.schemas import CITATION, ArticleClaim, ArticleDraft, ResearchBundle, SourceDocument
from journalist_agent.textmatch import (
    closest_quotation,
    contains,
    figures,
    find_span,
    missing_figures,
    quotations,
    sentences,
)


def cited_ids(text: str) -> list[str]:
    ids = [part.strip() for group in CITATION.findall(text) for part in re.split(r"[,;]", group)]
    return list(dict.fromkeys(ids))


def _searchable(source: SourceDocument) -> str:
    """The article text plus its headline and date, which a story may fairly refer to."""
    date = f"{source.published_at:%d %B %Y}" if source.published_at else ""
    return f"{source.text}\n{source.title}\n{date}"


def _list(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _quotation_problems(text: str, sources: list[str], where: str) -> list[str]:
    problems = []
    for quote in quotations(text):
        if any(contains(source, quote) for source in sources):
            continue
        real = closest_quotation(quote, sources)
        problems.append(
            f"These are not the exact words. The source has “{real.rstrip(' ,.')}”."
            if real
            else f"The quotation “{quote.rstrip(' ,.')}” was not found in {where}."
        )
    return problems


def _check_claim(claim: ArticleClaim, texts: dict[str, str]) -> None:
    claim.evidence = [item for item in claim.evidence if item.source_id in texts]
    for item in claim.evidence:
        item.found = bool(item.quote) and contains(texts[item.source_id], item.quote)

    ids = list(dict.fromkeys([e.source_id for e in claim.evidence] + cited_ids(claim.excerpt)))
    cited = [texts[item] for item in ids if item in texts]
    reasons: list[str] = []
    if not cited:
        reasons.append("No source is cited.")
    else:
        # When the editor already said what is wrong, that is the more useful reason.
        if claim.editor_supported and not any(item.found for item in claim.evidence):
            reasons.append("The supporting passage was not found in the cited source.")
        # Check the published sentence too: the model's own paraphrase may leave a figure out.
        missing = missing_figures(f"{claim.excerpt} {claim.claim}", cited)
        if missing:
            verb = "does" if len(missing) == 1 else "do"
            reasons.append(f"{_list(missing)} {verb} not appear in the cited source.")
        reasons += _quotation_problems(claim.excerpt or claim.claim, cited, "the cited source")
    if not claim.editor_supported:
        reasons.insert(0, claim.note or "The editor could not confirm this.")
    claim.reasons = reasons
    claim.supported = not reasons


def _unlisted_problems(draft: ArticleDraft, texts: dict[str, str]) -> list[ArticleClaim]:
    """Quotations and figures in the article that no listed claim covers."""
    problems: list[ArticleClaim] = []
    covered = [claim.excerpt for claim in draft.claims if claim.excerpt]
    passages = [draft.summary] + [
        paragraph for section in draft.sections for paragraph in section.content.split("\n\n")
    ]
    for passage in passages:
        for sentence in sentences(passage):
            overlap = " ".join(c for c in covered if find_span(sentence, c) or find_span(c, sentence))
            if (
                overlap
                and not missing_figures(sentence, [overlap])
                and all(contains(overlap, quote) for quote in quotations(sentence))
            ):
                continue
            ids = [item for item in cited_ids(sentence) if item in texts]
            cited = [texts[item] for item in ids]
            reasons = _quotation_problems(sentence, list(texts.values()), "any source")
            if figures(sentence):
                if not cited:
                    reasons.append("This sentence contains a figure but cites no source.")
                else:
                    missing = missing_figures(sentence, cited)
                    if missing:
                        verb = "does" if len(missing) == 1 else "do"
                        reasons.append(f"{_list(missing)} {verb} not appear in the cited source.")
            if reasons:
                problems.append(
                    ArticleClaim(
                        claim=CITATION.sub("", sentence).strip(), excerpt=sentence,
                        reasons=reasons, origin="check",
                    )
                )
    return problems


def verify(draft: ArticleDraft, research: ResearchBundle, *, after_edit: bool = False) -> ArticleDraft:
    """Return a copy of the draft with every claim checked against the source text."""
    result = draft.model_copy(deep=True)
    texts = {source.id: _searchable(source) for source in research.readable}
    article = "\n\n".join([result.summary, *(section.content for section in result.sections)])

    # Findings raised by an earlier pass are worked out again. A person's sign-off is kept.
    signed_off = {c.claim for c in result.claims if c.origin == "check" and c.reviewed}
    result.claims = [claim for claim in result.claims if claim.origin == "agent"]

    for claim in result.claims:
        present = bool(claim.excerpt) and find_span(article, claim.excerpt) is not None
        if after_edit:
            if not present and claim.excerpt:
                claim.changed, claim.reviewed = True, False
            elif present:
                claim.changed = False
        elif not present:
            located = next(
                (s for part in article.split("\n\n") for s in sentences(part)
                 if find_span(s, claim.claim)), "",
            )
            claim.excerpt = located
        _check_claim(claim, texts)

    for index, problem in enumerate(_unlisted_problems(result, texts), start=1):
        problem.id = f"x{index}"
        problem.reviewed = problem.claim in signed_off
        result.claims.append(problem)
    return result
