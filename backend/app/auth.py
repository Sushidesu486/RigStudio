"""Sentri (auth.shouss.top) authentication adapter for RigStudio write endpoints.

Supports two mutually complementary channels matching S-entri's IdP design:
1. Browser SSO via Caddy ForwardAuth (``Remote-User`` / ``Remote-Sub`` /
   ``Remote-Auth-Level``), accepted ONLY when the TCP peer is in
   ``RIGSTUDIO_TRUSTED_PROXIES``.
2. Headless Agent / CLI via Sentri Scoped Access Token (``Authorization: Bearer sat_...``),
   validated against ``GET <endpoint>/auth/session`` with primary->standby failover
   and strict ``aud`` + ``scope`` verification.

When ``RIGSTUDIO_AUTH_MODE=sentri`` (production), all write paths fail closed on
invalid credentials or upstream Sentri outages (401/403/503).
"""
from __future__ import annotations

from dataclasses import dataclass
import ipaddress
import json
import os
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request as UrlRequest, urlopen

from fastapi import HTTPException, Request


@dataclass(frozen=True)
class Principal:
    sub: str
    username: str
    auth_level: str
    via: str
    scopes: tuple[str, ...] = ()
    audience: str | None = None


def auth_mode() -> str:
    return os.getenv("RIGSTUDIO_AUTH_MODE", "disabled").strip().lower()


def sentri_endpoints() -> list[str]:
    raw = os.getenv("RIGSTUDIO_SENTRI_ENDPOINTS", "https://auth.shouss.top")
    return [item.strip().rstrip("/") for item in raw.split(",") if item.strip()]


def expected_audience() -> str:
    return os.getenv("RIGSTUDIO_AUTH_AUDIENCE", "rigstudio").strip()


def allow_legacy_session_bearer() -> bool:
    return os.getenv("RIGSTUDIO_ALLOW_LEGACY_SESSION_BEARER", "0").strip().lower() in {"1", "true", "yes"}


def _trusted_proxy_networks() -> list[ipaddress.IPv4Network | ipaddress.IPv6Network]:
    raw = os.getenv("RIGSTUDIO_TRUSTED_PROXIES", "127.0.0.1,::1")
    networks: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
    for entry in raw.split(","):
        token = entry.strip()
        if not token:
            continue
        try:
            networks.append(ipaddress.ip_network(token, strict=False))
        except ValueError:
            continue
    return networks


def _is_trusted_proxy(client_host: str | None) -> bool:
    if not client_host:
        return False
    try:
        address = ipaddress.ip_address(client_host)
    except ValueError:
        return False
    return any(address in network for network in _trusted_proxy_networks())


def _query_sentri_session(endpoint: str, token: str, timeout: float) -> tuple[int, dict[str, Any] | None]:
    req = UrlRequest(
        f"{endpoint}/auth/session",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
        },
        method="GET",
    )
    try:
        with urlopen(req, timeout=timeout) as response:
            body = response.read().decode("utf-8")
            return response.status, json.loads(body)
    except HTTPError as exc:
        return exc.code, None


def verify_bearer_token(token: str, required_scope: str | None = None) -> Principal:
    endpoints = sentri_endpoints()
    if not endpoints:
        raise HTTPException(status_code=503, detail="Sentri endpoints are not configured")
    timeout = float(os.getenv("RIGSTUDIO_SENTRI_TIMEOUT_S", "5.0"))
    last_error: str | None = None

    for endpoint in endpoints:
        try:
            status, payload = _query_sentri_session(endpoint, token, timeout)
        except (URLError, TimeoutError, OSError, ValueError) as exc:
            last_error = f"{endpoint}: {exc}"
            continue

        if status == 401:
            raise HTTPException(
                status_code=401,
                detail="Invalid or expired Sentri credentials",
                headers={"WWW-Authenticate": 'Bearer realm="sentri"'},
            )
        if status == 403:
            raise HTTPException(status_code=403, detail="Sentri credentials do not satisfy required auth level")
        if status >= 500 or status == 429:
            last_error = f"{endpoint}: HTTP {status}"
            continue
        if status != 200 or not isinstance(payload, dict):
            last_error = f"{endpoint}: unexpected HTTP {status}"
            continue

        username = str(payload.get("username") or "").strip()
        sub = str(payload.get("sub") or "").strip()
        auth_level = str(payload.get("auth_level") or "unknown").strip()
        if not username or not sub:
            raise HTTPException(status_code=401, detail="Malformed Sentri session response")

        token_type = payload.get("token_type")
        aud = payload.get("aud")
        raw_scopes = payload.get("scopes")

        if token_type == "access_token" or aud is not None or raw_scopes is not None:
            if aud != expected_audience():
                raise HTTPException(status_code=403, detail=f"Sentri token audience mismatch (expected '{expected_audience()}')")
            scopes = tuple(str(item) for item in (raw_scopes or []))
            if required_scope and required_scope not in scopes and "*" not in scopes:
                raise HTTPException(status_code=403, detail=f"Sentri token missing required scope '{required_scope}'")
            return Principal(sub=sub, username=username, auth_level=auth_level, via="sentri-bearer", scopes=scopes, audience=str(aud))

        if not allow_legacy_session_bearer():
            raise HTTPException(
                status_code=403,
                detail="Legacy session bearer tokens are disabled; use a Sentri scoped access token (sat_...)",
            )
        return Principal(sub=sub, username=username, auth_level=auth_level, via="sentri-legacy-bearer")

    raise HTTPException(status_code=503, detail=f"Sentri authentication service unavailable ({last_error or 'no response'})")


def require_write_auth(required_scope: str) -> Callable[[Request], Principal]:
    """FastAPI dependency enforcing Sentri auth on write / compute endpoints."""

    def dependency(request: Request) -> Principal:
        mode = auth_mode()
        if mode in {"disabled", "off", "none"}:
            return Principal(sub="local", username="local-dev", auth_level="disabled", via="disabled", scopes=("*",))
        if mode != "sentri":
            raise HTTPException(status_code=503, detail=f"Unsupported RIGSTUDIO_AUTH_MODE '{mode}'")

        auth_header = request.headers.get("authorization", "").strip()
        if auth_header.lower().startswith("bearer "):
            token = auth_header[7:].strip()
            if not token:
                raise HTTPException(
                    status_code=401,
                    detail="Empty bearer token",
                    headers={"WWW-Authenticate": 'Bearer realm="sentri"'},
                )
            return verify_bearer_token(token, required_scope=required_scope)

        client_host = request.client.host if request.client else None
        remote_user = request.headers.get("remote-user", "").strip()
        remote_sub = request.headers.get("remote-sub", "").strip()
        remote_level = request.headers.get("remote-auth-level", "password").strip()
        if remote_user and _is_trusted_proxy(client_host):
            return Principal(
                sub=remote_sub or remote_user,
                username=remote_user,
                auth_level=remote_level or "password",
                via="sentri-forward-auth",
                scopes=(required_scope,),
                audience=expected_audience(),
            )

        raise HTTPException(
            status_code=401,
            detail="Authentication via auth.shouss.top (Sentri) is required",
            headers={"WWW-Authenticate": 'Bearer realm="sentri"'},
        )

    return dependency
