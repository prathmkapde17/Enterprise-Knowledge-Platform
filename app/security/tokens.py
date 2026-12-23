"""Short-lived JWT creation and strict verification."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal

import jwt
from jwt import PyJWTError
from pydantic import BaseModel

from app.core.config import Settings
from app.core.errors import AuthenticationError

ALLOWED_JWT_ALGORITHMS = ["HS256"]


class TokenClaims(BaseModel):
    sub: str
    email: str
    scope: Literal["identity", "tenant"]
    tid: str | None = None
    iss: str
    aud: str
    jti: str
    iat: int
    exp: int


def create_identity_token(
    *,
    user_id: uuid.UUID,
    email: str,
    settings: Settings,
    ttl_minutes: int | None = None,
) -> tuple[str, int]:
    ttl = ttl_minutes or settings.jwt_access_ttl_minutes
    now = datetime.now(UTC)
    exp = now + timedelta(minutes=ttl)
    payload = {
        "sub": str(user_id),
        "email": email,
        "scope": "identity",
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
        "jti": str(uuid.uuid4()),
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    token = jwt.encode(payload, settings.jwt_secret_key, algorithm="HS256")
    return token, ttl * 60


def create_tenant_token(
    *,
    user_id: uuid.UUID,
    tenant_id: uuid.UUID,
    email: str,
    settings: Settings,
    ttl_minutes: int | None = None,
) -> tuple[str, int]:
    ttl = ttl_minutes or settings.jwt_access_ttl_minutes
    now = datetime.now(UTC)
    exp = now + timedelta(minutes=ttl)
    payload = {
        "sub": str(user_id),
        "tid": str(tenant_id),
        "email": email,
        "scope": "tenant",
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
        "jti": str(uuid.uuid4()),
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    token = jwt.encode(payload, settings.jwt_secret_key, algorithm="HS256")
    return token, ttl * 60


def decode_token(token: str, settings: Settings) -> TokenClaims:
    try:
        header = jwt.get_unverified_header(token)
        if header.get("alg") not in ALLOWED_JWT_ALGORITHMS:
            raise AuthenticationError("Unsupported token algorithm", code="INVALID_TOKEN")
        decoded = jwt.decode(
            token,
            settings.jwt_secret_key,
            algorithms=ALLOWED_JWT_ALGORITHMS,
            issuer=settings.jwt_issuer,
            audience=settings.jwt_audience,
            options={"require": ["sub", "iss", "aud", "exp", "iat", "jti", "scope"]},
        )
        return TokenClaims(**decoded)
    except AuthenticationError:
        raise
    except jwt.ExpiredSignatureError as exc:
        raise AuthenticationError("Token has expired", code="TOKEN_EXPIRED") from exc
    except (PyJWTError, ValueError) as exc:
        raise AuthenticationError("Invalid authentication token", code="INVALID_TOKEN") from exc
