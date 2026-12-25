"""ReconLoop FastAPI backend: app assembly, middleware and error mapping."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from backend.agents.llm import groq_api_key
from backend.api.routes import chat, dashboard, processing
from backend.api.schemas import HealthResponse
from backend.api.security import require_access
from backend.audit.repository import NotFound, StoreUnavailable
from backend.config import cors_origins, env_str, max_upload_bytes

VERSION = "1.1.0"

app = FastAPI(title="ReconLoop API", version=VERSION)
for module in (dashboard, chat, processing):
    app.include_router(module.router, dependencies=[Depends(require_access)])


@app.middleware("http")
async def reject_oversized_requests(request: Request, call_next):
    """Refuse bodies that cannot be valid before they are spooled to disk."""
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > 10 * max_upload_bytes():
        return JSONResponse({"detail": "Request body is too large"}, status_code=413)
    return await call_next(request)


# Added last so it wraps everything: error responses need CORS headers too.
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins(),
    allow_methods=["GET", "POST"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.exception_handler(StoreUnavailable)
async def store_unavailable(_: Request, exc: StoreUnavailable):
    return JSONResponse({"detail": str(exc)}, status_code=503)


@app.exception_handler(NotFound)
async def not_found(_: Request, exc: NotFound):
    return JSONResponse({"detail": str(exc)}, status_code=404)


@app.get("/health", response_model=HealthResponse, tags=["system"])
def health_check():
    return HealthResponse(
        status="healthy",
        version=VERSION,
        timestamp=datetime.now(timezone.utc).isoformat(),
        audit_configured=bool(env_str("SUPABASE_URL") and env_str("SUPABASE_KEY")),
        llm_configured=bool(groq_api_key()),
    )
