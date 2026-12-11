# AI Journalist Agent

**Autonomous multi-agent research, source-grounded journalism, and automated editorial evaluation**

AI Journalist Agent is a general-purpose editorial workspace for researching, drafting, and checking stories across technology, policy, business, science, culture, and other beats. Specialist Gemini agents plan research, search and scrape sources, produce structured articles, and audit factual claims before evaluation.

## Features

- **Flexible editorial briefs:** choose a category, article format, tone, and target length from 300 to 1,200 words.
- **Research with provenance:** Gemini expands the story angle; SerpAPI retrieves search results; Newspaper4k extracts article text and metadata.
- **Structured writing and editing:** Pydantic contracts keep article sections, claims, citations, and verification notes machine-readable.
- **Citation allowlisting:** the editor limits claim citations and inline Markdown links to successfully scraped search sources.
- **Failure transparency:** paywalled, empty, and failed source pages are identified; unavailable search expansion falls back to general-purpose research queries.
- **Automated evaluation:** an optional Gemini judge scores factual grounding and readability; deterministic checks score citation coverage, headline structure, and length compliance.
- **Editorial dashboard:** inspect source status, claim audits, historical scores, coverage, run counts, and latency.
- **Dark newsroom UI:** Streamlit's dark theme is customized with a high-contrast editorial palette.

## Architecture

```text
app.py
  └── src/pipeline.py
        ├── src/agents/researcher.py  ── Gemini query planning + SerpAPI/Newspaper4k
        ├── src/agents/writer.py      ── structured, source-grounded article draft
        ├── src/agents/editor.py      ── fact-check + citation allowlist
        └── src/evals/evaluator.py    ── LLM judge + deterministic metrics

src/config.py     Environment settings, Gemini config, retries/backoff
src/schemas.py    Pydantic contracts shared by agents and UI
tests/            Offline tests; no API keys or provider calls needed
```

### Editorial workflow

1. The researcher expands a story angle into varied search queries, favoring primary records, reputable reporting, data, and relevant context.
2. SerpAPI results are validated and deduplicated. Newspaper4k extracts readable pages and records access or extraction failures.
3. The writer returns a typed article with sections, material claims, source URLs, inline citations, and uncertainty notes.
4. The editor checks claims against scraped excerpts, flags unsupported claims, and strips inline citation links outside the source allowlist.
5. The evaluator writes a JSONL report to `eval_results/runs.jsonl`; the dashboard reads the same history.

## Editorial formats and categories

Formats: **Breaking News Brief**, **Investigative Feature**, **Analytical Explainer**, and **Executive Briefing**.

Categories: **General News**, **Technology & AI**, **Business & Economy**, **Science & Health**, **Policy & World Affairs**, and **Culture**.

Tones: **Neutral Wire Style**, **Analytical**, and **Accessible Explainer**.

## Evaluation methodology

All quality scores use a 1–5 scale:

| Metric | Evaluation |
| --- | --- |
| Factual grounding | Gemini judge compares claims with scraped excerpts. If unavailable, the verified-claim share supplies a deterministic fallback. |
| Citation coverage | Deterministic percentage of claims citing at least one successfully scraped URL, mapped to a 1–5 score. |
| Readability & structure | Gemini judge plus deterministic checks for headline clarity, summary, sections, and requested word-count range. |

Each persisted report also includes category, format, word count, latency, judge status, rationales, and deterministic checks. Rate-limited model calls use exponential backoff; if the judge remains unavailable, the app records the error type and retains deterministic scores.

### Sample benchmark reporting

No live-provider benchmark is claimed in this checkout because valid API credentials and a controlled evaluation corpus are not stored here. The dashboard reports actual runs after generation. Offline tests use a synthetic example with two claims and one cited claim (50% citation coverage); that verifies scoring behavior and is not a quality or latency benchmark.

## Setup

### 1. Create a virtual environment and install dependencies

Use Python 3.11 or newer. From this directory in PowerShell:

```powershell
python -m venv C:\editorial-studio-venv
& 'C:\editorial-studio-venv\Scripts\Activate.ps1'
python -m pip install -r requirements.txt
```

A short virtual-environment path avoids Windows path-length issues with deeply nested package assets.

### 2. Configure provider keys

Copy the example file and add your API keys to `.env`:

```powershell
Copy-Item .env.example .env
```

Then replace the placeholder values in `.env`. The active Gemini model can optionally be set with `GEMINI_MODEL_ID`.
The sidebar indicates whether each key came from `.env` or was entered manually. `.env` is ignored by Git; never commit provider credentials. Model availability and quotas are controlled by Google, while search usage follows SerpAPI's plan and limits.

Optional resilience settings:

```env
RATE_LIMIT_RETRIES=3
RETRY_BACKOFF_SECONDS=1
RETRY_MAX_BACKOFF_SECONDS=12
REQUEST_TIMEOUT_SECONDS=15
MAX_SEARCH_RESULTS=8
```

### 3. Run tests and launch

```powershell
python -m pytest -q
python -m streamlit run app.py
```

The app presents **Newsroom & Article Generator**, **Source & Fact Verification**, and **Evaluation Dashboard** tabs. Article generation requires valid Google AI Studio and SerpAPI credentials; unit tests run offline.

## Trust and editorial limitations

- Generated text is an editorial draft, not independent confirmation. Verify important claims against the cited source pages before publication.
- Search results may be stale, incomplete, or inaccessible. These cases are shown in the source audit.
- Unsupported, disputed, or uncorroborated claims should remain flagged rather than presented as fact.
- The LLM-as-judge score is a quality signal, not a guarantee of accuracy.
- Prefer original reporting and link to source material rather than reproducing it.

## Development

```powershell
python -m pytest -q
python -m py_compile app.py src\config.py src\schemas.py src\pipeline.py
```

Evaluation logs are stored locally at `eval_results/runs.jsonl` and excluded from version control.
