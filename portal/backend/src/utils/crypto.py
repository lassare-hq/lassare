"""
HMAC Signature Utilities for Portal

Reuses HMAC-SHA256 signature pattern from Feature 001 Gateway (src/services/webhook_service.py).

Used for:
- Outgoing webhook signatures (Portal → Customer endpoints)
- Incoming webhook verification (External services → Portal)
- API request signing (if needed for integrations)

Compatible with Gateway's signature format: X-Lassare-Signature: sha256={hex_signature}
"""

import hashlib
import hmac
import json
import logging
from typing import Any

logger = logging.getLogger(__name__)


class SignatureVerificationError(Exception):
    """Raised when signature verification fails."""

    pass


def compute_hmac_signature(payload: str, secret: str) -> str:
    """
    Compute HMAC-SHA256 signature for webhook payload.

    Reuses pattern from Gateway (src/services/webhook_service.py:411-426).

    Args:
        payload: JSON-serialized payload (or raw string)
        secret: Webhook secret

    Returns:
        Hex-encoded signature

    Example:
        >>> payload = json.dumps({"event": "request.decided"})
        >>> secret = "wh_secret_abc123"
        >>> sig = compute_hmac_signature(payload, secret)
        >>> sig
        'a3f2b1c4...'
    """
    return hmac.new(secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()


def sign_payload(payload: dict[str, Any], secret: str) -> tuple[str, str]:
    """
    Sign a payload dictionary and return both JSON and signature.

    Args:
        payload: Event payload (will be JSON serialized)
        secret: Webhook secret

    Returns:
        Tuple of (payload_json, signature_hex)

    Example:
        >>> payload = {"event": "request.decided", "requestId": "req_123"}
        >>> secret = "wh_secret_abc123"
        >>> payload_json, signature = sign_payload(payload, secret)
        >>> # Send with header: X-Lassare-Signature: sha256={signature}
    """
    # Serialize payload (consistent formatting, no spaces)
    payload_json = json.dumps(payload, separators=(",", ":"))

    # Compute signature
    signature = compute_hmac_signature(payload_json, secret)

    return payload_json, signature


def verify_signature(payload: str, signature_header: str, secret: str, strict: bool = True) -> bool:
    """
    Verify HMAC signature for incoming webhook/request.

    Args:
        payload: Raw request body (JSON string)
        signature_header: Value of X-Lassare-Signature header
        secret: Webhook secret to verify against
        strict: If True, raise exception on mismatch; if False, return False

    Returns:
        True if signature is valid

    Raises:
        SignatureVerificationError: If signature invalid and strict=True

    Example:
        >>> payload = '{"event":"request.decided"}'
        >>> header = "sha256=a3f2b1c4..."
        >>> secret = "wh_secret_abc123"
        >>> verify_signature(payload, header, secret)
        True
    """
    # Parse signature header (format: "sha256={hex_signature}")
    if not signature_header.startswith("sha256="):
        error_msg = f"Invalid signature header format: {signature_header}"
        logger.warning(error_msg)
        if strict:
            raise SignatureVerificationError(error_msg)
        return False

    # Extract signature
    received_signature = signature_header[len("sha256=") :]

    # Compute expected signature
    expected_signature = compute_hmac_signature(payload, secret)

    # Constant-time comparison to prevent timing attacks
    is_valid = hmac.compare_digest(received_signature, expected_signature)

    if not is_valid:
        error_msg = "Signature verification failed"
        logger.warning(
            error_msg,
            extra={
                "received_signature": received_signature[:8] + "...",  # Truncate for security
                "expected_signature": expected_signature[:8] + "...",
            },
        )
        if strict:
            raise SignatureVerificationError(error_msg)

    return is_valid


def create_signature_header(signature: str) -> str:
    """
    Create X-Lassare-Signature header value.

    Args:
        signature: Hex-encoded signature

    Returns:
        Header value in format: sha256={signature}

    Example:
        >>> sig = "a3f2b1c4..."
        >>> header = create_signature_header(sig)
        >>> header
        'sha256=a3f2b1c4...'
    """
    return f"sha256={signature}"


# Example usage in FastAPI dependency:
"""
from fastapi import Request, HTTPException, Header
from typing import Annotated

async def verify_webhook_signature(
    request: Request,
    x_lassare_signature: Annotated[str, Header()] = None
) -> bytes:
    '''Verify incoming webhook signature and return validated body.'''

    if not x_lassare_signature:
        raise HTTPException(status_code=401, detail="Missing signature header")

    # Read raw body
    body = await request.body()
    payload = body.decode('utf-8')

    # Get webhook secret (from database or config)
    webhook_secret = get_webhook_secret(request.state.webhook_id)

    try:
        verify_signature(payload, x_lassare_signature, webhook_secret, strict=True)
        return body
    except SignatureVerificationError as e:
        raise HTTPException(status_code=401, detail=str(e))

# In route:
@app.post("/webhooks/receive")
async def receive_webhook(
    body: Annotated[bytes, Depends(verify_webhook_signature)]
):
    payload = json.loads(body)
    # Process validated webhook
"""
