"""The web application: pages for people, and the JSON API those pages use."""

import base64
import hmac
import logging
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import urlsplit

from dotenv import set_key, unset_key
from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field

from journalist_agent import __version__, demo, export
from journalist_agent.config import ENV_FILE, PROJECT_ROOT, Settings, get_settings
from journalist_agent.errors import AgentError
from journalist_agent.evaluation import load_legacy_runs, structure_checks
from journalist_agent.jobs import JobRunner
from journalist_agent.llm import GeminiModel
from journalist_agent.pipeline import Services, live_services
from journalist_agent.render import article_blocks, inline_html, parse_body
from journalist_agent.schemas import (
    ArticleDraft,
    EditorialCategory,
    EditorialFormat,
    EditorialTone,
    ResearchBundle,
    Stage,
    Story,
    StoryBrief,
)
from journalist_agent.search import SerpApiSearch
from journalist_agent.storage import StoryStore
from journalist_agent.verification import verify

log = logging.getLogger("journalist_agent")
HERE = Path(__file__).parent
MAX_REQUEST_BYTES = 200_000
STAGE_NAMES = {
    Stage.PLAN: "Plan the research",
    Stage.SEARCH: "Search the web",
    Stage.READ: "Read the sources",
    Stage.WRITE: "Write the draft",
    Stage.CHECK: "Check every claim",
    Stage.SCORE: "Score the result",
}
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; img-src 'self' data:; object-src 'none'; "
    "base-uri 'none'; form-action 'self'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Opener-Policy": "same-origin",
}
ERROR_STATUS = {"busy": 409, "rate_limited": 429, "missing_key": 409}

ServiceFactory = Callable[[StoryBrief, Settings], Services]


class EditRequest(BaseModel):
    headline: str = Field(min_length=1, max_length=300)
    summary: str = Field(default="", max_length=2000)
    body: str = Field(min_length=1, max_length=60_000)


class ReviewRequest(BaseModel):
    reviewed: bool


class SettingsRequest(BaseModel):
    """None leaves a value alone. An empty string removes it."""

    google_api_key: str | None = Field(default=None, max_length=300)
    serpapi_api_key: str | None = Field(default=None, max_length=300)
    gemini_model_id: str | None = Field(default=None, max_length=100, pattern=r"^[A-Za-z0-9._\-/]+$")
    remember: bool = False


def create_app(
    settings: Settings | None = None,
    *,
    services: ServiceFactory = live_services,
    demo_delay: float = 1.5,
    env_file: Path = ENV_FILE,
    legacy_log: Path = PROJECT_ROOT / "eval_results" / "runs.jsonl",
) -> FastAPI:
    app = FastAPI(title="AI Journalist Agent", version=__version__, docs_url=None, redoc_url=None)
    app.state.settings = settings or get_settings()
    store = StoryStore(app.state.settings.data_dir)
    store.close_interrupted()
    runner = JobRunner(store)
    app.state.store, app.state.runner = store, runner

    templates = Jinja2Templates(directory=HERE / "templates")
    templates.env.trim_blocks = templates.env.lstrip_blocks = True
    templates.env.filters["inline"] = inline_html
    # Browsers keep these files for an hour, so the address changes whenever a file does.
    assets = str(int(max(path.stat().st_mtime for path in (HERE / "static").iterdir())))
    templates.env.globals["assets"] = assets
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")

    def current() -> Settings:
        return app.state.settings

    # --- Protection -------------------------------------------------------------------------

    @app.middleware("http")
    async def guard(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        config = current()
        host = (urlsplit(f"//{request.headers.get('host', '')}").hostname or "").lower()
        if host not in config.host_allowlist:
            # Stops another website from reaching a local copy through a crafted domain name.
            return JSONResponse({"error": {"message": "Unknown host name."}}, status_code=400)
        if config.app_password and not _password_ok(request, config.app_password):
            return Response(
                "Password needed.", status_code=401,
                headers={"WWW-Authenticate": 'Basic realm="AI Journalist Agent"'},
            )
        if request.method not in {"GET", "HEAD"}:
            origin = request.headers.get("origin")
            if origin and urlsplit(origin).netloc.lower() != request.headers.get("host", "").lower():
                return JSONResponse({"error": {"message": "Request refused."}}, status_code=403)
            if not request.headers.get("content-type", "").startswith("application/json"):
                return JSONResponse({"error": {"message": "Send JSON."}}, status_code=415)
            length = request.headers.get("content-length", "")
            if not length.isdigit() or int(length) > MAX_REQUEST_BYTES:
                return JSONResponse({"error": {"message": "The request is too large."}}, status_code=413)
        response = await call_next(request)
        response.headers.update(SECURITY_HEADERS)
        if request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "public, max-age=3600"
        else:
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(AgentError)
    async def agent_error(_: Request, error: AgentError) -> JSONResponse:
        return JSONResponse(
            {"error": error.as_story_error().model_dump()}, status_code=ERROR_STATUS.get(error.kind, 502)
        )

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, error: RequestValidationError) -> JSONResponse:
        fields: dict[str, str] = {}
        for item in error.errors():
            location = [str(part) for part in item["loc"] if part != "body"]
            name = location[0] if location else "form"
            fields.setdefault(name, _plain_message(name, item))
        return JSONResponse(
            {"error": {"kind": "invalid", "message": "Some details need fixing.", "fields": fields}},
            status_code=422,
        )

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, error: HTTPException) -> Response:
        if request.url.path.startswith("/api/"):
            return JSONResponse({"error": {"message": str(error.detail)}}, status_code=error.status_code)
        return page(request, "message.html", status_code=error.status_code, nav="", detail=error.detail)

    @app.exception_handler(404)
    async def not_found(request: Request, _: Exception) -> Response:
        return await http_error(request, HTTPException(404, "This page does not exist."))

    # --- Helpers ----------------------------------------------------------------------------

    def page(request: Request, name: str, status_code: int = 200, **context: Any) -> HTMLResponse:
        config = current()
        context.setdefault("has_model", bool(config.google_api_key))
        context.setdefault("has_search", bool(config.serpapi_api_key))
        return templates.TemplateResponse(request, name, context, status_code=status_code)

    def story_or_404(story_id: str) -> Story:
        story = store.get(story_id)
        if not story:
            raise HTTPException(404, "This story does not exist. It may have been deleted.")
        return story

    def finished_story(story_id: str) -> tuple[Story, ArticleDraft, ResearchBundle]:
        story = story_or_404(story_id)
        if story.status != "complete" or not story.draft or not story.research:
            raise HTTPException(409, "This story has no finished article.")
        return story, story.draft, story.research

    # --- Pages ------------------------------------------------------------------------------

    @app.get("/", response_class=HTMLResponse)
    def home(request: Request, again: str = "") -> HTMLResponse:
        previous = store.get(again) if again else None
        brief = previous.brief if previous and previous.mode == "live" else StoryBrief.model_construct(topic="")
        stories = store.list(5)
        return page(
            request, "home.html", nav="write", brief=brief, stories=stories,
            categories=list(EditorialCategory), formats=list(EditorialFormat), tones=list(EditorialTone),
        )

    @app.get("/stories", response_class=HTMLResponse)
    def stories(request: Request) -> HTMLResponse:
        return page(request, "stories.html", nav="stories", stories=store.list())

    @app.get("/stories/{story_id}", response_class=HTMLResponse)
    def story_page(request: Request, story_id: str) -> HTMLResponse:
        story = story_or_404(story_id)
        if story.status != "complete" or not story.draft:
            return page(request, "progress.html", nav="stories", story=story, progress=_progress(story))
        blocks, unplaced = article_blocks(story.draft)
        sources = story.research.sources if story.research else []
        return page(
            request, "story.html", nav="stories", story=story, draft=story.draft, blocks=blocks,
            unplaced=unplaced, sources=sources, by_id={s.id: s for s in sources if s.id},
            edited=story.draft.body_markdown != (story.original_draft or story.draft).body_markdown
            or story.draft.headline != (story.original_draft or story.draft).headline
            or story.draft.summary != (story.original_draft or story.draft).summary,
        )

    @app.get("/quality", response_class=HTMLResponse)
    def quality(request: Request) -> HTMLResponse:
        rows = [s for s in store.list() if s.status == "complete" and s.evaluation and s.mode == "live"]
        return page(request, "quality.html", nav="quality", stories=rows, legacy=load_legacy_runs(legacy_log))

    @app.get("/settings", response_class=HTMLResponse)
    def settings_page(request: Request) -> HTMLResponse:
        return page(request, "settings.html", nav="settings", config=current())

    @app.get("/guide", response_class=HTMLResponse)
    def guide(request: Request) -> HTMLResponse:
        return page(request, "guide.html", nav="guide")

    # --- API --------------------------------------------------------------------------------

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.post("/api/stories", status_code=201)
    def start_story(brief: Annotated[StoryBrief, Body()]) -> dict[str, str]:
        config = current()
        story = runner.start(brief, config, lambda: services(brief, config))
        return {"id": story.id, "url": f"/stories/{story.id}"}

    @app.post("/api/demo", status_code=201)
    def start_demo() -> dict[str, str]:
        story = runner.start(demo.BRIEF, current(), lambda: demo.demo_services(demo_delay), demo=True)
        return {"id": story.id, "url": f"/stories/{story.id}"}

    @app.get("/api/stories/{story_id}")
    def read_story(story_id: str) -> dict[str, Any]:
        story = story_or_404(story_id)
        return {"id": story.id, "status": story.status, "progress": _progress(story)}

    @app.post("/api/stories/{story_id}/cancel")
    def cancel_story(story_id: str) -> dict[str, bool]:
        return {"stopping": runner.cancel(story_id)}

    @app.delete("/api/stories/{story_id}")
    def delete_story(story_id: str) -> dict[str, bool]:
        if runner.is_running(story_id):
            raise HTTPException(409, "Stop this story before deleting it.")
        if not store.delete(story_id):
            raise HTTPException(404, "This story does not exist. It may have been deleted.")
        return {"deleted": True}

    @app.put("/api/stories/{story_id}/article")
    def save_edit(story_id: str, edit: EditRequest) -> dict[str, int]:
        story, draft, research = finished_story(story_id)
        draft.headline = " ".join(edit.headline.split())
        draft.summary = edit.summary.strip()
        draft.sections = parse_body(edit.body)
        return _save_checked(story, verify(draft, research, after_edit=True))

    @app.post("/api/stories/{story_id}/restore")
    def restore(story_id: str) -> dict[str, int]:
        story, _, _ = finished_story(story_id)
        if not story.original_draft:
            raise HTTPException(409, "There is no earlier version of this story.")
        return _save_checked(story, story.original_draft.model_copy(deep=True))

    @app.post("/api/stories/{story_id}/claims/{claim_id}")
    def review_claim(story_id: str, claim_id: str, review: ReviewRequest) -> dict[str, int]:
        story, draft, _ = finished_story(story_id)
        claim = next((c for c in draft.claims if c.id == claim_id), None)
        if not claim:
            raise HTTPException(404, "This statement is no longer in the article.")
        claim.reviewed = review.reviewed
        store.save(story)
        return {"open": len(draft.open_claims)}

    def _save_checked(story: Story, draft: ArticleDraft) -> dict[str, int]:
        story.draft = draft
        if story.evaluation:
            # Counts follow the edit. The judge's opinion was about the original and stays as it was.
            story.evaluation.claims_total = len(draft.claims)
            story.evaluation.claims_supported = sum(c.state in {"supported", "reviewed"} for c in draft.claims)
            story.evaluation.word_count = draft.word_count
            story.evaluation.deterministic_checks = structure_checks(draft, story.brief.target_word_count)
        store.save(story)
        return {"open": len(draft.open_claims)}

    @app.get("/api/stories/{story_id}/export/{kind}")
    def download(story_id: str, kind: str) -> Response:
        story, _, _ = finished_story(story_id)
        if kind == "md":
            content, media = export.to_markdown(story).encode(), "text/markdown; charset=utf-8"
        elif kind == "html":
            content, media = export.to_html(story).encode(), "text/html; charset=utf-8"
        elif kind == "docx":
            content = export.to_docx(story)
            media = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        else:
            raise HTTPException(404, "That file type is not available.")
        name = export.filename(story, kind)
        return Response(content, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @app.put("/api/settings")
    def save_settings(change: SettingsRequest) -> dict[str, Any]:
        sent = change.model_dump(exclude={"remember"}, exclude_none=True)
        merged = Settings.model_validate({**current().model_dump(), **sent})
        app.state.settings = merged
        if change.remember:
            env_file.touch(mode=0o600, exist_ok=True)
            for name in sent:
                value = getattr(merged, name)
                if value:
                    set_key(env_file, name.upper(), value, quote_mode="always")
                else:
                    unset_key(env_file, name.upper())
        return {"model": bool(merged.google_api_key), "search": bool(merged.serpapi_api_key)}

    @app.post("/api/settings/test/{provider}")
    def test_connection(provider: str) -> dict[str, str]:
        config = current().model_copy(update={"rate_limit_retries": 0})
        if provider == "gemini":
            return {"message": f"Connected. Using {GeminiModel(config).check_connection()}."}
        if provider == "serpapi":
            return {"message": f"Connected. {SerpApiSearch(config).check_connection()}."}
        raise HTTPException(404, "Unknown service.")

    return app


def _password_ok(request: Request, password: str) -> bool:
    scheme, _, encoded = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "basic":
        return False
    try:
        given = base64.b64decode(encoded).decode().partition(":")[2]
    except ValueError:
        return False
    return hmac.compare_digest(given.encode(), password.encode())


def _plain_message(name: str, item: dict[str, Any]) -> str:
    kind = item["type"]
    if kind == "value_error":
        return str(item["ctx"]["error"])
    if name == "source_urls":
        return "Add up to 5 links." if kind == "too_long" else "Each link must start with http:// or https://."
    if kind == "string_too_long":
        return f"Keep this under {item['ctx']['max_length']} characters."
    if kind in {"string_too_short", "missing"}:
        return "This cannot be empty."
    if name == "target_word_count":
        return "Choose a length between 300 and 1,200 words."
    return "Check this value."


def _progress(story: Story) -> list[dict[str, Any]]:
    """Each stage with its state and what it reported."""
    reached = [event.stage for event in story.events]
    latest = reached[-1] if reached else None
    order = list(Stage)
    rows = []
    for stage in order:
        messages = [event.message for event in story.events if event.stage == stage]
        if latest is None:
            state = "active" if stage == Stage.PLAN and story.status == "running" else "waiting"
        elif order.index(stage) < order.index(latest):
            state = "done" if messages else "skipped"
        elif stage == latest:
            state = {"running": "active", "complete": "done"}.get(story.status, "stopped")
        else:
            state = "waiting"
        rows.append({"stage": stage.value, "name": STAGE_NAMES[stage], "state": state, "messages": messages})
    return rows


