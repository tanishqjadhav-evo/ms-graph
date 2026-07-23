"""Teams & chat tools — Chat.Read / Chat.ReadWrite / Team.ReadBasic.All / ChannelMessage.Read.All."""
from ..graph_client import graph


def register(mcp):
    @mcp.tool()
    async def list_chats(top: int = 25) -> dict:
        """List the signed-in user's 1:1 and group chats."""
        top = min(max(top, 1), 50)
        chats = await graph.get_paginated("/me/chats", params={"$top": min(top, 50)}, max_items=top)
        return {
            "count": len(chats),
            "chats": [
                {
                    "id": c.get("id"),
                    "topic": c.get("topic"),
                    "chatType": c.get("chatType"),
                    "lastUpdatedDateTime": c.get("lastUpdatedDateTime"),
                }
                for c in chats
            ],
        }

    @mcp.tool()
    async def get_chat_messages(chat_id: str, top: int = 25) -> dict:
        """Get recent messages from a specific chat.

        Args:
            chat_id: id of the chat (from list_chats)
            top: max messages to return (default 25, max 50)
        """
        top = min(max(top, 1), 50)
        messages = await graph.get_paginated(
            f"/me/chats/{chat_id}/messages", params={"$top": min(top, 50)}, max_items=top
        )
        return {
            "count": len(messages),
            "messages": [
                {
                    "id": m.get("id"),
                    "from": (m.get("from") or {}).get("user", {}).get("displayName"),
                    "createdDateTime": m.get("createdDateTime"),
                    "content": (m.get("body") or {}).get("content"),
                }
                for m in messages
            ],
        }

    @mcp.tool()
    async def send_chat_message(chat_id: str, content_html: str) -> dict:
        """Send a message into an existing chat as the signed-in user.

        Args:
            chat_id: id of the chat (from list_chats)
            content_html: HTML content of the message
        """
        return await graph.post(
            f"/me/chats/{chat_id}/messages",
            json_body={"body": {"contentType": "html", "content": content_html}},
        )

    @mcp.tool()
    async def list_my_teams(top: int = 50) -> dict:
        """List the Microsoft Teams the signed-in user is a member of.
        Requires Team.ReadBasic.All (granted, no admin consent needed).
        """
        top = min(max(top, 1), 100)
        teams = await graph.get_paginated("/me/joinedTeams", max_items=top)
        return {
            "count": len(teams),
            "teams": [
                {"id": t.get("id"), "displayName": t.get("displayName"), "description": t.get("description")}
                for t in teams
            ],
        }

    @mcp.tool()
    async def list_team_channels(team_id: str) -> dict:
        """List the channels within a Microsoft Team.

        Args:
            team_id: id of the team (from list_my_teams)
        """
        channels = await graph.get_paginated(f"/teams/{team_id}/channels", max_items=100)
        return {
            "count": len(channels),
            "channels": [
                {"id": c.get("id"), "displayName": c.get("displayName"), "membershipType": c.get("membershipType")}
                for c in channels
            ],
        }

    @mcp.tool()
    async def list_channel_messages(team_id: str, channel_id: str, top: int = 25) -> dict:
        """List recent messages in a Team channel.

        NOTE: requires ChannelMessage.Read.All, which per your tenant's app
        registration currently shows admin consent as NOT granted for
        Evonence LLC. This call will likely fail with a 403 until a tenant
        admin grants consent for that permission in Entra ID > Enterprise
        applications > (your app) > Permissions.

        Args:
            team_id: id of the team (from list_my_teams)
            channel_id: id of the channel (from list_team_channels)
            top: max messages to return (default 25, max 50)
        """
        top = min(max(top, 1), 50)
        messages = await graph.get_paginated(
            f"/teams/{team_id}/channels/{channel_id}/messages",
            params={"$top": min(top, 50)},
            max_items=top,
        )
        return {
            "count": len(messages),
            "messages": [
                {
                    "id": m.get("id"),
                    "from": (m.get("from") or {}).get("user", {}).get("displayName"),
                    "createdDateTime": m.get("createdDateTime"),
                    "content": (m.get("body") or {}).get("content"),
                }
                for m in messages
            ],
        }
