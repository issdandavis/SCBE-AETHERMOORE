from __future__ import annotations

import json
import urllib.error
from pathlib import Path

import pytest

import client


class FakeResponse:
    def __init__(self, payload: dict) -> None:
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def read(self) -> bytes:
        return json.dumps(self.payload).encode("utf-8")


def test_headers_use_private_space_and_gateway_credentials(monkeypatch, tmp_path: Path) -> None:
    key_file = tmp_path / "key"
    key_file.write_text("g" * 40, encoding="utf-8")
    monkeypatch.setenv("HF_TOKEN", "hf-test")
    captured = {}

    def fake_open(request, timeout):
        captured["authorization"] = request.get_header("X-hf-authorization")
        captured["gateway"] = request.get_header("X-scbe-key")
        captured["timeout"] = timeout
        return FakeResponse({"ok": True})

    monkeypatch.setattr(client.urllib.request, "urlopen", fake_open)
    result = client._request(
        "https://private.example",
        "/v1/models",
        key_file=key_file,
        include_gateway_key=True,
    )
    assert result == {"ok": True}
    assert captured == {
        "authorization": "Bearer hf-test",
        "gateway": "g" * 40,
        "timeout": 240.0,
    }


def test_http_errors_do_not_echo_provider_body(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("HF_TOKEN", "hf-test")

    def fail(*_args, **_kwargs):
        raise urllib.error.HTTPError(
            "https://private.example", 401, "secret provider message", {}, None
        )

    monkeypatch.setattr(client.urllib.request, "urlopen", fail)
    with pytest.raises(client.ClientError, match="HTTP 401") as raised:
        client._request("https://private.example", "/healthz", key_file=tmp_path / "none")
    assert "secret provider message" not in str(raised.value)


def test_cli_rejects_non_https_endpoint() -> None:
    with pytest.raises(client.ClientError, match="HTTPS"):
        client.run(["--url", "http://localhost:7860", "health"])
