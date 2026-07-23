# Microsoft 365 Graph MCP Server

A Model Context Protocol (MCP) server, exposed over **streamable HTTP**, that
gives an MCP client (e.g. Gemini Enterprise) tools to read/act on a signed-in
Microsoft 365 user's Outlook calendar, mail, OneDrive files, Teams chats and
channels, and directory info — via Microsoft Graph.

Built for Cloud Run. Python 3.12, FastMCP (`mcp` SDK), MSAL, httpx, Starlette.

## How auth works (read this first)

Every permission in your Entra ID app registration is a **Delegated**
permission. Delegated permissions only work in the context of a signed-in
Microsoft 365 user — there is no app-only/client-credentials shortcut for
reading someone's calendar or mail.

So this server does a **one-time interactive sign-in**: you visit `/auth/login`
once after deploying, sign in as your organizational account, and Microsoft
redirects back to `/auth/callback` with an authorization code. MSAL exchanges
that for an access token + refresh token, which is cached (persisted to GCS
so it survives Cloud Run restarts/redeploys) and silently refreshed after
that. No human needs to be in the loop again until the refresh token itself
expires or is revoked (typically ~90 days of total inactivity, or immediately
if revoked by an admin / password change / conditional access policy).

**Important consequence:** every Graph call this server makes acts as the ONE
account that completed `/auth/login` — this is a single-account automation
integration (think: a dedicated automation/service mailbox), not per-user
impersonation of every person who talks to Gemini Enterprise through it. If
you need Gemini Enterprise to act as *each individual* end user, see
"Extending to per-user auth" at the bottom.

### Permissions that need admin consent

From the list you gave me, these three permissions are marked as requiring
admin consent, and the table indicates the first two are **not currently
granted for your tenant (Evonence LLC)**:

| Permission | Admin consent required | Status |
|---|---|---|
| `ChannelMessage.Read.All` | Yes | Not granted |
| `Group.Read.All` | Yes | Not granted |
| `User.Read.All` | Yes | Check in Entra ID |

The corresponding tools (`list_channel_messages`, `list_my_groups`,
`search_users`) are implemented and will work the moment a tenant admin
grants consent (Entra ID admin center → **Enterprise applications** → your
app → **Permissions** → **Grant admin consent**). Until then, calling them
will surface a clear 403 error rather than failing silently.

## 1. Azure AD / Entra ID app registration

You said you already have the app registration with these delegated scopes
configured — you just need to add one thing:

1. Go to **Entra ID → App registrations → (your app) → Authentication**.
2. Under **Platform configurations**, add a **Web** platform (not "Single-page
   application" — this server does the OAuth code exchange server-side).
3. Add a **Redirect URI**: `https://<your-cloud-run-url>/auth/callback`
   (you'll know the exact URL after the first deploy in step 3 below; you can
   deploy once, grab the URL, then come back and add this).
4. Under **Certificates & secrets**, create a **client secret** and copy its
   *value* immediately (you can't view it again later).
5. Note your **Application (client) ID** and **Directory (tenant) ID** from
   the Overview page.

## 2. Local development

```bash
cd graph-mcp-server
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
# edit .env: AZURE_CLIENT_ID, AZURE_CLIENT_SECRET, AZURE_TENANT_ID
# PUBLIC_BASE_URL=http://localhost:8080
# also add http://localhost:8080/auth/callback as a redirect URI in Azure AD if testing locally

uvicorn main:app --host 0.0.0.0 --port 8080 --reload
```

Then visit `http://localhost:8080/auth/login` in a browser, sign in, and you
should see "Microsoft 365 account connected successfully."

Check `http://localhost:8080/auth/status` → `{"authorized": true}`.

## 3. Deploy to Cloud Run

```bash
export PROJECT_ID=your-gcp-project
export REGION=us-central1
export SERVICE=graph-mcp-server
export BUCKET=your-gcp-project-graph-mcp-tokens   # must be globally unique

gcloud config set project $PROJECT_ID

# One-time: bucket to persist the MSAL token cache across deploys/restarts
gsutil mb -l $REGION gs://$BUCKET

# Build & push with Cloud Build
gcloud builds submit --tag gcr.io/$PROJECT_ID/$SERVICE

# Generate a shared secret Gemini Enterprise will send as a bearer token
MCP_SECRET=$(python3 -c "import secrets; print(secrets.token_urlsafe(32))")
echo "Save this — Gemini Enterprise connector config needs it: $MCP_SECRET"

# Deploy (placeholder PUBLIC_BASE_URL first; Cloud Run tells you the real URL)
gcloud run deploy $SERVICE \
  --image gcr.io/$PROJECT_ID/$SERVICE \
  --region $REGION \
  --platform managed \
  --allow-unauthenticated \
  --min-instances 1 \
  --set-env-vars "AZURE_CLIENT_ID=<client-id>,AZURE_TENANT_ID=<tenant-id>,GCS_BUCKET=$BUCKET,MCP_SHARED_SECRET=$MCP_SECRET,PUBLIC_BASE_URL=https://placeholder" \
  --set-secrets "AZURE_CLIENT_SECRET=graph-mcp-client-secret:latest"

# Grab the actual URL Cloud Run assigned...
SERVICE_URL=$(gcloud run services describe $SERVICE --region $REGION --format='value(status.url)')
echo $SERVICE_URL

# ...then update PUBLIC_BASE_URL to the real URL
gcloud run deploy $SERVICE \
  --image gcr.io/$PROJECT_ID/$SERVICE \
  --region $REGION \
  --update-env-vars "PUBLIC_BASE_URL=$SERVICE_URL"
```

Notes:
- `AZURE_CLIENT_SECRET` is passed via `--set-secrets` from Secret Manager
  (recommended) rather than a plain env var. Create it first with:
  `echo -n "your-secret-value" | gcloud secrets create graph-mcp-client-secret --data-file=-`
  and grant the Cloud Run service account `roles/secretmanager.secretAccessor`.
- Grant the Cloud Run service account `roles/storage.objectAdmin` on
  `$BUCKET` so it can read/write the token cache.
- `--min-instances 1` avoids cold-start MSAL discovery delays and keeps the
  in-memory OAuth `state` value alive across the login redirect. With
  `min-instances 0` the very first `/auth/login` occasionally needs a retry
  if a cold start happens mid-flow — harmless, just click login again.
- Now add `https://<SERVICE_URL>/auth/callback` as a Redirect URI back in
  Azure AD (step 1.3 above), then visit `https://<SERVICE_URL>/auth/login`
  once to complete sign-in.

## 4. Connect it to Gemini Enterprise

Gemini Enterprise's custom MCP connector only supports full **OAuth 2.0**
(or no auth at all) — it doesn't have a plain API-key/bearer-secret field.
The good part: your Entra ID app registration already *is* a full OAuth 2.0
provider, so you point Gemini Enterprise directly at Microsoft's own
endpoints, reusing the same app registration. This also means **each Gemini
Enterprise user signs in with their own Microsoft account** — real per-user
identity, not the single shared account from `/auth/login`.

**One extra Azure AD step first:** add Gemini Enterprise's own redirect URL
as another Redirect URI on your app (Entra ID → App registrations → your
app → Authentication → Web platform → Add URI):
```
https://vertexaisearch.cloud.google.com/oauth-redirect
```

Then in Gemini Enterprise's **Add MCP server** → **Authentication settings**:

| Field | Value |
|---|---|
| **MCP Server URL** | `https://<SERVICE_URL>/mcp` |
| **Authorization URL** | `https://login.microsoftonline.com/<AZURE_TENANT_ID>/oauth2/v2.0/authorize` |
| **Authorization URL Parameters** | `&prompt=consent` (optional — forces a fresh consent screen) |
| **Token URL** | `https://login.microsoftonline.com/<AZURE_TENANT_ID>/oauth2/v2.0/token` |
| **Client ID** | your `AZURE_CLIENT_ID` |
| **Client Secret** | your `AZURE_CLIENT_SECRET` |
| **Scopes** | `offline_access openid profile https://graph.microsoft.com/Calendars.Read https://graph.microsoft.com/Calendars.ReadWrite https://graph.microsoft.com/Mail.Read https://graph.microsoft.com/Mail.ReadWrite https://graph.microsoft.com/Mail.Send https://graph.microsoft.com/Files.Read https://graph.microsoft.com/Files.Read.All https://graph.microsoft.com/Files.ReadWrite https://graph.microsoft.com/Files.ReadWrite.All https://graph.microsoft.com/Chat.Read https://graph.microsoft.com/Chat.ReadWrite https://graph.microsoft.com/Team.ReadBasic.All https://graph.microsoft.com/People.Read https://graph.microsoft.com/Sites.Read.All https://graph.microsoft.com/User.Read` |

Click **Login** to test the flow, then continue through the wizard as normal.

**Why this works without extra code:** the server checks each tool call's
`Authorization` header. If Gemini Enterprise supplies a real Microsoft
access token (because it authenticated the end user directly against
Entra ID above), the server uses *that* token straight against Graph — no
`/auth/login`, no shared account, genuinely per-user. `/auth/login` and the
`MCP_SHARED_SECRET` still exist for local/MCP-Inspector testing, but once
Gemini Enterprise is wired up this way, they're no longer what's actually
authenticating each end user's requests.

**Leave out the three admin-consent scopes** (`Group.Read.All`,
`ChannelMessage.Read.All`, `User.Read.All`) from the Scopes field until
your tenant admin grants consent — including an ungranted scope in the
request can cause the whole consent to fail for non-admin users (the
"Need admin approval" screen). Add them back in once consent is granted.

## Available tools

| Area | Tools | Scopes used |
|---|---|---|
| Calendar | `list_calendar_events`, `get_calendar_event`, `create_calendar_event`, `update_calendar_event`, `delete_calendar_event` | `Calendars.Read`, `Calendars.ReadWrite` |
| Mail | `list_mail_messages`, `get_mail_message`, `send_mail`, `mark_mail_read`, `move_mail_message`, `delete_mail_message` | `Mail.Read`, `Mail.ReadWrite`, `Mail.Send` |
| Files | `list_onedrive_files`, `search_files`, `get_file_metadata`, `read_file_content`, `upload_file`, `delete_file` | `Files.Read(.All)`, `Files.ReadWrite(.All)` |
| Teams/Chat | `list_chats`, `get_chat_messages`, `send_chat_message`, `list_my_teams`, `list_team_channels`, `list_channel_messages`* | `Chat.Read`, `Chat.ReadWrite`, `Team.ReadBasic.All`, `ChannelMessage.Read.All`* |
| Directory | `get_my_profile`, `search_users`*, `list_relevant_people`, `search_sharepoint_sites`, `list_my_groups`* | `User.Read`, `User.Read.All`*, `People.Read`, `Sites.Read.All`, `Group.Read.All`* |

\* needs admin consent — see the table above.

## Per-user auth (already supported, via Gemini Enterprise's own OAuth)

As of section 4 above, this server supports two modes at once, decided
per-request by what's in the `Authorization` header:

- **A real Microsoft Graph access token** (Gemini Enterprise configured with
  its own OAuth against Entra ID, as in section 4) → used directly against
  Graph, so every call acts as *that specific signed-in user*. No token
  exchange needed, since the token was already requested with Graph scopes
  against the v2.0 endpoint.
- **The static `MCP_SHARED_SECRET`** (MCP Inspector, or any client without
  its own OAuth setup) → falls back to the single cached service account
  from `/auth/login`.

`app/graph_client.py`'s `_incoming_bearer_token()` / `_auth_headers()` is
where this decision happens, using `mcp.get_context()` to read the current
tool call's raw HTTP request headers.

One thing this server does **not** do: validate the incoming token's
signature/audience/expiry itself. An invalid or expired token simply gets
rejected by Microsoft Graph on the actual API call (surfacing as a normal
401/403 tool error) rather than being checked up front. If you want the
server itself to reject bad tokens earlier (e.g. to avoid even attempting
a Graph call), the next step would be validating against Entra ID's JWKS
before use — worth adding if this sees production traffic beyond a small
team.
