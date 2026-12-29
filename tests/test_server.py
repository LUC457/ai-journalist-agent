import base64

import pytest
from conftest import finish

from journalist_agent import demo
from journalist_agent.errors import AgentError
from journalist_agent.schemas import Story, StoryBrief

BRIEF = {"topic": "Why ferries are going electric"}


def demo_backed(brief, settings):
    return demo.demo_services(0)


@pytest.mark.parametrize("path", ["/", "/stories", "/quality", "/settings", "/guide", "/api/health"])
def test_pages_load_when_empty(client, path):
    assert client.get(path).status_code == 200


def test_unknown_pages(client):
    page = client.get("/nope")
    assert page.status_code == 404 and "does not exist" in page.text
    assert client.get("/stories/nope").status_code == 404
    assert client.get("/api/stories/nope").json()["error"]["message"]


def test_live_story_from_form_to_page(make_client):
    client = make_client(services=demo_backed)
    started = client.post("/api/stories", json=BRIEF)
    assert started.status_code == 201
    state = finish(client, started.json()["id"])
    assert state["status"] == "complete" and all(row["state"] == "done" for row in state["progress"])
    page = client.get(started.json()["url"]).text
    assert "11 of 13 statements hold up" in page and "Demo story." not in page
    assert "11 of 13" in client.get("/quality").text


@pytest.mark.parametrize(("change", "field"), [
    ({"topic": "   "}, "topic"),
    ({"topic": "ferries"}, "topic"),
    ({"topic": "12 !! ??"}, "topic"),
    ({"topic": "a b " * 200}, "topic"),
    ({"source_urls": ["not a link"]}, "source_urls"),
    ({"source_urls": ["https://a.example"] * 6}, "source_urls"),
    ({"target_word_count": 5000}, "target_word_count"),
    ({"format": "Poem"}, "format"),
])
def test_bad_briefs_name_the_field(client, change, field):
    response = client.post("/api/stories", json={**BRIEF, **change})
    assert response.status_code == 422
    assert set(response.json()["error"]["fields"]) == {field}


def test_topic_in_a_language_without_spaces():
    assert StoryBrief(topic="東京の電気フェリー計画").topic


def test_missing_keys_are_explained_and_no_story_is_left_behind(make_client, settings):
    bare = settings.model_copy(update={"google_api_key": None, "serpapi_api_key": None})
    client = make_client(settings=bare)
    response = client.post("/api/stories", json=BRIEF)
    assert response.status_code == 409 and response.json()["error"]["kind"] == "missing_key"
    assert client.app.state.store.list() == []
    assert "Live stories need" in client.get("/").text


def test_failure_page_says_what_happened(make_client):
    def broken(brief, settings):
        services = demo.demo_services(0)

        class Search:
            def search(self, query):
                raise AgentError("invalid_key", "SerpAPI rejected the search key.", "Check the key in Settings.")
        services.search = Search()
        return services
    client = make_client(services=broken)
    story_id = client.post("/api/stories", json=BRIEF).json()["id"]
    assert finish(client, story_id)["status"] == "failed"
    page = client.get(f"/stories/{story_id}").text
    assert "SerpAPI rejected the search key." in page and "Open Settings" in page
    assert BRIEF["topic"] in client.get(f"/?again={story_id}").text


def test_unexpected_error_is_contained(make_client, caplog):
    leak = "https://serpapi.com?api_key=SECRET"

    def broken(brief, settings):
        services = demo.demo_services(0)

        def scraper(url, **_):
            raise RuntimeError(leak)
        services.scraper = scraper
        return services
    client = make_client(services=broken)
    story_id = client.post("/api/stories", json=BRIEF).json()["id"]
    finish(client, story_id)
    assert "SECRET" not in client.get(f"/stories/{story_id}").text and "SECRET" not in caplog.text


def test_stop_then_delete(make_client):
    client = make_client(demo_delay=0.3)
    story_id = client.post("/api/demo", json={}).json()["id"]
    assert client.request("DELETE", f"/api/stories/{story_id}", json={}).status_code == 409
    assert client.post(f"/api/stories/{story_id}/cancel", json={}).json() == {"stopping": True}
    assert finish(client, story_id)["status"] == "cancelled"
    assert "You stopped this story" in client.get(f"/stories/{story_id}").text
    assert client.request("DELETE", f"/api/stories/{story_id}", json={}).status_code == 200
    assert client.get(f"/stories/{story_id}").status_code == 404


def test_limits(make_client, settings):
    client = make_client(demo_delay=0.3, settings=settings.model_copy(update={"max_concurrent_runs": 1}))
    first = client.post("/api/demo", json={}).json()["id"]
    assert client.post("/api/demo", json={}).status_code == 409
    client.post(f"/api/stories/{first}/cancel", json={})
    finish(client, first)

    hourly = make_client(services=demo_backed, settings=settings.model_copy(update={"max_runs_per_hour": 1}))
    finish(hourly, hourly.post("/api/stories", json=BRIEF).json()["id"])
    assert hourly.post("/api/stories", json=BRIEF).status_code == 429


def test_edit_recheck_and_restore(client, demo_story):
    path = f"/api/stories/{demo_story}"
    draft = client.app.state.store.get(demo_story).draft
    body = draft.body_markdown.replace("The sea wall cannot wait", "The sea wall will not wait")
    body = body.replace("1.7 million last year", "1.9 million last year")
    saved = client.put(f"{path}/article", json={"headline": "New headline here", "summary": draft.summary, "body": body})
    assert saved.status_code == 200
    edited = client.app.state.store.get(demo_story)
    assert edited.draft.headline == "New headline here"
    states = {c.id: c.state for c in edited.draft.claims}
    assert states["c6"] == "changed" and states["c7"] == "changed"
    assert any(c.origin == "check" and "1.9 million" in c.reasons[0] for c in edited.draft.claims)
    assert "Go back to the agent" in client.get(f"/stories/{demo_story}").text

    client.post(f"{path}/restore", json={})
    assert client.app.state.store.get(demo_story).draft == edited.original_draft


@pytest.mark.parametrize("edit", [{"headline": "", "body": "x"}, {"headline": "x", "body": ""}])
def test_empty_edits_are_refused(client, demo_story, edit):
    assert client.put(f"/api/stories/{demo_story}/article", json=edit).status_code == 422


def test_signing_off_a_statement(client, demo_story):
    path = f"/api/stories/{demo_story}/claims"
    assert client.post(f"{path}/c7", json={"reviewed": True}).json() == {"open": 1}
    assert "Checked by you" in client.get(f"/stories/{demo_story}").text
    assert client.post(f"{path}/c7", json={"reviewed": False}).json() == {"open": 2}
    assert client.post(f"{path}/zz", json={"reviewed": True}).status_code == 404


def test_demo_is_always_labelled(client, demo_story):
    assert "invented" in client.get(f"/stories/{demo_story}").text
    for kind in ("md", "html"):
        assert "Demo story" in client.get(f"/api/stories/{demo_story}/export/{kind}").text
    assert "Nothing to measure yet" in client.get("/quality").text


def test_downloads(client, demo_story):
    for kind in ("md", "html", "docx"):
        response = client.get(f"/api/stories/{demo_story}/export/{kind}")
        assert response.status_code == 200 and f".{kind}" in response.headers["content-disposition"]
    assert client.get(f"/api/stories/{demo_story}/export/exe").status_code == 404


def test_runs_cut_off_by_a_restart_are_closed(client, make_client):
    client.app.state.store.save(Story(id="cut", brief=StoryBrief(**BRIEF)))
    assert make_client().get("/api/stories/cut").json()["status"] == "failed"


# --- Settings and protection


def test_keys_are_saved_but_never_sent_back(client, tmp_path):
    keys = {"google_api_key": "AIza-secret-1", "serpapi_api_key": "serp-secret-2"}
    assert client.put("/api/settings", json={**keys, "remember": True}).json() == {"model": True, "search": True}
    page = client.get("/settings").text
    assert "secret" not in page and "A key is saved" in page
    assert "AIza-secret-1" in (tmp_path / ".env").read_text()
    client.put("/api/settings", json={"google_api_key": "", "remember": True})
    assert "GOOGLE_API_KEY" not in (tmp_path / ".env").read_text()
    assert client.app.state.settings.google_api_key is None


def test_unremembered_keys_are_not_written(client, tmp_path):
    client.put("/api/settings", json={"google_api_key": "temp-key", "remember": False})
    assert not (tmp_path / ".env").exists()
    assert client.app.state.settings.google_api_key == "temp-key"


def test_key_cannot_inject_other_settings(client, tmp_path):
    client.put("/api/settings", json={"google_api_key": "x'\nHOST='0.0.0.0", "remember": True})
    from dotenv import dotenv_values
    assert set(dotenv_values(tmp_path / ".env")) == {"GOOGLE_API_KEY"}


def test_requests_from_other_websites_are_refused(client):
    assert client.post("/api/demo", json={}, headers={"origin": "https://evil.example"}).status_code == 403
    assert client.post("/api/demo", content="{}", headers={"content-type": "text/plain"}).status_code == 415
    assert client.get("/", headers={"host": "evil.example"}).status_code == 400
    assert client.post("/api/demo", json={}, headers={"origin": "http://localhost"}).status_code == 201


def test_large_requests_are_refused(client):
    assert client.post("/api/stories", json={"topic": "x" * 300_000}).status_code == 413


def test_security_headers(client):
    headers = client.get("/").headers
    assert "default-src 'self'" in headers["content-security-policy"]
    assert headers["x-content-type-options"] == "nosniff"


def test_password(make_client, settings):
    client = make_client(settings=settings.model_copy(update={"app_password": "open sesame"}))
    assert client.get("/").status_code == 401

    def login(password):
        return {"authorization": "Basic " + base64.b64encode(f"me:{password}".encode()).decode()}
    assert client.get("/", headers=login("wrong")).status_code == 401
    assert client.get("/", headers=login("open sesame")).status_code == 200


def test_app_refuses_to_be_public_without_a_password(monkeypatch, settings):
    from journalist_agent import __main__ as start
    monkeypatch.setattr(start, "get_settings", lambda: settings.model_copy(update={"host": "0.0.0.0"}))
    monkeypatch.setattr("sys.argv", ["app"])
    with pytest.raises(SystemExit) as stopped:
        start.main()
    assert "APP_PASSWORD" in str(stopped.value)
