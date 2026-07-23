"""
Holds the single FastMCP instance, separate from server.py, so that both
server.py (which registers tools + builds the Starlette app) and
graph_client.py (which needs mcp.get_context() to read per-request headers)
can import it without a circular import.
"""
from mcp.server.fastmcp import FastMCP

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
)
