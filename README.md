# Microsoft 365 Graph MCP Server

## What this is

An MCP (Model Context Protocol) server that connects Gemini Enterprise to
Microsoft 365 — Outlook calendar, mail, OneDrive files, Teams chats, and
directory info — via the Microsoft Graph API.

It runs as a small Python web service (Cloud Run or anywhere else that can
host a container) and exposes Microsoft 365 actions as **tools** that Gemini
Enterprise can call during a conversation.

## What it can do

| Area | Examples of what you can ask Gemini |
|---|---|
| **Calendar** | "What's on my calendar this week?", "Schedule a meeting with John tomorrow at 3pm" |
| **Mail** | "Show me unread emails from my manager", "Send an email to the team about the delay" |
| **Files** | "Find the Q3 report in my OneDrive", "Upload this summary to my Documents folder" |
| **Teams / Chat** | "What did Sarah say in our chat today?", "Post an update in the Engineering channel" |
| **Directory** | "What's my job title?", "Find contact info for someone named Priya" |

It acts on behalf of **one signed-in Microsoft 365 account** (set up once via
a sign-in link) — think of it as a dedicated automation account that Gemini
Enterprise uses to do these tasks, rather than logging in as each individual
person who talks to it.

## Running it locally

Useful for testing before deploying anywhere.

1. Install dependencies (from the project root, ideally in a virtual
   environment):
   ```bash
   pip install -r requirements.txt
   ```
2. Copy `.env.example` to `.env` and fill in `AZURE_CLIENT_ID`,
   `AZURE_CLIENT_SECRET`, `AZURE_TENANT_ID`. Leave
   `PUBLIC_BASE_URL=http://localhost:8080`.
3. In Azure AD, make sure `http://localhost:8080/auth/callback` is added as
   a Redirect URI under the app's **Web** platform.
4. Start the server from the project root (not from inside `app/`):
   ```bash
   uvicorn main:app --host 0.0.0.0 --port 8080 --reload
   ```
5. Visit `http://localhost:8080/auth/login` once and sign in with the
   Microsoft 365 account you want it to act as.
6. Confirm it worked: `http://localhost:8080/auth/status` should return
   `{"authorized": true}`.

From here you can point an MCP client (e.g. MCP Inspector) at
`http://localhost:8080/mcp` to try out the tools before deploying.

## One-time setup (deployed)

1. Deploy the service (Cloud Run or similar) and note its URL, e.g.
   `https://graph-mcp-xxxx.a.run.app`.
2. Visit `https://graph-mcp-xxxx.a.run.app/auth/login` once and sign in with
   the Microsoft 365 account you want it to act as.
3. Confirm it worked: `https://graph-mcp-xxxx.a.run.app/auth/status` should
   return `{"authorized": true}`.

That's it — no further sign-in needed unless the connection is later revoked.

## Connecting it to Gemini Enterprise

In Gemini Enterprise's connector / tool settings, add a new MCP connection:

| Setting | Value |
|---|---|
| **Endpoint URL** | `https://graph-mcp-xxxx.a.run.app/mcp` |
| **Transport** | Streamable HTTP |
| **Auth type** | Bearer token |
| **Token** | the `MCP_SHARED_SECRET` value configured on the service |

Once connected, Gemini Enterprise will automatically discover all available
tools (calendar, mail, files, chat, directory) and can call them whenever a
user's request needs Microsoft 365 data or actions.

## Notes

- Some directory features (searching all users, listing groups, reading
  Teams channel messages) need admin consent granted in Entra ID before they
  work — everything else works as soon as the one-time sign-in is done.
- If the connection ever stops working, the fix is simply to visit
  `/auth/login` again and re-authorize.
