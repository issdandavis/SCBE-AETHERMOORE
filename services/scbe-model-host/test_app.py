from __future__ import annotations

import logging

from fastapi.testclient import TestClient

from app import MODEL_ID, MODEL_REVISION, MODEL_SHA256, Settings, create_app


TOKEN = "test-token-that-is-longer-than-thirty-two-characters"


class FakeRuntime:
    phase = "ready"
    error_code = None
    ready = True

    def load(self) -> None:
        self.phase = "ready"

    def generate(self, messages, max_tokens, temperature, top_p, stop):
        assert messages[-1]["content"] == "write a safe parser"
        assert max_tokens == 32
        return {
            "choices": [
                {
                    "message": {"role": "assistant", "content": "def parse(value):\n    return value"},
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": 4, "completion_tokens": 8, "total_tokens": 12},
        }


def make_client(**settings_overrides) -> TestClient:
    settings = Settings(gateway_token=TOKEN, **settings_overrides)
    return TestClient(create_app(settings=settings, runtime=FakeRuntime()))


def test_public_health_contains_no_credential() -> None:
    with make_client() as client:
        response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json()["ok"] is True
    assert response.json()["revision"] == MODEL_REVISION
    assert TOKEN not in response.text


def test_private_routes_require_exact_key() -> None:
    with make_client() as client:
        assert client.get("/v1/models").status_code == 401
        assert client.get("/v1/models", headers={"X-SCBE-Key": "wrong"}).status_code == 401
        response = client.get("/v1/models", headers={"X-SCBE-Key": TOKEN})
    assert response.status_code == 200
    assert response.json()["data"][0]["sha256"] == MODEL_SHA256


def test_missing_gateway_key_fails_closed() -> None:
    app = create_app(settings=Settings(gateway_token=""), runtime=FakeRuntime())
    with TestClient(app) as client:
        response = client.get("/v1/models", headers={"X-SCBE-Key": TOKEN})
    assert response.status_code == 503


def test_chat_returns_integrity_receipt_without_logging_prompt(caplog) -> None:
    caplog.set_level(logging.INFO)
    payload = {
        "model": MODEL_ID,
        "messages": [{"role": "user", "content": "write a safe parser"}],
        "max_tokens": 32,
    }
    with make_client() as client:
        response = client.post(
            "/v1/chat/completions",
            headers={"X-SCBE-Key": TOKEN},
            json=payload,
        )
    assert response.status_code == 200
    body = response.json()
    assert body["model"] == MODEL_ID
    assert body["scbe_receipt"]["model_revision"] == MODEL_REVISION
    assert body["scbe_receipt"]["model_sha256"] == MODEL_SHA256
    assert body["scbe_receipt"]["request_sha256"]
    assert "write a safe parser" not in caplog.text


def test_unknown_model_and_streaming_are_rejected() -> None:
    headers = {"X-SCBE-Key": TOKEN}
    base = {"messages": [{"role": "user", "content": "write a safe parser"}]}
    with make_client() as client:
        unknown = client.post(
            "/v1/chat/completions", headers=headers, json={**base, "model": "other"}
        )
        streaming = client.post(
            "/v1/chat/completions", headers=headers, json={**base, "stream": True}
        )
    assert unknown.status_code == 404
    assert streaming.status_code == 400


def test_cors_is_exact_and_never_wildcard() -> None:
    allowed = "https://console.example.test"
    with make_client(allowed_origins=(allowed,)) as client:
        accepted = client.options(
            "/v1/chat/completions",
            headers={
                "Origin": allowed,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "X-SCBE-Key",
            },
        )
        rejected = client.options(
            "/v1/chat/completions",
            headers={
                "Origin": "https://attacker.example",
                "Access-Control-Request-Method": "POST",
            },
        )
    assert accepted.status_code == 200
    assert accepted.headers["access-control-allow-origin"] == allowed
    assert rejected.headers.get("access-control-allow-origin") is None
