"""Google sign-in (OpenID Connect, authorization code with PKCE)."""

from __future__ import annotations

import base64
import hashlib
import secrets
from dataclasses import dataclass
from datetime import timedelta
from typing import Any
from urllib.parse import urlencode

import httpx
import jwt

from app.core.config import settings
from app.models.user import utcnow
from app.services import settings_store

AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
ISSUERS = ("https://accounts.google.com", "accounts.google.com")
#: time to finish at Google, and to prove an existing account's password after it
TICKET_TTL = timedelta(minutes=10)


class GoogleError(Exception):
    """`code` goes to the sign-in screen."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class GoogleConfig:
    enabled: bool
    client_id: str
    client_secret: str
    base_url: str

    @property
    def redirect_uri(self) -> str:
        """Registered at Google letter for letter."""
        return f"{self.base_url}{settings.api_prefix}/auth/google/callback" if self.base_url else ""


@dataclass(frozen=True)
class GoogleIdentity:
    sub: str
    email: str
    name: str


async def config() -> GoogleConfig:
    """`enabled` only when everything it needs is set, the allowed domains included."""
    values = await settings_store.all_values()
    client_id = values.get(settings_store.GOOGLE_CLIENT_ID, "")
    secret = values.get(settings_store.GOOGLE_CLIENT_SECRET, "")
    base_url = (await settings_store.smtp_config())["baseUrl"].rstrip("/")
    domains = settings_store.parse_domains(values.get(settings_store.SIGNUP_DOMAINS, ""))
    asked = values.get(settings_store.GOOGLE_ENABLED, "") == "on"
    return GoogleConfig(
        asked and all((client_id, secret, base_url, domains)), client_id, secret, base_url
    )


def seal(purpose: str, claims: dict[str, Any]) -> str:
    """A short-lived cookie value only this service can write."""
    return jwt.encode(
        {**claims, "typ": purpose, "exp": int((utcnow() + TICKET_TTL).timestamp())},
        settings.jwt_secret, algorithm=settings.jwt_algorithm,
    )


def unseal(purpose: str, value: str | None) -> dict[str, Any] | None:
    try:
        claims = jwt.decode(value or "", settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    except jwt.PyJWTError:
        return None
    return claims if claims.get("typ") == purpose else None


def begin(cfg: GoogleConfig, domains: list[str]) -> tuple[str, dict[str, str]]:
    """Google's address, and what the callback checks against."""
    kept = {name: secrets.token_urlsafe(32) for name in ("state", "nonce", "verifier")}
    challenge = base64.urlsafe_b64encode(hashlib.sha256(kept["verifier"].encode()).digest())
    query = {
        "client_id": cfg.client_id,
        "redirect_uri": cfg.redirect_uri,
        "response_type": "code",
        "scope": "openid email profile",
        "state": kept["state"],
        "nonce": kept["nonce"],
        "code_challenge": challenge.rstrip(b"=").decode(),
        "code_challenge_method": "S256",
        "prompt": "select_account",
    }
    # narrows Google's account list; the callback decides
    if len(domains) == 1 and domains[0] != "gmail.com":
        query["hd"] = domains[0]
    return f"{AUTHORIZE_URL}?{urlencode(query)}", kept


async def finish(cfg: GoogleConfig, code: str, kept: dict[str, Any]) -> GoogleIdentity:
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            answer = await client.post(TOKEN_URL, data={
                "code": code,
                "client_id": cfg.client_id,
                "client_secret": cfg.client_secret,
                "redirect_uri": cfg.redirect_uri,
                "grant_type": "authorization_code",
                "code_verifier": kept["verifier"],
            })
            answer.raise_for_status()
            id_token = answer.json()["id_token"]
        # straight from Google over TLS, so the signature adds nothing (OIDC Core 3.1.3.7)
        claims = jwt.decode(id_token, options={"verify_signature": False, "verify_exp": True},
                            leeway=60)
    except (httpx.HTTPError, jwt.PyJWTError, KeyError, ValueError) as exc:
        raise GoogleError("failed") from exc
    return identify(cfg, claims, kept["nonce"])


def identify(cfg: GoogleConfig, claims: dict[str, Any], nonce: str) -> GoogleIdentity:
    if (claims.get("iss") not in ISSUERS or claims.get("aud") != cfg.client_id
            or not secrets.compare_digest(str(claims.get("nonce") or ""), nonce)
            or not claims.get("sub")):
        raise GoogleError("failed")
    email = str(claims.get("email") or "").strip().lower()
    # `hd`: the address belongs to an organisation that manages it at Google. A personal account
    # registered under an institution's address has none and may outlive the person's time there.
    managed = bool(claims.get("hd")) or email.endswith("@gmail.com")
    if not email or claims.get("email_verified") is not True or not managed:
        raise GoogleError("unverified")
    name = str(claims.get("name") or "").strip() or email.split("@")[0]
    return GoogleIdentity(sub=str(claims["sub"]), email=email, name=name[:80])


__all__ = ["GoogleConfig", "GoogleError", "GoogleIdentity", "TICKET_TTL", "begin", "config",
           "finish", "identify", "seal", "unseal"]
