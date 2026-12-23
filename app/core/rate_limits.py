"""Per-user and per-tenant sliding-window rate limiter (Redis with in-memory fallback)."""
from __future__ import annotations

import time
from collections import defaultdict, deque

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.errors import RateLimitError

_IN_MEM_BUCKETS: dict[str, deque[float]] = defaultdict(deque)


async def enforce_rate_limit(
    *,
    redis_client: Redis | None,
    bucket_key: str,
    limit: int,
    window_seconds: int,
) -> None:
    now = time.time()
    cutoff = now - window_seconds

    if redis_client is not None:
        try:
            key = f"rl:{bucket_key}"
            pipe = redis_client.pipeline()
            pipe.zremrangebyscore(key, 0, cutoff)
            pipe.zcard(key)
            pipe.zadd(key, {f"{now}": now})
            pipe.expire(key, window_seconds + 5)
            results = await pipe.execute()
            current_count = int(results[1])
            if current_count >= limit:
                raise RateLimitError(
                    f"Rate limit exceeded ({limit} requests per {window_seconds}s).",
                    code="RATE_LIMITED",
                )
            return
        except RateLimitError:
            raise
        except (RedisError, OSError):
            pass

    q = _IN_MEM_BUCKETS[bucket_key]
    while q and q[0] <= cutoff:
        q.popleft()
    if len(q) >= limit:
        raise RateLimitError(
            f"Rate limit exceeded ({limit} requests per {window_seconds}s).",
            code="RATE_LIMITED",
        )
    q.append(now)
