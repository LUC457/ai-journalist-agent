# How it fits together

```text
browser ── server.py ── jobs.py ── pipeline.py ─┬─ agents/researcher.py ─ search.py, agents/scraper.py
              │            │                    ├─ agents/writer.py ───── llm.py
              │            │                    ├─ agents/editor.py ───── llm.py
              │            │                    ├─ verification.py ────── textmatch.py
              │            │                    └─ evaluation.py ──────── llm.py
              │            └─ storage.py (SQLite)
              └─ render.py, export.py, templates/, static/
```

## One story, step by step

1. **Plan.** Gemini writes three queries: latest reporting, primary sources, other views. If planning fails, general queries are used and the story says so.
2. **Search.** All three run through SerpAPI. Results are taken in turn, at most two per website, so one query cannot fill every place.
3. **Read.** Pages are fetched six at a time. If fewer than four open, the next results are tried. Only readable pages receive an id (`S1`, `S2`...), so only they can be cited.
4. **Write.** Gemini returns sections, claims and the passage behind each claim. Any address it writes and any unknown id is removed.
5. **Check.** Gemini reviews each claim and proposes exact replacements. Then `verification.py` confirms passages, figures and quotations in code, and raises problems no claim covered.
6. **Score.** Counts come from step 5. A separate Gemini call gives an opinion on faithfulness and clarity.

## When something fails

| Failure | Result |
|---|---|
| Bad key, no quota, unknown model | The run stops with the reason and what to do |
| Service busy or timing out | Retried with growing waits, then explained |
| Some pages unreadable | Listed under Sources with the reason |
| No page readable | The run stops. Nothing is written from memory |
| Fact-check fails | The draft is kept and every statement is marked as needing a check |
| Scoring fails | The article is kept without the opinion |
| App closed during a run | The story is marked as interrupted on the next start |

`errors.AgentError` carries a message and a next step for the user. Provider responses and exception text never reach the page, because they can contain keys.

## Decisions worth knowing

- **Gemini is called through Google's own library.** Version 1 used an agent framework that returned failures as ordinary text, so retries never ran.
- **Models get no tools.** They read text and return structured data. A hostile web page has nothing to operate.
- **Pages are treated as hostile.** `scraper.py` refuses private network addresses, checks every redirect, connects to the address it checked, and limits size. `render.py` escapes everything.
- **Pages are rendered on the server** with a small script on top. There is no build step.
- **Demo mode replaces three things**: the model, the search and the page reader. Everything else is the real pipeline.
