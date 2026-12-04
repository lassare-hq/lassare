"""
Environment Configuration Management for Portal Backend

Portal-specific environment variables using Pydantic BaseSettings pattern.
Following pattern from src/utils/config.py (shared patterns).

Portal uses DIFFERENT environment variables than Gateway:
- COGNITO_USER_POOL_ID, COGNITO_CLIENT_ID (Cognito-specific for portal)
- PORTAL_TABLE_NAME (separate DynamoDB table: lassare-portal-{env})
- Different Lambda memory configurations (512MB vs gateway configs)
"""

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class PortalSettings(BaseSettings):
    """
    Portal-specific configuration settings.

    Environment Variables:
    - ENVIRONMENT: dev, staging, prod
    - AWS_REGION: AWS region (default: us-east-1)
    - PORTAL_TABLE_NAME: DynamoDB table name (lassare-portal-{env})
    - COGNITO_USER_POOL_ID: AWS Cognito User Pool ID
    - COGNITO_CLIENT_ID: AWS Cognito User Pool Client ID
    - COGNITO_REGION: AWS region for Cognito (default: same as AWS_REGION)
    - JWT_ALGORITHM: JWT algorithm (RS256 for Cognito)
    - LOG_LEVEL: Logging level (INFO, DEBUG, WARNING, ERROR)
    - WEBHOOK_DLQ_URL: SQS Dead-Letter Queue URL for failed webhooks
    """

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", case_sensitive=False, extra="ignore")

    # Environment
    environment: str = Field(default="dev", description="Environment name (dev, staging, prod)")
    aws_region: str = Field(default="us-east-1", description="AWS region")
    log_level: str = Field(default="INFO", description="Logging level")

    # DynamoDB
    portal_table_name: str = Field(..., description="DynamoDB table name for portal data (lassare-portal-{env})")
    gateway_table_name: str = Field(
        default="",
        description="Gateway's DynamoDB table name (lassare-main-{env}) - Portal writes channel configs here",
    )
    dynamodb_endpoint_url: str | None = Field(
        default=None, description="DynamoDB endpoint URL (for local development with DynamoDB Local)"
    )

    # AWS Cognito (portal-specific authentication)
    cognito_user_pool_id: str = Field(..., description="AWS Cognito User Pool ID for customer authentication")
    cognito_client_id: str = Field(..., description="AWS Cognito User Pool Client ID for frontend")
    cognito_region: str | None = Field(
        default=None, description="AWS region for Cognito (defaults to aws_region if not set)"
    )

    # JWT Configuration (Cognito RS256 tokens)
    jwt_algorithm: str = Field(default="RS256", description="JWT algorithm (RS256 for Cognito public key validation)")
    jwt_audience: str | None = Field(default=None, description="JWT audience claim validation (Cognito client_id)")

    # SQS (webhook delivery infrastructure)
    webhook_delivery_queue_url: str | None = Field(
        default=None, description="SQS FIFO Queue URL for webhook delivery (lassare-webhook-delivery-{env}.fifo)"
    )
    webhook_dlq_url: str | None = Field(
        default=None, description="SQS Dead-Letter Queue URL for failed webhook deliveries"
    )

    # API Configuration
    api_gateway_url: str | None = Field(default=None, description="API Gateway endpoint URL (for CORS validation)")

    # Gateway API (for internal Portal → Gateway communication)
    gateway_api_url: str = Field(
        default="",
        description="Gateway API URL for internal communication (Slack validation, etc.)"
    )
    gateway_ws_url: str = Field(
        default="",
        description="Gateway WebSocket URL for SDK test (wss://ws.lassare.com in prod)"
    )
    gateway_api_key: str | None = Field(
        default=None,
        description="API key for Portal → Gateway communication"
    )

    # Feature Flags
    enable_pii_redaction: bool = Field(
        default=True, description="Enable PII redaction in logs (reuses src/utils/pii_redaction.py)"
    )
    enable_metrics: bool = Field(default=True, description="Enable CloudWatch metrics publishing")

    # Legal Compliance
    current_terms_version: str = Field(
        default="2026-02",
        description="Current Terms of Service version (e.g., '2026-02'). Update when ToS changes."
    )
    current_privacy_version: str = Field(
        default="2026-02",
        description="Current Privacy Policy version (e.g., '2026-02'). Update when privacy policy changes."
    )
    terms_effective_date: str | None = Field(
        default=None,
        description="ISO 8601 date when next terms version takes effect (for 30-day notification)"
    )
    privacy_effective_date: str | None = Field(
        default=None,
        description="ISO 8601 date when next privacy version takes effect (for 30-day notification)"
    )
    current_dpa_version: str = Field(
        default="2026-02",
        description="Current Data Processing Agreement version (e.g., '2026-02'). Update when DPA changes."
    )
    dpa_effective_date: str | None = Field(
        default=None,
        description="ISO 8601 date when next DPA version takes effect (for 30-day notification)"
    )

    def model_post_init(self, __context: object) -> None:
        """Derive environment-specific defaults for fields not set via env vars."""
        env = self.environment
        defaults = {
            "gateway_table_name": f"lassare-main-{env}",
            "gateway_api_url": f"https://api-{env}.lassare.com" if env != "prod" else "https://api.lassare.com",
            "gateway_ws_url": f"wss://ws-{env}.lassare.com" if env != "prod" else "wss://ws.lassare.com",
        }
        for field, default in defaults.items():
            if not getattr(self, field):
                object.__setattr__(self, field, default)

    @property
    def website_base_url(self) -> str:
        """Base URL for marketing website, derived from environment."""
        if self.environment == "prod":
            return "https://lassare.com"
        elif self.environment == "staging":
            return "https://www-staging.lassare.com"
        else:
            return "https://www-dev.lassare.com"

    @property
    def terms_url(self) -> str:
        """URL to Terms of Service page."""
        return f"{self.website_base_url}/en/terms"

    @property
    def privacy_url(self) -> str:
        """URL to Privacy Policy page."""
        return f"{self.website_base_url}/en/privacy"

    @property
    def dpa_url(self) -> str:
        """URL to Data Processing Agreement page."""
        return f"{self.website_base_url}/en/dpa"

    @property
    def cognito_issuer_url(self) -> str:
        """Construct Cognito JWT issuer URL for token validation."""
        region = self.cognito_region or self.aws_region
        return f"https://cognito-idp.{region}.amazonaws.com/{self.cognito_user_pool_id}"

    @property
    def is_production(self) -> bool:
        """Check if running in production environment."""
        return self.environment.lower() == "prod"

    @property
    def is_development(self) -> bool:
        """Check if running in development environment."""
        return self.environment.lower() in ("dev", "development", "local")

    @property
    def dynamodb_table_name(self) -> str:
        """
        Get DynamoDB table name (alias for portal_table_name).

        Provides consistent naming with webhook service expectations.
        """
        return self.portal_table_name

    @property
    def portal_url(self) -> str:
        """
        Get the Portal frontend URL for links in emails and Slack notifications.

        Uses environment to determine correct URL.
        """
        if self.is_production:
            return "https://portal.lassare.com"
        return "https://portal-dev.lassare.com"

    @property
    def cors_origins(self) -> list[str]:
        """
        Get CORS origins for the API.

        In production, use specific frontend URL.
        In development, allow localhost AND Amplify domains.
        """
        origins = [
            "http://localhost:3000",
            "http://localhost:8000",
            "https://portal-dev.lassare.com",
            "https://portal-ask-dev.lassare.com",  # Portal Ask mode (dev)
            "https://admin-dev.lassare.com",
            "https://www-dev.lassare.com",  # Marketing site (dev)
            "https://dxxxxxxxxxxxxx.amplifyapp.com",  # Amplify default domain - main
            "https://develop.dxxxxxxxxxxxxx.amplifyapp.com",  # Amplify default domain - develop
        ]

        if self.is_production:
            origins.extend([
                "https://portal.lassare.com",
                "https://portal-ask.lassare.com",  # Portal Ask mode (prod)
                "https://admin.lassare.com",
                "https://preview.lassare.com",  # Full portal preview (prod)
                "https://www.lassare.com",  # Marketing site (prod)
                "https://lassare.com",  # Marketing site apex domain
            ])

        return origins


@lru_cache
def get_portal_settings() -> PortalSettings:
    """
    Get cached portal settings instance.

    Using lru_cache ensures settings are loaded once per process lifetime.
    """
    return PortalSettings()
