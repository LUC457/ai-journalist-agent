from io import BytesIO

from docx import Document

from journalist_agent.export import to_docx, to_html, to_markdown
from journalist_agent.render import article_blocks, inline_html, parse_body, split_blocks
from journalist_agent.schemas import ArticleClaim, ArticleDraft, DraftSection

ATTACK = '<img src=x onerror=alert(1)> [x](javascript:alert(1)) <script>alert(1)</script>'


def test_article_text_is_never_html():
    html = inline_html(ATTACK)
    assert "<img" not in html and "<script" not in html and "href" not in html


def test_link_address_cannot_break_out_of_the_attribute():
    assert '" onclick' not in inline_html('[a](https://x.example/"onclick="alert(1))')


def test_styles_nest_inside_marks():
    claim = ArticleClaim(id="c1", claim="x", excerpt="big rise in **river** levels", supported=True)
    html = inline_html("A big rise in **river levels** [S1].", [claim])
    assert html.count("<mark") == html.count("</mark>") == 1
    assert html.count("<strong>") == html.count("</strong>")
    assert "**" not in html


def test_unmatched_claims_are_returned_not_dropped():
    draft = ArticleDraft(headline="h", sections=[DraftSection(content="Something else entirely.")],
                         claims=[ArticleClaim(id="c1", claim="lost", excerpt="not in the text")])
    assert [c.id for c in article_blocks(draft)[1]] == ["c1"]


def test_body_survives_a_round_trip():
    text = "Opening.\n\n## One\n\nFirst [S1].\n\n- a\n- b\n\n## Two\n\nSecond."
    draft = ArticleDraft(headline="h", sections=parse_body(text))
    assert draft.body_markdown == text
    assert split_blocks("- a\n- b\n\n> said") == [("bullet", "a"), ("bullet", "b"), ("quote", "said")]


def test_exports(client, demo_story):
    story = client.app.state.store.get(demo_story)
    story.draft.sections[0].content += "\n\n" + ATTACK

    markdown = to_markdown(story)
    assert "Demo story" in markdown and "2 statements still need checking" in markdown
    assert "[[2]](https://portellery-council.example/minutes/ferry-renewal)" in markdown
    assert "[S" not in markdown and "## Sources" in markdown

    html = to_html(story)
    assert "<script" not in html and "<img" not in html and 'href="#s2"' in html

    document = Document(BytesIO(to_docx(story)))
    text = "\n".join(p.text for p in document.paragraphs)
    assert story.draft.headline in text and "Demo story" in text and "[S" not in text
    links = [r.target_ref for r in document.part.rels.values() if r.is_external]
    assert "https://portellery-council.example/minutes/ferry-renewal" in links
