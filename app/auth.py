"""
Delegated (on-behalf-of-a-signed-in-user) auth against Microsoft Entra ID
using MSAL's confidential client + authorization code flow.

Why this shape:
  All the Graph permissions you listed are DELEGATED, not application
  permissions. Delegated permissions require a real signed-in Microsoft 365
  user to have consented — there's no client-credentials/app-only shortcut.

  So this service does a one-time interactive sign-in (visit /auth/login),
  Entra ID redirects back to /auth/callback with an auth code, and MSAL
  exchanges that for an access + refresh token pair. The refresh token is
  cached and silently renewed after that, so day-to-day tool calls don't
  need any human in the loop.

  Cloud Run is stateless and can scale to multiple instances / cold start
  at any time, so the MSAL token cache is persisted to a GCS object rather
  than kept only in memory or on local disk.

  IMPORTANT CAVEAT: this pattern authenticates as ONE Microsoft 365 user
  (whoever completes /auth/login) — every Graph call this server makes acts
  as that user. That's the right model for a single-account automation
  integration (e.g. a dedicated service/automation mailbox). It is NOT
  per-end-user impersonation of every Gemini Enterprise user. If you need
  Gemini Enterprise to act as each individual caller, you'd extend this
  with the MCP Authorization spec (the MCP client does its own OAuth
  dance against Entra ID per user, and forwards a bearer token this server
  validates/uses directly) — see the README for notes on that extension.
"""
import logging
import os
import threading

import msal
from google.cloud import storage

from .config import settings

logger = logging.getLogger("graph_mcp.auth")

# Keep this list in sync with the delegated permissions actually granted
# on the Entra ID app registration. Scopes here are requested at sign-in
# time; Graph will 403 on any call whose specific scope wasn't consented.
GRAPH_SCOPES = [
    "Calendars.Read",
    "Calendars.ReadWrite",
    "Chat.Read",
    "Chat.ReadWrite",
    "Files.Read",
    "Files.Read.All",
    "Files.ReadWrite",
    "Files.ReadWrite.All",
    "Mail.Read",
    "Mail.ReadWrite",
    "Mail.Send",
    "People.Read",
    "Sites.Read.All",
    "Team.ReadBasic.All",
    "User.Read",
    #"User.Read.All",
    #"Group.Read.All",
    #"ChannelMessage.Read.All",
]

AUTHORITY = "https://login.microsoftonline.com/{tenant}"


class TokenCacheStore:
    """Persists MSAL's SerializableTokenCache to GCS (preferred) or local disk."""

    def __init__(self, bucket_name: str, blob_name: str, local_path: str):
        self.bucket_name = bucket_name
        self.blob_name = blob_name
        self.local_path = local_path
        self._lock = threading.Lock()
        self._gcs_client_instance = None

    @property
    def gcs_client(self):
        if self._gcs_client_instance is None and self.bucket_name:
            try:
                self._gcs_client_instance = storage.Client()
            except Exception:
                logger.exception("Could not initialize GCS storage client; falling back to local file cache.")
        return self._gcs_client_instance

    def load(self) -> msal.SerializableTokenCache:
        cache = msal.SerializableTokenCache()
        data = None
        client = self.gcs_client
        if client:
            try:
                blob = client.bucket(self.bucket_name).blob(self.blob_name)
                if blob.exists():
                    data = blob.download_as_text()
            except Exception:
                logger.exception("Could not load token cache from GCS; starting empty.")
        else:
            try:
                with open(self.local_path, "r") as f:
                    data = f.read()
            except FileNotFoundError:
                pass
        if data:
            cache.deserialize(data)
        return cache

    def save(self, cache: msal.SerializableTokenCache) -> None:
        if not cache.has_state_changed:
            return
        with self._lock:
            if not cache.has_state_changed:
                return
            data = cache.serialize()
            client = self.gcs_client
            if client:
                try:
                    blob = client.bucket(self.bucket_name).blob(self.blob_name)
                    blob.upload_from_string(data)
                    cache.has_state_changed = False
                    return
                except Exception:
                    logger.exception("Could not persist token cache to GCS; falling back to local disk.")
            dir_path = os.path.dirname(os.path.abspath(self.local_path))
            if dir_path:
                os.makedirs(dir_path, exist_ok=True)
            with open(self.local_path, "w") as f:
                f.write(data)
            cache.has_state_changed = False


class GraphAuthManager:
    def __init__(self):
        if not settings.azure_client_id or not settings.azure_tenant_id:
            logger.warning(
                "AZURE_CLIENT_ID / AZURE_TENANT_ID not set yet. "
                "The server will start, but Graph calls will fail until configured."
            )
        self.store = TokenCacheStore(
            settings.gcs_bucket, settings.gcs_blob_name, settings.local_token_cache_path
        )
        self.cache = self.store.load()
        self._lock = threading.Lock()
        self._app = None

    @property
    def app(self):
        """Lazily builds the MSAL client on first use.

        MSAL always performs a tenant OIDC-discovery network call
        (login.microsoftonline.com/.../.well-known/openid-configuration) the
        first time it builds the authority object. Doing this lazily (on the
        first real request) rather than at module import time means a
        transient network hiccup during container boot can't crash the
        whole Cloud Run instance before it even starts serving /healthz.
        """
        if self._app is None:
            with self._lock:
                if self._app is None:
                    self._app = msal.ConfidentialClientApplication(
                        client_id=settings.azure_client_id,
                        client_credential=settings.azure_client_secret,
                        authority=AUTHORITY.format(tenant=settings.azure_tenant_id),
                        token_cache=self.cache,
                        validate_authority=False,
                    )
        return self._app

    def redirect_uri(self) -> str:
        return f"{settings.public_base_url.rstrip('/')}/auth/callback"

    def get_auth_url(self, state: str) -> str:
        return self.app.get_authorization_request_url(
            GRAPH_SCOPES,
            redirect_uri=self.redirect_uri(),
            state=state,
        )

    def exchange_code_for_token(self, code: str) -> dict:
        with self._lock:
            result = self.app.acquire_token_by_authorization_code(
                code, scopes=GRAPH_SCOPES, redirect_uri=self.redirect_uri()
            )
            self.store.save(self.cache)
        if "error" in result:
            raise RuntimeError(f"{result.get('error')}: {result.get('error_description')}")
        return result

    def signed_in_account(self):
        accounts = self.app.get_accounts()
        return accounts[0] if accounts else None

    def get_access_token(self) -> str:
        """Returns a valid Graph access token, refreshing silently if needed."""
        account = self.signed_in_account()
        if not account:
            raise RuntimeError(
                "No signed-in Microsoft 365 account found. "
                f"Visit {settings.public_base_url.rstrip('/')}/auth/login once to authorize this service."
            )
        with self._lock:
            result = self.app.acquire_token_silent(GRAPH_SCOPES, account=account)
            self.store.save(self.cache)
        if not result or "access_token" not in result:
            raise RuntimeError(
                "Stored credentials could not be refreshed (refresh token may have expired "
                f"or been revoked). Visit {settings.public_base_url.rstrip('/')}/auth/login again."
            )
        return result["access_token"]

    def is_authorized(self) -> bool:
        return self.signed_in_account() is not None


auth_manager = GraphAuthManager()
