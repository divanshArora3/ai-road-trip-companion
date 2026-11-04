"""Small single-process request guards for the portfolio deployment."""

from __future__ import annotations

import json
import time
from collections import defaultdict, deque
from threading import Lock
from typing import Any


def _json_response(status: int, detail: str, headers: list[tuple[bytes, bytes]] | None = None):
    body = json.dumps({"detail": detail}).encode("utf-8")
    response_headers = [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]
    response_headers.extend(headers or [])
    return [
        {"type": "http.response.start", "status": status, "headers": response_headers},
        {"type": "http.response.body", "body": body},
    ]


class RequestGuardMiddleware:
    """Bound trip request bodies and apply a basic per-IP in-memory rate limit.

    The limiter is intentionally process-local for a single-instance demo. A
    multi-worker or multi-instance deployment must enforce limits at its proxy.
    """

    PLAN_PATHS = {"/api/trips/plan", "/api/trips/plan/stream", "/api/trips/modify"}
    TILE_PREFIX = "/api/maps/tiles/"

    def __init__(self, app: Any, settings: Any):
        self.app = app
        self.settings = settings
        self._requests: dict[tuple[str, str], deque[float]] = defaultdict(deque)
        self._lock = Lock()

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        method = scope.get("method", "GET").upper()
        limited = (method == "POST" and path in self.PLAN_PATHS) or path.startswith(self.TILE_PREFIX)
        if not limited:
            await self.app(scope, receive, send)
            return

        client = scope.get("client")
        client_ip = client[0] if client else "unknown"
        bucket = "planning" if path in self.PLAN_PATHS else "map_tiles"
        now = time.monotonic()
        window = self.settings.rate_limit_window_seconds
        limit = self.settings.rate_limit_requests if bucket == "planning" else self.settings.rate_limit_requests * 12
        key = (client_ip, bucket)
        retry_after = None
        with self._lock:
            requests = self._requests[key]
            while requests and now - requests[0] >= window:
                requests.popleft()
            if len(requests) >= limit:
                retry_after = max(1, int(window - (now - requests[0])))
            else:
                requests.append(now)
            if len(self._requests) > 4096:
                stale = [bucket_key for bucket_key, values in self._requests.items() if not values or now - values[-1] >= window]
                for bucket_key in stale:
                    self._requests.pop(bucket_key, None)
                while len(self._requests) > 4096:
                    self._requests.pop(next(iter(self._requests)))
        if retry_after is not None:
            for message in _json_response(429, "Request rate limit exceeded. Please retry later.", [(b"retry-after", str(retry_after).encode())]):
                await send(message)
            return

        if method == "POST" and path in self.PLAN_PATHS:
            body = bytearray()
            more_body = True
            while more_body:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return
                body.extend(message.get("body", b""))
                if len(body) > self.settings.max_request_body_bytes:
                    for response_message in _json_response(413, "Request body is too large."):
                        await send(response_message)
                    return
                more_body = message.get("more_body", False)

            replayed = False
            original_receive = receive

            async def replay_body():
                nonlocal replayed
                if replayed:
                    return await original_receive()
                replayed = True
                return {"type": "http.request", "body": bytes(body), "more_body": False}

            receive = replay_body

        await self.app(scope, receive, send)
