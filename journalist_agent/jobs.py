"""Run stories in the background, a few at a time."""

import logging
import threading
import time
import traceback
from collections import deque
from collections.abc import Callable
from uuid import uuid4

from journalist_agent.config import Settings
from journalist_agent.errors import AgentError, RunCancelled
from journalist_agent.pipeline import Services, run_story
from journalist_agent.schemas import (
    ProgressEvent,
    ResearchBundle,
    Stage,
    Story,
    StoryBrief,
    StoryError,
)
from journalist_agent.storage import StoryStore

log = logging.getLogger("journalist_agent")


class JobRunner:
    def __init__(self, store: StoryStore) -> None:
        self.store = store
        self._cancel: dict[str, threading.Event] = {}
        self._starts: deque[float] = deque()
        self._lock = threading.Lock()

    def start(
        self, brief: StoryBrief, settings: Settings, services: Callable[[], Services], *, demo: bool = False
    ) -> Story:
        ready = services()  # Raises straight away if a key is missing, before a story is created.
        story = Story(
            id=uuid4().hex[:12], brief=brief, mode="demo" if demo else "live",
            model_id="" if demo else settings.gemini_model_id,
        )
        with self._lock:
            if len(self._cancel) >= settings.max_concurrent_runs:
                raise AgentError(
                    "busy", "Another story is still being written.",
                    "Wait for it to finish, or stop it first.",
                )
            if not demo:
                now = time.monotonic()
                while self._starts and now - self._starts[0] > 3600:
                    self._starts.popleft()
                if len(self._starts) >= settings.max_runs_per_hour:
                    raise AgentError(
                        "rate_limited",
                        f"The limit of {settings.max_runs_per_hour} stories an hour has been reached.",
                        "Wait a while, or raise MAX_RUNS_PER_HOUR in the .env file.",
                    )
                self._starts.append(now)
            self._cancel[story.id] = threading.Event()
        self.store.save(story)
        threading.Thread(
            target=self._run, args=(story, settings, ready), name=f"story-{story.id}", daemon=True
        ).start()
        return story

    def cancel(self, story_id: str) -> bool:
        event = self._cancel.get(story_id)
        if event:
            event.set()
        return event is not None

    def is_running(self, story_id: str) -> bool:
        return story_id in self._cancel

    def _run(self, story: Story, settings: Settings, services: Services) -> None:
        def emit(stage: Stage, message: str) -> None:
            story.events.append(ProgressEvent(stage=stage, message=message))
            self.store.save(story)

        def save_research(research: ResearchBundle) -> None:
            story.research = research
            self.store.save(story)

        try:
            result = run_story(
                story.brief, settings, services, run_id=story.id, emit=emit,
                cancelled=self._cancel[story.id].is_set, save_research=save_research,
            )
            story.research, story.draft = result.research, result.draft
            story.original_draft = result.draft.model_copy(deep=True)
            story.evaluation = result.evaluation
            story.status = "complete"
        except RunCancelled:
            story.status = "cancelled"
        except AgentError as error:
            log.warning("Story %s failed: %s", story.id, error.kind)
            story.status, story.error = "failed", error.as_story_error()
        except Exception as error:
            # Log where it broke but not the message, which can quote a URL that contains a key.
            trace = "".join(traceback.format_tb(error.__traceback__))
            log.error("Story %s failed: %s\n%s", story.id, type(error).__name__, trace)
            story.status = "failed"
            story.error = StoryError(
                kind="unexpected",
                message="Something went wrong inside the app.",
                hint=f"Run the story again. If it keeps happening, report the error “{type(error).__name__}”.",
            )
        finally:
            # Save before the job disappears, so a reader never sees neither.
            try:
                self.store.save(story)
            finally:
                self._cancel.pop(story.id, None)
