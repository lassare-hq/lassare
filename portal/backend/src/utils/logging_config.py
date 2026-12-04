"""
Logging Configuration for Portal with AWS Lambda Powertools

Provides structured logging with:
- AWS Lambda Powertools Logger for CloudWatch
- PII redaction in all log messages
- Correlation ID tracking (X-Request-ID)
- JSON structured output for CloudWatch Insights
- Context injection (company_id, user_id, environment)

Usage:
    from portal.backend.src.utils.logging_config import get_logger

    logger = get_logger(__name__)
    logger.info("User logged in", extra={"user_id": "usr_123"})
"""

import os
from typing import Any

from aws_lambda_powertools import Logger
from portal.backend.src.utils.pii_redaction import PIIRedactor

# Global PII redactor instance
_pii_redactor = PIIRedactor()


class PIIRedactingLogger(Logger):
    """
    Extended AWS Lambda Powertools Logger with automatic PII redaction.

    Wraps all logging methods to automatically redact PII from log messages
    and structured data before sending to CloudWatch.
    """

    def __init__(self, *args, **kwargs):
        """Initialize logger with PII redaction."""
        super().__init__(*args, **kwargs)
        self.pii_redactor = _pii_redactor

    def _redact_if_needed(self, message: Any, extra: dict[str, Any] | None = None) -> tuple[Any, dict[str, Any] | None]:
        """
        Redact PII from log message and extra fields.

        Args:
            message: Log message (string or dict)
            extra: Extra structured data

        Returns:
            Tuple of (redacted_message, redacted_extra)
        """
        # Redact message if it's a string
        if isinstance(message, str):
            message = self.pii_redactor.redact_for_logs(message)

        # Redact extra dict if present
        if extra:
            extra = self.pii_redactor.redact_for_logs(extra)

        return message, extra

    def info(self, msg: Any, *args, **kwargs):
        """Log INFO with PII redaction."""
        msg, extra = self._redact_if_needed(msg, kwargs.get("extra"))
        if extra:
            kwargs["extra"] = extra
        super().info(msg, *args, **kwargs)

    def warning(self, msg: Any, *args, **kwargs):
        """Log WARNING with PII redaction."""
        msg, extra = self._redact_if_needed(msg, kwargs.get("extra"))
        if extra:
            kwargs["extra"] = extra
        super().warning(msg, *args, **kwargs)

    def error(self, msg: Any, *args, **kwargs):
        """Log ERROR with PII redaction."""
        msg, extra = self._redact_if_needed(msg, kwargs.get("extra"))
        if extra:
            kwargs["extra"] = extra
        super().error(msg, *args, **kwargs)

    def debug(self, msg: Any, *args, **kwargs):
        """Log DEBUG with PII redaction."""
        msg, extra = self._redact_if_needed(msg, kwargs.get("extra"))
        if extra:
            kwargs["extra"] = extra
        super().debug(msg, *args, **kwargs)

    def critical(self, msg: Any, *args, **kwargs):
        """Log CRITICAL with PII redaction."""
        msg, extra = self._redact_if_needed(msg, kwargs.get("extra"))
        if extra:
            kwargs["extra"] = extra
        super().critical(msg, *args, **kwargs)


def get_logger(name: str | None = None, level: str | None = None, service: str = "portal-api") -> PIIRedactingLogger:
    """
    Get configured logger instance with PII redaction.

    Args:
        name: Logger name (typically __name__ of calling module)
        level: Log level (DEBUG, INFO, WARNING, ERROR, CRITICAL)
               Defaults to LOG_LEVEL environment variable or INFO
        service: Service name for CloudWatch namespacing

    Returns:
        PIIRedactingLogger instance

    Example:
        logger = get_logger(__name__)
        logger.info("User action", extra={
            "user_id": "usr_123",
            "action": "webhook_created"
        })
    """
    # Get log level from environment or default to INFO
    log_level = level or os.getenv("LOG_LEVEL", "INFO")

    # Create logger with Lambda Powertools
    logger = PIIRedactingLogger(
        service=service,
        level=log_level,
        logger_handler=None,  # Use default handler (CloudWatch)
    )

    # Logger name is set via service parameter, not directly
    # (Lambda Powertools Logger doesn't allow setting name directly)

    return logger


def setup_lambda_logging(service: str = "portal-api") -> PIIRedactingLogger:
    """
    Setup logging for Lambda function handler.

    Configures Lambda Powertools Logger with:
    - Structured JSON output
    - Request ID correlation (X-Request-ID from API Gateway)
    - Environment and service metadata
    - PII redaction

    Args:
        service: Service name for log namespacing

    Returns:
        Configured logger instance

    Example (in Lambda handler):
        logger = setup_lambda_logging("portal-api")

        def lambda_handler(event, context):
            logger.info("Processing request", extra={"event_type": event.get("eventType")})
            # ...
    """
    logger = get_logger(__name__, service=service)

    # Add Lambda context metadata
    logger.append_keys(environment=os.getenv("ENVIRONMENT", "dev"), service=service)

    return logger


def inject_lambda_context(logger: PIIRedactingLogger, event: dict[str, Any], context: Any) -> None:
    """
    Inject Lambda context and API Gateway request ID into logger.

    Extracts correlation IDs from API Gateway event and Lambda context.

    Args:
        logger: Logger instance
        event: Lambda event (from API Gateway)
        context: Lambda context object

    Example:
        def lambda_handler(event, context):
            logger = get_logger(__name__)
            inject_lambda_context(logger, event, context)
            logger.info("Request received")  # Will include request_id
    """
    # Extract request ID from API Gateway event
    request_id = None
    if "requestContext" in event:
        request_id = event["requestContext"].get("requestId")

    # Inject into logger
    if request_id:
        logger.append_keys(request_id=request_id)

    # Add Lambda function metadata
    if hasattr(context, "function_name"):
        logger.append_keys(
            function_name=context.function_name,
            function_version=context.function_version,
            aws_request_id=context.aws_request_id,
        )


# Example usage in Lambda handler:
"""
from portal.backend.src.utils.logging_config import setup_lambda_logging, inject_lambda_context

# Setup logger at module level
logger = setup_lambda_logging("portal-api")

def lambda_handler(event, context):
    # Inject Lambda context for correlation
    inject_lambda_context(logger, event, context)

    # Log with structured data (PII automatically redacted)
    logger.info(
        "Processing API request",
        extra={
            "method": event.get("httpMethod"),
            "path": event.get("path"),
            "user_email": "user@example.com"  # Will be redacted
        }
    )

    try:
        # Process request
        result = process_request(event)
        logger.info("Request processed successfully")
        return result
    except Exception as e:
        logger.error(
            "Request processing failed",
            exc_info=True,
            extra={"error": str(e)}
        )
        raise
"""
