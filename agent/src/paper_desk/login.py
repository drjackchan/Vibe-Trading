"""Login gate for the trading desk. Secrets come from the environment only."""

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

from src.paper_desk.google_oauth import (
    GOOGLE_CALLBACK_PATH,
    GOOGLE_START_ALIAS,
    GOOGLE_START_PATH,
    STATE_COOKIE,
    STATE_MAX_AGE,
    exchange_google_code,
    google_authorize_url,
    google_configured,
    is_allowed_owner,
    issue_state_cookie,
    pkce_pair,
    read_state_cookie,
    request_origin,
)

COOKIE_NAME = "paper_desk_session"
SESSION_SECONDS = 12 * 60 * 60
_PUBLIC_PATHS = frozenset({"/login", GOOGLE_START_PATH, GOOGLE_START_ALIAS, GOOGLE_CALLBACK_PATH})
_AUTH_ERRORS = {
    "not_allowed": "That Google account is not allowed to sign in.",
    "denied": "Google sign-in was cancelled.",
    "oauth_failed": "Google sign-in failed. Please try again.",
    "not_configured": "Google sign-in is not configured on the server.",
}


def login_required() -> bool:
    """Return whether every page and API route must present a login session."""
    return True


def configured_password() -> str:
    """Return the login password from the environment. Never invent one."""
    return (os.environ.get("PAPER_DESK_PASSWORD") or os.environ.get("API_AUTH_KEY") or "").strip()


def _session_secret() -> bytes:
    explicit = (os.environ.get("PAPER_DESK_SESSION_SECRET") or "").strip()
    google_secret = (os.environ.get("GOOGLE_CLIENT_SECRET") or "").strip()
    material = explicit or configured_password() or google_secret
    return hashlib.sha256(f"paper-desk-session:{material}".encode("utf-8")).digest()


def _session_ready() -> bool:
    return bool(
        (os.environ.get("PAPER_DESK_SESSION_SECRET") or "").strip()
        or configured_password()
        or (os.environ.get("GOOGLE_CLIENT_SECRET") or "").strip()
    )


def issue_session(now: int | None = None) -> str:
    issued = int(time.time() if now is None else now)
    nonce = secrets.token_hex(16)
    payload = f"{issued}.{nonce}"
    signature = hmac.new(_session_secret(), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}.{signature}"


def session_valid(token: str | None, now: int | None = None) -> bool:
    if not token or not _session_ready():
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


def password_login_enabled() -> bool:
    """Password login stays until Google login is working on the server."""
    return True


def _password_form(message: str) -> str:
    if not password_login_enabled():
        return ""
    configured = bool(configured_password())
    note = message or (
        "Enter the trading desk password."
        if configured
        else "Password login is not configured. Set PAPER_DESK_PASSWORD in the environment."
    )
    disabled = "" if configured else "disabled"
    return f"""
  <form method="post" action="/login">
    <p>{note}</p>
    <label for="password">Password</label>
    <input id="password" name="password" type="password" autocomplete="current-password" {disabled}>
    <button type="submit" {disabled}>Log in</button>
  </form>
"""


def _login_page(message: str = "", auth_error: str = "") -> HTMLResponse:
    error = message or _AUTH_ERRORS.get(auth_error, "")
    html = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Trading desk login</title>
  <style>
    body {{ margin: 0; min-height: 100vh; display: grid; place-items: center; background: #0b1016; color: #e7eef6; font-family: sans-serif; }}
    main {{ width: min(360px, 92vw); background: #121923; border: 1px solid #243140; border-radius: 12px; padding: 20px; }}
    label, p {{ color: #93a4b5; font-size: 14px; }}
    input, button, a.google {{ display: block; width: 100%; margin-top: 8px; padding: 10px; border-radius: 8px; border: 1px solid #243140; background: #0b1016; color: #e7eef6; text-align: center; text-decoration: none; box-sizing: border-box; }}
    button, a.google {{ cursor: pointer; }}
  </style>
</head>
<body>
  <main>
    <h1>Trading desk login</h1>
    <p>Only jackccy@gmail.com can sign in.</p>
    <p>{error}</p>
    <a class="google" href="{GOOGLE_START_PATH}">Continue with Google</a>
    {_password_form("")}
  </main>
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
    def login_form(request: Request) -> HTMLResponse:
        return _login_page(auth_error=request.query_params.get("auth_error", ""))

    @app.post("/login")
    async def login_submit(request: Request) -> Response:
        if not password_login_enabled():
            return _login_page("Password login is turned off.")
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

    def _google_start(request: Request) -> Response:
        if not google_configured():
            return RedirectResponse("/login?auth_error=not_configured", status_code=303)
        origin = request_origin(request)
        nonce, verifier, challenge = pkce_pair()
        response = RedirectResponse(google_authorize_url(origin, nonce, challenge), status_code=302)
        response.set_cookie(
            STATE_COOKIE,
            issue_state_cookie(nonce, verifier),
            max_age=STATE_MAX_AGE,
            httponly=True,
            samesite="lax",
            secure=request.url.scheme == "https",
            path="/",
        )
        return response

    @app.get(GOOGLE_START_PATH)
    def google_start(request: Request) -> Response:
        return _google_start(request)

    @app.get(GOOGLE_START_ALIAS)
    def google_start_alias(request: Request) -> Response:
        return _google_start(request)

    @app.get(GOOGLE_CALLBACK_PATH)
    def google_callback(request: Request) -> Response:
        def fail(code: str) -> Response:
            response = RedirectResponse(f"/login?auth_error={code}", status_code=303)
            response.delete_cookie(STATE_COOKIE, path="/")
            return response

        if request.query_params.get("error") == "access_denied":
            return fail("denied")
        if not google_configured():
            return fail("not_configured")
        code = request.query_params.get("code") or ""
        state = request.query_params.get("state") or ""
        stored = read_state_cookie(request.cookies.get(STATE_COOKIE))
        if not code or not state or stored is None or stored[0] != state:
            return fail("oauth_failed")
        try:
            profile = exchange_google_code(code, stored[1], request_origin(request))
        except Exception:
            return fail("oauth_failed")
        email = str(profile.get("email") or "")
        verified = profile.get("email_verified")
        if verified is not True and str(verified).lower() != "true":
            return fail("oauth_failed")
        if not is_allowed_owner(email):
            return fail("not_allowed")
        response = RedirectResponse("/paper-desk", status_code=303)
        _set_session_cookie(response, request)
        response.delete_cookie(STATE_COOKIE, path="/")
        return response

    @app.post("/logout")
    def logout() -> Response:
        response = RedirectResponse("/login", status_code=303)
        response.delete_cookie(COOKIE_NAME, path="/")
        return response
