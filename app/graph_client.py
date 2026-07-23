"""
Thin async wrapper around the Microsoft Graph REST API (v1.0).

Token resolution order for every call:
  1. A per-request Microsoft Graph access token forwarded by the MCP client
     in the `Authorization: Bearer <token>` header of the current tool call.
     This is how Gemini Enterprise's own OAuth flow (configured against
     Entra ID directly) supplies a *different user's* token on every call —
     true per-user identity, no shared account involved.
  2. If no such token is present (e.g. MCP Inspector / local testing using
     the static MCP_SHARED_SECRET), fall back to the single cached
     service-account token from `auth_manager` (the `/auth/login` flow).
"""
import logging
from typing import Any, Optional

import httpx

from .auth import auth_manager
from .config import settings
from .mcp_instance import mcp  # FastMCP instance; used only for get_context()

logger = logging.getLogger("graph_mcp.graph")

GRAPH_BASE = "https://graph.microsoft.com/v1.0"


class GraphAPIError(RuntimeError):
    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code


def _incoming_bearer_token() -> Optional[str]:
    """Returns the raw bearer token the current tool call arrived with, if any."""
    try:
        ctx = mcp.get_context()
        request = ctx.request_context.request
        if request is None:
            return None
        auth_header = request.headers.get("authorization", "")
    except (LookupError, ValueError, AttributeError):
        # No active request context (e.g. called outside a real tool invocation)
        return None
    if not auth_header.lower().startswith("bearer "):
        return None
    return auth_header.split(" ", 1)[1].strip()


class GraphClient:
    def __init__(self):
        self._client = httpx.AsyncClient(timeout=30.0)

    async def _auth_headers(self) -> dict:
        incoming = _incoming_bearer_token()
        # The static MCP_SHARED_SECRET or local Inspector tokens (e.g. 'dev') are server-access
        # locks, not Microsoft Graph tokens. Only forward incoming if it is a real Graph JWT (starts with 'ey').
        # Otherwise, fall back to the cached service-account token from auth_manager.
        if (
            incoming
            and incoming != settings.mcp_shared_secret
            and (settings.mcp_shared_secret and incoming != settings.mcp_shared_secret)
            and incoming.startswith("ey")
        ):
            return {"Authorization": f"Bearer {incoming}"}
        token = auth_manager.get_access_token()
        return {"Authorization": f"Bearer {token}"}

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: Optional[dict] = None,
        json_body: Optional[Any] = None,
        content: Optional[bytes] = None,
        extra_headers: Optional[dict] = None,
    ) -> Any:
        url = path if path.startswith("http") else f"{GRAPH_BASE}{path}"
        headers = await self._auth_headers()
        if json_body is not None:
            headers["Content-Type"] = "application/json"
        if extra_headers:
            headers.update(extra_headers)

        resp = await self._client.request(
            method, url, headers=headers, params=params, json=json_body, content=content
        )

        if resp.status_code == 401:
            raise GraphAPIError(401, "Graph API returned 401 Unauthorized. The token may have expired.")
        if resp.status_code == 403:
            raise GraphAPIError(
                403,
                f"Graph API returned 403 Forbidden for {method} {path}. "
                "The scope needed for this call may not have admin consent granted in your tenant "
                "(e.g. ChannelMessage.Read.All, Group.Read.All, User.Read.All).",
            )
        if resp.status_code == 404:
            raise GraphAPIError(404, f"Graph API returned 404 Not Found for {method} {path}.")
        if resp.status_code >= 400:
            raise GraphAPIError(resp.status_code, f"Graph API error {resp.status_code}: {resp.text[:800]}")

        if resp.status_code == 204 or not resp.content:
            return {}
        ctype = resp.headers.get("content-type", "")
        if "application/json" in ctype:
            return resp.json()
        return {"content_bytes": resp.content, "content_type": ctype}

    async def get(self, path: str, params: Optional[dict] = None, extra_headers: Optional[dict] = None) -> Any:
        return await self.request("GET", path, params=params, extra_headers=extra_headers)

    async def get_paginated(
        self,
        path: str,
        params: Optional[dict] = None,
        max_items: int = 50,
        extra_headers: Optional[dict] = None,
    ) -> list:
        """Follows @odata.nextLink until max_items is reached or pages run out."""
        items: list = []
        url = path
        current_params = params
        while url and len(items) < max_items:
            data = await self.request("GET", url, params=current_params, extra_headers=extra_headers)
            items.extend(data.get("value", []))
            url = data.get("@odata.nextLink")
            current_params = None  # nextLink already encodes params
        return items[:max_items]

    async def post(self, path: str, json_body: Optional[Any] = None, extra_headers: Optional[dict] = None) -> Any:
        return await self.request("POST", path, json_body=json_body, extra_headers=extra_headers)

    async def patch(self, path: str, json_body: Optional[Any] = None, extra_headers: Optional[dict] = None) -> Any:
        return await self.request("PATCH", path, json_body=json_body, extra_headers=extra_headers)

    async def delete(self, path: str, extra_headers: Optional[dict] = None) -> Any:
        return await self.request("DELETE", path, extra_headers=extra_headers)

    async def put_bytes(self, path: str, content: bytes, content_type: str = "application/octet-stream") -> Any:
        return await self.request("PUT", path, content=content, extra_headers={"Content-Type": content_type})


graph = GraphClient()
