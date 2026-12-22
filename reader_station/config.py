from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: SecretStr = SecretStr("postgresql://reader@localhost/reader")
    public_url: str = "http://127.0.0.1:8080"
    port: int = 8080
    bind_host: str = "0.0.0.0"
    feed_poll_minutes: int = Field(default=10, ge=5, le=15)
    feed_subscription_limit: int = Field(default=100, ge=1, le=200)
    library_items_limit: int = Field(default=1000, ge=1, le=10000)
    private_feed_entries_limit: int = Field(default=2500, ge=1, le=25000)
    account_storage_mib: int = Field(default=1024, ge=1, le=32768)
    max_upload_mib: int = Field(default=64, ge=1, le=64)
    max_restore_mib: int = Field(default=256, ge=1, le=4096)
    upload_timeout_seconds: int = Field(default=120, ge=5, le=1800)
    worker_concurrency: int = Field(default=2, ge=1, le=8)
    manual_refresh_sources_per_15_minutes: int = Field(default=30, ge=1, le=200)
    auth_mode: Literal["single-user", "oidc"] = "single-user"
    oidc_issuer: str = ""
    oidc_client_id: str = ""
    oidc_client_secret: SecretStr = SecretStr("")
    reader_admin_subjects: str = ""
    session_secret: SecretStr = SecretStr("")
    mcp_bootstrap_token: SecretStr = SecretStr("")
    mcp_account_subject: str = ""
    document_directory: str = "/var/lib/reader-station/documents"
    document_s3_bucket: str = ""
    document_s3_endpoint: str = ""
    document_s3_region: str = ""
    feed_fetch_blocked_domains: str = ""
    feed_catalog_token: SecretStr = SecretStr("")

    @model_validator(mode="after")
    def validate_auth(self):
        if self.auth_mode == "oidc" and not (
            self.oidc_issuer.startswith("https://")
            and self.public_url.startswith("https://")
            and self.oidc_client_id
            and self.oidc_client_secret.get_secret_value()
            and len(self.session_secret.get_secret_value()) >= 32
        ):
            raise ValueError("OIDC requires HTTPS issuer and public URL, client credentials, and a session secret")
        if self.mcp_bootstrap_token.get_secret_value():
            if len(self.mcp_bootstrap_token.get_secret_value()) < 32:
                raise ValueError("MCP requires a token of at least 32 characters")
            if self.auth_mode == "oidc" and not self.mcp_account_subject:
                raise ValueError("MCP in OIDC mode requires an explicit account subject")
        if self.feed_catalog_token.get_secret_value() and len(self.feed_catalog_token.get_secret_value()) < 32:
            raise ValueError("Feed catalog maintenance requires a token of at least 32 characters")
        return self


@lru_cache
def settings():
    return Settings()
