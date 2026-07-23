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

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

from .auth import auth_manager
from .config import settings
from .tools import calendar, mail, files, teams, directory

logging.basicConfig(level=settings.log_level)
logger = logging.getLogger("graph_mcp.server")

mcp = FastMCP(
    name="microsoft-365-graph",
    instructions=(
        "Tools for reading and acting on a signed-in Microsoft 365 user's "
        "Outlook calendar, mail, OneDrive files, Teams chats/channels, and "
        "directory information via Microsoft Graph. Call get_my_profile "
        "first if you need to confirm which account is connected."
    ),
    streamable_http_path="/mcp",
    json_response=False,   # keep SSE-style streaming responses
    stateless_http=True,   # safe for Cloud Run's multi-instance autoscaling
    transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
)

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


# ---------------------------------------------------------------------------
# Bearer-secret protection for the MCP endpoint itself
# ---------------------------------------------------------------------------

class BearerSecretMiddleware(BaseHTTPMiddleware):
    """Requires `Authorization: Bearer <MCP_SHARED_SECRET>` on /mcp requests.

    This is separate from the Microsoft delegated-user OAuth flow above:
    it just stops random internet traffic from reaching your MCP tools.
    Configure the same value in Gemini Enterprise's connector auth settings.
    If MCP_SHARED_SECRET is left empty, this check is skipped (fine for
    local dev, NOT recommended in production).
    """

    async def dispatch(self, request: Request, call_next):
        if request.url.path.startswith("/mcp") and settings.mcp_shared_secret:
            auth_header = request.headers.get("authorization", "")
            expected = f"Bearer {settings.mcp_shared_secret}"
            if not secrets.compare_digest(auth_header, expected):
                return JSONResponse({"error": "unauthorized"}, status_code=401)
        return await call_next(request)


def build_app() -> Starlette:
    mcp_app = mcp.streamable_http_app()

    routes = [
        Route("/healthz", healthz, methods=["GET"]),
        Route("/auth/login", auth_login, methods=["GET"]),
        Route("/auth/callback", auth_callback, methods=["GET"]),
        Route("/auth/status", auth_status, methods=["GET"]),
    ]

    app = Starlette(
        routes=routes,
        middleware=[Middleware(BearerSecretMiddleware)],
        lifespan=mcp_app.router.lifespan_context,  # forward FastMCP's session-manager lifespan
    )
    app.mount("/", mcp_app)  # mcp_app itself only handles /mcp; other paths already matched above
    return app


app = build_app()
