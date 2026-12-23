"""Server-side JWT jti revocation store (Redis with bounded in-memory fallback)."""
from __future__ import annotations

import time

from redis.asyncio import Redis
from redis.exceptions import RedisError

_REVOKED_LOCAL: dict[str, float] = {}


def _prune_local(now: float) -> None:
    if len(_REVOKED_LOCAL) < 512:
        return
    expired = [jti for jti, exp in _REVOKED_LOCAL.items() if exp <= now]
    for jti in expired:
        _REVOKED_LOCAL.pop(jti, None)


async def revoke_token(
    redis_client: Redis | None,
    *,
    jti: str | None,
    exp_timestamp: int | None,
) -> None:
    """Record a JWT `jti` as revoked until its natural expiration."""
    if not jti:
        return
    now = time.time()
    ttl = max(60, int((exp_timestamp or (now + 1200)) - now))
    _prune_local(now)
    _REVOKED_LOCAL[jti] = now + ttl

    if redis_client is not None:
        try:
            await redis_client.setex(f"revoked_jti:{jti}", ttl, b"1")
        except (RedisError, OSError):
            pass


async def is_token_revoked(
    redis_client: Redis | None,
    *,
    jti: str | None,
) -> bool:
    """Return True if a token `jti` was explicitly revoked before expiry."""
    if not jti:
        return False
    now = time.time()
    local_exp = _REVOKED_LOCAL.get(jti)
    if local_exp is not None:
        if local_exp > now:
            return True
        _REVOKED_LOCAL.pop(jti, None)

    if redis_client is not None:
        try:
            exists = await redis_client.exists(f"revoked_jti:{jti}")
            return bool(exists)
        except (RedisError, OSError):
            return False
    return False
