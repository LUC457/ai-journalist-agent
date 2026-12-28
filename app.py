import html
import json
import math
import re

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

from src.config import get_settings
from src.evals.evaluator import load_evaluation_runs
from src.pipeline import WorkflowError, WorkflowResult, run_workflow
from src.schemas import EditorialCategory, EditorialFormat, EditorialTone, SourceStatus

st.set_page_config(
    page_title="AI Journalist Agent",
    page_icon="🗞️",
    layout="wide",
)

st.markdown(
    """
    <style>
    :root {
        color-scheme: dark;
        --ink: #e6edf3;
        --muted: #9ba8b5;
        --paper: #0e1117;
        --surface: #161b22;
        --surface-raised: #1d2630;
        --line: #303a45;
        --accent: #73d6bb;
        --accent-soft: #19332e;
        --background-color: var(--paper);
        --secondary-background-color: var(--surface);
        --text-color: var(--ink);
        --primary-color: var(--accent);
    }
    html, body, .stApp, [data-testid="stAppViewContainer"] {
        background: var(--paper);
        color: var(--ink);
    }
    [data-testid="stHeader"] { background: rgba(14, 17, 23, .92); }
    [data-testid="stSidebar"] { background: var(--surface); border-right: 1px solid var(--line); }
    [data-testid="stMainBlockContainer"] { max-width: 1440px; padding-top: 2rem; }
    h1, h2, h3, p, label { color: var(--ink); }
    h1, h2, h3 { letter-spacing: -.025em; }
    h1, [data-testid="stMarkdownContainer"] h1 { font-family: Georgia, "Times New Roman", serif; }
    [data-testid="stVerticalBlockBorderWrapper"] {
        background: var(--surface);
        border-color: var(--line);
        border-radius: 14px;
    }
    [data-testid="stMetric"] {
        background: var(--surface); border: 1px solid var(--line); border-radius: 12px;
        padding: 1rem 1.15rem; min-height: 110px;
    }
    [data-testid="stMetricLabel"], [data-testid="stCaptionContainer"] { color: var(--muted); }
    [data-testid="stMetricValue"] { color: var(--ink); }
    [data-baseweb="input"], [data-baseweb="textarea"], [data-baseweb="select"] > div {
        background: var(--surface-raised);
        border-color: var(--line);
        color: var(--ink);
    }
    input, textarea { color: var(--ink) !important; }
    [data-baseweb="popover"], [data-baseweb="menu"], [role="listbox"] {
        background: var(--surface-raised);
        color: var(--ink);
    }
    [role="option"] { color: var(--ink); }
    [role="option"]:hover { background: var(--accent-soft); }
    [data-testid="stDataFrame"] { border: 1px solid var(--line); border-radius: 10px; }
    [data-testid="stAlert"] { background: var(--surface); }
    [data-testid="stTabs"] button { color: var(--muted); }
    [data-testid="stTabs"] button[aria-selected="true"] { color: var(--accent); }
    .stButton > button, .stDownloadButton > button {
        background: var(--surface-raised);
        color: var(--ink);
        border-color: var(--line);
    }
    .stButton > button:hover, .stDownloadButton > button:hover {
        border-color: var(--accent);
        color: var(--accent);
    }
    .eyebrow {
        color: var(--accent); font-size: .75rem; font-weight: 700;
        letter-spacing: .12em; text-transform: uppercase; margin-bottom: .4rem;
    }
    .byline { color: var(--muted); font-size: .9rem; margin: .5rem 0 1.2rem; }
    .provider-status { color: var(--muted); font-size: .8rem; margin: -.3rem 0 .8rem; }
    .status-badge {
        display: inline-block; border-radius: 999px; padding: .2rem .65rem;
        font-size: .76rem; font-weight: 700; border: 1px solid transparent;
    }
    .status-verified, .status-scraped { color: #91e2ae; background: #173326; border-color: #285d3b; }
    .status-unverified, .status-paywalled { color: #f2c276; background: #382b18; border-color: #705126; }
    .status-failed, .status-empty { color: #ff9a94; background: #3a2022; border-color: #713539; }
    .stButton > button[kind="primary"], .stDownloadButton > button {
        border-radius: 9px; font-weight: 650;
    }
    [data-testid^="stBaseButton-primary"] p { color: var(--paper); }
    a { color: var(--accent) !important; }
    </style>
    """,
    unsafe_allow_html=True,
)

st.title("AI Journalist Agent")
st.caption(
    "Autonomous multi-agent research, source-grounded journalism, and automated editorial evaluation"
)

base_settings = get_settings()


def provider_status(env_value: str | None, manual_value: str) -> str:
    if env_value:
        return "✅ Loaded from .env"
    if manual_value.strip():
        return "✍️ Manual input"
    return "⚪ Not configured"


with st.sidebar:
    st.header("Provider Configuration")
    google_api_key = st.text_input(
        "Google AI Studio API key",
        value=base_settings.google_api_key or "",
        type="password",
        help="Used by Gemini for query planning, drafting, editing, and evaluation.",
        key="google_api_key_input",
    )
    st.markdown(
        f'<div class="provider-status">{html.escape(provider_status(base_settings.google_api_key, google_api_key))}</div>',
        unsafe_allow_html=True,
    )
    serpapi_api_key = st.text_input(
        "SerpAPI key",
        value=base_settings.serpapi_api_key or "",
        type="password",
        help="Used to discover reporting and primary sources.",
        key="serpapi_api_key_input",
    )
    st.markdown(
        f'<div class="provider-status">{html.escape(provider_status(base_settings.serpapi_api_key, serpapi_api_key))}</div>',
        unsafe_allow_html=True,
    )
    st.markdown("**Active Gemini model**")
    st.code(base_settings.gemini_model_id, language=None)

settings = base_settings.model_copy(
    update={
        "google_api_key": google_api_key.strip() or None,
        "serpapi_api_key": serpapi_api_key.strip() or None,
    }
)

newsroom_tab, verification_tab, evaluation_tab = st.tabs(
    [
        "Newsroom & Article Generator",
        "Source & Fact Verification",
        "Evaluation Dashboard",
    ]
)

with newsroom_tab:
    st.markdown('<div class="eyebrow">Editorial workspace</div>', unsafe_allow_html=True)
    with st.container(border=True):
        st.subheader("Shape the story")
        with st.form("editorial_generation_form"):
            topic = st.text_input(
                "Topic or Story Angle",
                placeholder="e.g., Global semiconductor supply chain shifts in 2026",
            )
            category_column, format_column = st.columns(2)
            category = category_column.selectbox(
                "Category / Beat",
                list(EditorialCategory),
                format_func=lambda value: value.value,
            )
            editorial_format = format_column.selectbox(
                "Editorial Format",
                list(EditorialFormat),
                format_func=lambda value: value.value,
            )
            length_column, tone_column = st.columns(2)
            target_word_count = length_column.slider(
                "Target Word Count",
                min_value=300,
                max_value=1200,
                value=800,
                step=100,
            )
            tone = tone_column.selectbox(
                "Tone",
                list(EditorialTone),
                format_func=lambda value: value.value,
            )
            submitted = st.form_submit_button(
                "Research and draft",
                type="primary",
                use_container_width=True,
            )

    if submitted:
        try:
            with st.spinner("Researching sources, drafting, and checking claims..."):
                result = run_workflow(
                    topic=topic,
                    category=category,
                    editorial_format=editorial_format,
                    target_word_count=target_word_count,
                    tone=tone,
                    settings=settings,
                )
            st.session_state["editorial_last_run"] = result
            st.success("Article drafted, fact-checked, and evaluated.")
        except WorkflowError as error:
            st.error(str(error))
        except Exception as error:
            st.error(f"Generation failed ({type(error).__name__}): {error}")

    result: WorkflowResult | None = st.session_state.get("editorial_last_run")
    if result:
        draft = result.draft
        cited_sources = {
            str(url)
            for claim in draft.claims
            for url in claim.source_urls
        }
        reading_minutes = max(1, math.ceil(draft.word_count / 220))
        st.markdown('<div class="eyebrow">Generated editorial</div>', unsafe_allow_html=True)
        with st.container(border=True):
            st.markdown(f"**{draft.category.value} · {draft.format.value}**")
            st.markdown(f"# {draft.headline}")
            st.markdown(
                f'<div class="byline">AI Journalist Agent · {draft.tone.value} · '
                f'{draft.word_count:,} words · {reading_minutes} min read · '
                f'{len(cited_sources)} sources cited</div>',
                unsafe_allow_html=True,
            )
            st.markdown(draft.full_text)
            if draft.editorial_notes:
                st.info("Editorial notes: " + " ".join(draft.editorial_notes))

            download_column, copy_column, run_column = st.columns([1, 1, 2])
            safe_filename = re.sub(r"[^a-z0-9]+", "-", draft.headline.lower()).strip("-") or "article"
            download_column.download_button(
                "Download Markdown",
                data=draft.full_text,
                file_name=f"{safe_filename}.md",
                mime="text/markdown",
                use_container_width=True,
            )
            escaped_text = (
                json.dumps(draft.full_text, ensure_ascii=False)
                .replace("<", "\\u003c")
                .replace(">", "\\u003e")
                .replace("&", "\\u0026")
            )
            components.html(
                f"""
                <button id="copy-article" style="font: inherit; font-weight: 600; padding: .48rem .9rem;
                    border: 1px solid #303a45; border-radius: 8px; background: #1d2630; color: #73d6bb;
                    cursor: pointer; width: 100%;">Copy Text</button>
                <script>
                const articleText = {escaped_text};
                document.getElementById("copy-article").addEventListener("click", async () => {{
                    try {{
                        await navigator.clipboard.writeText(articleText);
                    }} catch (error) {{
                        const area = document.createElement("textarea");
                        area.value = articleText;
                        document.body.appendChild(area);
                        area.select();
                        document.execCommand("copy");
                        area.remove();
                    }}
                    document.getElementById("copy-article").textContent = "Copied";
                }});
                </script>
                """,
                height=46,
                scrolling=False,
            )
            run_column.caption(
                f"Run {result.evaluation.run_id} · "
                f"{result.evaluation.latency_ms / 1000:.1f}s"
            )
        if draft.claims:
            with st.expander("Claim citations and verification"):
                for claim in draft.claims:
                    badge = "verified" if claim.verified else "unverified"
                    label = "Verified" if claim.verified else "Unverified"
                    st.markdown(
                        f'<span class="status-badge status-{badge}">{label}</span>  '
                        f'{html.escape(claim.claim)}',
                        unsafe_allow_html=True,
                    )
                    for url in claim.source_urls:
                        st.markdown(f"- [Source]({url})")
                    if claim.verification_note:
                        st.caption(claim.verification_note)

with verification_tab:
    st.markdown('<div class="eyebrow">Evidence desk</div>', unsafe_allow_html=True)
    st.subheader("Source & Fact Verification")
    result = st.session_state.get("editorial_last_run")
    if not result:
        st.info("Generate an article to review scraped sources and the claim-by-claim audit.")
    else:
        source_column, claims_column = st.columns([1, 1.2], gap="large")
        with source_column:
            st.markdown("#### Sources")
            st.caption(
                f"{len(result.research.sources)} sources collected · "
                f"{len(result.research.search_results)} search results"
            )
            for source in result.research.sources:
                with st.container(border=True):
                    st.markdown(f"**{source.title or 'Untitled source'}**")
                    st.caption(source.domain or str(source.url))
                    status_class = source.status.value
                    status_label = source.status.value.replace("_", " ").title()
                    st.markdown(
                        f'<span class="status-badge status-{status_class}">{status_label}</span>',
                        unsafe_allow_html=True,
                    )
                    if source.status == SourceStatus.SCRAPED:
                        st.write(source.text[:600] + ("…" if len(source.text) > 600 else ""))
                    elif source.error:
                        st.caption(source.error)
                    st.markdown(f"[Open source]({source.url})")
            for issue in result.research.issues:
                st.warning(issue)

        with claims_column:
            st.markdown("#### Claim-by-claim audit")
            if result.draft.claims:
                claim_rows = [
                    {
                        "Fact check": "Verified" if claim.verified else "Flagged",
                        "Claim": claim.claim,
                        "Citation URLs": ", ".join(str(url) for url in claim.source_urls) or "None",
                        "Editorial note": claim.verification_note,
                    }
                    for claim in result.draft.claims
                ]
                st.dataframe(
                    pd.DataFrame(claim_rows),
                    use_container_width=True,
                    hide_index=True,
                )
            else:
                st.info("The draft did not return a structured claims list.")

with evaluation_tab:
    st.markdown('<div class="eyebrow">Quality and run history</div>', unsafe_allow_html=True)
    st.subheader("Evaluation Dashboard")
    reports, log_issues = load_evaluation_runs()
    for issue in log_issues:
        st.warning(issue)
    if not reports:
        st.info("No evaluation runs yet. Generate an article to populate this dashboard.")
    else:
        average_grounding = sum(report.scores.factual_grounding for report in reports) / len(reports)
        average_citations = sum(
            report.citation_coverage_percent for report in reports
        ) / len(reports)
        average_latency = sum(report.latency_ms for report in reports) / len(reports)
        metric_columns = st.columns(4)
        metric_columns[0].metric("Average Grounding Score", f"{average_grounding:.2f} / 5")
        metric_columns[1].metric("Citation Coverage", f"{average_citations:.1f}%")
        metric_columns[2].metric("Total Runs", f"{len(reports):,}")
        metric_columns[3].metric("Avg Latency", f"{average_latency / 1000:.1f}s")

        run_rows = [
            {
                "run_id": report.run_id,
                "date": report.evaluated_at.strftime("%Y-%m-%d %H:%M UTC"),
                "format": report.format.value,
                "grounding": report.scores.factual_grounding,
                "citation coverage %": report.citation_coverage_percent,
                "readability": report.scores.readability_structure,
                "words": report.word_count,
                "latency ms": round(report.latency_ms),
                "LLM judge": report.judge_used,
            }
            for report in reports
        ]
        history = pd.DataFrame(run_rows).sort_values("date", ascending=True)
        score_chart, coverage_chart = st.columns(2)
        with score_chart:
            st.markdown("#### Quality scores")
            st.line_chart(
                history.set_index("run_id")[["grounding", "readability"]],
                height=260,
            )
        with coverage_chart:
            st.markdown("#### Citation coverage")
            st.line_chart(
                history.set_index("run_id")[["citation coverage %"]],
                height=260,
            )
        st.markdown("#### Run details")
        st.dataframe(
            history.sort_values("date", ascending=False),
            use_container_width=True,
            hide_index=True,
        )
        latest = reports[-1]
        if latest.judge_error:
            st.caption(f"Latest evaluation note: {latest.judge_error}")
