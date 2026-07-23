"""OneDrive / SharePoint file tools — requires Files.Read(.All) / Files.ReadWrite(.All)."""
import base64
from typing import Optional

from ..graph_client import graph


def register(mcp):
    @mcp.tool()
    async def list_onedrive_files(folder_path: str = "/", top: int = 50) -> dict:
        """List files and folders in the signed-in user's OneDrive at a given path.

        Args:
            folder_path: path relative to OneDrive root, "/" for root, e.g. "/Documents/Reports"
            top: max items to return (default 50, max 100)
        """
        top = min(max(top, 1), 100)
        path = "/me/drive/root/children" if folder_path in ("/", "") else (
            f"/me/drive/root:{folder_path}:/children"
        )
        items = await graph.get_paginated(path, params={"$top": min(top, 50)}, max_items=top)
        return {
            "count": len(items),
            "items": [
                {
                    "id": i.get("id"),
                    "name": i.get("name"),
                    "isFolder": "folder" in i,
                    "size": i.get("size"),
                    "lastModifiedDateTime": i.get("lastModifiedDateTime"),
                    "webUrl": i.get("webUrl"),
                }
                for i in items
            ],
        }

    @mcp.tool()
    async def search_files(query: str, top: int = 25) -> dict:
        """Search for files across the user's OneDrive (and shared files) by name/content.

        Args:
            query: search text
            top: max results (default 25, max 50)
        """
        top = min(max(top, 1), 50)
        results = await graph.get_paginated(
            f"/me/drive/root/search(q='{query}')", max_items=top
        )
        return {
            "count": len(results),
            "items": [
                {
                    "id": i.get("id"),
                    "name": i.get("name"),
                    "webUrl": i.get("webUrl"),
                    "lastModifiedDateTime": i.get("lastModifiedDateTime"),
                    "parentPath": (i.get("parentReference") or {}).get("path"),
                }
                for i in results
            ],
        }

    @mcp.tool()
    async def get_file_metadata(item_id: str) -> dict:
        """Get metadata (name, size, owner, links) for a OneDrive item by its id."""
        return await graph.get(f"/me/drive/items/{item_id}")

    @mcp.tool()
    async def read_file_content(item_id: str, max_bytes: int = 200_000) -> dict:
        """Download a file's content by item id. Returns UTF-8 text if decodable,
        otherwise base64-encoded bytes. Intended for small-to-medium text/office files.

        Args:
            item_id: the drive item id (from list_onedrive_files / search_files)
            max_bytes: safety cap on how much content to read (default ~200KB)
        """
        result = await graph.request("GET", f"/me/drive/items/{item_id}/content")
        content_bytes = result.get("content_bytes") if isinstance(result, dict) else None
        if content_bytes is None:
            return {"note": "No binary content returned; item may be a folder or unsupported type."}
        content_bytes = content_bytes[:max_bytes]
        try:
            return {"encoding": "utf-8", "content": content_bytes.decode("utf-8")}
        except UnicodeDecodeError:
            return {"encoding": "base64", "content": base64.b64encode(content_bytes).decode("ascii")}

    @mcp.tool()
    async def upload_file(
        folder_path: str,
        file_name: str,
        content_base64: str,
    ) -> dict:
        """Upload (create or overwrite) a small file (<4MB) in the user's OneDrive.

        Args:
            folder_path: destination folder path relative to OneDrive root, e.g. "/Documents"
            file_name: file name including extension, e.g. "report.txt"
            content_base64: file content encoded as base64
        """
        content = base64.b64decode(content_base64)
        if len(content) > 4 * 1024 * 1024:
            return {"error": "File too large for simple upload (>4MB). Use a resumable upload session instead."}
        clean_folder = folder_path.strip("/")
        if not clean_folder:
            path = f"/me/drive/root:/{file_name}:/content"
        else:
            path = f"/me/drive/root:/{clean_folder}/{file_name}:/content"
        result = await graph.put_bytes(path, content, content_type="application/octet-stream")
        return {
            "status": "uploaded",
            "id": result.get("id"),
            "name": result.get("name"),
            "webUrl": result.get("webUrl"),
        }

    @mcp.tool()
    async def delete_file(item_id: str) -> dict:
        """Delete a OneDrive file or folder by item id."""
        await graph.delete(f"/me/drive/items/{item_id}")
        return {"status": "deleted", "item_id": item_id}
