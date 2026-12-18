"""Production Amazon Cognito JWT verification and opt-in local development authentication."""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re
import threading
import time
import uuid
from dataclasses import dataclass
from typing import Any

import httpx
import jwt
from jwt.algorithms import RSAAlgorithm
from jwt.exceptions import InvalidTokenError

LOCAL_TOKEN_ISSUER = "bijliguard-local-dev"
LOCAL_TOKEN_AUDIENCE = "bijliguard-local-client"
ACCESS_TOKEN_TTL_SECONDS = 1800
REFRESH_TOKEN_TTL_SECONDS = 7 * 24 * 3600
JWKS_CACHE_TTL_SECONDS = 300.0
JWKS_MIN_REFRESH_INTERVAL_SECONDS = 10.0

_POOL_ID_RE = re.compile(r"^[a-z0-9-]+_[A-Za-z0-9]+$")
_REGION_RE = re.compile(r"^[a-z]{2}(?:-[a-z]+)+-\d+$")
_EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,253}\.[A-Za-z]{2,24}$")

_JWKS_LOCK = threading.Lock()
# Maps (region, pool_id) -> {"fetched_at": float, "keys": dict[str, dict[str, Any]]}
_JWKS_CACHE: dict[tuple[str, str], dict[str, Any]] = {}


class AuthError(Exception):
    """Raised when authentication fails, configuration is incomplete, or access is forbidden."""

    def __init__(self, message: str, status_code: int = 401) -> None:
        super().__init__(message)
        self.status_code = status_code


class AuthConfigError(AuthError):
    """Raised when server authentication configuration is missing or invalid."""

    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=500)


@dataclass(frozen=True)
class AuthUser:
    """Verified caller identity extracted strictly from a validated JWT."""

    sub: str
    email: str | None = None
    username: str | None = None
    auth_provider: str = "cognito"  # "cognito" | "local_dev"
    roles: tuple[str, ...] = ("member",)
    groups: tuple[str, ...] = ()
    token_use: str = "access"
    jti: str | None = None


def is_live_mode_env(live_mode_override: bool | None = None) -> bool:
    """Resolve whether live AWS mode is active (local dev auth is forbidden in live mode)."""
    if live_mode_override is not None:
        return bool(live_mode_override)
    aws_mode_env = (os.getenv("AWS_MODE") or "").strip().lower()
    if os.getenv("BIJLIGUARD_FORCE_LOCAL", "0") == "1" or aws_mode_env in ("local", "moto"):
        return False
    if aws_mode_env == "live":
        return True
    is_lambda = bool(os.getenv("AWS_LAMBDA_FUNCTION_NAME") or os.getenv("AWS_EXECUTION_ENV"))
    has_creds = bool(os.getenv("AWS_ACCESS_KEY_ID") and os.getenv("AWS_SECRET_ACCESS_KEY"))
    return is_lambda or has_creds


def is_local_auth_enabled(live_mode_override: bool | None = None) -> bool:
    """Local dev authentication is ALWAYS disabled in live mode and opt-in otherwise."""
    if is_live_mode_env(live_mode_override):
        return False
    return (os.getenv("LOCAL_AUTH_ENABLED") or "false").strip().lower() in ("1", "true", "yes")


def get_cognito_config() -> dict[str, str]:
    """Read validated Amazon Cognito User Pool settings from environment variables."""
    region = (os.getenv("COGNITO_REGION") or os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION") or "ap-south-1").strip()
    pool_id = (os.getenv("COGNITO_USER_POOL_ID") or "").strip()
    client_id = (os.getenv("COGNITO_CLIENT_ID") or "").strip()
    domain = (os.getenv("COGNITO_DOMAIN") or "").strip().rstrip("/")
    return {
        "region": region,
        "user_pool_id": pool_id,
        "client_id": client_id,
        "domain": domain,
    }


def _require_cognito_config() -> tuple[str, str, str]:
    cfg = get_cognito_config()
    region, pool_id, client_id = cfg["region"], cfg["user_pool_id"], cfg["client_id"]
    if not pool_id or not client_id:
        raise AuthConfigError(
            "Amazon Cognito authentication is not configured (missing COGNITO_USER_POOL_ID or COGNITO_CLIENT_ID)."
        )
    if not _REGION_RE.match(region) or not _POOL_ID_RE.match(pool_id):
        raise AuthConfigError("Invalid COGNITO_REGION or COGNITO_USER_POOL_ID format.")
    return region, pool_id, client_id


def _require_local_secret(live_mode_override: bool | None = None) -> str:
    if not is_local_auth_enabled(live_mode_override):
        raise AuthError("Local development authentication is disabled.", status_code=403)
    secret = (os.getenv("LOCAL_AUTH_SECRET") or "").strip()
    if len(secret) < 16:
        raise AuthConfigError(
            "LOCAL_AUTH_SECRET environment variable must be set to at least 16 characters for local dev auth."
        )
    return secret


def get_public_auth_config(live_mode_override: bool | None = None) -> dict[str, Any]:
    """Return non-secret auth settings so the frontend knows whether to use Cognito or local dev auth."""
    live = is_live_mode_env(live_mode_override)
    cognito = get_cognito_config()
    cognito_ready = bool(cognito["user_pool_id"] and cognito["client_id"])
    local_enabled = is_local_auth_enabled(live)

    if live or cognito_ready:
        provider = "cognito"
    elif local_enabled:
        provider = "local_dev"
    else:
        provider = "unconfigured"

    return {
        "provider": provider,
        "live_mode": live,
        "local_auth_enabled": local_enabled,
        "cognito_configured": cognito_ready,
        "cognito": {
            "region": cognito["region"],
            "user_pool_id": cognito["user_pool_id"] or None,
            "client_id": cognito["client_id"] or None,
            "domain": cognito["domain"] or None,
        }
        if cognito_ready
        else None,
        "warning": (
            "Local development authentication active (disabled automatically in live AWS / Lambda mode)."
            if provider == "local_dev"
            else None
        ),
    }


def validate_email_and_password(email: str, password: str) -> tuple[str, str]:
    """Normalize email and enforce basic password policy for local dev accounts."""
    clean_email = (email or "").strip().lower()
    if not clean_email or len(clean_email) > 254 or not _EMAIL_RE.match(clean_email):
        raise ValueError("Please enter a valid email address.")
    if not password or len(password) < 8 or len(password) > 128:
        raise ValueError("Password must be between 8 and 128 characters.")
    return clean_email, password


def hash_password(password: str, iterations: int = 310_000) -> str:
    """Hash a password using PBKDF2-HMAC-SHA256 with a CSPRNG salt."""
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return (
        f"pbkdf2_sha256${iterations}$"
        f"{base64.b64encode(salt).decode('ascii')}$"
        f"{base64.b64encode(dk).decode('ascii')}"
    )


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a plaintext password against a stored PBKDF2-HMAC-SHA256 hash in constant time."""
    try:
        algo, iter_str, salt_b64, dk_b64 = stored_hash.split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        iterations = int(iter_str)
        if iterations < 100_000:
            return False
        salt = base64.b64decode(salt_b64.encode("ascii"))
        expected = base64.b64decode(dk_b64.encode("ascii"))
    except Exception:
        return False
    derived = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(derived, expected)


def clear_jwks_cache() -> None:
    """Clear cached Cognito JWKS public keys (used by unit tests)."""
    with _JWKS_LOCK:
        _JWKS_CACHE.clear()


def seed_jwks_cache_for_test(region: str, pool_id: str, keys: list[dict[str, Any]]) -> None:
    """Populate Cognito JWKS cache cleanly inside unit tests without network calls."""
    with _JWKS_LOCK:
        _JWKS_CACHE[(region, pool_id)] = {
            "fetched_at": time.monotonic(),
            "keys": {str(k["kid"]): k for k in keys if k.get("kid")},
        }


def _fetch_cognito_jwks(region: str, pool_id: str) -> dict[str, dict[str, Any]]:
    jwks_url = f"https://cognito-idp.{region}.amazonaws.com/{pool_id}/.well-known/jwks.json"
    try:
        resp = httpx.get(jwks_url, timeout=5.0)
        resp.raise_for_status()
        payload = resp.json()
    except Exception as exc:
        raise AuthError("Unable to reach Amazon Cognito JWKS endpoint for token verification.", status_code=503) from exc

    raw_keys = payload.get("keys")
    if not isinstance(raw_keys, list) or not raw_keys:
        raise AuthError("Cognito JWKS response contained no signing keys.", status_code=401)
    return {str(k["kid"]): k for k in raw_keys if isinstance(k, dict) and k.get("kid")}


def _get_jwk_for_kid(region: str, pool_id: str, kid: str) -> dict[str, Any]:
    cache_key = (region, pool_id)
    now = time.monotonic()

    with _JWKS_LOCK:
        entry = _JWKS_CACHE.get(cache_key)
        if entry and (now - entry["fetched_at"]) < JWKS_CACHE_TTL_SECONDS:
            jwk = entry["keys"].get(kid)
            if jwk:
                return jwk
            if (now - entry["fetched_at"]) < JWKS_MIN_REFRESH_INTERVAL_SECONDS:
                raise AuthError("Token signing key is not recognized.", status_code=401)

    fresh_keys = _fetch_cognito_jwks(region, pool_id)
    with _JWKS_LOCK:
        _JWKS_CACHE[cache_key] = {"fetched_at": time.monotonic(), "keys": fresh_keys}
        jwk = fresh_keys.get(kid)
    if not jwk:
        raise AuthError("Token signing key is not recognized.", status_code=401)
    return jwk


def verify_cognito_jwt(token: str) -> AuthUser:
    """Verify an Amazon Cognito access or ID JWT signature, expiry, issuer, and client audience."""
    region, pool_id, client_id = _require_cognito_config()
    try:
        header = jwt.get_unverified_header(token)
    except InvalidTokenError as exc:
        raise AuthError("Malformed authentication token.", status_code=401) from exc

    if header.get("alg") != "RS256":
        raise AuthError("Unsupported JWT signing algorithm; Cognito requires RS256.", status_code=401)
    kid = str(header.get("kid") or "").strip()
    if not kid:
        raise AuthError("Missing Cognito JWT key identifier (kid).", status_code=401)

    jwk_dict = _get_jwk_for_kid(region, pool_id, kid)
    try:
        public_key = RSAAlgorithm.from_jwk(jwk_dict)
    except Exception as exc:
        raise AuthError("Invalid Cognito JWK signing key.", status_code=401) from exc

    expected_issuer = f"https://cognito-idp.{region}.amazonaws.com/{pool_id}"
    try:
        claims = jwt.decode(
            token,
            key=public_key,
            algorithms=["RS256"],
            issuer=expected_issuer,
            options={
                "verify_signature": True,
                "verify_exp": True,
                "verify_iss": True,
                "verify_aud": False,
                "require": ["exp", "sub", "iss"],
            },
            leeway=5,
        )
    except jwt.ExpiredSignatureError as exc:
        raise AuthError("Authentication session expired. Please sign in again.", status_code=401) from exc
    except InvalidTokenError as exc:
        raise AuthError("Invalid Cognito authentication token.", status_code=401) from exc

    token_use = str(claims.get("token_use") or "").strip()
    if token_use == "access":
        if claims.get("client_id") != client_id:
            raise AuthError("Cognito access token client_id mismatch.", status_code=401)
    elif token_use == "id":
        aud = claims.get("aud")
        aud_matches = (aud == client_id) or (isinstance(aud, list) and client_id in aud)
        if not aud_matches:
            raise AuthError("Cognito ID token audience mismatch.", status_code=401)
    else:
        raise AuthError("Invalid Cognito token_use claim.", status_code=401)

    sub = str(claims.get("sub") or "").strip()
    if not sub:
        raise AuthError("Cognito token is missing required subject (sub).", status_code=401)

    raw_groups = claims.get("cognito:groups") or []
    groups = tuple(str(g) for g in raw_groups if str(g).strip()) if isinstance(raw_groups, list) else ()
    roles = ["member"]
    if "admins" in groups or "admin" in groups:
        roles.append("admin")

    return AuthUser(
        sub=sub,
        email=claims.get("email"),
        username=claims.get("cognito:username") or claims.get("username") or claims.get("email"),
        auth_provider="cognito",
        roles=tuple(roles),
        groups=groups,
        token_use=token_use,
        jti=claims.get("jti"),
    )


def issue_local_tokens(
    *,
    user_sub: str,
    email: str,
    username: str,
    roles: tuple[str, ...] = ("member",),
    live_mode_override: bool | None = None,
    ttl_seconds: int = ACCESS_TOKEN_TTL_SECONDS,
) -> dict[str, Any]:
    """Issue signed local-development access & refresh JWTs using LOCAL_AUTH_SECRET."""
    secret = _require_local_secret(live_mode_override)
    now = int(time.time())
    access_exp = now + int(ttl_seconds)
    refresh_exp = now + REFRESH_TOKEN_TTL_SECONDS
    access_jti = uuid.uuid4().hex
    refresh_jti = uuid.uuid4().hex

    access_payload = {
        "sub": user_sub,
        "email": email,
        "username": username,
        "roles": list(roles),
        "iss": LOCAL_TOKEN_ISSUER,
        "aud": LOCAL_TOKEN_AUDIENCE,
        "token_use": "access",
        "iat": now,
        "exp": access_exp,
        "jti": access_jti,
    }
    refresh_payload = {
        "sub": user_sub,
        "email": email,
        "username": username,
        "roles": list(roles),
        "iss": LOCAL_TOKEN_ISSUER,
        "aud": LOCAL_TOKEN_AUDIENCE,
        "token_use": "refresh",
        "iat": now,
        "exp": refresh_exp,
        "jti": refresh_jti,
    }

    return {
        "access_token": jwt.encode(access_payload, secret, algorithm="HS256"),
        "refresh_token": jwt.encode(refresh_payload, secret, algorithm="HS256"),
        "token_type": "Bearer",
        "expires_in": max(0, int(ttl_seconds)),
        "expires_at": access_exp,
        "refresh_jti": refresh_jti,
        "auth_provider": "local_dev",
        "user": {
            "sub": user_sub,
            "email": email,
            "username": username,
            "roles": list(roles),
        },
    }


def verify_local_jwt(
    token: str,
    *,
    expected_use: str = "access",
    live_mode_override: bool | None = None,
) -> AuthUser:
    """Validate a local-development HS256 JWT; strictly rejected in live AWS mode."""
    secret = _require_local_secret(live_mode_override)
    try:
        header = jwt.get_unverified_header(token)
    except InvalidTokenError as exc:
        raise AuthError("Malformed authentication token.", status_code=401) from exc

    if header.get("alg") != "HS256":
        raise AuthError("Invalid local development JWT signing algorithm.", status_code=401)

    try:
        claims = jwt.decode(
            token,
            key=secret,
            algorithms=["HS256"],
            issuer=LOCAL_TOKEN_ISSUER,
            audience=LOCAL_TOKEN_AUDIENCE,
            options={
                "verify_signature": True,
                "verify_exp": True,
                "verify_iss": True,
                "verify_aud": True,
                "require": ["exp", "sub", "iss", "aud", "token_use"],
            },
            leeway=2,
        )
    except jwt.ExpiredSignatureError as exc:
        raise AuthError("Session expired. Please sign in again.", status_code=401) from exc
    except InvalidTokenError as exc:
        raise AuthError("Invalid authentication token.", status_code=401) from exc

    token_use = str(claims.get("token_use") or "")
    if token_use != expected_use:
        raise AuthError("Refresh tokens cannot be used as access tokens." if token_use == "refresh" else "Invalid token_use claim.", status_code=401)

    sub = str(claims.get("sub") or "").strip()
    if not sub:
        raise AuthError("Token missing required subject (sub).", status_code=401)

    raw_roles = claims.get("roles") or ["member"]
    roles = tuple(str(r) for r in raw_roles if str(r).strip()) if isinstance(raw_roles, list) else ("member",)

    return AuthUser(
        sub=sub,
        email=claims.get("email"),
        username=claims.get("username") or claims.get("email"),
        auth_provider="local_dev",
        roles=roles,
        groups=(),
        token_use=token_use,
        jti=claims.get("jti"),
    )


def verify_bearer_token(
    authorization_header: str | None,
    *,
    live_mode_override: bool | None = None,
) -> AuthUser:
    """Authenticate an HTTP Bearer token via Cognito (live/configured) or Local Dev JWT (local opt-in)."""
    if not authorization_header or not authorization_header.strip():
        raise AuthError("Missing Authorization Bearer token.", status_code=401)
    parts = authorization_header.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise AuthError("Invalid Authorization header format. Expected 'Bearer <token>'.", status_code=401)
    token = parts[1].strip()

    live = is_live_mode_env(live_mode_override)
    cognito_cfg = get_cognito_config()
    cognito_configured = bool(cognito_cfg["user_pool_id"] and cognito_cfg["client_id"])

    if live:
        # In live AWS mode, Cognito is the ONLY valid identity provider.
        return verify_cognito_jwt(token)

    # Non-live mode: inspect unverified alg strictly to pick validator cleanly without trusting unverified claims.
    try:
        alg = jwt.get_unverified_header(token).get("alg")
    except InvalidTokenError as exc:
        raise AuthError("Malformed authentication token.", status_code=401) from exc

    if alg == "RS256" and cognito_configured:
        return verify_cognito_jwt(token)
    if alg == "HS256" and is_local_auth_enabled(live_mode_override):
        return verify_local_jwt(token, expected_use="access", live_mode_override=live_mode_override)
    if cognito_configured:
        raise AuthError("Unsupported token algorithm for Cognito.", status_code=401)
    raise AuthError("Authentication is not enabled or token algorithm is rejected.", status_code=401)
