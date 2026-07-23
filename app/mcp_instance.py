"""
Holds the single FastMCP instance, separate from server.py, so that both
server.py (which registers tools + builds the Starlette app) and
graph_client.py (which needs mcp.get_context() to read per-request headers)
can import it without a circular import.
"""
from urllib.parse import urlparse

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

from .config import settings

# The MCP SDK enforces DNS-rebinding protection by checking the incoming
# `Host` header against an allow-list. Localhost variants are always
# allowed (for local dev / MCP Inspector). We also derive the deployed
# server's own hostname from PUBLIC_BASE_URL so requests made directly to
# the Cloud Run URL (or wherever this is deployed) aren't rejected with a
# 421 "Invalid Host header" — that header carries the real service
# hostname, not "localhost", once this is running anywhere but a laptop.
_allowed_hosts = ["127.0.0.1:*", "localhost:*", "[::1]:*"]
_public_host = urlparse(settings.public_base_url).netloc
if _public_host:
    _allowed_hosts.extend([_public_host, f"{_public_host}:*"])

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
    transport_security=TransportSecuritySettings(allowed_hosts=_allowed_hosts),
)