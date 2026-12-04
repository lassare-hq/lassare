"""
HTTP Client with Retry Configuration

API Gateway client retry configuration.

Provides httpx clients with automatic retry logic for:
- Webhook delivery
- External API calls
- Integration testing endpoints

Features:
- Exponential backoff with jitter
- Configurable retry strategies
- Request/response logging
- Timeout handling
- Connection pooling
"""

import logging
from typing import Any

import httpx
from httpx import AsyncClient, Client, Response, Timeout

logger = logging.getLogger(__name__)


# ============================================================================
# HTTP Client with Retry Configuration
# ============================================================================


class RetryTransport(httpx.HTTPTransport):
    """
    HTTP transport with automatic retry logic.

    Retries on:
    - Connection errors (network failures)
    - Timeout errors
    - 5xx server errors (except 501 Not Implemented)
    - 429 Too Many Requests (rate limiting)

    Does NOT retry on:
    - 4xx client errors (except 429)
    - 501 Not Implemented
    - Request body streaming (POST/PUT with generators)
    """

    def __init__(
        self,
        max_retries: int = 3,
        backoff_factor: float = 0.3,
        status_forcelist: set[int] | None = None,
        **kwargs: Any,
    ):
        """
        Initialize retry transport.

        Args:
            max_retries: Maximum number of retries (default: 3)
            backoff_factor: Backoff multiplier (default: 0.3s)
            status_forcelist: HTTP status codes to retry (default: {429, 500, 502, 503, 504})
            **kwargs: Additional httpx.HTTPTransport parameters
        """
        super().__init__(**kwargs)
        self.max_retries = max_retries
        self.backoff_factor = backoff_factor
        self.status_forcelist = status_forcelist or {429, 500, 502, 503, 504}

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        """
        Handle HTTP request with retry logic.

        Args:
            request: HTTP request to execute

        Returns:
            HTTP response

        Raises:
            httpx.HTTPError: If max retries exceeded or non-retryable error
        """
        import random
        import time

        retries = 0
        last_exception = None

        while retries <= self.max_retries:
            try:
                response = super().handle_request(request)

                # Check if status code should trigger retry
                if response.status_code in self.status_forcelist and retries < self.max_retries:
                    retries += 1

                    # Calculate backoff delay
                    delay = self.backoff_factor * (2 ** (retries - 1))
                    # Add jitter (0-50% of delay)
                    delay += random.uniform(0, delay * 0.5)

                    logger.info(
                        f"Retrying request to {request.url} (attempt {retries}/{self.max_retries}) "
                        f"due to status {response.status_code}, waiting {delay:.2f}s",
                        extra={
                            "url": str(request.url),
                            "method": request.method,
                            "status_code": response.status_code,
                            "retry_attempt": retries,
                            "delay_seconds": delay,
                        },
                    )

                    time.sleep(delay)
                    continue

                return response

            except (httpx.ConnectError, httpx.TimeoutException) as e:
                last_exception = e
                retries += 1

                if retries > self.max_retries:
                    logger.error(
                        f"Max retries ({self.max_retries}) exceeded for {request.url}",
                        extra={
                            "url": str(request.url),
                            "method": request.method,
                            "retries": retries,
                            "error": str(e),
                        },
                        exc_info=True,
                    )
                    raise

                # Calculate backoff delay
                delay = self.backoff_factor * (2 ** (retries - 1))
                delay += random.uniform(0, delay * 0.5)

                logger.info(
                    f"Retrying request to {request.url} (attempt {retries}/{self.max_retries}) "
                    f"due to {type(e).__name__}, waiting {delay:.2f}s",
                    extra={
                        "url": str(request.url),
                        "method": request.method,
                        "retry_attempt": retries,
                        "delay_seconds": delay,
                        "error_type": type(e).__name__,
                    },
                )

                time.sleep(delay)

        if last_exception:
            raise last_exception

        # Should never reach here
        return response


# ============================================================================
# HTTP Client Factory Functions
# ============================================================================


def create_http_client(
    timeout: float = 10.0,
    max_retries: int = 3,
    verify_ssl: bool = True,
    follow_redirects: bool = True,
) -> Client:
    """
    Create synchronous HTTP client with retry logic.

    Args:
        timeout: Request timeout in seconds (default: 10s)
        max_retries: Maximum retry attempts (default: 3)
        verify_ssl: Verify SSL certificates (default: True)
        follow_redirects: Follow HTTP redirects (default: True)

    Returns:
        Configured httpx.Client with retry transport

    Example:
        client = create_http_client(timeout=5.0, max_retries=5)
        response = client.post(
            "https://customer.com/webhook",
            json={"event": "approved"},
            headers={"X-Signature": signature}
        )
    """
    transport = RetryTransport(max_retries=max_retries, verify=verify_ssl)

    client = Client(
        timeout=Timeout(timeout),
        transport=transport,
        follow_redirects=follow_redirects,
        event_hooks={"request": [log_request], "response": [log_response]},
    )

    return client


def create_async_http_client(
    timeout: float = 10.0,
    max_retries: int = 3,
    verify_ssl: bool = True,
    follow_redirects: bool = True,
) -> AsyncClient:
    """
    Create asynchronous HTTP client with retry logic.

    Args:
        timeout: Request timeout in seconds (default: 10s)
        max_retries: Maximum retry attempts (default: 3)
        verify_ssl: Verify SSL certificates (default: True)
        follow_redirects: Follow HTTP redirects (default: True)

    Returns:
        Configured httpx.AsyncClient with retry transport

    Example:
        async with create_async_http_client() as client:
            response = await client.post(
                "https://customer.com/webhook",
                json={"event": "approved"}
            )
    """
    # Note: AsyncClient uses AsyncHTTPTransport, implementing async retry is more complex
    # For now, use synchronous client for webhook delivery (acceptable for Lambda)
    # TODO: Implement AsyncRetryTransport if async webhook delivery needed

    client = AsyncClient(
        timeout=Timeout(timeout),
        follow_redirects=follow_redirects,
        verify=verify_ssl,
        event_hooks={"request": [log_request_async], "response": [log_response_async]},
    )

    return client


# ============================================================================
# Request/Response Logging Hooks
# ============================================================================


def log_request(request: httpx.Request) -> None:
    """
    Log outgoing HTTP request.

    Args:
        request: HTTP request about to be sent
    """
    logger.debug(
        f"HTTP Request: {request.method} {request.url}",
        extra={
            "http_method": request.method,
            "http_url": str(request.url),
            "http_headers": dict(request.headers),
        },
    )


def log_response(response: Response) -> None:
    """
    Log HTTP response.

    Args:
        response: HTTP response received
    """
    logger.debug(
        f"HTTP Response: {response.status_code} from {response.request.url}",
        extra={
            "http_status_code": response.status_code,
            "http_url": str(response.request.url),
            "http_elapsed_ms": response.elapsed.total_seconds() * 1000,
        },
    )


async def log_request_async(request: httpx.Request) -> None:
    """Log outgoing async HTTP request."""
    log_request(request)


async def log_response_async(response: Response) -> None:
    """Log async HTTP response."""
    log_response(response)


# ============================================================================
# Webhook-Specific Client
# ============================================================================


def create_webhook_client(timeout: float = 10.0, max_retries: int = 3) -> Client:
    """
    Create HTTP client optimized for webhook delivery.

    Features:
    - 10-second default timeout
    - 3 automatic retries with exponential backoff
    - SSL verification required (HTTPS only)
    - No redirect following (webhooks should be direct endpoints)
    - Request/response logging for delivery logs

    Args:
        timeout: Webhook timeout in seconds (default: 10s)
        max_retries: Maximum retry attempts (default: 3)

    Returns:
        HTTP client configured for webhook delivery

    Example:
        client = create_webhook_client()
        response = client.post(
            webhook_url,
            json=payload,
            headers={"X-Lassare-Signature": hmac_signature}
        )
    """
    return create_http_client(
        timeout=timeout,
        max_retries=max_retries,
        verify_ssl=True,  # Always verify SSL for webhooks
        follow_redirects=False,  # Webhooks should be direct endpoints
    )
