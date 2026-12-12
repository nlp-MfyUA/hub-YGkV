"""Build the FastAPI application and attach all inbound routes and middleware."""
import logging
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlencode

from fastapi import APIRouter, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from config import access_sign, valid_sign, validate_runtime_config
from .body_limit import BodyLimitMiddleware
from models import APIErrorResponse

from .history import router as history_router
from .interview import router as interview_router
from .session import router as session_router

MAX_JSON_BODY_BYTES = 32 * 1024 * 1024
PROJECT_ROOT = Path(__file__).resolve().parent.parent


def create_app(static_dir: str | Path | None = None) -> FastAPI:
    """Create the app, keeping route modules independent from deployment setup."""
    static_root = Path(static_dir or PROJECT_ROOT / "static").expanduser().resolve()

    @asynccontextmanager
    async def lifespan(app):
        validate_runtime_config()
        yield

    app = FastAPI(
        lifespan=lifespan,
        title="Voice Interview Agent",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )

    app.add_middleware(BodyLimitMiddleware, limit=MAX_JSON_BODY_BYTES)

    @app.middleware("http")
    async def enforce_access_sign(request: Request, call_next):
        required = access_sign()
        if not required:
            return await call_next(request)
        path = request.url.path
        entry = path in ("/", "/voice-interview", "/voice-interview/", "/index.html")
        if request.method == "GET" and entry and valid_sign(request.query_params.get("sign")):
            clean = urlencode([(k, v) for k, v in request.query_params.multi_items() if k != "sign"])
            target = "/voice-interview/" if path in ("/", "/voice-interview") else path
            response = RedirectResponse(target + ("?" + clean if clean else ""), 302)
            response.set_cookie("_sign", required, httponly=True, secure=request.url.scheme == "https",
                                path="/", samesite="strict")
            response.headers["Referrer-Policy"] = "no-referrer"
            response.headers["Cache-Control"] = "no-store"
            return response
        if valid_sign(request.cookies.get("_sign")) or (request.method == "GET" and path in ("/", "/voice-interview")):
            return await call_next(request)
        if path.startswith(("/api/", "/voice-interview/api/")):
            return JSONResponse({"ok": False, "error": "未授权访问"}, 403)
        return HTMLResponse("<h2>403 · 需要有效的访问签名</h2>", 403)

    @app.exception_handler(RequestValidationError)
    async def request_validation_error(_request: Request, exc: RequestValidationError):
        message = "; ".join(item.get("msg", "请求参数无效") for item in exc.errors())
        return JSONResponse(
            status_code=400,
            content=APIErrorResponse(error=message or "请求参数无效").model_dump(mode="json"),
        )

    @app.exception_handler(ValueError)
    async def value_error(_request: Request, exc: ValueError):
        return JSONResponse(
            status_code=400,
            content=APIErrorResponse(error=str(exc)).model_dump(mode="json"),
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_request: Request, exc: StarletteHTTPException):
        return JSONResponse(
            status_code=exc.status_code,
            content=APIErrorResponse(error=str(exc.detail)).model_dump(mode="json"),
            headers=exc.headers,
        )

    @app.exception_handler(Exception)
    async def unexpected_error(_request: Request, exc: Exception):
        error_id = uuid.uuid4().hex
        logging.getLogger(__name__).exception("请求处理失败 [%s]", error_id)
        return JSONResponse(
            status_code=500,
            content={"ok": False, "error": "服务器内部错误", "error_id": error_id},
        )

    inbound_routers = APIRouter()
    inbound_routers.include_router(interview_router)
    inbound_routers.include_router(session_router)
    inbound_routers.include_router(history_router)
    app.include_router(inbound_routers, prefix="/api")
    app.include_router(inbound_routers, prefix="/voice-interview/api")

    @app.get("/", include_in_schema=False)
    def root_redirect():
        return RedirectResponse("/voice-interview/", status_code=301)

    @app.get("/voice-interview", include_in_schema=False)
    def app_prefix_redirect():
        return RedirectResponse("/voice-interview/", status_code=301)

    app.mount(
        "/voice-interview",
        StaticFiles(directory=str(static_root), html=True),
        name="voice-interview-static",
    )
    app.mount("/", StaticFiles(directory=str(static_root), html=True), name="static-root")
    return app


app = create_app()
