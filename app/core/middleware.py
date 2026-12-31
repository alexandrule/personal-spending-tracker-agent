import time
from collections import defaultdict, deque
from collections.abc import Awaitable, Callable

from fastapi import Request, Response, status
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse


class InMemoryRateLimitMiddleware(BaseHTTPMiddleware):
    """Simple single-process rate limiter; replace with Redis before multi-worker use."""

    def __init__(
        self, app, requests_per_minute: int, exempt_paths: tuple[str, ...] = ()
    ) -> None:
        super().__init__(app)
        self.requests_per_minute = requests_per_minute
        # Exact paths that are never counted (webhooks that many users share one address on).
        self.exempt_paths = frozenset(exempt_paths)
        self.window_seconds = 60
        self.requests: dict[str, deque[float]] = defaultdict(deque)

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        if request.url.path in self.exempt_paths:
            return await call_next(request)
        client_host = request.client.host if request.client else "unknown"
        now = time.monotonic()
        timestamps = self.requests[client_host]

        while timestamps and now - timestamps[0] > self.window_seconds:
            timestamps.popleft()

        if len(timestamps) >= self.requests_per_minute:
            return JSONResponse(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                content={"detail": "Rate limit exceeded"},
            )

        timestamps.append(now)
        return await call_next(request)
