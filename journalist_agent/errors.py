"""Failures a user can act on. Provider responses never reach the user unfiltered."""

import random
import time
from collections.abc import Callable
from typing import TypeVar

from journalist_agent.config import Settings
from journalist_agent.schemas import StoryError

T = TypeVar("T")


class AgentError(RuntimeError):
    """Something stopped the run. `message` says what, `hint` says what to do next."""

    def __init__(self, kind: str, message: str, hint: str = "", *, retryable: bool = False) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.hint = hint
        self.retryable = retryable

    def as_story_error(self) -> StoryError:
        return StoryError(kind=self.kind, message=self.message, hint=self.hint)


class RunCancelled(Exception):
    """The user stopped the run."""


def with_retry(
    operation: Callable[[], T],
    settings: Settings,
    *,
    sleep: Callable[[float], None] = time.sleep,
    jitter: Callable[[], float] = random.random,
) -> T:
    """Retry only errors marked retryable, waiting longer each time."""
    attempt = 0
    while True:
        try:
            return operation()
        except AgentError as error:
            if not error.retryable or attempt >= settings.rate_limit_retries:
                raise
            delay = min(
                settings.retry_max_backoff_seconds, settings.retry_backoff_seconds * (2**attempt)
            )
            sleep(delay + jitter() * min(delay * 0.1, 1.0))
            attempt += 1
