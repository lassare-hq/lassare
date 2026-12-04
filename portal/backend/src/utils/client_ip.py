"""
Utility for extracting client IP address from requests.

Handles AWS API Gateway / Lambda proxy scenarios where the real client IP
is in the X-Forwarded-For header, not request.client.host.
"""

from fastapi import Request


def get_client_ip(request: Request) -> str:
    """
    Extract real client IP address from request.

    Priority:
    1. X-Forwarded-For header (first IP if multiple, for AWS API Gateway)
    2. X-Real-IP header (fallback for some proxies)
    3. request.client.host (direct connection)
    4. "unknown" if all above fail

    Args:
        request: FastAPI Request object

    Returns:
        Client IP address string or "unknown"

    Note:
        AWS API Gateway sets X-Forwarded-For with format:
        "client_ip, proxy1_ip, proxy2_ip" - we extract the first one.
    """
    # Check X-Forwarded-For header (AWS API Gateway)
    forwarded_for = request.headers.get("X-Forwarded-For")
    if forwarded_for:
        # Take first IP if multiple (client IP)
        return forwarded_for.split(",")[0].strip()

    # Check X-Real-IP header (some proxies)
    real_ip = request.headers.get("X-Real-IP")
    if real_ip:
        return real_ip.strip()

    # Fallback to direct connection IP
    if request.client and request.client.host:
        return request.client.host

    # Unknown if all above failed
    return "unknown"
