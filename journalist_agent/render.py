"""Turn stored article text into safe HTML blocks.

The article comes from a model that has read untrusted web pages, and from people's edits. Nothing
in it is ever treated as HTML: text is split into styled runs, and every run is escaped.
"""

import re
from dataclasses import dataclass, field
from html import escape
from itertools import groupby

from journalist_agent.schemas import CITATION, ArticleClaim, ArticleDraft, DraftSection
from journalist_agent.textmatch import find_span
from journalist_agent.verification import cited_ids

_LINK = re.compile(r"\[([^\]\n]+)\]\((https?://[^\s)]+)\)")
_BOLD = re.compile(r"\*\*(?=\S)(.+?)(?<=\S)\*\*")
_ITALIC = re.compile(r"(?<!\*)\*(?=[^\s*])(.+?)(?<=[^\s*])\*(?!\*)")


@dataclass
class Run:
    text: str = ""
    bold: bool = False
    italic: bool = False
    href: str = ""
    cites: list[str] = field(default_factory=list)
    claim: str = ""


@dataclass
class Block:
    kind: str  # heading, paragraph, bullet, quote, summary
    text: str
    claims: list[ArticleClaim] = field(default_factory=list)
    html: str = ""


def inline_runs(text: str, claims: list[ArticleClaim] | None = None) -> list[Run]:
    """Split text into runs. Styles are worked out per character, so they always nest correctly."""
    size = len(text)
    hidden = [False] * size
    bold, italic = [False] * size, [False] * size
    href, claim_at = [""] * size, [""] * size
    cite_at: dict[int, list[str]] = {}

    for match in CITATION.finditer(text):
        for i in range(*match.span()):
            hidden[i] = True
        cite_at[match.start()] = cited_ids(match.group(0))
    for match in _LINK.finditer(text):
        for i in range(match.start(), match.end()):
            hidden[i] = not match.start(1) <= i < match.end(1)
        for i in range(*match.span(1)):
            href[i] = match.group(2)
    for pattern, flags in ((_BOLD, bold), (_ITALIC, italic)):
        for match in pattern.finditer(text):
            for i in range(*match.span()):
                if match.start(1) <= i < match.end(1):
                    flags[i] = True
                else:
                    hidden[i] = True
    for claim in claims or []:
        span = find_span(text, claim.excerpt)
        if not span:
            continue
        start, end = span
        while end > start and (hidden[end - 1] or text[end - 1] in ".!? "):
            end -= 1  # The line ends with the last word, before the source number and full stop.
        if not any(claim_at[start:end]):
            claim_at[start:end] = [claim.id] * (end - start)

    runs: list[Run] = []
    for i, char in enumerate(text):
        if i in cite_at:
            runs.append(Run(cites=cite_at[i], claim=claim_at[i]))
        if hidden[i]:
            continue
        style = (bold[i], italic[i], href[i], claim_at[i])
        last = runs[-1] if runs else None
        if last and not last.cites and (last.bold, last.italic, last.href, last.claim) == style:
            last.text += char
        else:
            runs.append(Run(char, *style[:3], claim=style[3]))
    return runs


def _run_html(run: Run) -> str:
    if run.cites:
        # Word joiners keep the number with the word before it and the full stop after it.
        return "\u2060" + "\u2060".join(
            f'<a class="cite" href="#source-{escape(c)}" aria-label="Source {escape(c[1:])}">{escape(c[1:])}</a>'
            for c in run.cites
        ) + "\u2060"
    html = escape(run.text)
    if run.bold:
        html = f"<strong>{html}</strong>"
    if run.italic:
        html = f"<em>{html}</em>"
    if run.href:
        html = f'<a href="{escape(run.href)}" rel="noopener noreferrer nofollow" target="_blank">{html}</a>'
    return html


def inline_html(text: str, claims: list[ArticleClaim] | None = None) -> str:
    by_id = {claim.id: claim for claim in claims or []}
    parts = []
    for claim_id, group in groupby(inline_runs(text, claims), key=lambda run: run.claim):
        html = "".join(_run_html(run) for run in group)
        if claim_id:
            state = by_id[claim_id].state
            html = f'<mark class="mark mark-{state}" id="mark-{claim_id}" data-claim="{claim_id}">{html}</mark>'
        parts.append(html)
    return "".join(parts)


def split_blocks(content: str) -> list[tuple[str, str]]:
    """Paragraphs, "- " bullets and "> " quotes. Anything else is a paragraph."""
    blocks: list[tuple[str, str]] = []
    for chunk in re.split(r"\n\s*\n", content.replace("\r\n", "\n")):
        plain: list[str] = []
        for line in chunk.split("\n"):
            bullet = re.match(r"\s*[-*•]\s+(.+)", line)
            quote = re.match(r"\s*>\s?(.+)", line)
            if bullet or quote:
                if plain:
                    blocks.append(("paragraph", " ".join(plain)))
                    plain = []
                found = bullet or quote
                assert found
                blocks.append(("bullet" if bullet else "quote", found.group(1).strip()))
            elif line.strip():
                plain.append(line.strip().lstrip("#").strip())
        if plain:
            blocks.append(("paragraph", " ".join(plain)))
    return blocks


def article_blocks(draft: ArticleDraft) -> tuple[list[Block], list[ArticleClaim]]:
    """The article as blocks with their claims beside them, plus claims no passage matches."""
    blocks: list[Block] = []
    if draft.summary:
        blocks.append(Block("summary", draft.summary))
    for section in draft.sections:
        if section.heading:
            blocks.append(Block("heading", section.heading))
        blocks += [Block(kind, text) for kind, text in split_blocks(section.content)]

    placed: set[str] = set()
    for block in blocks:
        if block.kind != "heading":
            for claim in draft.claims:
                if claim.id not in placed and claim.excerpt and find_span(block.text, claim.excerpt):
                    block.claims.append(claim)
                    placed.add(claim.id)
        block.html = inline_html(block.text, block.claims)
    return blocks, [claim for claim in draft.claims if claim.id not in placed]


def parse_body(markdown: str) -> list[DraftSection]:
    """Read the edited article back into sections. "## " starts a new one."""
    sections: list[DraftSection] = []
    heading = ""
    lines: list[str] = []

    def close() -> None:
        content = "\n".join(lines).strip()
        if heading or content:
            sections.append(DraftSection(heading=heading, content=content))

    for line in markdown.replace("\r\n", "\n").split("\n"):
        match = re.match(r"\s*#{1,6}\s+(.+)", line)
        if match:
            close()
            heading, lines = match.group(1).strip(), []
        else:
            lines.append(line)
    close()
    return sections
