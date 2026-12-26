"""One process serves the web app, the commerce API (/api) and the MCP server (/mcp)."""
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.cors import CORSMiddleware
from starlette.routing import Route

from .commerce import CommerceError
from .config import ROOT
from .mcp_server import mcp, mcp_app
from .routes import api
from .seed import prepare_database

logging.basicConfig(level=logging.INFO)
STATIC = ROOT / "frontend" / "dist"


@asynccontextmanager
async def lifespan(app: FastAPI):
    prepare_database()
    async with mcp.session_manager.run():
        yield


app = FastAPI(title="Twiggy Commerce API", version="1.0.0", lifespan=lifespan)
# Browser-based MCP clients call from other origins. Safe because auth is a bearer header, never a cookie.
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"],
                   expose_headers=["mcp-session-id", "mcp-protocol-version", "www-authenticate"])

_STATUS = {"UNKNOWN_CITY": 422, "BAD_LOCATION": 422, "DISH_NOT_FOUND": 404, "RESTAURANT_NOT_FOUND": 404, "ORDER_NOT_FOUND": 404,
           "NOT_IN_CART": 404, "OUTSIDE_DELIVERY_AREA": 409, "BLOCKED_BY_PROFILE": 403}


@app.exception_handler(CommerceError)
def commerce_error(_: Request, error: CommerceError) -> JSONResponse:
    return JSONResponse({"code": error.code, "detail": error.message}, status_code=_STATUS.get(error.code, 409))


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


app.include_router(api)


class McpEndpoint:
    """Hands /mcp and /mcp/ to the MCP app as /mcp. A mount would redirect /mcp to /mcp/, and the MCP app's own
    router would redirect /mcp/ to /mcp; some clients follow neither. A class, not a function: Starlette passes
    every HTTP method to an ASGI object, but treats a plain function as a GET-only page."""

    async def __call__(self, scope, receive, send):
        await mcp_app({**scope, "path": "/mcp", "raw_path": b"/mcp"}, receive, send)


for path in ("/mcp", "/mcp/"):
    app.router.routes.append(Route(path, endpoint=McpEndpoint()))

if STATIC.exists():
    app.mount("/assets", StaticFiles(directory=STATIC / "assets"))

    @app.get("/{path:path}", include_in_schema=False)
    def web_app(path: str) -> FileResponse:
        file = (STATIC / path).resolve()
        return FileResponse(file if path and file.is_relative_to(STATIC) and file.is_file() else STATIC / "index.html")
