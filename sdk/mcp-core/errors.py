"""Shared error types for Lassare MCP servers."""

from typing import Optional


class LassareError(Exception):
    """Base error for all Lassare MCP errors."""

    def __init__(self, message: str, code: str, details: Optional[dict] = None):
        super().__init__(message)
        self.message = message
        self.code = code
        self.details = details or {}

    def to_dict(self) -> dict:
        """Convert to error response format."""
        return {
            "error": {
                "code": self.code,
                "message": self.message,
                **self.details,
            }
        }


class RateLimitedError(LassareError):
    """Raised when rate limit is exceeded."""

    def __init__(self, retry_after: int):
        super().__init__(
            message=f"Rate limit exceeded. Retry after {retry_after} seconds.",
            code="rate_limited",
            details={
                "retry_after": retry_after,
            },
        )


class NoConnectorError(LassareError):
    """Raised when Slack is not connected."""

    def __init__(self):
        super().__init__(
            message="Slack not connected. Configure Slack in Portal to use the ask tool.",
            code="no_connector",
            details={
                "setup_url": "https://portal.lassare.com/developer-setup",
            },
        )


class QuestionTimeoutError(LassareError):
    """Raised when a question times out without an answer."""

    def __init__(self, question_id: str, timeout_seconds: int):
        super().__init__(
            message=f"Question timed out after {timeout_seconds} seconds without an answer.",
            code="question_timeout",
            details={
                "question_id": question_id,
                "timeout_seconds": timeout_seconds,
            },
        )


class InvalidAPIKeyError(LassareError):
    """Raised when API key is invalid or expired."""

    def __init__(self):
        super().__init__(
            message="Invalid or expired API key.",
            code="invalid_api_key",
        )
