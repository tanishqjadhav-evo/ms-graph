"""
Central configuration, loaded from environment variables.

On Cloud Run, set these as environment variables / secrets (see README.md).
For local dev, copy .env.example to .env and fill it in.
"""
import os
import tempfile

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # --- Azure AD / Entra ID app registration ---
    azure_client_id: str = ""
    azure_client_secret: str = ""
    azure_tenant_id: str = ""

    # Public base URL of THIS service, e.g. https://graph-mcp-xxxx-uc.a.run.app
    # Used to build the OAuth redirect_uri (must exactly match what's registered
    # in Azure AD under Authentication > Redirect URIs).
    public_base_url: str = "http://localhost:8080"

    # --- Token cache persistence ---
    # If gcs_bucket is set, the MSAL token cache is persisted to GCS so it
    # survives Cloud Run cold starts / multiple instances. Otherwise it falls
    # back to a local file (fine for local dev, NOT durable on Cloud Run).
    gcs_bucket: str = ""
    gcs_blob_name: str = "graph-mcp/token_cache.bin"
    local_token_cache_path: str = os.path.join(tempfile.gettempdir(), "token_cache.bin")

    # --- Shared secret required from callers of the MCP endpoint ---
    # Simple bearer secret Gemini Enterprise / any client must send in
    # `Authorization: Bearer <mcp_shared_secret>` to reach the MCP endpoint.
    # This protects your Graph-connected server from being called by randoms.
    # (Independent from the Microsoft delegated-user OAuth flow below.)
    mcp_shared_secret: str = ""

    # --- Server ---
    host: str = "0.0.0.0"
    port: int = 8080
    log_level: str = "INFO"

    # Max items returned by list-style tools unless the caller overrides it
    default_page_size: int = 25
    max_page_size: int = 100


settings = Settings()
