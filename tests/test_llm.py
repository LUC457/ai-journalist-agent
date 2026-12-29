"""The real Gemini library talking to a stand-in server on this computer."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from journalist_agent.errors import AgentError
from journalist_agent.llm import GeminiModel, parse_structured
from journalist_agent.schemas import EditorReview, JudgeScores, PlannedQueries, WrittenArticle


@pytest.fixture
def gemini(settings):
    replies, requests = [], []

    class Handler(BaseHTTPRequestHandler):
        def _reply(self):
            size = int(self.headers.get("content-length") or 0)
            requests.append((self.path, dict(self.headers), json.loads(self.rfile.read(size) or "{}")))
            status, body = replies.pop(0) if len(replies) > 1 else replies[0]
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_POST = do_GET = _reply

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    model = GeminiModel(settings, base_url=f"http://127.0.0.1:{server.server_port}")
    yield model, replies, requests
    server.shutdown()
    server.server_close()


def says(text):
    return 200, {"candidates": [{"content": {"role": "model", "parts": [{"text": text}]}, "finishReason": "STOP"}]}


def failure(code, message="x"):
    return code, {"error": {"code": code, "message": message, "status": "X"}}


def ask(model, schema=PlannedQueries):
    return model.generate(task="plan", instructions=["Be brief"], payload={"topic": "ferries"}, schema=schema)


def test_request_and_answer(gemini, settings):
    model, replies, requests = gemini
    replies.append(says('{"queries": ["a", "b"]}'))
    assert ask(model).queries == ["a", "b"]
    path, headers, body = requests[0]
    assert settings.gemini_model_id in path and "test-gemini" not in path
    assert {k.lower(): v for k, v in headers.items()}["x-goog-api-key"] == "test-gemini"
    assert body["generationConfig"]["responseMimeType"] == "application/json"
    assert "tools" not in body
    assert json.loads(body["contents"][0]["parts"][0]["text"]) == {"topic": "ferries"}


@pytest.mark.parametrize("schema", [WrittenArticle, EditorReview, JudgeScores])
def test_every_schema_is_accepted_by_the_library(gemini, schema):
    model, replies, requests = gemini
    replies.append(failure(400))
    with pytest.raises(AgentError):
        ask(model, schema)
    sent = requests[0][2]["generationConfig"]["responseSchema"]
    assert set(sent["properties"]) == set(schema.model_fields)


def test_rate_limit_is_retried_until_it_clears(gemini):
    model, replies, requests = gemini
    replies.extend([failure(429), failure(503), says('{"queries": ["a"]}')])
    assert ask(model).queries == ["a"]
    assert len(requests) == 3


@pytest.mark.parametrize(("code", "message", "kind", "calls"), [
    (400, "API key not valid. Please pass a valid API key.", "invalid_key", 1),
    (403, "denied", "invalid_key", 1),
    (404, "no such model", "bad_model", 1),
    (429, "quota", "quota", 4),
    (500, "oops", "unavailable", 4),
    (400, "bad schema", "rejected", 1),
])
def test_failures_are_explained(gemini, code, message, kind, calls):
    model, replies, requests = gemini
    replies.append(failure(code, message))
    with pytest.raises(AgentError) as caught:
        ask(model)
    assert caught.value.kind == kind and caught.value.hint
    assert len(requests) == calls


def test_unreadable_answer_is_tried_again(gemini):
    model, replies, requests = gemini
    replies.extend([says("Sorry, here you go:"), says('```json\n{"queries": ["a"]}\n```')])
    assert ask(model).queries == ["a"] and len(requests) == 2


def test_blocked_answer(gemini):
    model, replies, _ = gemini
    replies.append((200, {"promptFeedback": {"blockReason": "SAFETY"}}))
    with pytest.raises(AgentError) as caught:
        ask(model)
    assert caught.value.kind == "refused"


def test_unreachable_server_is_explained(settings):
    model = GeminiModel(settings.model_copy(update={"rate_limit_retries": 0}), base_url="http://127.0.0.1:9")
    with pytest.raises(AgentError) as caught:
        ask(model)
    assert caught.value.kind in {"offline", "timeout"}


def test_connection_check(gemini):
    model, replies, requests = gemini
    replies.append((200, {"name": "models/x", "displayName": "Gemini X"}))
    assert model.check_connection() == "Gemini X" and "generateContent" not in requests[0][0]


def test_parse_rejects_missing_fields():
    with pytest.raises(AgentError):
        parse_structured('{"queries": 5}', PlannedQueries)
