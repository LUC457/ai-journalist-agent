# Changes

## 2.0.0

A new interface, a rebuilt agent, and checks that no longer rely on the model's word.

### Added
- Margin notes that show the source behind each statement, or why it needs checking
- Checks in code for quotations, figures and supporting passages
- Live progress, stopping a run, saved stories, editing with re-checking, and sign-off
- Word, web page and Markdown downloads
- Your own links as sources, and instructions for the writer
- A demo story that needs no keys
- Settings page with free connection tests

### Fixed
- Retries never ran, because failed Gemini calls were treated as answers
- Only the first of three planned searches was used
- Open articles were discarded when the page mentioned subscribing anywhere
- An empty search was reported as a failure, and a rejected key as an empty search
- A finished article was lost if its score could not be saved
- The writer did not know today's date or when its sources were published

### Security
- Saved API keys were sent to the browser
- Search results could make the app read addresses on the private network
- The previous agent framework sent usage data by default

### Changed
- Start with `python -m journalist_agent`. Streamlit is no longer used.
- Scores from version 1 still appear on the Quality page
