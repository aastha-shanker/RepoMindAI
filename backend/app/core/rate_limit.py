import math
import threading
import time
from collections import deque
from typing import Callable

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.config import Settings


class SlidingWindowRateLimiter:
    """Thread-safe in-memory sliding-window rate limiter (per process / single worker)."""

    def __init__(
        self,
        *,
        window_seconds: int = 60,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.window_seconds = max(1, window_seconds)
        self._clock = clock
        self._lock = threading.Lock()
        self._buckets: dict[tuple[str, str], deque[float]] = {}

    def check(self, *, client_ip: str, route_key: str, limit: int) -> tuple[bool, int]:
        """Record a hit if allowed. Returns (allowed, retry_after_seconds)."""
        if limit <= 0:
            return False, self.window_seconds

        now = self._clock()
        cutoff = now - self.window_seconds
        key = (client_ip, route_key)

        with self._lock:
            bucket = self._buckets.get(key)
            if bucket is None:
                bucket = deque()
                self._buckets[key] = bucket

            while bucket and bucket[0] <= cutoff:
                bucket.popleft()

            if len(bucket) >= limit:
                oldest = bucket[0]
                retry_after = max(1, math.ceil((oldest + self.window_seconds) - now))
                return False, retry_after

            bucket.append(now)
            return True, 0

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()


def resolve_client_ip(request: Request, settings: Settings) -> str:
    """Extract client IP safely. Trusts X-Forwarded-For only from configured proxies."""
    direct_ip = request.client.host if request.client and request.client.host else "unknown"
    if not settings.trust_proxy_headers:
        return direct_ip

    if direct_ip not in settings.trusted_proxy_ips:
        return direct_ip

    forwarded_for = request.headers.get("x-forwarded-for")
    if not forwarded_for:
        return direct_ip

    first_ip = forwarded_for.split(",")[0].strip()
    return first_ip or direct_ip


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Per-endpoint IP rate limiting middleware for expensive POST routes."""

    def __init__(self, app, *, settings: Settings, limiter: SlidingWindowRateLimiter | None = None):
        super().__init__(app)
        self.settings = settings
        self.limiter = limiter or SlidingWindowRateLimiter(
            window_seconds=settings.rate_limit_window_seconds
        )
        self.limits: dict[str, int] = {
            "/api/repository/index": settings.rate_limit_index_per_minute,
            "/api/query/ask": settings.rate_limit_ask_per_minute,
            "/api/query/search": settings.rate_limit_search_per_minute,
            "/api/repository/analyze": settings.rate_limit_analyze_per_minute,
            "/api/repository/structure": settings.rate_limit_structure_per_minute,
        }

    async def dispatch(self, request: Request, call_next):
        if not self.settings.rate_limit_enabled or request.method.upper() != "POST":
            return await call_next(request)

        path = request.url.path.rstrip("/")
        limit = self.limits.get(path)
        if limit is None:
            return await call_next(request)

        client_ip = resolve_client_ip(request, self.settings)
        allowed, retry_after = self.limiter.check(
            client_ip=client_ip,
            route_key=path,
            limit=limit,
        )
        if not allowed:
            return JSONResponse(
                status_code=429,
                content={
                    "detail": (
                        f"Rate limit exceeded for {path} "
                        f"({limit} requests per {self.settings.rate_limit_window_seconds}s). "
                        f"Please retry after {retry_after} seconds."
                    )
                },
                headers={"Retry-After": str(retry_after)},
            )

        return await call_next(request)
