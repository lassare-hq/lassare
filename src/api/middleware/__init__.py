"""
Middleware modules for Gateway API.

Provides:
- Authentication (auth.py, api_key_auth.py)
- Request logging (logging.py)
- Security headers (security.py)
- Error handling (error_handler.py)
- Payload size validation (size_validator.py)
- Slack signature verification (slack_verifier.py)

Per-company rate limiting is handled in the WebSocket handlers
(src/services/limit_service.py).
"""

__all__: list[str] = []
