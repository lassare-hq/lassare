"""
Approval Error Templates

HTML templates for user-friendly error pages when email approval links fail.
Matches Lassare branding from email templates and decision.html.

Enhanced to show decision details (who, when) for already-decided requests.
"""

from datetime import datetime
from pathlib import Path

# Template directory
TEMPLATE_DIR = Path(__file__).parent


# Status-specific display helpers
def _get_status_title(status: str | None) -> str:
    """Get title for status."""
    titles = {
        "approved": "Request Approved",
        "rejected": "Request Rejected",
        "cancelled": "Request Cancelled",
        "expired": "Request Expired",
        "failed": "Request Failed",
    }
    return titles.get(status or "", "Already Decided")


def _get_status_header_class(status: str | None) -> str:
    """Get CSS class for header based on status."""
    classes = {
        "approved": "success",
        "rejected": "error",
        "cancelled": "warning",
        "expired": "warning",
        "failed": "error",
    }
    return classes.get(status or "", "info")


def _get_status_message(status: str | None) -> str:
    """Get user-friendly message for status."""
    messages = {
        "approved": "This request has already been approved.",
        "rejected": "This request has already been rejected.",
        "cancelled": "This request was cancelled by an administrator.",
        "expired": "This request expired before a decision was made.",
        "failed": "This request could not be delivered successfully.",
    }
    return messages.get(status or "", "This request has already been decided.")


def render_approval_error(
    error_type: str,
    request_id: str | None = None,
    details: str | None = None,
    decided_by: str | None = None,
    decided_at: str | None = None,
    expired_at: str | None = None,
    status: str | None = None,
) -> str:
    """
    Render an approval error HTML page.

    Args:
        error_type: Type of error:
            - "token_expired" - JWT token has expired
            - "already_decided" - Request was already approved/rejected
            - "request_expired" - Request expired without decision
            - "invalid_token" - Token is malformed or invalid
            - "not_found" - Request not found
            - "forbidden" - User not authorized
        request_id: The request ID (for display)
        details: Additional details to show
        decided_by: Who made the decision (for already_decided)
        decided_at: When decision was made (for already_decided)
        expired_at: When token/request expired (for expired errors)
        status: Request status (approved/rejected) for already_decided

    Returns:
        Rendered HTML string
    """
    # Load base template
    template_path = TEMPLATE_DIR / "approval_error.html"
    with open(template_path) as f:
        template = f.read()

    # Error configurations (no icons - title and header color convey status)
    error_configs = {
        "token_expired": {
            "title": "Link Expired",
            "header_class": "warning",
            "icon_class": "warning",
            "icon": "",
            "message": "This approval link has expired.",
            "details": f"The link expired on {expired_at}." if expired_at else "Please request a new approval link.",
            "info_box": _info_box("You can request a new approval link from your administrator or wait for a reminder email."),
            "action_button": "",
        },
        "already_decided": {
            "title": _get_status_title(status),
            "header_class": _get_status_header_class(status),
            "icon_class": _get_status_header_class(status),
            "icon": "",
            "message": _get_status_message(status),
            "details": _format_decided_details(decided_by, decided_at, status),
            "info_box": "",
            "action_button": "",
        },
        "request_expired": {
            "title": "Request Expired",
            "header_class": "warning",
            "icon_class": "warning",
            "icon": "",
            "message": "This request has expired.",
            "details": f"The request expired on {expired_at} without receiving a decision." if expired_at else "No decision was made before the deadline.",
            "info_box": _info_box("The requesting system has been notified that this request expired without approval."),
            "action_button": "",
        },
        "invalid_token": {
            "title": "Invalid Link",
            "header_class": "error",
            "icon_class": "error",
            "icon": "",
            "message": "This approval link is invalid.",
            "details": details or "The link may be incomplete or corrupted.",
            "info_box": _info_box("Please check that you copied the entire link from your email. If the problem persists, contact your administrator."),
            "action_button": "",
        },
        "not_found": {
            "title": "Request Not Found",
            "header_class": "error",
            "icon_class": "error",
            "icon": "",
            "message": "This approval request could not be found.",
            "details": details or "The request may have been deleted or the ID is incorrect.",
            "info_box": "",
            "action_button": "",
        },
        "forbidden": {
            "title": "Access Denied",
            "header_class": "error",
            "icon_class": "error",
            "icon": "",
            "message": "You don't have permission to access this request.",
            "details": details or "This approval link may have been generated for a different user.",
            "info_box": "",
            "action_button": "",
        },
    }

    # Get config for error type (default to invalid_token)
    config = error_configs.get(error_type, error_configs["invalid_token"])

    # Add request ID to details if provided
    if request_id:
        config["details"] += f'<br><br>Request ID: <code>{request_id}</code>'

    # Render template using replace() to avoid CSS brace conflicts
    html = template
    html = html.replace("{title}", config["title"])
    html = html.replace("{header_class}", config["header_class"])
    html = html.replace("{icon_class}", config["icon_class"])
    html = html.replace("{icon}", config["icon"])
    html = html.replace("{message}", config["message"])
    html = html.replace("{details}", config["details"])
    html = html.replace("{info_box}", config["info_box"])
    html = html.replace("{action_button}", config["action_button"])

    return html


def _info_box(text: str) -> str:
    """Generate info box HTML."""
    return f'<div class="info-box"><p>{text}</p></div>'


def _format_datetime(iso_string: str | None) -> str | None:
    """
    Format ISO datetime string to human-readable format.

    Args:
        iso_string: ISO 8601 datetime string (e.g., "2025-12-24T15:45:00Z")

    Returns:
        Human-readable format (e.g., "Dec 24, 2025 at 3:45 PM UTC")
    """
    if not iso_string:
        return None

    try:
        # Parse ISO format (handle both Z and +00:00 suffixes)
        dt_str = iso_string.replace("Z", "+00:00")
        dt = datetime.fromisoformat(dt_str)

        # Format as human-readable
        return dt.strftime("%b %d, %Y at %-I:%M %p UTC").replace(" 0", " ")
    except (ValueError, AttributeError):
        # Return original if parsing fails
        return iso_string


def _format_decided_details(decided_by: str | None, decided_at: str | None, status: str | None = None) -> str:
    """
    Format the decision details for display.

    Shows human-readable information about when and by whom a decision was made.

    Args:
        decided_by: Email or identifier of who made the decision
        decided_at: ISO 8601 timestamp of when decision was made
        status: The request status (approved, rejected, cancelled, expired, failed)

    Returns:
        Formatted HTML string with decision details
    """
    formatted_date = _format_datetime(decided_at)

    # Build status-specific message
    if status == "approved" and decided_by and formatted_date:
        return f"Approved by <strong>{decided_by}</strong> on {formatted_date}"
    elif status == "rejected" and decided_by and formatted_date:
        return f"Rejected by <strong>{decided_by}</strong> on {formatted_date}"
    elif status == "cancelled" and formatted_date:
        return f"Cancelled on {formatted_date}"
    elif status == "expired" and formatted_date:
        return f"Expired on {formatted_date} (no decision was received in time)"
    elif status == "failed" and formatted_date:
        return f"Failed on {formatted_date} (delivery was unsuccessful)"

    # Fallback for partial information
    parts = []
    if decided_by:
        parts.append(f"Decided by: <strong>{decided_by}</strong>")
    if formatted_date:
        parts.append(f"On: {formatted_date}")
    elif decided_at:
        parts.append(f"On: {decided_at}")

    return "<br>".join(parts) if parts else "No additional details available."


def is_browser_request(accept_header: str | None) -> bool:
    """
    Check if the request is from a browser (expects HTML).

    Args:
        accept_header: The Accept header value

    Returns:
        True if request prefers HTML over JSON
    """
    if not accept_header:
        return False

    # Check if text/html appears before application/json
    # Browsers typically send: text/html,application/xhtml+xml,...
    accept_lower = accept_header.lower()

    if "text/html" in accept_lower:
        # Check if HTML is preferred over JSON
        html_pos = accept_lower.find("text/html")
        json_pos = accept_lower.find("application/json")

        # If JSON not present, or HTML comes first, it's a browser request
        if json_pos == -1 or html_pos < json_pos:
            return True

    return False
