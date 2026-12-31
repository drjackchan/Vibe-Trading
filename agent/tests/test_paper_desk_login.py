"""Trading desk login: Google session required, password login rejected."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import api_server


@pytest.fixture
def desk_client(tmp_path, monkeypatch):
    monkeypatch.setenv("VIBE_TRADING_HOME", str(tmp_path))
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-google-client-id")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "test-google-client-secret")
    monkeypatch.delenv("API_AUTH_KEY", raising=False)
    monkeypatch.delenv("VIBE_TRADING_API_KEY", raising=False)
    monkeypatch.delenv("PAPER_DESK_PASSWORD", raising=False)
    return TestClient(api_server.app, client=("127.0.0.1", 50000))


def _sign_in(client: TestClient, monkeypatch, email: str = "jackccy@gmail.com") -> None:
    started = client.get("/api/auth/google-start", follow_redirects=False)
    query = started.headers["location"].split("?", 1)[1]
    state = dict(part.split("=", 1) for part in query.split("&"))["state"]

    def fake_exchange(code, verifier, origin):
        return {"email": email, "email_verified": True}

    monkeypatch.setattr("src.paper_desk.login.exchange_google_code", fake_exchange)
    response = client.get(
        f"/api/auth/callback/google?code=test-code&state={state}",
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/paper-desk"


def test_login_page_has_google_only(desk_client):
    response = desk_client.get("/login")
    assert response.status_code == 200
    assert "Trading desk login" in response.text
    assert "Continue with Google" in response.text
    assert "Only jackccy@gmail.com can sign in." in response.text
    assert "Password" not in response.text
    assert "Log in" not in response.text
    assert "PAPER_DESK_PASSWORD" not in response.text
    assert "Password login is not configured" not in response.text
    assert 'type="password"' not in response.text


def test_password_post_cannot_sign_in(desk_client):
    response = desk_client.post("/login", data={"password": "anything"}, follow_redirects=False)
    assert response.status_code == 405
    assert "paper_desk_session" not in response.cookies
    assert desk_client.get("/api/paper-desk").status_code == 401


def test_unauthenticated_paper_desk_page_is_refused(desk_client):
    response = desk_client.get("/paper-desk", follow_redirects=False)
    assert response.status_code in {303, 401}
    assert response.status_code != 200
    if response.status_code == 303:
        assert response.headers["location"] == "/login"


def test_unauthenticated_control_api_is_refused(desk_client):
    overview = desk_client.get("/api/paper-desk")
    pause = desk_client.post("/api/paper-desk/pause")
    resume = desk_client.post("/api/paper-desk/resume")
    live = desk_client.get("/live", follow_redirects=False)
    sessions = desk_client.get("/sessions", follow_redirects=False)
    assert overview.status_code == 401
    assert pause.status_code == 401
    assert resume.status_code == 401
    assert live.status_code in {303, 401}
    assert "healthy" not in live.text
    assert sessions.status_code in {303, 401}


def test_signed_in_remote_session_loads_conversations(tmp_path, monkeypatch):
    monkeypatch.setenv("VIBE_TRADING_HOME", str(tmp_path))
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-google-client-id")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "test-google-client-secret")
    monkeypatch.delenv("API_AUTH_KEY", raising=False)
    monkeypatch.delenv("VIBE_TRADING_API_KEY", raising=False)
    client = TestClient(api_server.app, client=("203.0.113.10", 50000))
    _sign_in(client, monkeypatch)

    sessions = client.get("/sessions")
    assert sessions.status_code == 200
    assert isinstance(sessions.json(), list)

    created = client.post("/sessions", json={"title": "Desk chat"})
    assert created.status_code == 201

    overview = client.get("/api/paper-desk")
    assert overview.status_code == 200
    paused = client.post("/api/paper-desk/pause")
    assert paused.status_code == 200
    assert paused.json()["paused"] is True
    resumed = client.post("/api/paper-desk/resume")
    assert resumed.status_code == 200
    assert resumed.json()["paused"] is False


def test_localhost_is_not_trusted_without_login(desk_client):
    response = desk_client.get("/api/paper-desk")
    assert response.status_code == 401


def test_google_start_redirects_when_configured(desk_client):
    response = desk_client.get("/api/auth/google-start", follow_redirects=False)
    assert response.status_code == 302
    location = response.headers["location"]
    assert location.startswith("https://accounts.google.com/o/oauth2/v2/auth?")
    assert "login_hint=jackccy%40gmail.com" in location
    assert "code_challenge=" in location
    assert "code_challenge_method=S256" in location
    assert "state=" in location
    assert "paper_desk_google_oauth" in response.cookies

    alias = desk_client.get("/api/auth/google", follow_redirects=False)
    assert alias.status_code == 302
    assert alias.headers["location"].startswith("https://accounts.google.com/")


def test_google_callback_rejects_non_owner(desk_client, monkeypatch):
    started = desk_client.get("/api/auth/google-start", follow_redirects=False)
    query = started.headers["location"].split("?", 1)[1]
    state = dict(part.split("=", 1) for part in query.split("&"))["state"]

    def fake_exchange(code, verifier, origin):
        return {"email": "someone@example.com", "email_verified": True}

    monkeypatch.setattr("src.paper_desk.login.exchange_google_code", fake_exchange)
    response = desk_client.get(
        f"/api/auth/callback/google?code=test-code&state={state}",
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/login?auth_error=not_allowed"
    assert desk_client.get("/api/paper-desk").status_code == 401


def test_google_callback_accepts_only_the_owner(desk_client, monkeypatch):
    _sign_in(desk_client, monkeypatch, email="Jack.ccy@googlemail.com")
    overview = desk_client.get("/api/paper-desk")
    assert overview.status_code == 200
    assert overview.json()["mode_label"] == "PAPER"
