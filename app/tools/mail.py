"""Mail tools — requires Mail.Read / Mail.ReadWrite / Mail.Send."""
from typing import Optional

from ..graph_client import graph


def register(mcp):
    @mcp.tool()
    async def list_mail_messages(
        folder: str = "inbox",
        search: Optional[str] = None,
        top: int = 25,
    ) -> dict:
        """List messages in a mail folder, optionally filtered by a search string.

        Args:
            folder: well-known folder name ("inbox", "sentitems", "drafts", "deleteditems")
                    or a folder id
            search: free-text search across subject/body/sender (Graph $search syntax)
            top: max messages to return (default 25, max 100)
        """
        top = min(max(top, 1), 100)
        params = {"$orderby": "receivedDateTime desc", "$top": min(top, 50)}
        extra_headers = None
        if search:
            params = {"$search": f'"{search}"', "$top": min(top, 50)}
            extra_headers = {"ConsistencyLevel": "eventual"}
        messages = await graph.get_paginated(
            f"/me/mailFolders/{folder}/messages", params=params, max_items=top, extra_headers=extra_headers
        )
        return {
            "count": len(messages),
            "messages": [
                {
                    "id": m.get("id"),
                    "subject": m.get("subject"),
                    "from": (m.get("from") or {}).get("emailAddress", {}).get("address"),
                    "receivedDateTime": m.get("receivedDateTime"),
                    "isRead": m.get("isRead"),
                    "bodyPreview": m.get("bodyPreview"),
                    "hasAttachments": m.get("hasAttachments"),
                }
                for m in messages
            ],
        }

    @mcp.tool()
    async def get_mail_message(message_id: str) -> dict:
        """Get the full content (including HTML body) of a mail message by id."""
        return await graph.get(f"/me/messages/{message_id}")

    @mcp.tool()
    async def send_mail(
        to: list[str],
        subject: str,
        body_html: str,
        cc: Optional[list[str]] = None,
        bcc: Optional[list[str]] = None,
    ) -> dict:
        """Send an email as the signed-in user.

        Args:
            to: list of recipient email addresses
            subject: email subject
            body_html: HTML body content
            cc: optional list of cc email addresses
            bcc: optional list of bcc email addresses
        """
        def addr_list(emails):
            return [{"emailAddress": {"address": e}} for e in emails]

        payload = {
            "message": {
                "subject": subject,
                "body": {"contentType": "HTML", "content": body_html},
                "toRecipients": addr_list(to),
                "ccRecipients": addr_list(cc) if cc else [],
                "bccRecipients": addr_list(bcc) if bcc else [],
            },
            "saveToSentItems": True,
        }
        await graph.post("/me/sendMail", json_body=payload)
        return {"status": "sent", "to": to, "subject": subject}

    @mcp.tool()
    async def mark_mail_read(message_id: str, is_read: bool = True) -> dict:
        """Mark a message as read or unread."""
        return await graph.patch(f"/me/messages/{message_id}", json_body={"isRead": is_read})

    @mcp.tool()
    async def move_mail_message(message_id: str, destination_folder: str) -> dict:
        """Move a message to another folder.

        Args:
            message_id: id of the message to move
            destination_folder: well-known folder name (e.g. "archive", "deleteditems") or folder id
        """
        return await graph.post(
            f"/me/messages/{message_id}/move", json_body={"destinationId": destination_folder}
        )

    @mcp.tool()
    async def delete_mail_message(message_id: str) -> dict:
        """Delete a mail message by id."""
        await graph.delete(f"/me/messages/{message_id}")
        return {"status": "deleted", "message_id": message_id}
