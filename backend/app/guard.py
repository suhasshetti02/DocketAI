"""Limit in-flight work, request bytes, and (in demo/configured mode) per-IP rate."""
import asyncio
import logging
import os
import traceback
from collections import deque
from pathlib import Path
from time import monotonic
from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from app import limits
from app.demo_policy import is_public_demo
from app.evaluator_auth import evaluator_upload_bytes

logger = logging.getLogger(__name__)


def _rate_limit_per_min() -> int:
    raw = os.getenv("DOCKET_RATE_LIMIT_PER_MIN", "").strip()
    if raw.isascii() and raw.isdigit():
        return int(raw)
    return 30 if os.getenv("DOCKET_PUBLIC_DEMO", "0").strip() == "1" else 0


class RequestGuard:
    def __init__(self, app):
        self.app = app
        self.slots = asyncio.Semaphore(2)
        self._hits: dict[str, deque[float]] = {}

    def _allow_ip(self, scope) -> bool:
        limit = _rate_limit_per_min()
        if limit <= 0:
            return True
        now = monotonic()
        cutoff = now - 60.0
        headers = Headers(scope=scope)
        forwarded = (headers.get("x-forwarded-for") or "").split(",", 1)[0].strip()
        client_ip = forwarded or (scope.get("client")[0] if scope.get("client") else "unknown")
        # Bounded table to avoid memory growth under spoofed/many IPs
        if len(self._hits) > 2048:
            self._hits.clear()
        bucket = self._hits.setdefault(client_ip, deque())
        while bucket and bucket[0] < cutoff:
            bucket.popleft()
        if len(bucket) >= limit:
            return False
        bucket.append(now)
        return True

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = Headers(scope=scope)
        started = False

        async def reply(status, message):
            if not started:
                await JSONResponse({"detail": message}, status, headers={"Cache-Control":"no-store"})(scope, receive, send)

        async def safe_send(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                message["headers"].extend([(b"cache-control", b"no-store"), (b"x-content-type-options", b"nosniff")])
            await send(message)

        if headers.get("origin") and headers["origin"] not in limits.ORIGINS:
            return await reply(403, "Origin not allowed.")
        if scope["method"] != "POST":
            try:
                return await self.app(scope, receive, safe_send)
            except Exception:
                return await reply(500, "Service unavailable.")
        if not self._allow_ip(scope):
            return await reply(429, "Rate limit exceeded. Please wait a minute and retry.")
        path = scope["path"]
        check_cap = (evaluator_upload_bytes() + 65536) if (is_public_demo() and headers.get("x-docket-evaluator")) else (limits.UPLOAD + 65536)
        cap = {
            "/api/check": check_cap,
            "/api/ask": 8192,
            "/api/draft": 131072,
            "/api/redline": 1024**2,
            "/api/evaluator/login": 2048,
            "/api/evaluator/logout": 512,
        }.get(path, 16 * 1024**2)
        length = headers.get("content-length", "0")
        if not length.isascii() or not length.isdecimal() or len(length) > 10 or int(length) > cap:
            return await reply(413, "Request too large.")
        if self.slots.locked():
            return await reply(503, "Busy. Retry shortly.")
        async with self.slots:
            try:
                async with asyncio.timeout(limits.TIMEOUT):
                    body = bytearray()
                    while True:
                        event = await receive()
                        if event["type"] == "http.disconnect":
                            return
                        if len(body) + len(event["body"]) > cap:
                            return await reply(413, "Request too large.")
                        body.extend(event["body"])
                        if not event.get("more_body"):
                            break

                    disconnected = asyncio.Event()

                    async def replay():
                        nonlocal body
                        if body is None:
                            await disconnected.wait()
                            return {"type":"http.disconnect"}
                        data, body = bytes(body), None
                        return {"type":"http.request", "body": data, "more_body":False}

                    async def watch_disconnect():
                        while (await receive())["type"] != "http.disconnect":
                            pass
                        disconnected.set()

                    task = asyncio.create_task(self.app(scope, replay, safe_send))
                    watcher = asyncio.create_task(watch_disconnect())
                    try:
                        await asyncio.wait({task, watcher}, return_when=asyncio.FIRST_COMPLETED)
                        if task.done():
                            await task
                    finally:
                        for pending in (task, watcher):
                            pending.cancel()
                        await asyncio.gather(task, watcher, return_exceptions=True)
            except TimeoutError:
                await reply(504, "Request timed out.")
            except Exception as exc:
                # Log only exception class, path, and code locations — never request bodies, text, or secrets.
                frames = [
                    f"{Path(f.filename).name}:{f.lineno}:{f.name}"
                    for f in traceback.extract_tb(exc.__traceback__)[-5:]
                ]
                logger.error("RequestGuard unhandled %s on %s [%s]", type(exc).__name__, path, " > ".join(frames))
                await reply(500, "Unable to process request.")
