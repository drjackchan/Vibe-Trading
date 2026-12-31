"""Login gate for the paper desk. Password comes from the environment only."""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import time
from typing import Callable
from urllib.parse import parse_qs

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

COOKIE_NAME = "paper_desk_session"
SESSION_SECONDS = 12 * 60 * 60
_PUBLIC_PATHS = frozenset({"/login"})


def login_required() -> bool:
    """Return whether every page and API route must present a login session."""
    return True


def configured_password() -> str:
    """Return the login password from the environment. Never invent one."""
    return (os.environ.get("PAPER_DESK_PASSWORD") or os.environ.get("API_AUTH_KEY") or "").strip()


def _session_secret() -> bytes:
    explicit = (os.environ.get("PAPER_DESK_SESSION_SECRET") or "").strip()
    material = explicit or configured_password()
    return hashlib.sha256(f"paper-desk-session:{material}".encode("utf-8")).digest()


def issue_session(now: int | None = None) -> str:
    issued = int(time.time() if now is None else now)
    nonce = secrets.token_hex(16)
    payload = f"{issued}.{nonce}"
    signature = hmac.new(_session_secret(), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}.{signature}"


def session_valid(token: str | None, now: int | None = None) -> bool:
    if not token or not configured_password():
        return False
    parts = token.split(".")
    if len(parts) != 3:
        return False
    issued_text, nonce, signature = parts
    if not issued_text.isdigit() or not nonce or not signature:
        return False
    payload = f"{issued_text}.{nonce}"
    expected = hmac.new(_session_secret(), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature, expected):
        return False
    issued = int(issued_text)
    current = int(time.time() if now is None else now)
    return 0 <= current - issued <= SESSION_SECONDS


def password_matches(candidate: str) -> bool:
    expected = configured_password()
    if not expected or not candidate:
        return False
    return hmac.compare_digest(candidate, expected)


def request_authenticated(request: Request) -> bool:
    if session_valid(request.cookies.get(COOKIE_NAME)):
        return True
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return password_matches(header[7:].strip())
    return False


def _wants_html(request: Request) -> bool:
    if request.url.path.startswith("/api/") or request.url.path.startswith("/auth/"):
        return False
    accept = request.headers.get("accept", "")
    return "text/html" in accept or request.method.upper() in {"GET", "HEAD"}


def _login_page(message: str = "") -> HTMLResponse:
    configured = bool(configured_password())
    note = message or (
        "Enter the trading desk password."
        if configured
        else "Login is not configured. Set PAPER_DESK_PASSWORD in the environment."
    )
    disabled = "" if configured else "disabled"
    html = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Trading desk login</title>
  <style>
    body {{ margin: 0; min-height: 100vh; display: grid; place-items: center; background: #0b1016; color: #e7eef6; font-family: sans-serif; }}
    form {{ width: min(360px, 92vw); background: #121923; border: 1px solid #243140; border-radius: 12px; padding: 20px; }}
    label, p {{ color: #93a4b5; font-size: 14px; }}
    input, button {{ width: 100%; margin-top: 8px; padding: 10px; border-radius: 8px; border: 1px solid #243140; background: #0b1016; color: #e7eef6; }}
    button {{ cursor: pointer; }}
  </style>
</head>
<body>
  <form method="post" action="/login">
    <h1>Trading desk login</h1>
    <p>{note}</p>
    <label for="password">Password</label>
    <input id="password" name="password" type="password" autocomplete="current-password" {disabled}>
    <button type="submit" {disabled}>Log in</button>
  </form>
</body>
</html>
"""
    return HTMLResponse(html)


def _set_session_cookie(response: Response, request: Request) -> None:
    response.set_cookie(
        COOKIE_NAME,
        issue_session(),
        max_age=SESSION_SECONDS,
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
        path="/",
    )


async def login_gate(request: Request, call_next: Callable) -> Response:
    """Refuse every page and API route that does not carry a valid login."""
    if not login_required():
        return await call_next(request)
    path = request.url.path
    if path in _PUBLIC_PATHS:
        return await call_next(request)
    if request_authenticated(request):
        return await call_next(request)
    if _wants_html(request) and request.method.upper() in {"GET", "HEAD"}:
        return RedirectResponse("/login", status_code=303)
    return JSONResponse({"detail": "Login required"}, status_code=401)


def register_login_routes(app: FastAPI) -> None:
    """Register the login page and password check."""

    @app.get("/login")
    def login_form() -> HTMLResponse:
        return _login_page()

    @app.post("/login")
    async def login_submit(request: Request) -> Response:
        body = (await request.body()).decode("utf-8", errors="replace")
        content_type = request.headers.get("content-type", "")
        password = ""
        if "application/json" in content_type:
            try:
                import json

                payload = json.loads(body or "{}")
            except json.JSONDecodeError:
                payload = {}
            password = str(payload.get("password") or "")
        else:
            password = (parse_qs(body).get("password") or [""])[0]
        if not password_matches(password):
            if "application/json" in content_type:
                return JSONResponse({"detail": "Invalid password"}, status_code=401)
            return _login_page("Invalid password.")
        response = RedirectResponse("/paper-desk", status_code=303)
        _set_session_cookie(response, request)
        return response

    @app.post("/logout")
    def logout() -> Response:
        response = RedirectResponse("/login", status_code=303)
        response.delete_cookie(COOKIE_NAME, path="/")
        return response
