"""FastAPI app factory — static GUI + JSON API on a single port."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.types import ASGIApp, Receive, Scope, Send

from hermes_panel import __version__
from hermes_panel.config import Settings, get_settings
from hermes_panel.deps import get_settings_dep
from hermes_panel.mgmt import MgmtError
from hermes_panel.models import ApiResponse

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).parent / "static"


class NoCacheStatic(StaticFiles):
    """Buộc trình duyệt kiểm tra lại mỗi lần tải.

    Không có header này, sau khi nâng cấp panel người dùng vẫn chạy JS/CSS cũ
    trong cache cho tới khi tự bấm hard-reload.
    """

    def file_response(self, *args, **kwargs) -> Response:
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


class BasePathMiddleware:
    """Cho panel chạy được cả ở gốc domain lẫn dưới một tiền tố (vd `/panel`).

    Caddy `handle_path /panel/*` cắt tiền tố trước khi chuyển vào, nên app nhận
    `/api/...`. Mở thẳng cổng panel (không qua Caddy) thì đường dẫn vẫn còn
    `/panel/...` — middleware cắt giúp để cả hai cách đều chạy. `/panel` không
    có dấu `/` cuối được chuyển sang `/panel/`, nếu không mọi đường dẫn tương đối
    của giao diện sẽ trỏ lệch lên gốc domain.
    """

    def __init__(self, app: ASGIApp, base_path: str) -> None:
        self.app = app
        self.base = base_path

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if self.base and scope["type"] in ("http", "websocket"):
            path = scope["path"]
            if path == self.base and scope["type"] == "http":
                query = scope.get("query_string", b"").decode("latin-1")
                target = self.base + "/" + (f"?{query}" if query else "")
                await Response(status_code=308, headers={"Location": target})(scope, receive, send)
                return
            if path.startswith(self.base + "/"):
                scope = dict(scope)
                scope["path"] = path[len(self.base):]
                scope["raw_path"] = scope["path"].encode("utf-8")
        await self.app(scope, receive, send)


def render_index(settings: Settings) -> str:
    """index.html với <base href> và chế độ backend của máy này.

    Mọi đường dẫn trong giao diện là tương đối (`api/...`, `static/...`), nên chỉ
    cần đổi <base href> là chạy được dưới bất kỳ tiền tố nào.
    """
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    html = html.replace('<base href="/">', f'<base href="{settings.base_path}/">', 1)
    return html.replace(
        '<meta name="panel-backend" content="local">',
        f'<meta name="panel-backend" content="{settings.backend}">',
        1,
    )


def create_app() -> FastAPI:
    app = FastAPI(title="Hermes LAN Panel", version=__version__, docs_url=None, redoc_url=None)
    settings = get_settings()

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
        # Giữ header của HTTPException (vd WWW-Authenticate ở lỗi 401) — dựng
        # JSONResponse mới mà quên chúng là client mất manh mối để thử lại.
        return JSONResponse(
            status_code=exc.status_code,
            content=ApiResponse(ok=False, error=str(exc.detail)).model_dump(),
            headers=exc.headers,
        )

    @app.exception_handler(MgmtError)
    async def mgmt_error(request: Request, exc: MgmtError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=ApiResponse(ok=False, error=exc.message).model_dump(),
        )

    @app.exception_handler(Exception)
    async def unhandled_error(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Lỗi không bắt được tại %s", request.url)
        return JSONResponse(
            status_code=500,
            content=ApiResponse(ok=False, error="Lỗi nội bộ của panel").model_dump(),
        )

    @app.middleware("http")
    async def chat_cors(request: Request, call_next):
        """CORS chỉ cho /api/chat, và chỉ với origin đã khai báo.

        Cố ý KHÔNG dùng CORSMiddleware toàn app: như vậy trang web bên ngoài sẽ
        gọi được cả endpoint quản trị. Cũng không gửi
        Access-Control-Allow-Credentials — widget xác thực bằng khoá riêng, nên
        trình duyệt không cần (và không nên) kèm cookie phiên của panel.
        """
        origin = request.headers.get("origin", "")
        allowed = origin and origin in get_settings().widget_origins
        is_chat = request.url.path == "/api/chat"

        if is_chat and request.method == "OPTIONS":
            response = Response(status_code=204 if allowed else 403)
        else:
            response = await call_next(request)

        if is_chat and allowed:
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers["Access-Control-Allow-Headers"] = "Authorization, Content-Type"
            response.headers["Access-Control-Allow-Methods"] = "POST, OPTIONS"
            response.headers["Access-Control-Max-Age"] = "600"
            # Cache theo Origin, tránh proxy trả nhầm header của site khác.
            response.headers["Vary"] = "Origin"
        return response

    @app.get("/health", include_in_schema=False)
    async def health() -> dict:
        return {"ok": True, "version": __version__}

    from hermes_panel.routes import all_routers, tino_routers

    for router in tino_routers if settings.tino_mgmt else all_routers:
        app.include_router(router)

    app.mount("/static", NoCacheStatic(directory=STATIC_DIR), name="static")

    @app.get("/", include_in_schema=False)
    async def index(current: Annotated[Settings, Depends(get_settings_dep)]) -> HTMLResponse:
        return HTMLResponse(render_index(current), headers={"Cache-Control": "no-cache"})

    # Thêm cuối cùng = lớp ngoài cùng: cắt tiền tố trước mọi middleware khác.
    app.add_middleware(BasePathMiddleware, base_path=settings.base_path)
    return app


app = create_app()
