"""
Assembles the MCP server (streamable HTTP transport) plus a few plain HTTP
routes needed for the Microsoft OAuth sign-in dance and health checks, all
served from a single Starlette ASGI app suitable for Cloud Run.

Endpoints:
  GET  /healthz          -> liveness/readiness probe (no auth)
  GET  /auth/login       -> starts Microsoft sign-in (do this once after deploy)
  GET  /auth/callback    -> Microsoft redirects here with the auth code
  GET  /auth/status      -> whether the service currently has a signed-in account
  *    /mcp              -> the MCP streamable-http endpoint (tools live here)
"""
import logging
import secrets

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, RedirectResponse
from starlette.routing import Route

from .auth import auth_manager
from .config import settings
from .mcp_instance import mcp
from .tools import calendar, mail, files, teams, directory

logging.basicConfig(level=settings.log_level)
logger = logging.getLogger("graph_mcp.server")

# Register all tool groups
calendar.register(mcp)
mail.register(mcp)
files.register(mcp)
teams.register(mcp)
directory.register(mcp)


# ---------------------------------------------------------------------------
# Plain HTTP routes (auth + health)
# ---------------------------------------------------------------------------

_pending_states: set[str] = set()  # tiny in-memory CSRF-state guard; fine for single-instance sign-in


async def healthz(request: Request):
    return PlainTextResponse("ok")


async def auth_status(request: Request):
    return JSONResponse({"authorized": auth_manager.is_authorized()})


async def auth_login(request: Request):
    state = secrets.token_urlsafe(16)
    _pending_states.add(state)
    url = auth_manager.get_auth_url(state=state)
    return RedirectResponse(url)


async def auth_callback(request: Request):
    error = request.query_params.get("error")
    if error:
        return PlainTextResponse(
            f"Sign-in failed: {error} — {request.query_params.get('error_description', '')}",
            status_code=400,
        )
    code = request.query_params.get("code")
    state = request.query_params.get("state")
    if not code:
        return PlainTextResponse("Missing 'code' parameter from Microsoft redirect.", status_code=400)
    if state not in _pending_states:
        logger.warning("Auth callback received with unrecognized state (continuing anyway).")
    else:
        _pending_states.discard(state)
    try:
        auth_manager.exchange_code_for_token(code)
    except Exception as exc:
        logger.exception("Token exchange failed")
        return PlainTextResponse(f"Token exchange failed: {exc}", status_code=500)
    return PlainTextResponse(
        "Microsoft 365 account connected successfully. You can close this tab and start using the MCP tools."
    )


async def auth_register(request: Request):
    return JSONResponse(
        {
            "error": "unsupported_grant_type",
            "error_description": "Dynamic OAuth client registration is not supported by this server. Please select None / Bearer Token auth in Inspector.",
        },
        status_code=400,
    )


# ---------------------------------------------------------------------------
# Bearer-secret protection for the MCP endpoint itself
# ---------------------------------------------------------------------------

class BearerSecretMiddleware(BaseHTTPMiddleware):
    """Requires *some* `Authorization: Bearer <token>` on /mcp requests.

    Two supported modes, both handled by this one check:

    1. Local/Inspector testing: the token equals MCP_SHARED_SECRET exactly.
       graph_client.py recognizes this and falls back to the single cached
       service-account token from the /auth/login flow.

    2. Gemini Enterprise (or any MCP client) configured with its own OAuth
       against Entra ID directly: the token is a real, per-user Microsoft
       Graph access token. This middleware does NOT validate it — it just
       requires *a* bearer token be present. An invalid/expired token
       simply fails later as a 401/403 from Microsoft Graph itself inside
       graph_client.py, which surfaces as a clear tool-call error rather
       than being silently blocked here. Real validation of the token's
       signature/audience happens at Microsoft's end, not this server's.
    """

    async def dispatch(self, request: Request, call_next):
        if request.url.path.startswith("/mcp"):
            auth_header = request.headers.get("authorization", "")
            if not auth_header.lower().startswith("bearer ") or not auth_header[7:].strip():
                return JSONResponse({"error": "unauthorized"}, status_code=401)
        return await call_next(request)


def build_app() -> Starlette:
    mcp_app = mcp.streamable_http_app()

    routes = [
        Route("/healthz", healthz, methods=["GET"]),
        Route("/auth/login", auth_login, methods=["GET"]),
        Route("/auth/callback", auth_callback, methods=["GET"]),
        Route("/auth/status", auth_status, methods=["GET"]),
        Route("/register", auth_register, methods=["POST", "GET"]),
    ]

    app = Starlette(
        routes=routes,
        middleware=[Middleware(BearerSecretMiddleware)],
        lifespan=mcp_app.router.lifespan_context,  # forward FastMCP's session-manager lifespan
    )
    app.mount("/", mcp_app)  # mcp_app itself only handles /mcp; other paths already matched above
    return app


app = build_app()
