"""Google results through SerpAPI."""

from typing import Any, Protocol

import httpx

from journalist_agent.config import Settings
from journalist_agent.errors import AgentError, with_retry

BASE_URL = "https://serpapi.com"


class SearchEngine(Protocol):
    def search(self, query: str) -> list[dict[str, Any]]: ...


class SerpApiSearch:
    def __init__(self, settings: Settings, *, transport: httpx.BaseTransport | None = None) -> None:
        if not settings.serpapi_api_key:
            raise AgentError(
                "missing_key", "A SerpAPI key is needed to search the web.", "Add one in Settings."
            )
        self.settings = settings
        self._client = httpx.Client(
            base_url=BASE_URL, timeout=settings.request_timeout_seconds * 2, transport=transport
        )

    def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        # The key travels in the URL, so exception text (which quotes the URL) is never shown.
        try:
            response = self._client.get(
                path, params={**params, "api_key": self.settings.serpapi_api_key}
            )
        except httpx.HTTPError:
            raise AgentError(
                "offline",
                "The app could not reach SerpAPI.",
                "Check the internet connection and try again.",
                retryable=True,
            ) from None
        try:
            data = response.json()
        except ValueError:
            data = {}
        if not isinstance(data, dict):
            data = {}
        detail = str(data.get("error") or "").lower()

        if response.status_code == 401 or "invalid api key" in detail:
            raise AgentError(
                "invalid_key",
                "SerpAPI rejected the search key.",
                "Check the key in Settings. It should come from your SerpAPI dashboard.",
            )
        if response.status_code == 429 or "run out of searches" in detail:
            exhausted = "run out" in detail
            raise AgentError(
                "quota",
                "The SerpAPI plan has no searches left."
                if exhausted
                else "SerpAPI is limiting requests right now.",
                "Check your SerpAPI plan, or paste source links into the brief instead.",
                retryable=not exhausted,
            )
        if response.status_code >= 500:
            raise AgentError(
                "unavailable", "SerpAPI is not responding right now.", "Try again shortly.",
                retryable=True,
            )
        if response.status_code >= 400:
            raise AgentError(
                "rejected", f"SerpAPI refused the search (code {response.status_code}).", ""
            )
        return data

    def search(self, query: str) -> list[dict[str, Any]]:
        # "No results" also arrives in SerpAPI's error field, with status 200. It is not a failure.
        data = with_retry(
            lambda: self._get("/search.json", {"engine": "google", "q": query}), self.settings
        )
        results = data.get("organic_results")
        return [item for item in results if isinstance(item, dict)] if isinstance(results, list) else []

    def check_connection(self) -> str:
        """Read the account page, which does not use up a search."""
        left = self._get("/account.json", {}).get("total_searches_left")
        return f"{left:,} searches left" if isinstance(left, int) else "Key accepted"
