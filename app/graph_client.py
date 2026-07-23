"""
Thin async wrapper around the Microsoft Graph REST API (v1.0).

Every call fetches a fresh (silently-refreshed) access token from the
auth manager, so callers never have to deal with tokens directly.
"""
import logging
from typing import Any, Optional

import httpx

from .auth import auth_manager

logger = logging.getLogger("graph_mcp.graph")

GRAPH_BASE = "https://graph.microsoft.com/v1.0"


class GraphAPIError(RuntimeError):
    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code


class GraphClient:
    def __init__(self):
        self._client = httpx.AsyncClient(timeout=30.0, follow_redirects=True)

    async def _auth_headers(self) -> dict:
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

    async def post(self, path: str, json_body: Optional[Any] = None) -> Any:
        return await self.request("POST", path, json_body=json_body)

    async def patch(self, path: str, json_body: Optional[Any] = None) -> Any:
        return await self.request("PATCH", path, json_body=json_body)

    async def delete(self, path: str) -> Any:
        return await self.request("DELETE", path)

    async def put_bytes(self, path: str, content: bytes, content_type: str = "application/octet-stream") -> Any:
        return await self.request("PUT", path, content=content, extra_headers={"Content-Type": content_type})


graph = GraphClient()
