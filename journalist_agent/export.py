"""Download an article as Markdown, a web page or a Word document."""

import re
from html import escape
from io import BytesIO

from journalist_agent.render import Run, inline_runs, split_blocks
from journalist_agent.schemas import SourceDocument, Story

DEMO_NOTICE = "Demo story. The town, people and sources in it are invented."


def filename(story: Story, extension: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", story.title.lower()).strip("-")[:70].strip("-")
    return f"{slug or 'article'}.{extension}"


def _notices(story: Story) -> list[str]:
    assert story.draft
    notices = [DEMO_NOTICE] if story.mode == "demo" else []
    count = len(story.draft.open_claims)
    if count:
        noun = "statement still needs" if count == 1 else "statements still need"
        notices.append(f"Draft: {count} {noun} checking before publication.")
    return notices


def cited_sources(story: Story) -> list[SourceDocument]:
    assert story.draft and story.research
    text = "\n".join([story.draft.summary, story.draft.body_markdown])
    used = {cite for run in inline_runs(text) for cite in run.cites}
    return [source for source in story.research.readable if source.id in used]


def _source_line(source: SourceDocument) -> str:
    date = f", {source.published_at:%d %B %Y}".replace(", 0", ", ") if source.published_at else ""
    return f"{source.title or source.domain} ({source.domain}{date})"


def to_markdown(story: Story) -> str:
    assert story.draft
    sources = cited_sources(story)
    urls = {source.id: str(source.url) for source in sources}

    def inline(text: str) -> str:
        out = []
        for run in inline_runs(text):
            if run.cites:
                out.append("".join(f" [[{c[1:]}]]({urls[c]})" for c in run.cites if c in urls))
                continue
            piece = run.text
            piece = f"*{piece}*" if run.italic else piece
            piece = f"**{piece}**" if run.bold else piece
            out.append(f"[{piece}]({run.href})" if run.href else piece)
        return "".join(out)

    parts = [f"> {notice}" for notice in _notices(story)]
    parts.append(f"# {story.draft.headline}")
    if story.draft.summary:
        parts.append(f"**{inline(story.draft.summary)}**")
    prefix = {"bullet": "- ", "quote": "> "}
    for section in story.draft.sections:
        if section.heading:
            parts.append(f"## {section.heading}")
        parts += [prefix.get(kind, "") + inline(text) for kind, text in split_blocks(section.content)]
    if sources:
        parts.append("## Sources")
        parts.append("\n".join(f"{s.id[1:]}. [{_source_line(s)}]({s.url})" for s in sources))
    return "\n\n".join(parts) + "\n"


def to_html(story: Story) -> str:
    assert story.draft
    sources = cited_sources(story)
    known = {source.id for source in sources}

    def inline(text: str) -> str:
        out = []
        for run in inline_runs(text):
            if run.cites:
                links = ", ".join(f'<a href="#s{c[1:]}">{c[1:]}</a>' for c in run.cites if c in known)
                out.append(f"<sup>{links}</sup>" if links else "")
                continue
            piece = escape(run.text)
            piece = f"<em>{piece}</em>" if run.italic else piece
            piece = f"<strong>{piece}</strong>" if run.bold else piece
            out.append(f'<a href="{escape(run.href)}">{piece}</a>' if run.href else piece)
        return "".join(out)

    body = [f'<p class="notice">{escape(notice)}</p>' for notice in _notices(story)]
    body.append(f"<h1>{escape(story.draft.headline)}</h1>")
    if story.draft.summary:
        body.append(f'<p class="summary">{inline(story.draft.summary)}</p>')
    wrap = {"bullet": "<ul><li>{}</li></ul>", "quote": "<blockquote><p>{}</p></blockquote>"}
    for section in story.draft.sections:
        if section.heading:
            body.append(f"<h2>{escape(section.heading)}</h2>")
        for kind, text in split_blocks(section.content):
            body.append(wrap.get(kind, "<p>{}</p>").replace("{}", inline(text)))
    if sources:
        items = "".join(
            f'<li id="s{s.id[1:]}" value="{s.id[1:]}"><a href="{escape(str(s.url))}">{escape(_source_line(s))}</a></li>'
            for s in sources
        )
        body.append(f"<h2>Sources</h2><ol>{items}</ol>")
    joined = "\n".join(body)
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>{escape(story.draft.headline)}</title>
<style>body{{max-width:42rem;margin:3rem auto;padding:0 1.25rem;font:1.125rem/1.65 Georgia,serif;color:#17212b}}
h1{{font-size:2.25rem;line-height:1.15}}h2{{font-size:1.3rem;margin-top:2.2rem}}.summary{{font-size:1.25rem}}
.notice{{padding:.6rem .9rem;background:#fff1a8;font:.95rem/1.5 system-ui,sans-serif}}
sup{{font:.7em system-ui,sans-serif}}a{{color:#1c4fd1}}</style></head>
<body>
{joined}
</body></html>
"""


def to_docx(story: Story) -> bytes:
    from docx import Document
    from docx.opc.constants import RELATIONSHIP_TYPE
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    assert story.draft
    sources = cited_sources(story)
    known = {source.id for source in sources}
    document = Document()
    document.core_properties.title = story.draft.headline[:250]
    document.core_properties.author = ""

    def add_link(paragraph, text: str, url: str) -> None:
        link = OxmlElement("w:hyperlink")
        link.set(qn("r:id"), document.part.relate_to(url, RELATIONSHIP_TYPE.HYPERLINK, is_external=True))
        run = paragraph.add_run(text)
        run.font.underline = True
        link.append(run._r)
        paragraph._p.append(link)

    def add_runs(paragraph, runs: list[Run], bold: bool = False) -> None:
        for run in runs:
            if run.cites:
                label = ", ".join(c[1:] for c in run.cites if c in known)
                if label:
                    paragraph.add_run(f"[{label}]").font.superscript = True
            elif run.href:
                add_link(paragraph, run.text, run.href)
            else:
                piece = paragraph.add_run(run.text)
                piece.bold, piece.italic = run.bold or bold, run.italic

    for notice in _notices(story):
        document.add_paragraph().add_run(notice).italic = True
    document.add_heading(story.draft.headline, level=0)
    if story.draft.summary:
        add_runs(document.add_paragraph(), inline_runs(story.draft.summary), bold=True)
    styles = {"bullet": "List Bullet", "quote": "Intense Quote"}
    for section in story.draft.sections:
        if section.heading:
            document.add_heading(section.heading, level=1)
        for kind, text in split_blocks(section.content):
            add_runs(document.add_paragraph(style=styles.get(kind)), inline_runs(text))
    if sources:
        document.add_heading("Sources", level=1)
        for source in sources:
            paragraph = document.add_paragraph(f"{source.id[1:]}. ")
            add_link(paragraph, _source_line(source), str(source.url))
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()
