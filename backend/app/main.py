import asyncio
import logging
import os
import re
from contextlib import asynccontextmanager, suppress
from time import perf_counter

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app import limits
from app.api.routes_ask import expire_sessions, router as ask_router, session_key
from app.api.routes_check import router as check_router
from app.api.routes_draft import router as draft_router
from app.api.routes_redline import router as redline_router
from app.evaluator_auth import (
    clear_evaluator_sessions,
    evaluator_authorized,
    evaluator_token_hash,
    hash_evaluator_token,
    router as evaluator_router,
    verify_evaluator_token,
)
from app.graph.build_dynamic_graph import InvalidStaticGraphError
from app.guard import RequestGuard
from app.provider_policy import request_scope
from app.readiness import capabilities


@asynccontextmanager
async def lifespan(application):
    async def cleanup():
        while True:
            await asyncio.sleep(60)
            expire_sessions()

    # Transport diagnostics may contain provider URLs, headers or request payloads.
    names = ("httpx", "httpx2", "httpcore", "httpcore2", "google.genai", "python_multipart")
    previous = {logging.getLogger(name): logging.getLogger(name).level for name in names}
    for logger in previous:
        logger.setLevel(logging.CRITICAL + 1)
    task = asyncio.create_task(cleanup())
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        expire_sessions(shutdown=True)
        clear_evaluator_sessions()
        for logger, level in previous.items():
            logger.setLevel(level)


app = FastAPI(title="Docket — Contract Risk Checker API", lifespan=lifespan,
              openapi_url=None if limits.PRODUCTION else "/openapi.json")


@app.exception_handler(RequestValidationError)
async def invalid_input(request, exc):
    return JSONResponse({"detail": "Invalid request fields or limits exceeded."}, status_code=422)


@app.middleware("http")
async def processing_policy(request: Request, call_next):
    # Never inherit consent from another request, even when reusing a worker.
    consent = request.headers.getlist("X-Docket-Processing") == ["cloud"]
    start = perf_counter()
    with request_scope(consent) as state:
        key = request.headers.get("X-Docket-Session", "")
        token = session_key.set(key if re.fullmatch(r"[a-f0-9]{64}", key) else None)
        raw_eval = request.headers.get("X-Docket-Evaluator")
        eval_ok = verify_evaluator_token(raw_eval)
        eval_token = evaluator_authorized.set(eval_ok)
        eval_hash = evaluator_token_hash.set(hash_evaluator_token(raw_eval) if eval_ok else None)
        try:
            response = await call_next(request)
        finally:
            evaluator_token_hash.reset(eval_hash)
            evaluator_authorized.reset(eval_token)
            session_key.reset(token)
        if os.getenv("DOCKET_PROFILE") == "1":
            elapsed = (perf_counter() - start) * 1000
            response.headers["Server-Timing"] = (
                f"request;dur={elapsed:.3f}, parse;dur={state.parse_ms - state.extraction_ms:.3f}, "
                f"extraction;dur={state.extraction_ms:.3f}"
            )
            response.headers["X-Docket-Provider-Attempts"] = str(state.attempts)
        return response


app.include_router(ask_router)
app.include_router(check_router)
app.include_router(draft_router)
app.include_router(redline_router)
app.include_router(evaluator_router)


@app.exception_handler(InvalidStaticGraphError)
async def unavailable_graph(request: Request, exc: InvalidStaticGraphError):
    return JSONResponse(
        status_code=503,
        content={"detail": "CORPUS_UNAVAILABLE: The local statutory graph is unreadable or invalid."},
    )


@app.get("/api/health")
def health():
    return capabilities()


@app.get("/api/ready")
def ready():
    data = capabilities()
    return JSONResponse(data, status_code=200 if data["ready"] else 503)


app.add_middleware(RequestGuard)
app.add_middleware(CORSMiddleware, allow_origins=limits.ORIGINS, allow_methods=["GET", "POST"],
                   allow_headers=["Content-Type", "X-Docket-Processing", "X-Docket-Session", "X-Docket-Evaluator"])
