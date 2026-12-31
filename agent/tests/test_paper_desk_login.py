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
    assert "Paper desk login" in response.text
    assert PASSWORD not in response.text


def test_unauthenticated_paper_desk_page_is_refused(desk_client):
    response = desk_client.get("/paper-desk", follow_redirects=False)
    assert response.status_code in {303, 401}
    assert "Paper trading desk" not in response.text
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
