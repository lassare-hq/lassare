"""
Security Headers Middleware

Security headers for production hardening.

Adds security-focused HTTP headers to all responses:
- HSTS (Strict-Transport-Security)
- X-Content-Type-Options
- X-Frame-Options
- X-XSS-Protection
- Content-Security-Policy (CSP)
- Referrer-Policy
- Permissions-Policy

Production Readiness
"""

import logging
from collections.abc import Callable

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware

logger = logging.getLogger(__name__)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """
    Middleware to add security headers to all HTTP responses.

    Headers added:
    - Strict-Transport-Security: Enforce HTTPS
    - X-Content-Type-Options: Prevent MIME type sniffing
    - X-Frame-Options: Prevent clickjacking
    - X-XSS-Protection: Enable browser XSS protection
    - Content-Security-Policy: Restrict resource loading
    - Referrer-Policy: Control referrer information
    - Permissions-Policy: Control browser features
    """

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        """
        Process request and add security headers to response.

        Args:
            request: Incoming HTTP request
            call_next: Next middleware in chain

        Returns:
            Response with security headers
        """
        # Process request
        response = await call_next(request)

        # Add security headers
        self._add_security_headers(response)

        return response

    def _add_security_headers(self, response: Response) -> None:
        """
        Add all security headers to response.

        Args:
            response: HTTP response object
        """
        # HSTS: Force HTTPS for 1 year
        # Tells browsers to only access this site via HTTPS
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains; preload"

        # X-Content-Type-Options: Prevent MIME sniffing
        # Prevents browsers from guessing content types
        response.headers["X-Content-Type-Options"] = "nosniff"

        # X-Frame-Options: Prevent clickjacking
        # Prevents page from being embedded in iframes
        response.headers["X-Frame-Options"] = "DENY"

        # X-XSS-Protection: Enable browser XSS filter
        # Legacy header but still useful for older browsers
        response.headers["X-XSS-Protection"] = "1; mode=block"

        # Content-Security-Policy: Strict CSP
        # Prevents XSS by restricting where resources can be loaded from
        csp_directives = [
            "default-src 'self'",  # Only allow resources from same origin
            "script-src 'self'",  # Only allow scripts from same origin
            "style-src 'self' 'unsafe-inline'",  # Allow inline styles (for docs UI)
            "img-src 'self' data: https:",  # Allow images from same origin, data URIs, and HTTPS
            "font-src 'self' data:",  # Allow fonts from same origin and data URIs
            "connect-src 'self'",  # Only allow API calls to same origin
            "frame-ancestors 'none'",  # Prevent embedding (same as X-Frame-Options)
            "base-uri 'self'",  # Restrict <base> tag URLs
            "form-action 'self'",  # Only allow form submissions to same origin
            "upgrade-insecure-requests",  # Upgrade HTTP to HTTPS
        ]
        response.headers["Content-Security-Policy"] = "; ".join(csp_directives)

        # Referrer-Policy: Control referrer information
        # Prevents leaking sensitive URLs in referrer headers
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"

        # Permissions-Policy: Restrict browser features
        # Disables unnecessary browser APIs
        permissions = [
            "geolocation=()",  # Disable geolocation
            "microphone=()",  # Disable microphone
            "camera=()",  # Disable camera
            "payment=()",  # Disable payment APIs
            "usb=()",  # Disable USB
            "magnetometer=()",  # Disable sensors
            "accelerometer=()",
            "gyroscope=()",
        ]
        response.headers["Permissions-Policy"] = ", ".join(permissions)

        # X-Permitted-Cross-Domain-Policies: Restrict Flash/PDF cross-domain
        # Legacy but still recommended
        response.headers["X-Permitted-Cross-Domain-Policies"] = "none"

        logger.debug("Security headers added to response")


def configure_security_middleware(app) -> None:
    """
    Configure security headers middleware on FastAPI app.

    Should be called during app initialization in main.py.

    Args:
        app: FastAPI application instance

    Example:
        from src.api.middleware.security import configure_security_middleware
        configure_security_middleware(app)
    """
    app.add_middleware(SecurityHeadersMiddleware)
    logger.info("Security headers middleware configured")
