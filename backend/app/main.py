from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes_check import router as check_router
from app.api.routes_draft import router as draft_router
from app.api.routes_redline import router as redline_router

from app.graph.build_dynamic_graph import InvalidStaticGraphError

app = FastAPI(title="Docket — Contract Risk Checker API")

# TODO(engineer): lock this down before anything beyond local dev.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:5174",
        "http://127.0.0.1:5174",
        "http://localhost:4173",
        "http://127.0.0.1:4173",
    ],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(check_router)
app.include_router(draft_router)
app.include_router(redline_router)


@app.exception_handler(InvalidStaticGraphError)
async def unavailable_graph(request: Request, exc: InvalidStaticGraphError):
    return JSONResponse(
        status_code=503,
        content={"detail": "CORPUS_UNAVAILABLE: The local statutory graph is unreadable or invalid."},
    )


@app.get("/api/health")
def health():
    return {"status": "ok"}
