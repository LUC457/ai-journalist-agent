# AI Journalist Agent

**Give it a topic. Get an article with its evidence.**

AI Journalist Agent researches the web, writes the story, and then checks every statement against the page it came from. Statements backed by a source get a blue line. Statements that need a person get a red one, with the reason beside them.

![A finished story, with margin notes showing which source backs each statement](docs/images/story.png)

## Why it is different

AI writing tools produce confident text, and it is hard to tell which parts are real. Here, the checking is done by ordinary code as well as by AI:

- **Quotations** must match the source word for word. If they do not, you see the real wording.
- **Figures and dates** must appear in the cited source.
- **Supporting passages** must exist in the source. A model cannot vouch for itself.
- **Links cannot be invented.** The model cites sources by number and the app adds the addresses.
- **Your edits are checked too.** Change a number and the check runs again.

## Who it is for

- Small newsrooms and newsletter writers who need sourced first drafts
- Communications and research teams who brief others on current topics
- Anyone who has to show where a claim came from

## What you get

| | |
|---|---|
| **Four formats** | Breaking news brief, investigative feature, analytical explainer, executive briefing |
| **Your own sources** | Paste up to five links for the agent to read first |
| **Live progress** | See each step as it happens, and stop at any time |
| **Editing** | Rewrite the article, sign off statements you have checked, or go back to the original |
| **Downloads** | Word, web page or Markdown, with the source list included |
| **History** | Every story is saved on your computer with its sources and checks |

## Start

You need Python 3.11 or newer.

**Windows (PowerShell)**

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m journalist_agent
```

**Mac or Linux**

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m journalist_agent
```

The app opens at <http://localhost:8600>. Choose **Watch a demo story** to try it without any keys. The demo uses an invented town and prepared text, and says so on every page.

If Windows reports that a file name is too long, move the project to a shorter path such as `C:\journalist`.

## Connect your accounts

Live stories use two services, with your own accounts:

| Service | Used for | Get a key |
|---|---|---|
| Google Gemini | Planning, writing, editing, scoring | [Google AI Studio](https://aistudio.google.com/apikey) |
| SerpAPI | Google search results | [SerpAPI dashboard](https://serpapi.com/manage-api-key) |

Paste them into **Settings** and press **Test it**. The tests are free. You can also add them by hand, as described below.

One story uses three searches and four Gemini requests, plus retries if a service is busy. Without a SerpAPI key, the app can still write from links you paste.

## Where keys and secrets go

Every secret belongs in one file named `.env`, in the main project folder. Git ignores that file, so it is never uploaded.

| Secret | Name in `.env` | Needed for |
|---|---|---|
| Gemini key | `GOOGLE_API_KEY` | Writing live stories |
| SerpAPI key | `SERPAPI_API_KEY` | Searching the web |
| App password | `APP_PASSWORD` | Only if other computers can reach the app |

To create it by hand, copy the example and replace the placeholder values:

```powershell
Copy-Item .env.example .env
```

On Mac or Linux, use `cp .env.example .env`. The Settings page writes the two keys to the same file if you leave the option to save them switched on.

- **Keep `.env.example` as it is.** It is public and holds placeholders only.
- **Never put a key in the code**, a test, a screenshot or a GitHub issue.
- **On a hosted server**, set the same names as environment variables in the host's secret settings. They take priority over `.env`.
- **If a key is ever exposed**, delete it on the provider's website and create a new one. Removing it from the code is not enough, because Git keeps old versions.

Saved stories are in `data/stories.db`, which Git also ignores. No keys are stored there.

## What it cannot do

- It shows that a source says something. It cannot show that the source is right.
- It does not read PDFs, videos, social media or pages behind a paywall. Some news sites block automated reading.
- It can miss context or choose a weak source. A person should read every article before it is published.
- Stories that could harm someone's reputation need human judgement, and possibly legal advice.

## Privacy and safety

- Stories and keys stay on the computer running the app. Keys are never sent to the browser.
- Topics, instructions and source text go to Google. Search phrases go to SerpAPI.
- The app is only reachable from your own computer. It refuses to open to a network without a password.

## For developers

```text
journalist_agent/      The app
  agents/              Researcher, page reader, writer and editor
  templates/, static/  Pages, styles, script and fonts
  config.py            Reads settings and keys from .env
  server.py            Web pages and form handling
  pipeline.py          Runs one story from topic to checked article
  verification.py      Checks figures, quotations and passages in code
tests/                 Tests, which need no keys
docs/                  Architecture notes and screenshots
.env.example           Template for your own .env file
```

[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) explains how it fits together.

```bash
python -m pip install -r requirements-dev.txt
python -m pytest
python -m ruff check .
python -m mypy
```

The tests need no keys and make no outside requests.

## Licence

MIT. See [LICENSE](LICENSE). The bundled fonts, Libre Franklin and Newsreader, use the SIL Open Font License.
