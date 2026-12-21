from __future__ import annotations

import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api import admin, approvals, auth, integrations, knowledge, meetings, projects, team
from app.config import get_settings
from app.observability.telemetry import record_event, request_id_var
from app.security.ratelimit import limiter
from app.security.redaction import RedactingFilter

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
for h in logging.getLogger().handlers:
    h.addFilter(RedactingFilter())
log = logging.getLogger("m2e")


@asynccontextmanager
async def lifespan(app: FastAPI):
    st = get_settings()
    if st.environment != "test":
        from app.followup.scheduler import start_background_loop
        from app.workflow.pipeline import recover_interrupted_runs
        resumed = recover_interrupted_runs()
        if resumed:
            log.info("resumed interrupted workflow runs: %s", resumed)
        start_background_loop()
    yield
    from app.followup.scheduler import stop_background_loop
    stop_background_loop()


app = FastAPI(title="Meeting-to-Execution Agent API", version="0.1.0", lifespan=lifespan,
              docs_url="/api/docs", openapi_url="/api/openapi.json")

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "microphone=(self), camera=(), geolocation=()",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
    "Cache-Control": "no-store",
}


@app.middleware("http")
async def request_context(request: Request, call_next):
    rid = request.headers.get("x-request-id", "")
    rid = rid if rid.isalnum() and len(rid) <= 40 else uuid.uuid4().hex[:16]
    request.state.request_id = rid
    request_id_var.set(rid)
    st = get_settings()
    path = request.url.path
    ip = request.client.host if request.client else "unknown"
    t0 = time.perf_counter()
    try:
        if st.environment != "test" or request.headers.get("x-test-ratelimit"):
            limiter.check(f"all:{ip}", st.rate_limit_per_minute)
            if path.endswith("/auth/login"):
                limiter.check(f"login:{ip}", st.login_rate_limit_per_minute)
            if path.endswith(("/knowledge/ask", "/process")):
                limiter.check(f"ai:{ip}", st.ai_rate_limit_per_minute)
    except StarletteHTTPException as e:
        from app.observability.audit import record_security_event
        record_security_event(None, None, None, "rate_limited", "low", f"Rate limit exceeded on {path}", {"ip": ip}, rid)
        return JSONResponse({"detail": e.detail}, status_code=e.status_code, headers={"X-Request-ID": rid})
    response = await call_next(request)
    for k, v in SECURITY_HEADERS.items():
        response.headers.setdefault(k, v)
    response.headers["X-Request-ID"] = rid
    if path.startswith("/api/") and response.status_code >= 500:
        record_event("http", path[:100], status="error", latency_ms=(time.perf_counter() - t0) * 1000)
    return response


@app.exception_handler(StarletteHTTPException)
async def http_exc(request: Request, exc: StarletteHTTPException):
    return JSONResponse({"detail": exc.detail, "request_id": getattr(request.state, "request_id", "")},
                        status_code=exc.status_code)


@app.exception_handler(RequestValidationError)
async def validation_exc(request: Request, exc: RequestValidationError):
    errs = [{"loc": e["loc"], "msg": e["msg"]} for e in exc.errors()][:10]
    return JSONResponse({"detail": "Invalid request", "errors": errs}, status_code=422)


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    log.exception("unhandled error")  # internals are never returned to the client
    return JSONResponse({"detail": "Internal error", "request_id": getattr(request.state, "request_id", "")},
                        status_code=500)


for r in (auth.router, meetings.router, projects.router, approvals.router, knowledge.router, team.router,
          integrations.router, admin.router):
    app.include_router(r, prefix="/api")


@app.get("/api/health")
def health():
    from app.ai.embeddings import get_embedder
    from app.ai.llm import status_summary
    from app.ai.transcription import status as stt
    s = status_summary()
    ok, models = s["ollama"]["available"], s["ollama"]["models"]
    return {"status": "ok", "llm": {"ollama_available": ok, "models": models,
                                    "external_usable": s["external"]["usable"],
                                    "active_for_meetings": s["active_for_meetings"],
                                    "fallback": "rule_based (deterministic, not AI inference)" if not ok else None},
            "embeddings": get_embedder().name, "transcription": stt(), "integration_mode_default": get_settings().integration_mode}
