import time

import pytest
from fastapi.testclient import TestClient

from journalist_agent.config import Settings
from journalist_agent.server import create_app


@pytest.fixture
def settings(tmp_path):
    return Settings(
        _env_file=None, google_api_key="test-gemini", serpapi_api_key="test-serp",
        data_dir=tmp_path / "data", retry_backoff_seconds=0.001, retry_max_backoff_seconds=0.002,
    )


@pytest.fixture
def make_client(settings, tmp_path):
    def build(**options):
        config = options.pop("settings", settings)
        app = create_app(
            config, demo_delay=options.pop("demo_delay", 0), env_file=tmp_path / ".env",
            legacy_log=tmp_path / "runs.jsonl", **options,
        )
        return TestClient(app, base_url="http://localhost")

    return build


@pytest.fixture
def client(make_client):
    return make_client()


def finish(client, story_id, timeout=10):
    """Wait for a background run to end and return its final state."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        state = client.get(f"/api/stories/{story_id}").json()
        if state["status"] != "running" and not client.app.state.runner.is_running(story_id):
            return state
        time.sleep(0.02)
    raise AssertionError("The story did not finish in time.")


@pytest.fixture
def demo_story(client):
    story_id = client.post("/api/demo", json={}).json()["id"]
    assert finish(client, story_id)["status"] == "complete"
    return story_id
