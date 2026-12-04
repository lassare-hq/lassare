"""
Slack Signature Verification Middleware

- Slack signature verification with HMAC-SHA256
- Slack signature verification requirement

Security:
- Verifies X-Slack-Signature header using HMAC-SHA256
- Validates X-Slack-Request-Timestamp (reject if >5 minutes old)
- Retrieves signing secret from AWS Secrets Manager
- Uses constant-time comparison to prevent timing attacks
- Logs security events on verification failure

References:
- https://api.slack.com/authentication/verifying-requests-from-slack
"""

import hashlib
import hmac
import logging
import time

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.status import HTTP_401_UNAUTHORIZED

from src.utils.observability import get_metrics_service
from src.utils.secrets import get_secret

logger = logging.getLogger(__name__)
metrics = get_metrics_service()


# Slack endpoints that require signature verification
SLACK_ENDPOINTS = {"/v1/webhooks/slack/events", "/v1/webhooks/slack/interactive"}


class SlackSignatureVerifier(BaseHTTPMiddleware):
    """
    Middleware for Slack request signature verification.

    Validates Slack requests using HMAC-SHA256 signature:
    1. Extract X-Slack-Request-Timestamp and X-Slack-Signature
    2. Validate timestamp (reject if >5 minutes old - replay attack prevention)
    3. Retrieve signing secret from AWS Secrets Manager (cached with TTL)
    4. Compute HMAC-SHA256 with base string: v0:{timestamp}:{request_body}
    5. Constant-time comparison with X-Slack-Signature
    6. Return 401 + log security event on failure

    """

    def __init__(self, app, signing_secret: str | None = None):
        """
        Initialize Slack signature verifier.

        Args:
            app: FastAPI application
            signing_secret: Slack signing secret (if None, retrieved from Secrets Manager)
        """
        super().__init__(app)
        self._signing_secret = signing_secret
        self._secret_cache = None
        self._secret_cache_time = 0
        self._secret_ttl = 300  # 5 minutes cache

    async def dispatch(self, request: Request, call_next):
        """Process request and verify Slack signature."""

        # Only verify Slack webhook endpoints
        if not self._is_slack_endpoint(request.url.path):
            return await call_next(request)

        # Extract headers
        timestamp = request.headers.get("X-Slack-Request-Timestamp")
        signature = request.headers.get("X-Slack-Signature")

        if not timestamp or not signature:
            logger.warning(
                "Slack request missing signature headers",
                extra={"path": request.url.path, "has_timestamp": bool(timestamp), "has_signature": bool(signature)},
            )
            metrics.put_metric("slack.signature.missing", 1)
            return JSONResponse(status_code=HTTP_401_UNAUTHORIZED, content={"error": "Missing Slack signature headers"})

        # Validate timestamp (replay attack prevention)
        try:
            request_time = int(timestamp)
            current_time = int(time.time())

            if abs(current_time - request_time) > 300:  # 5 minutes
                logger.warning(
                    "Slack request timestamp too old (replay attack?)",
                    extra={
                        "path": request.url.path,
                        "timestamp": timestamp,
                        "age_seconds": abs(current_time - request_time),
                    },
                )
                metrics.put_metric("slack.signature.expired", 1)
                return JSONResponse(status_code=HTTP_401_UNAUTHORIZED, content={"error": "Request timestamp expired"})
        except ValueError:
            logger.warning("Invalid Slack request timestamp", extra={"path": request.url.path, "timestamp": timestamp})
            metrics.put_metric("slack.signature.invalid_timestamp", 1)
            return JSONResponse(status_code=HTTP_401_UNAUTHORIZED, content={"error": "Invalid request timestamp"})

        # Read request body
        body_bytes = await request.body()

        # Get signing secret
        try:
            signing_secret = await self._get_signing_secret()
        except Exception as e:
            logger.error(
                f"Failed to retrieve Slack signing secret: {e}", extra={"path": request.url.path}, exc_info=True
            )
            return JSONResponse(status_code=HTTP_401_UNAUTHORIZED, content={"error": "Unable to verify signature"})

        # Compute HMAC-SHA256 signature
        base_string = f"v0:{timestamp}:{body_bytes.decode('utf-8')}"
        computed_signature = "v0=" + hmac.new(signing_secret.encode(), base_string.encode(), hashlib.sha256).hexdigest()

        # Constant-time comparison (prevents timing attacks)
        if not hmac.compare_digest(computed_signature, signature):
            logger.warning(
                "Slack signature verification failed",
                extra={
                    "path": request.url.path,
                    "timestamp": timestamp,
                    "computed_signature": computed_signature[:20] + "...",  # Log prefix only
                    "provided_signature": signature[:20] + "...",
                },
            )
            metrics.put_metric("slack.signature.failed", 1)
            return JSONResponse(status_code=HTTP_401_UNAUTHORIZED, content={"error": "Invalid signature"})

        # Signature valid
        logger.info("Slack signature verified successfully", extra={"path": request.url.path, "timestamp": timestamp})
        metrics.put_metric("slack.signature.verified", 1)

        # Restore body for downstream handlers
        # (body was consumed by await request.body())
        async def receive():
            return {"type": "http.request", "body": body_bytes}

        request._receive = receive

        return await call_next(request)

    def _is_slack_endpoint(self, path: str) -> bool:
        """
        Check if path is a Slack webhook endpoint.

        Args:
            path: Request path

        Returns:
            True if Slack endpoint
        """
        return path in SLACK_ENDPOINTS or path.startswith("/v1/webhooks/slack/")

    async def _get_signing_secret(self) -> str:
        """
        Get Slack signing secret from Secrets Manager (with cache).

        Returns:
            Slack signing secret

        Raises:
            Exception: If unable to retrieve secret
        """
        # Use explicit secret if provided (for testing)
        if self._signing_secret:
            return self._signing_secret

        # Check cache
        current_time = time.time()
        if self._secret_cache and (current_time - self._secret_cache_time) < self._secret_ttl:
            return self._secret_cache

        # Retrieve from Secrets Manager
        # Note: In production, signing secret would be per-workspace
        # For MVP, using global signing secret
        secret_name = "slack/signing-secret"

        try:
            secret_value = get_secret(secret_name)
            self._secret_cache = secret_value
            self._secret_cache_time = current_time

            logger.info("Retrieved Slack signing secret from Secrets Manager", extra={"secret_name": secret_name})

            return secret_value

        except Exception as e:
            logger.error(f"Failed to retrieve secret {secret_name}: {e}", exc_info=True)
            raise
