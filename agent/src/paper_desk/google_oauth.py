"""Google OAuth for the trading desk. Secrets come from the environment only."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

GOOGLE_START_PATH = "/api/auth/google-start"
GOOGLE_START_ALIAS = "/api/auth/google"
GOOGLE_CALLBACK_PATH = "/api/auth/callback/google"
STATE_COOKIE = "paper_desk_google_oauth"
OWNER_EMAIL = "jackccy@gmail.com"
STATE_MAX_AGE = 600


def _env(name: str) -> str:
    return (os.environ.get(name) or "").strip()


def google_configured() -> bool:
    return bool(_env("GOOGLE_CLIENT_ID") and _env("GOOGLE_CLIENT_SECRET"))


def normalize_email(email: str) -> str:
    trimmed = email.strip().lower()
    at = trimmed.rfind("@")
    if at <= 0:
        return trimmed
    local = trimmed[:at]
    domain = trimmed[at + 1 :]
    if domain == "googlemail.com":
        domain = "gmail.com"
    if domain == "gmail.com":
        local = local.split("+", 1)[0].replace(".", "")
    return f"{local}@{domain}"


def is_allowed_owner(email: str | None) -> bool:
    return normalize_email(email or "") == normalize_email(OWNER_EMAIL)


def request_origin(request: Any) -> str:
    proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "http").split(",")[0].strip()
    host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "localhost").split(",")[0].strip()
    return f"{proto}://{host}"


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _state_secret() -> bytes:
    material = _env("PAPER_DESK_SESSION_SECRET") or _env("GOOGLE_CLIENT_SECRET") or _env("PAPER_DESK_PASSWORD")
    return hashlib.sha256(f"paper-desk-google-state:{material}".encode("utf-8")).digest()


def issue_state_cookie(nonce: str, verifier: str) -> str:
    payload = f"{nonce}.{verifier}"
    signature = hmac.new(_state_secret(), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}.{signature}"


def read_state_cookie(token: str | None) -> tuple[str, str] | None:
    if not token:
        return None
    parts = token.split(".")
    if len(parts) != 3:
        return None
    nonce, verifier, signature = parts
    payload = f"{nonce}.{verifier}"
    expected = hmac.new(_state_secret(), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    if not nonce or not verifier or not hmac.compare_digest(signature, expected):
        return None
    return nonce, verifier


def google_authorize_url(origin: str, nonce: str, challenge: str) -> str:
    query = urllib.parse.urlencode(
        {
            "client_id": _env("GOOGLE_CLIENT_ID"),
            "redirect_uri": f"{origin}{GOOGLE_CALLBACK_PATH}",
            "response_type": "code",
            "scope": "openid email profile",
            "prompt": "select_account",
            "login_hint": OWNER_EMAIL,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": nonce,
        }
    )
    return f"https://accounts.google.com/o/oauth2/v2/auth?{query}"


def pkce_pair() -> tuple[str, str, str]:
    verifier = _b64url(secrets.token_bytes(32))
    challenge = _b64url(hashlib.sha256(verifier.encode("ascii")).digest())
    nonce = _b64url(secrets.token_bytes(16))
    return nonce, verifier, challenge


def exchange_google_code(code: str, verifier: str, origin: str) -> dict[str, Any]:
    """Exchange an authorization code for the Google profile. Tests replace this."""
    body = urllib.parse.urlencode(
        {
            "client_id": _env("GOOGLE_CLIENT_ID"),
            "client_secret": _env("GOOGLE_CLIENT_SECRET"),
            "code": code,
            "code_verifier": verifier,
            "grant_type": "authorization_code",
            "redirect_uri": f"{origin}{GOOGLE_CALLBACK_PATH}",
        }
    ).encode("utf-8")
    request = urllib.request.Request(
        "https://oauth2.googleapis.com/token",
        data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            token = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise RuntimeError("Google token exchange failed") from exc
    access = token.get("access_token")
    if not access:
        raise RuntimeError(token.get("error_description") or token.get("error") or "Google token exchange failed")
    profile_request = urllib.request.Request(
        "https://openidconnect.googleapis.com/v1/userinfo",
        headers={"Authorization": f"Bearer {access}", "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(profile_request, timeout=15) as response:
            profile = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise RuntimeError("Google profile lookup failed") from exc
    return profile
