"""Limit in-flight work and request bytes before multipart parsing."""
import asyncio
from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from app import limits


class RequestGuard:
    def __init__(self, app):
        self.app = app
        self.slots = asyncio.Semaphore(2)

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
        path = scope["path"]
        cap = {"/api/check": limits.UPLOAD + 65536, "/api/ask": 8192,
               "/api/draft": 131072, "/api/redline": 1024**2}.get(path, 16 * 1024**2)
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
            except Exception:
                await reply(500, "Unable to process request.")
