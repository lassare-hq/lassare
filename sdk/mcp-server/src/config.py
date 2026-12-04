"""Configuration management for Lassare MCP Server.

Environment variable and config file loading.
"""

import os
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class Config:
    """MCP Server configuration.

    All settings can be configured via environment variables or constructor args.
    Environment variables take precedence over defaults.
    """

    # Required: Lassare API key
    api_key: str = field(default_factory=lambda: os.environ.get("LASSARE_API_KEY", ""))

    # Gateway URLs
    ws_url: str = field(
        default_factory=lambda: os.environ.get("LASSARE_WS_URL", "wss://ws.lassare.com")
    )
    api_url: str = field(
        default_factory=lambda: os.environ.get("LASSARE_API_URL", "https://api.lassare.com")
    )

    # Server settings
    host: str = field(default_factory=lambda: os.environ.get("MCP_HOST", "0.0.0.0"))
    port: int = field(default_factory=lambda: int(os.environ.get("MCP_PORT", "8080")))

    # Transport mode
    use_websocket: bool = field(
        default_factory=lambda: os.environ.get("LASSARE_USE_WEBSOCKET", "true").lower() == "true"
    )

    # Default project/policy (optional)
    project_id: Optional[str] = field(
        default_factory=lambda: os.environ.get("LASSARE_PROJECT_ID")
    )
    policy_id: Optional[str] = field(
        default_factory=lambda: os.environ.get("LASSARE_POLICY_ID")
    )

    # Logging
    log_level: str = field(
        default_factory=lambda: os.environ.get("LOG_LEVEL", "INFO")
    )
    log_format: str = field(
        default_factory=lambda: os.environ.get("LOG_FORMAT", "json")
    )

    def validate(self) -> list[str]:
        """Validate configuration and return list of errors."""
        errors = []

        if not self.api_key:
            errors.append("LASSARE_API_KEY is required")
        elif not self.api_key.startswith("lsk_"):
            errors.append("LASSARE_API_KEY must start with 'lsk_'")

        if self.port < 1 or self.port > 65535:
            errors.append(f"MCP_PORT must be between 1-65535, got {self.port}")

        if self.log_level not in ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"):
            errors.append(f"LOG_LEVEL must be DEBUG/INFO/WARNING/ERROR/CRITICAL, got {self.log_level}")

        return errors


def load_config(**overrides) -> Config:
    """Load configuration from environment with optional overrides.

    Args:
        **overrides: Override specific config values

    Returns:
        Validated Config instance

    Raises:
        ValueError: If configuration is invalid
    """
    config = Config(**{k: v for k, v in overrides.items() if v is not None})

    errors = config.validate()
    if errors:
        raise ValueError(f"Configuration errors: {'; '.join(errors)}")

    return config
