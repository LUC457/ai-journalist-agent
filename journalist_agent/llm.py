"""Gemini, reduced to one operation: send a task, get a validated object back."""

import json
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel, ValidationError

from journalist_agent.config import Settings
from journalist_agent.errors import AgentError, with_retry

ModelT = TypeVar("ModelT", bound=BaseModel)


class LanguageModel(Protocol):
    def generate(
        self, *, task: str, instructions: list[str], payload: dict[str, Any], schema: type[ModelT]
    ) -> ModelT: ...


def parse_structured(text: str | None, schema: type[ModelT]) -> ModelT:
    candidate = (text or "").strip()
    if candidate.startswith("```"):
        candidate = candidate.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
    try:
        return schema.model_validate_json(candidate)
    except ValidationError as error:
        raise AgentError(
            "bad_output",
            "Gemini returned an answer the app could not read.",
            "Run the story again. If it keeps happening, choose a stronger model in Settings.",
            retryable=True,
        ) from error


def explain_status(code: int, message: str, model_id: str) -> AgentError:
    """Turn a Gemini status code into something the user can act on."""
    lowered = message.lower()
    if code in {401, 403} or "api key not valid" in lowered or "api_key_invalid" in lowered:
        return AgentError(
            "invalid_key",
            "Google rejected the Gemini API key.",
            "Check the key in Settings. It should come from Google AI Studio.",
        )
    if code == 404:
        return AgentError(
            "bad_model",
            f"Google does not offer a model called “{model_id}” to this key.",
            "Choose another model in Settings.",
        )
    if code == 429:
        return AgentError(
            "quota",
            "The Gemini key has reached its usage limit.",
            "Wait a minute and try again, or check the key's quota in Google AI Studio.",
            retryable=True,
        )
    if code in {408, 500, 502, 503, 504}:
        return AgentError(
            "unavailable",
            "Gemini is not responding right now.",
            "Try again in a few minutes.",
            retryable=True,
        )
    return AgentError(
        "rejected",
        f"Gemini could not process the request (code {code}).",
        "Try a different model in Settings.",
    )


class GeminiModel:
    def __init__(self, settings: Settings, *, base_url: str | None = None) -> None:
        if not settings.google_api_key:
            raise AgentError(
                "missing_key", "A Gemini API key is needed to write a story.", "Add one in Settings."
            )
        from google import genai
        from google.genai import types

        self.settings = settings
        self._types = types
        self._client = genai.Client(
            api_key=settings.google_api_key,
            vertexai=False,
            http_options=types.HttpOptions(
                base_url=base_url,
                timeout=settings.model_timeout_seconds * 1000,
                # Retries happen once, in with_retry, so waits do not multiply.
                retry_options=types.HttpRetryOptions(attempts=1),
            ),
        )

    def _call(self, operation: Any) -> Any:
        from google.genai import errors

        try:
            return operation()
        except errors.APIError as error:
            raise explain_status(
                int(error.code or 0), str(error.message or ""), self.settings.gemini_model_id
            ) from error
        except AgentError:
            raise
        except Exception as error:  # The SDK lets its HTTP library's connection errors through.
            name = type(error).__name__
            if "Timeout" in name:
                raise AgentError(
                    "timeout", "Gemini took too long to answer.", "Try again.", retryable=True
                ) from error
            if "Connect" in name or "Network" in name or "Protocol" in name:
                raise AgentError(
                    "offline",
                    "The app could not reach Google.",
                    "Check the internet connection and try again.",
                    retryable=True,
                ) from error
            raise

    def generate(
        self, *, task: str, instructions: list[str], payload: dict[str, Any], schema: type[ModelT]
    ) -> ModelT:
        config = self._types.GenerateContentConfig(
            system_instruction="\n".join(f"- {line}" for line in instructions),
            response_mime_type="application/json",
            response_schema=schema,
        )
        contents = json.dumps(payload, ensure_ascii=False)

        def attempt() -> ModelT:
            response = self._call(
                lambda: self._client.models.generate_content(
                    model=self.settings.gemini_model_id, contents=contents, config=config
                )
            )
            if not response.text:
                raise AgentError(
                    "refused",
                    "Gemini declined to answer this request.",
                    "Its safety filters may have been triggered. Rephrase the topic and try again.",
                )
            return parse_structured(response.text, schema)

        return with_retry(attempt, self.settings)

    def check_connection(self) -> str:
        """Look up the configured model. This costs nothing."""
        model = self._call(
            lambda: self._client.models.get(model=self.settings.gemini_model_id)
        )
        return str(model.display_name or self.settings.gemini_model_id)
