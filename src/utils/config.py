"""
Environment configuration management for Lassare Gateway.

Loads configuration from environment variables with validation and type safety.
"""

from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Application
    app_name: str = "lassare-gateway"
    environment: Literal["dev", "staging", "prod"] = "dev"

    @field_validator("environment", mode="before")
    @classmethod
    def normalize_environment(cls, v: str) -> str:
        """Normalize 'production' to 'prod' for consistency."""
        if v == "production":
            return "prod"
        return v
    debug: bool = False
    log_level: str = "INFO"

    # AWS
    aws_region: str = "us-east-1"
    dynamodb_table_name: str = "lassare-main"  # Also reads from DYNAMODB_TABLE env var
    dynamodb_table: str = ""  # Alias for DYNAMODB_TABLE env var
    dynamodb_endpoint_url: str | None = None  # For local DynamoDB (e.g., "http://localhost:8000")

    # Portal DynamoDB table (Approver Directory integration)
    portal_table_name: str = ""  # Set from PORTAL_TABLE_NAME or derived from environment

    # AWS Secrets Manager
    jwt_secret_name: str = ""  # Set from JWT_SECRET_NAME or derived from environment

    # SQS Queue URLs
    notification_queue_url: str = ""  # Unified notification queue (lassare-notifications-{env})
    slack_notifications_queue_url: str = ""  # Legacy - deprecated
    email_notifications_queue_url: str = ""  # Legacy - deprecated

    # Slack
    slack_bot_token_secret_prefix: str = ""  # Set from env or derived: lassare/{env}/slack/bot-token
    slack_signing_secret_prefix: str = ""  # Set from env or derived: lassare/{env}/slack/signing-secret

    # Slack OAuth (self-service install)
    slack_client_id: str = ""
    slack_client_secret_name: str = ""  # Secrets Manager name, e.g. lassare/{env}/slack-client-secret
    slack_signing_secret_name: str = ""  # Secrets Manager name, e.g. lassare/{env}/slack-signing-secret

    # SendGrid / SES
    sendgrid_api_key: str = ""  # Optional: for SendGrid
    ses_sender_email: str = "notifications@lassare.com"
    ses_max_send_rate: int = 10  # emails per second

    # Webhook
    webhook_secret_prefix: str = ""  # Set from env or derived: lassare/{env}/webhook

    # API Gateway
    api_gateway_url: str = "https://api.lassare.com"

    # Web UI (for email approval links)
    app_web_url: str = "https://app.lassare.com"

    # Security
    jwt_algorithm: str = "HS256"
    jwt_expiry_hours: int = 24

    # Performance
    dynamodb_cache_ttl_seconds: int = 300  # 5 minutes

    # Requests per minute per company (WebSocket ask/approve/pause_for_human)
    rate_limit_per_minute: int = 100

    # Observability
    enable_xray: bool = False
    cloudwatch_namespace: str = "Lassare"

    def model_post_init(self, __context: object) -> None:
        """Derive environment-specific defaults for fields not set via env vars."""
        env = self.environment
        defaults = {
            "portal_table_name": f"lassare-portal-{env}",
            "jwt_secret_name": f"lassare/{env}/jwt-signing-secret",
            "slack_bot_token_secret_prefix": f"lassare/{env}/slack/bot-token",
            "slack_signing_secret_prefix": f"lassare/{env}/slack/signing-secret",
            "webhook_secret_prefix": f"lassare/{env}/webhook",
        }
        for field, default in defaults.items():
            if not getattr(self, field):
                object.__setattr__(self, field, default)


# Global settings instance
_settings: Settings | None = None


def get_settings() -> Settings:
    """
    Get application settings.

    Returns:
        Settings: Application configuration

    Usage:
        from src.utils.config import get_settings

        settings = get_settings()
        print(settings.aws_region)
    """
    global _settings
    if _settings is None:
        _settings = Settings()
        # Support DYNAMODB_TABLE as alias for DYNAMODB_TABLE_NAME
        if _settings.dynamodb_table:
            _settings.dynamodb_table_name = _settings.dynamodb_table
    return _settings
