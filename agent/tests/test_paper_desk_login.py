"""Paper desk login: unauthenticated requests are refused, logged-in requests work."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import api_server


PASSWORD = "test-desk-password"


@pytest.fixture
def desk_client(tmp_path, monkeypatch):
    monkeypatch.setenv("VIBE_TRADING_HOME", str(tmp_path))
    monkeypatch.setenv("PAPER_DESK_PASSWORD", PASSWORD)
    monkeypatch.delenv("API_AUTH_KEY", raising=False)
    return TestClient(api_server.app, client=("127.0.0.1", 50000))


def test_login_page_exists(desk_client):
    response = desk_client.get("/login")
    assert response.status_code == 200
    assert "Trading desk login" in response.text
    assert "Continue with Google" in response.text
    assert "Only jackccy@gmail.com can sign in." in response.text
    assert PASSWORD not in response.text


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
    assert overview.status_code == 401
    assert pause.status_code == 401
    assert resume.status_code == 401
    assert live.status_code in {303, 401}
    assert "healthy" not in live.text


def test_logged_in_request_succeeds(desk_client):
    denied = desk_client.post("/login", data={"password": "wrong-password"})
    assert denied.status_code == 200
    assert "Invalid password" in denied.text

    login = desk_client.post("/login", data={"password": PASSWORD}, follow_redirects=False)
    assert login.status_code == 303
    assert login.headers["location"] == "/paper-desk"
    assert "paper_desk_session" in login.cookies

    overview = desk_client.get("/api/paper-desk")
    assert overview.status_code == 200
    assert overview.json()["mode_label"] == "PAPER"

    paused = desk_client.post("/api/paper-desk/pause")
    assert paused.status_code == 200
    assert paused.json()["paused"] is True

    resumed = desk_client.post("/api/paper-desk/resume")
    assert resumed.status_code == 200
    assert resumed.json()["paused"] is False


def test_localhost_is_not_trusted_without_login(desk_client):
    response = desk_client.get("/api/paper-desk")
    assert response.status_code == 401


def _google_env(monkeypatch):
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-google-client-id")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "test-google-client-secret")


def test_google_start_redirects_when_configured(desk_client, monkeypatch):
    _google_env(monkeypatch)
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


def _start_google(desk_client):
    started = desk_client.get("/api/auth/google-start", follow_redirects=False)
    query = started.headers["location"].split("?", 1)[1]
    state = dict(part.split("=", 1) for part in query.split("&"))["state"]
    return state


def test_google_callback_rejects_non_owner(desk_client, monkeypatch):
    _google_env(monkeypatch)
    state = _start_google(desk_client)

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
    _google_env(monkeypatch)
    state = _start_google(desk_client)

    def fake_exchange(code, verifier, origin):
        return {"email": "Jack.ccy@googlemail.com", "email_verified": True}

    monkeypatch.setattr("src.paper_desk.login.exchange_google_code", fake_exchange)
    response = desk_client.get(
        f"/api/auth/callback/google?code=test-code&state={state}",
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/paper-desk"
    assert "paper_desk_session" in response.cookies
    overview = desk_client.get("/api/paper-desk")
    assert overview.status_code == 200
    assert overview.json()["mode_label"] == "PAPER"
