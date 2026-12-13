"""Auth, destination, and rate-limit checks for AetherBrowser /v1/polly routes.

The Twilio client is replaced in-process. These tests must not dial a real number.
"""

from __future__ import annotations

from typing import Any, Optional

import pytest
from fastapi.testclient import TestClient

from scripts.aetherbrowser import api_server

pytestmark = [pytest.mark.security, pytest.mark.unit, pytest.mark.api]

_TOKEN = "expected-token"
_VALID_PHONE = "+14155550100"
_POLLY_ROUTES: tuple[tuple[str, str, Optional[dict[str, str]]], ...] = (
    ("post", "/v1/polly/call", {"phone": _VALID_PHONE}),
    ("post", "/v1/polly/chat", {"message": "hello"}),
    ("post", "/v1/polly/respond", {"text": "hello"}),
    ("get", "/v1/polly/context", None),
    ("post", "/v1/polly/search", {"query": "hello"}),
    ("post", "/v1/polly/delegate", {"text": "hello"}),
    ("post", "/v1/polly/email", {"to": "a@example.com", "subject": "s", "body": "b"}),
    ("post", "/v1/polly/slack", {"message": "hello"}),
)
_MALFORMED_PHONES = (
    "14155550100",
    "+014155550100",
    "+1 (415) 555-0100",
    "+1-415-555-0100",
    "+14155550100 ",
    " +14155550100",
    "",
    "+1234567890123456",
    "+1",
    "tel:+14155550100",
    "+14155550100;ext=1",
    "＋14155550100",
    "+１４１５５５５０１００",
)


class _FakeCall:
    sid = "CA_FAKE_SID"
    status = "queued"


class _FakeCalls:
    def __init__(self) -> None:
        self.created: list[dict[str, str]] = []

    def create(self, *, to: str, from_: str, twiml: str) -> _FakeCall:
        self.created.append({"to": to, "from_": from_, "twiml": twiml})
        return _FakeCall()


class _FakeTwilioClient:
    def __init__(self, account_sid: str, auth_token: str) -> None:
        self.account_sid = account_sid
        self.auth_token = auth_token
        self.calls = _FakeCalls()


class _TwilioRecorder:
    def __init__(self) -> None:
        self.built: list[_FakeTwilioClient] = []

    def __call__(self, account_sid: str, auth_token: str) -> _FakeTwilioClient:
        client = _FakeTwilioClient(account_sid, auth_token)
        self.built.append(client)
        return client

    @property
    def calls(self) -> list[dict[str, str]]:
        placed: list[dict[str, str]] = []
        for client in self.built:
            placed.extend(client.calls.created)
        return placed


def _request(
    client: TestClient,
    method: str,
    path: str,
    body: Optional[dict[str, str]],
    headers: Optional[dict[str, str]] = None,
) -> Any:
    if method == "get":
        return client.get(path, headers=headers)
    return client.post(path, json=body, headers=headers)


def _enable_twilio(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TWILIO_ACCOUNT_SID", "AC_TEST")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "auth-test")
    monkeypatch.setenv("TWILIO_PHONE_NUMBER", "+15005550006")
    monkeypatch.setenv("BUSINESS_PHONE_NUMBER", "+15005550001")


@pytest.fixture
def twilio_recorder(monkeypatch: pytest.MonkeyPatch) -> _TwilioRecorder:
    recorder = _TwilioRecorder()
    monkeypatch.setattr(api_server, "_twilio_voice_client", recorder)
    return recorder


@pytest.fixture(autouse=True)
def _isolate_polly(monkeypatch: pytest.MonkeyPatch, twilio_recorder: _TwilioRecorder) -> None:
    for name in (
        "SCBE_OPS_ADMIN_TOKEN",
        "SCBE_RUNTIME_GATE_ADMIN_TOKEN",
        "SCBE_POLLY_CORS_ORIGINS",
        "SCBE_POLLY_CALL_IP_LIMIT",
        "SCBE_POLLY_CALL_IP_WINDOW_SECONDS",
        "SCBE_POLLY_CALL_GLOBAL_LIMIT",
        "SCBE_POLLY_CALL_GLOBAL_WINDOW_SECONDS",
        "TWILIO_ACCOUNT_SID",
        "TWILIO_AUTH_TOKEN",
        "TWILIO_PHONE_NUMBER",
        "BUSINESS_PHONE_NUMBER",
    ):
        monkeypatch.delenv(name, raising=False)
    api_server.reset_polly_call_rate_limits()
    yield
    api_server.reset_polly_call_rate_limits()


@pytest.fixture
def client() -> Any:
    with TestClient(api_server.app) as test_client:
        yield test_client


def test_polly_routes_fail_closed_without_admin_token(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    twilio_recorder: _TwilioRecorder,
) -> None:
    _enable_twilio(monkeypatch)
    for method, path, body in _POLLY_ROUTES:
        response = _request(client, method, path, body)
        assert response.status_code == 403, path
        assert response.json() == {"detail": "operator endpoints disabled (set SCBE_OPS_ADMIN_TOKEN to enable)"}
    assert twilio_recorder.built == []


def test_polly_routes_reject_wrong_admin_token(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    twilio_recorder: _TwilioRecorder,
) -> None:
    monkeypatch.setenv("SCBE_OPS_ADMIN_TOKEN", _TOKEN)
    _enable_twilio(monkeypatch)
    headers = {"X-Admin-Token": "wrong-token"}
    for method, path, body in _POLLY_ROUTES:
        response = _request(client, method, path, body, headers)
        assert response.status_code == 401, path
        assert response.json() == {"detail": "invalid or missing X-Admin-Token"}
    assert twilio_recorder.built == []


def test_polly_call_accepts_runtime_gate_token_fallback(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    twilio_recorder: _TwilioRecorder,
) -> None:
    monkeypatch.setenv("SCBE_RUNTIME_GATE_ADMIN_TOKEN", "runtime-token")
    response = client.post(
        "/v1/polly/call",
        json={"phone": "not-a-number"},
        headers={"X-Admin-Token": "runtime-token"},
    )
    assert response.status_code == 400
    assert twilio_recorder.built == []


@pytest.mark.parametrize("phone", _MALFORMED_PHONES)
def test_malformed_destination_is_400(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    twilio_recorder: _TwilioRecorder,
    phone: str,
) -> None:
    monkeypatch.setenv("SCBE_OPS_ADMIN_TOKEN", _TOKEN)
    _enable_twilio(monkeypatch)
    response = client.post(
        "/v1/polly/call",
        json={"phone": phone},
        headers={"X-Admin-Token": _TOKEN},
    )
    assert response.status_code == 400
    assert response.json() == {"detail": "destination phone must be strict E.164"}
    assert twilio_recorder.built == []


def test_authorized_e164_call_reaches_mocked_twilio_client(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    twilio_recorder: _TwilioRecorder,
) -> None:
    monkeypatch.setenv("SCBE_OPS_ADMIN_TOKEN", _TOKEN)
    _enable_twilio(monkeypatch)
    response = client.post(
        "/v1/polly/call",
        json={"phone": _VALID_PHONE, "name": "Ada"},
        headers={"X-Admin-Token": _TOKEN},
    )
    assert response.status_code == 200
    assert response.json() == {"ok": True, "data": {"call_sid": "CA_FAKE_SID", "status": "queued"}}
    assert len(twilio_recorder.built) == 1
    assert twilio_recorder.built[0].account_sid == "AC_TEST"
    assert twilio_recorder.built[0].auth_token == "auth-test"
    assert twilio_recorder.calls == [
        {
            "to": _VALID_PHONE,
            "from_": "+15005550006",
            "twiml": "<Response><Dial>+15005550001</Dial></Response>",
        }
    ]


def test_per_ip_rate_limit_returns_429_and_does_not_dial(
    monkeypatch: pytest.MonkeyPatch,
    twilio_recorder: _TwilioRecorder,
) -> None:
    monkeypatch.setenv("SCBE_OPS_ADMIN_TOKEN", _TOKEN)
    monkeypatch.setenv("SCBE_POLLY_CALL_IP_LIMIT", "1")
    monkeypatch.setenv("SCBE_POLLY_CALL_GLOBAL_LIMIT", "10")
    _enable_twilio(monkeypatch)
    headers = {"X-Admin-Token": _TOKEN}
    body = {"phone": _VALID_PHONE}
    with TestClient(api_server.app, client=("203.0.113.10", 50000)) as first:
        assert first.post("/v1/polly/call", json=body, headers=headers).status_code == 200
        blocked = first.post("/v1/polly/call", json=body, headers=headers)
    with TestClient(api_server.app, client=("203.0.113.11", 50000)) as second:
        allowed = second.post("/v1/polly/call", json=body, headers=headers)
    assert blocked.status_code == 429
    assert blocked.json() == {"detail": "rate limit exceeded"}
    assert int(blocked.headers["retry-after"]) >= 1
    assert allowed.status_code == 200
    assert len(twilio_recorder.calls) == 2


def test_global_rate_limit_returns_429_for_a_new_ip(
    monkeypatch: pytest.MonkeyPatch,
    twilio_recorder: _TwilioRecorder,
) -> None:
    monkeypatch.setenv("SCBE_OPS_ADMIN_TOKEN", _TOKEN)
    monkeypatch.setenv("SCBE_POLLY_CALL_IP_LIMIT", "10")
    monkeypatch.setenv("SCBE_POLLY_CALL_GLOBAL_LIMIT", "2")
    _enable_twilio(monkeypatch)
    headers = {"X-Admin-Token": _TOKEN}
    body = {"phone": _VALID_PHONE}
    statuses = []
    for host in ("203.0.113.21", "203.0.113.22", "203.0.113.23"):
        with TestClient(api_server.app, client=(host, 50000)) as caller:
            statuses.append(caller.post("/v1/polly/call", json=body, headers=headers).status_code)
    assert statuses == [200, 200, 429]
    assert len(twilio_recorder.calls) == 2


def test_rate_limit_window_expires(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    twilio_recorder: _TwilioRecorder,
) -> None:
    clock = {"now": 1_000.0}
    monkeypatch.setattr(api_server.time, "monotonic", lambda: clock["now"])
    monkeypatch.setenv("SCBE_OPS_ADMIN_TOKEN", _TOKEN)
    monkeypatch.setenv("SCBE_POLLY_CALL_IP_LIMIT", "1")
    monkeypatch.setenv("SCBE_POLLY_CALL_IP_WINDOW_SECONDS", "60")
    monkeypatch.setenv("SCBE_POLLY_CALL_GLOBAL_LIMIT", "100")
    _enable_twilio(monkeypatch)
    headers = {"X-Admin-Token": _TOKEN}
    body = {"phone": _VALID_PHONE}
    assert client.post("/v1/polly/call", json=body, headers=headers).status_code == 200
    clock["now"] = 1_030.0
    blocked = client.post("/v1/polly/call", json=body, headers=headers)
    assert blocked.status_code == 429
    clock["now"] = 1_060.0
    assert client.post("/v1/polly/call", json=body, headers=headers).status_code == 200
    assert len(twilio_recorder.calls) == 2


def test_malformed_number_does_not_consume_call_budget(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    twilio_recorder: _TwilioRecorder,
) -> None:
    monkeypatch.setenv("SCBE_OPS_ADMIN_TOKEN", _TOKEN)
    monkeypatch.setenv("SCBE_POLLY_CALL_IP_LIMIT", "1")
    monkeypatch.setenv("SCBE_POLLY_CALL_GLOBAL_LIMIT", "1")
    _enable_twilio(monkeypatch)
    headers = {"X-Admin-Token": _TOKEN}
    rejected = client.post("/v1/polly/call", json={"phone": "555-0100"}, headers=headers)
    allowed = client.post("/v1/polly/call", json={"phone": _VALID_PHONE}, headers=headers)
    assert rejected.status_code == 400
    assert allowed.status_code == 200
    assert len(twilio_recorder.calls) == 1


def test_polly_preflight_does_not_authorize_the_post(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    twilio_recorder: _TwilioRecorder,
) -> None:
    _enable_twilio(monkeypatch)
    preflight = client.options(
        "/v1/polly/call",
        headers={
            "Origin": "https://evil.example",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "x-admin-token, content-type",
        },
    )
    response = client.post("/v1/polly/call", json={"phone": _VALID_PHONE})
    assert response.status_code == 403
    assert "access-control-allow-origin" not in preflight.headers
    assert preflight.headers.get("access-control-allow-credentials") is None
    assert twilio_recorder.built == []


def test_polly_cors_does_not_reflect_arbitrary_origins(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SCBE_OPS_ADMIN_TOKEN", _TOKEN)
    monkeypatch.setenv("SCBE_POLLY_CORS_ORIGINS", "*")
    response = client.post(
        "/v1/polly/call",
        json={"phone": "bad"},
        headers={"Origin": "https://evil.example", "X-Admin-Token": _TOKEN},
    )
    assert response.status_code == 400
    assert "access-control-allow-origin" not in response.headers
    assert response.headers.get("access-control-allow-credentials") is None


def test_polly_cors_allows_only_configured_origins(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SCBE_OPS_ADMIN_TOKEN", _TOKEN)
    monkeypatch.setenv("SCBE_POLLY_CORS_ORIGINS", "https://ops.example, https://evil.example/path")
    denied = client.post(
        "/v1/polly/call",
        json={"phone": "bad"},
        headers={"Origin": "https://evil.example", "X-Admin-Token": _TOKEN},
    )
    allowed = client.post(
        "/v1/polly/call",
        json={"phone": "bad"},
        headers={"Origin": "https://ops.example", "X-Admin-Token": _TOKEN},
    )
    preflight = client.options(
        "/v1/polly/call",
        headers={
            "Origin": "https://ops.example",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    unauthenticated = client.post(
        "/v1/polly/call",
        json={"phone": _VALID_PHONE},
        headers={"Origin": "https://ops.example"},
    )
    assert "access-control-allow-origin" not in denied.headers
    assert allowed.headers["access-control-allow-origin"] == "https://ops.example"
    assert allowed.headers.get("access-control-allow-credentials") is None
    assert "x-admin-token" in allowed.headers["access-control-allow-headers"].lower()
    assert preflight.headers["access-control-allow-origin"] == "https://ops.example"
    assert "x-admin-token" in preflight.headers["access-control-allow-headers"].lower()
    assert preflight.headers.get("access-control-allow-credentials") is None
    assert unauthenticated.status_code == 401
    assert unauthenticated.json() == {"detail": "invalid or missing X-Admin-Token"}
    assert unauthenticated.headers["access-control-allow-origin"] == "https://ops.example"
    assert unauthenticated.headers.get("access-control-allow-credentials") is None


def test_non_polly_routes_keep_global_cors(client: TestClient) -> None:
    response = client.get("/api/health", headers={"Origin": "https://app.example"})
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "https://app.example"
    assert response.headers["access-control-allow-credentials"] == "true"
