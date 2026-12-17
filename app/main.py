"""FastAPI application: intake UI (/), HITL dashboard (/review), JSON API (/api/*), docs (/docs)."""

import json
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.branding import BRAND_FILES, brand_media_type, brand_path
from app.chat.api import KEY_HEADER, register_chat_routes
from app.config import load_settings
from app.container import Container, build_container
from app.guard.input_guard import InputRejected
from app.hitl import ReviewError
from app.models import ReviewDecision, ReviewFeedback, RouteRequest, RouteResponse
from app.providers.secrets import install_log_scrubber
from app.security import BodySizeLimitMiddleware, Principal, RateLimiter, SecurityHeadersMiddleware, authenticate, client_key

log = logging.getLogger("intent_router")
WEB_DIST = Path(__file__).parent / "web_dist"
ALLOWED_ORIGINS = ["http://localhost:8000", "http://127.0.0.1:8000", "http://localhost:5173", "http://127.0.0.1:5173"]


def create_app(container: Container | None = None, start_health_thread: bool = True) -> FastAPI:
    install_log_scrubber()
    holder: dict[str, Container] = {}
    limiter = RateLimiter()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        c = container or build_container()
        holder["c"] = c
        if start_health_thread:
            c.status.start()
        c.audit.append("startup", details={"llm_online": c.status.online, "llm_detail": c.status.detail, "version": __version__})
        log.info("Intent Router ready; LLM: %s", c.status.detail)
        yield
        c.status.stop()

    app = FastAPI(
        title="Intent Router",
        version=__version__,
        description="Routes one free-text request to the right handler with minimal follow-ups. "
        "Authenticate with the `X-API-Key` header (user or reviewer key from `.env`).",
        lifespan=lifespan,
    )
    if container is not None:
        holder["c"] = container

    def get_c() -> Container:
        return holder["c"]

    def principal(x_api_key: Annotated[str | None, Header()] = None) -> Principal:
        c = get_c()
        return authenticate(x_api_key, c.settings.user_keys, c.settings.reviewer_keys)

    def user(request: Request, p: Annotated[Principal, Depends(principal)]) -> Principal:
        c = get_c()
        lim = c.settings.config.limits
        limiter.check(client_key(request, p), lim.reviewer_rate_limit_per_minute if p.role == "reviewer" else lim.rate_limit_per_minute)
        return p

    def reviewer(p: Annotated[Principal, Depends(user)]) -> Principal:
        if p.role != "reviewer":
            raise HTTPException(403, "Reviewer role required")
        return p

    # Middleware order: outermost added last.
    app.add_middleware(
        CORSMiddleware, allow_origins=ALLOWED_ORIGINS, allow_methods=["GET", "POST"], allow_headers=["X-API-Key", KEY_HEADER, "Content-Type"]
    )
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=(container.settings if container else load_settings()).config.limits.max_body_bytes)
    app.add_middleware(SecurityHeadersMiddleware)
    if (WEB_DIST / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=WEB_DIST / "assets"), name="assets")

    @app.exception_handler(InputRejected)
    async def _rejected(_: Request, exc: InputRejected) -> JSONResponse:
        return JSONResponse({"detail": exc.reason}, status_code=exc.status_code)

    # ---------------- pages
    def spa() -> Response:
        index = WEB_DIST / "index.html"
        if not index.exists():
            return HTMLResponse(
                "<h1>Frontend not built</h1><p>Run <code>npm ci && npm run build</code> in <code>web/</code>, or use the Docker image.</p>",
                status_code=503,
            )
        return FileResponse(index, headers={"Cache-Control": "no-cache"})

    @app.get("/", include_in_schema=False)
    def index() -> Response:
        return spa()

    @app.get("/review", include_in_schema=False)
    def review_page() -> Response:
        return spa()

    @app.get("/favicon.svg", include_in_schema=False)
    def favicon() -> Response:
        f = WEB_DIST / "favicon.svg"
        return FileResponse(f, media_type="image/svg+xml") if f.exists() else Response(status_code=404)

    @app.get("/theme-init.js", include_in_schema=False)
    def theme_init() -> Response:
        f = WEB_DIST / "theme-init.js"
        return FileResponse(f, media_type="text/javascript") if f.exists() else Response(status_code=404)

    @app.get("/ribbon-still.webp", include_in_schema=False)
    def ribbon_still() -> Response:
        f = WEB_DIST / "ribbon-still.webp"  # pre-rendered static fallback for the 3D background
        return FileResponse(f, media_type="image/webp", headers={"Cache-Control": "public, max-age=86400"}) if f.exists() else Response(status_code=404)

    @app.get("/brand/{name}", include_in_schema=False)
    def brand_file(name: str) -> Response:
        f = brand_path(name)  # fixed allow-list: no path traversal
        if f is None:
            return Response(status_code=404)
        return FileResponse(f, media_type=brand_media_type(f, BRAND_FILES[name]), headers={"Cache-Control": "public, max-age=86400"})

    @app.get("/api/me", tags=["system"])
    def me(p: Annotated[Principal, Depends(user)]) -> dict[str, str]:
        return {"name": p.name, "role": p.role}

    # ---------------- public status
    @app.get("/api/status", tags=["system"])
    def api_status() -> dict[str, Any]:
        c = get_c()
        return {
            "version": __version__,
            "llm_online": c.status.online,
            "llm_detail": c.status.detail,
            "llm_model": getattr(c.llm, "model", None),
            "embedder": c.embedder.name,
            "pii_backend": c.redactor.backend,
            "policy_placeholders": c.policies.placeholders,
            "auth_configured": bool(c.settings.user_keys or c.settings.reviewer_keys),
        }

    # ---------------- user API
    @app.post("/api/route", response_model=RouteResponse, tags=["routing"])
    def route(req: RouteRequest, p: Annotated[Principal, Depends(user)]) -> RouteResponse:
        return get_c().orchestrator.handle(req.text, user_id=p.name, conversation_id=req.conversation_id)

    @app.get("/api/requests/{request_id}", tags=["routing"])
    def get_request(request_id: str, p: Annotated[Principal, Depends(user)]) -> dict[str, Any]:
        rows = get_c().db.query("SELECT user_id, response FROM requests WHERE id = ?", (request_id,))
        if not rows or (rows[0]["user_id"] != p.name and p.role != "reviewer"):
            raise HTTPException(404, "Not found")
        return json.loads(rows[0]["response"])

    @app.get("/api/intents", tags=["routing"])
    def intents(_: Annotated[Principal, Depends(user)]) -> list[dict[str, Any]]:
        return [
            {"name": i.name, "description": i.description, "risk_level": i.risk_level, "side_effects": i.side_effects} for i in get_c().registry.all()
        ]

    # ---------------- reviewer API
    @app.get("/api/reviews", tags=["review"])
    def list_reviews(
        _: Annotated[Principal, Depends(reviewer)], status: str | None = Query("pending", pattern="^(pending|approved|rejected|edited|all)$")
    ) -> list[dict[str, Any]]:
        return get_c().reviews.list(None if status == "all" else status)

    @app.get("/api/reviews/{review_id}", tags=["review"])
    def get_review(review_id: int, _: Annotated[Principal, Depends(reviewer)]) -> dict[str, Any]:
        try:
            return get_c().reviews.get(review_id)
        except ReviewError as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.post("/api/reviews/{review_id}/decision", tags=["review"])
    def decide(review_id: int, body: ReviewDecision, p: Annotated[Principal, Depends(reviewer)]) -> dict[str, Any]:
        try:
            return get_c().reviews.decide(review_id, p.name, body.action, body.edited_response, body.reason)
        except ReviewError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/reviews/{review_id}/feedback", tags=["review"])
    def feedback(review_id: int, body: ReviewFeedback, p: Annotated[Principal, Depends(reviewer)]) -> dict[str, Any]:
        try:
            return get_c().reviews.feedback(review_id, p.name, body.label, body.corrected_intent)
        except ReviewError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/api/metrics", tags=["review"])
    def metrics(_: Annotated[Principal, Depends(reviewer)]) -> dict[str, Any]:
        return get_c().orchestrator.metrics()

    @app.get("/api/audit/verify", tags=["compliance"])
    def audit_verify(_: Annotated[Principal, Depends(reviewer)]) -> dict[str, Any]:
        r = get_c().audit.verify()
        return {"ok": r.ok, "rows": r.rows, "first_bad_id": r.first_bad_id, "message": r.message}

    @app.get("/api/policies", tags=["compliance"])
    def policies(_: Annotated[Principal, Depends(reviewer)]) -> list[dict[str, Any]]:
        return [{"key": d.key, "title": d.title, "placeholder": d.placeholder, "loaded": d.loaded} for d in get_c().policies.docs]

    register_chat_routes(app, get_c, user)

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, exc: Exception) -> JSONResponse:
        log.exception("unhandled error")  # the log scrubber removes any key from the message and traceback
        return JSONResponse({"detail": "Internal server error"}, status_code=500)

    return app


app = create_app()
