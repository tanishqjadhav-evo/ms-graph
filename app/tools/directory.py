"""User profile, People, Sites and Groups tools.

Covers: User.Read, User.Read.All, People.Read, Sites.Read.All, Group.Read.All.
"""
from ..graph_client import graph


def register(mcp):
    @mcp.tool()
    async def get_my_profile() -> dict:
        """Get the signed-in user's own profile (User.Read)."""
        return await graph.get("/me")

    @mcp.tool()
    async def search_users(query: str, top: int = 25) -> dict:
        """Search the organization's directory for users by name or email.

        NOTE: requires User.Read.All. If admin consent for this permission
        hasn't been granted in your tenant, this call will 403 — in that
        case only get_my_profile (User.Read) will work.

        Args:
            query: partial display name or email to search for
            top: max results (default 25, max 50)
        """
        top = min(max(top, 1), 50)
        users = await graph.get_paginated(
            "/users",
            params={
                "$search": f'"displayName:{query}"',
                "$count": "true",
                "$top": min(top, 50),
                "$select": "id,displayName,mail,jobTitle,userPrincipalName",
            },
            max_items=top,
            extra_headers={"ConsistencyLevel": "eventual"},
        )
        return {"count": len(users), "users": users}

    @mcp.tool()
    async def list_relevant_people(top: int = 25) -> dict:
        """List people relevant to the signed-in user (frequent contacts / org chart), via People.Read."""
        top = min(max(top, 1), 50)
        people = await graph.get_paginated("/me/people", params={"$top": min(top, 50)}, max_items=top)
        return {
            "count": len(people),
            "people": [
                {
                    "displayName": p.get("displayName"),
                    "emailAddress": (p.get("scoredEmailAddresses") or [{}])[0].get("address"),
                    "jobTitle": p.get("jobTitle"),
                }
                for p in people
            ],
        }

    @mcp.tool()
    async def search_sharepoint_sites(query: str, top: int = 10) -> dict:
        """Search SharePoint sites the user has access to, via Sites.Read.All.

        Args:
            query: search text (site name or keyword)
            top: max results (default 10, max 25)
        """
        top = min(max(top, 1), 25)
        sites = await graph.get_paginated(
            "/sites", params={"search": query, "$top": min(top, 25)}, max_items=top
        )
        return {
            "count": len(sites),
            "sites": [
                {"id": s.get("id"), "displayName": s.get("displayName"), "webUrl": s.get("webUrl")}
                for s in sites
            ],
        }

    @mcp.tool()
    async def list_my_groups(top: int = 50) -> dict:
        """List Microsoft 365 / security groups the signed-in user belongs to.

        NOTE: requires Group.Read.All, which per your tenant's app
        registration currently shows admin consent as NOT granted for
        Evonence LLC. This call will likely fail with a 403 until a tenant
        admin grants consent in Entra ID > Enterprise applications >
        (your app) > Permissions.

        Args:
            top: max results (default 50, max 100)
        """
        top = min(max(top, 1), 100)
        groups = await graph.get_paginated(
            "/me/memberOf", params={"$top": min(top, 100)}, max_items=top
        )
        return {
            "count": len(groups),
            "groups": [
                {
                    "id": g.get("id"),
                    "displayName": g.get("displayName"),
                    "type": g.get("@odata.type"),
                }
                for g in groups
            ],
        }
