"""CORS policy for the deployed api.main app (Render/Procfile/Dockerfile.api)."""

import pytest

pytest.importorskip("_cffi_backend", reason="cffi backend unavailable — cryptography will panic")

from fastapi.testclient import TestClient  # noqa: E402

from api import main as api_main  # noqa: E402


def _preflight(origin: str):
    client = TestClient(api_main.app)
    return client.options(
        "/v1/health",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "SCBE_api_key",
        },
    )


def test_untrusted_origin_is_not_reflected_or_credentialed() -> None:
    response = _preflight("https://evil.example")

    assert response.headers.get("access-control-allow-origin") is None
    assert response.headers.get("access-control-allow-credentials") is None


def test_first_party_origin_is_allowed_without_credentials() -> None:
    response = _preflight("https://aethermoore.com")

    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == "https://aethermoore.com"
    assert response.headers.get("access-control-allow-credentials") is None


def test_env_override_ignores_wildcard(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SCBE_CORS_ORIGINS", "*")
    assert api_main._cors_allowed_origins() == list(api_main.DEFAULT_CORS_ORIGINS)

    monkeypatch.setenv("SCBE_CORS_ORIGINS", "https://a.example, https://b.example")
    assert api_main._cors_allowed_origins() == ["https://a.example", "https://b.example"]
