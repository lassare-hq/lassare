"""
Email Notification Connector

- Email connector with SES integration, templated emails, company timezone formatting
- Log verbosity control per company (ops-controlled via Admin backend)

Responsibilities:
- Send notification emails via AWS SES
- Format timestamps in company timezone with locale conventions
- Render HTML email templates
- Generate JWT tokens for email approval links
- Handle email suppression (bounce/complaint lists)
- Track SES quota and sandbox status
"""

import json
import logging
import os
import time
from datetime import datetime
from typing import Any

import boto3
import jwt
import pytz
from botocore.exceptions import ClientError
from dateutil import parser as date_parser

from src.connectors.base import (
    INotificationConnector,
    NotificationContent,
    NotificationResult,
    NotificationTarget,
    NotificationType,
    get_notification_type_label,
    get_time_remaining,
    get_urgency_indicator,
)
from src.models.delivery_record import create_delivery_record
from src.repositories.delivery_repo import get_delivery_repo
from src.repositories.email_repo import EmailSuppressionRepository
from src.services.ses_monitor import get_ses_quota_monitor
from src.utils.config import get_settings
from src.utils.log_verbosity import get_log_verbosity, should_log
from src.utils.observability import get_metrics_service

logger = logging.getLogger(__name__)
metrics = get_metrics_service()

# Lassare Branding (aligned with Portal email templates)
LASSARE_CDN_BASE = os.getenv("CDN_BASE_URL", "https://assets-dev.lassare.com")
LASSARE_WORDMARK_URL = f"{LASSARE_CDN_BASE}/logos/lassare-wordmark-white-nopadding-1200w.png"

# Official Lassare Color Palette (from assets/COLOR-SYSTEM.md)
BRAND_COLORS = {
    "gradient_start": "#D64025",  # Lassare red (brand header)
    "gradient_end": "#B8351E",    # Darker red
    "success": "#10B981",         # Green - Approve
    "success_hover": "#059669",
    "error": "#EF4444",           # Red - Reject
    "error_hover": "#DC2626",
    "text_primary": "#262626",
    "text_secondary": "#718096",
    "text_muted": "#a0aec0",
    "border": "#e8e8e8",
    "bg_light": "#f5f5f5",
    "bg_info": "#f0f5ff",
    "button_primary": "#1890ff",
}


class EmailConnector(INotificationConnector):
    """
    Email notification connector using AWS SES.

    Features:
    - HTML email templates with inline CSS
    - Timezone-aware timestamp formatting with locale conventions
    - Email suppression checking (bounce/complaint lists)
    - SES quota monitoring
    """

    def __init__(
        self,
        ses_client: Any | None = None,
        from_email: str = "notifications@lassare.com",
        from_name: str = "Lassare Notifications",
        email_repo: EmailSuppressionRepository | None = None,
        jwt_secret: str | None = None,
    ):
        """
        Initialize Email connector.

        Args:
            ses_client: AWS SES client (defaults to boto3.client('ses'))
            from_email: Sender email address
            from_name: Sender display name
            email_repo: Email suppression repository (defaults to new instance)
            jwt_secret: JWT signing secret for email approval links (loaded from Secrets Manager if None)
        """
        # Use SES_REGION if set, otherwise fall back to us-east-1 (where SES is configured)
        ses_region = os.getenv("SES_REGION", "us-east-1")
        self.ses_client = ses_client or boto3.client("ses", region_name=ses_region)
        self.from_email = from_email
        self.from_name = from_name
        self.email_repo = email_repo or EmailSuppressionRepository()
        self.quota_monitor = get_ses_quota_monitor(ses_client=self.ses_client)
        self._channel_name = "email"
        self.settings = get_settings()
        self._jwt_secret = jwt_secret  # Lazy-loaded from Secrets Manager when needed

    async def send_notification(
        self, content: NotificationContent, targets: list[NotificationTarget]
    ) -> list[NotificationResult]:
        """
        Send notification email to recipients.

        Args:
            content: Standardized notification content
            targets: List of email addresses

        Returns:
            List of delivery results
        """
        results = []

        for target in targets:
            if not self.validate_target(target):
                results.append(NotificationResult(success=False, error=f"Invalid target type: {target.target_type}"))
                continue

            start_time = time.time()

            try:
                # Check if email is suppressed
                if self.email_repo.is_suppressed(target.target_id):
                    suppression = self.email_repo.get(target.target_id)

                    # Emit metric for suppressed email
                    metrics.put_metric("email.suppressed", 1)

                    logger.warning(
                        f"Skipping suppressed email: {target.target_id}",
                        extra={
                            "request_id": content.request_id,
                            "target": target.target_id,
                            "suppression_type": suppression.suppression_type.value if suppression else "unknown",
                            "bounce_count": suppression.bounce_count if suppression else 0,
                        },
                    )
                    results.append(
                        NotificationResult(
                            success=False,
                            error=f"Email suppressed due to {suppression.suppression_type.value if suppression else 'previous bounce/complaint'}",
                            metadata={"suppressed": True},
                        )
                    )
                    continue

                # Acquire rate limit token
                if not self.quota_monitor.acquire_send_token(timeout=5.0):
                    logger.error(
                        "Rate limit exceeded - unable to acquire send token",
                        extra={"request_id": content.request_id, "target": target.target_id},
                    )
                    results.append(
                        NotificationResult(
                            success=False,
                            error="Rate limit exceeded - SES quota exhausted",
                            metadata={"rate_limited": True},
                        )
                    )
                    metrics.put_metric("email.rate_limited", 1)
                    continue

                # Build email HTML (with JWT approval tokens)
                html_body = self._build_html_email(content, target.target_id)

                # Build plain text fallback (with JWT approval tokens)
                text_body = self._build_text_email(content, target.target_id)

                # Build subject line (prefix with URGENT for critical)
                subject = f"{get_notification_type_label(content.notification_type)}: {content.title}"
                if content.urgency.value == "critical":
                    subject = f"⚠️ URGENT: {subject}"

                # Build MIME message with priority headers
                raw_message = self._build_raw_email(
                    to_email=target.target_id,
                    subject=subject,
                    html_body=html_body,
                    text_body=text_body,
                    urgency=content.urgency.value,
                )

                # Structured logging for outbound email request
                # Check verbosity before logging (ops-controlled)
                verbosity = get_log_verbosity(content.company_id)
                if should_log("summary", verbosity):
                    logger.info(json.dumps({
                        "log_type": "outbound_request",
                        "channel": "email",
                        "request_id": content.request_id,
                        "company_id": content.company_id,
                        "recipient": target.target_id,
                        "subject": subject,
                        "urgency": content.urgency.value,
                        "notification_type": content.notification_type.value if hasattr(content.notification_type, 'value') else str(content.notification_type),
                        "from_email": self.from_email,
                    }))

                # Send email via SES (raw email for custom headers)
                response = self.ses_client.send_raw_email(
                    Source=f"Lassare Notifications <{self.from_email}>",
                    Destinations=[target.target_id],
                    RawMessage={"Data": raw_message},
                )

                latency_ms = (time.time() - start_time) * 1000

                # Emit metrics for successful send
                metrics.put_metric("email.sent", 1)
                metrics.put_metric("email.latency_ms", latency_ms)

                results.append(
                    NotificationResult(success=True, message_id=response["MessageId"], latency_ms=latency_ms)
                )

                # Structured logging for SES response (success)
                # Check verbosity before logging (summary logs)
                if should_log("summary", verbosity):
                    logger.info(json.dumps({
                        "log_type": "outbound_response",
                        "channel": "email",
                        "request_id": content.request_id,
                        "recipient": target.target_id,
                        "ses_message_id": response["MessageId"],
                        "latency_ms": round(latency_ms, 2),
                        "status": "delivered",
                    }))

                # Save delivery record for customer visibility
                get_delivery_repo().save(create_delivery_record(
                    request_id=content.request_id,
                    channel="email",
                    recipient=target.target_id,
                    status="sent",
                    latency_ms=latency_ms,
                    message_id=response["MessageId"],
                ))

            except ClientError as e:
                latency_ms = (time.time() - start_time) * 1000
                error_code = e.response["Error"]["Code"]
                error_message = e.response["Error"]["Message"]
                error_msg = f"SES error: {error_code}"

                # Emit metric for failed send
                metrics.put_metric("email.failed", 1)

                # Structured logging for SES response (failure)
                logger.error(
                    "Email notification failed - SES error",
                    extra={
                        "log_type": "outbound_response",
                        "channel": "email",
                        "request_id": content.request_id,
                        "company_id": content.company_id,
                        "recipient": target.target_id,
                        "status": "failed",
                        "error_code": error_code,
                        "error_message": error_message,
                        "latency_ms": latency_ms,
                    },
                    exc_info=True,
                )

                # Save delivery record for customer visibility
                get_delivery_repo().save(create_delivery_record(
                    request_id=content.request_id,
                    channel="email",
                    recipient=target.target_id,
                    status="failed",
                    latency_ms=latency_ms,
                    error_code=error_code,
                    error_message=error_message,
                ))

                results.append(NotificationResult(success=False, error=error_msg, latency_ms=latency_ms))

            except Exception as e:
                latency_ms = (time.time() - start_time) * 1000
                error_msg = f"Unexpected error: {str(e)}"

                # Emit metric for failed send
                metrics.put_metric("email.failed", 1)

                # Structured logging for unexpected error
                logger.error(
                    "Email notification failed - unexpected error",
                    extra={
                        "log_type": "outbound_response",
                        "channel": "email",
                        "request_id": content.request_id,
                        "company_id": content.company_id,
                        "recipient": target.target_id,
                        "status": "failed",
                        "error_type": type(e).__name__,
                        "error_message": str(e),
                        "latency_ms": latency_ms,
                    },
                    exc_info=True,
                )

                # Save delivery record for customer visibility
                get_delivery_repo().save(create_delivery_record(
                    request_id=content.request_id,
                    channel="email",
                    recipient=target.target_id,
                    status="failed",
                    latency_ms=latency_ms,
                    error_code=type(e).__name__,
                    error_message=str(e),
                ))

                results.append(NotificationResult(success=False, error=error_msg, latency_ms=latency_ms))

        return results

    async def update_notification(
        self,
        message_id: str,
        status: str,
        decided_by: str | None = None,
        decided_at: str | None = None,
        comment: str | None = None,
    ) -> bool:
        """
        Update notification after decision (sends follow-up email).

        Args:
            message_id: SES message ID
            status: Decision status
            decided_by: User who made decision
            decided_at: ISO 8601 timestamp
            comment: Optional decision comment

        Returns:
            True if update succeeded
        """
        # Email doesn't support message updates
        # Could send a follow-up email, but for MVP we'll just log
        logger.info(
            f"Email notification update (no-op): {message_id} -> {status}",
            extra={"message_id": message_id, "status": status},
        )
        return True

    def format_timestamp(self, iso_timestamp: str, timezone: str, locale: str) -> str:
        """
        Format timestamp in company timezone with locale conventions.

        Examples:
            - Italy (it-IT, Europe/Rome): "27/10/2025 14:30 CEST"
            - US (en-US, America/New_York): "10/27/2025 2:30 PM EDT"

        Args:
            iso_timestamp: UTC timestamp (e.g., "2025-10-27T14:30:00Z")
            timezone: IANA timezone (e.g., "Europe/Rome", "America/New_York")
            locale: Locale code (e.g., "it-IT", "en-US")

        Returns:
            Formatted timestamp string with timezone abbreviation
        """
        try:
            # Parse ISO timestamp
            dt_utc = datetime.fromisoformat(iso_timestamp.replace("Z", "+00:00"))

            # Convert to company timezone
            tz = pytz.timezone(timezone)
            dt_local = dt_utc.astimezone(tz)

            # Format based on locale conventions
            if locale.startswith("it"):
                # Italy: DD/MM/YYYY 24-hour format
                formatted = dt_local.strftime("%d/%m/%Y %H:%M %Z")
            elif locale.startswith("en-US"):
                # US: MM/DD/YYYY 12-hour AM/PM format
                formatted = dt_local.strftime("%m/%d/%Y %-I:%M %p %Z")
            elif locale.startswith("en-GB"):
                # UK: DD/MM/YYYY 24-hour format
                formatted = dt_local.strftime("%d/%m/%Y %H:%M %Z")
            elif locale.startswith("de"):
                # Germany: DD.MM.YYYY 24-hour format
                formatted = dt_local.strftime("%d.%m.%Y %H:%M %Z")
            elif locale.startswith("fr"):
                # France: DD/MM/YYYY 24-hour format
                formatted = dt_local.strftime("%d/%m/%Y %H:%M %Z")
            elif locale.startswith("es"):
                # Spain/Latin America: DD/MM/YYYY 24-hour format
                formatted = dt_local.strftime("%d/%m/%Y %H:%M %Z")
            else:
                # Default: ISO format with timezone
                formatted = dt_local.strftime("%Y-%m-%d %H:%M %Z")

            return formatted

        except Exception as e:
            logger.warning(f"Failed to format email timestamp: {e}", exc_info=True)
            return iso_timestamp  # Fallback to ISO format

    def validate_target(self, target: NotificationTarget) -> bool:
        """
        Validate that target is an email address.

        Args:
            target: Notification target

        Returns:
            True if target is valid email
        """
        return target.target_type == "email"

    @property
    def channel_name(self) -> str:
        """Get connector channel name."""
        return self._channel_name

    def _generate_approval_token(
        self, request_id: str, action: str, email: str, expires_at: str, company_id: str
    ) -> str:
        """
        Generate JWT token for email approval links.

        Token contains: sub, company_id, email, request_id, action, iat, exp
        Token expires when the decision request expires.

        Args:
            request_id: Decision request ID
            action: approve, reject, or view
            email: Recipient email address
            expires_at: ISO timestamp when request expires
            company_id: Company ID for multi-tenancy

        Returns:
            JWT token string
        """
        # Lazy-load JWT secret from Secrets Manager
        if not self._jwt_secret:
            secrets_client = boto3.client("secretsmanager")
            try:
                response = secrets_client.get_secret_value(SecretId=self.settings.jwt_secret_name)
                self._jwt_secret = response["SecretString"]
            except Exception as e:
                logger.error(f"Failed to load JWT secret: {e}")
                raise

        # Parse expires_at to get expiration timestamp
        exp_dt = date_parser.isoparse(expires_at)
        exp_timestamp = int(exp_dt.timestamp())

        # TEMPORARY FIX: Use default company_id for testing if None
        # TODO: Remove this once proper company management is implemented
        if not company_id:
            company_id = "comp_stooj_srl"
            logger.warning(f"Using default company_id for testing: {company_id}")

        # Generate JWT per spec with required auth claims
        payload = {
            "sub": email,  # Subject is the approver's email
            "company_id": company_id,  # Required by auth middleware
            "email": email,  # Required by auth middleware
            "request_id": request_id,  # For decision context
            "action": action,  # For decision context
            "iat": int(datetime.now().timestamp()),
            "exp": exp_timestamp,  # Token expires when request expires
        }

        token = jwt.encode(payload, self._jwt_secret, algorithm=self.settings.jwt_algorithm)
        return token

    def _build_raw_email(
        self,
        to_email: str,
        subject: str,
        html_body: str,
        text_body: str,
        urgency: str,
    ) -> str:
        """
        Build raw MIME email with priority headers.

        Priority headers for email clients:
        - X-Priority: 1 (High), 3 (Normal), 5 (Low)
        - X-MSMail-Priority: High, Normal, Low (Outlook)
        - Importance: High, Normal, Low (RFC 2156)

        Args:
            to_email: Recipient email address
            subject: Email subject
            html_body: HTML email body
            text_body: Plain text email body
            urgency: Urgency level (critical, standard, extended)

        Returns:
            Raw MIME message as string
        """
        from email.mime.multipart import MIMEMultipart
        from email.mime.text import MIMEText

        # Create multipart message
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = f"{self.from_name} <{self.from_email}>"
        msg["To"] = to_email

        # Set priority headers based on urgency
        if urgency == "critical":
            # High priority - shows ❗ in most email clients
            msg["X-Priority"] = "1"
            msg["X-MSMail-Priority"] = "High"
            msg["Importance"] = "High"
        elif urgency == "extended":
            # Low priority - non-urgent
            msg["X-Priority"] = "5"
            msg["X-MSMail-Priority"] = "Low"
            msg["Importance"] = "Low"
        # else: standard = normal priority (no headers needed, it's the default)

        # Attach plain text and HTML parts
        part_text = MIMEText(text_body, "plain", "utf-8")
        part_html = MIMEText(html_body, "html", "utf-8")

        msg.attach(part_text)
        msg.attach(part_html)

        return msg.as_string()

    def _build_html_email(self, content: NotificationContent, recipient_email: str) -> str:
        """
        Build HTML email body with approval/reject buttons.

        Uses standardized Lassare branding template (aligned with Portal emails).

        Args:
            content: Notification content
            recipient_email: Email address of the recipient (for JWT token)

        Returns:
            HTML email body
        """
        # Generate JWT tokens for approval links
        approve_token = self._generate_approval_token(
            content.request_id, "approve", recipient_email, content.expires_at, content.company_id
        )
        reject_token = self._generate_approval_token(
            content.request_id, "reject", recipient_email, content.expires_at, content.company_id
        )

        # Build approval URLs
        approve_url = f"{self.settings.app_web_url}/decision.html?request_id={content.request_id}&action=approve&token={approve_token}"
        reject_url = f"{self.settings.app_web_url}/decision.html?request_id={content.request_id}&action=reject&token={reject_token}"

        notification_label = get_notification_type_label(content.notification_type)

        created_ts = self.format_timestamp(content.created_at, content.company_timezone, content.locale)
        expires_ts = self.format_timestamp(content.expires_at, content.company_timezone, content.locale)

        # Header gradient colors based on urgency (red for critical, blue for others)
        if content.urgency.value == "critical":
            header_gradient_start = "#EF4444"  # Red 500
            header_gradient_end = "#B91C1C"    # Red 700
        else:
            header_gradient_start = BRAND_COLORS["gradient_start"]  # Blue
            header_gradient_end = BRAND_COLORS["gradient_end"]

        # Build staging banner HTML (shown at top for staging environment)
        staging_banner_html = ""
        if content.environment == "staging":
            staging_banner_html = """
                <div style="background-color: #FEF3C7; border: 1px solid #F59E0B; border-radius: 4px; padding: 12px 16px; margin-bottom: 20px; text-align: center;">
                    <span style="font-size: 14px; font-weight: 600; color: #92400E;">STAGING ENVIRONMENT</span>
                </div>
            """

        # Build escalation banner HTML (shown for escalation notifications with time remaining)
        escalation_banner_html = ""
        if content.notification_type == NotificationType.ESCALATION:
            time_remaining = get_time_remaining(content.expires_at)
            if time_remaining:
                escalation_banner_html = f"""
                <div style="background-color: #FEE2E2; border: 1px solid #EF4444; border-radius: 4px; padding: 12px 16px; margin-bottom: 20px; text-align: center;">
                    <span style="font-size: 14px; font-weight: 600; color: #991B1B;">⚠️ ESCALATION - Expires in {time_remaining}</span>
                </div>
                """

        # Build metadata HTML (context section)
        metadata_html = ""
        if content.metadata:
            metadata_items = "".join(
                [f"<li style='margin: 8px 0;'><strong>{key}:</strong> {value}</li>" for key, value in list(content.metadata.items())[:3]]
            )
            metadata_html = f"""
                <div class="info-box">
                    <p style="margin: 0 0 10px 0; font-weight: 600;">Context</p>
                    <ul style="margin: 0; padding-left: 20px;">
                        {metadata_items}
                    </ul>
                </div>
            """

        # Urgency badge color
        urgency_badge_color = {
            "critical": BRAND_COLORS["error"],
            "standard": "#F59E0B",  # Amber/Warning
            "extended": BRAND_COLORS["success"],
        }.get(content.urgency.value, "#F59E0B")

        html = f"""
        <!DOCTYPE html>
        <html>
        <head>
            <meta charset="UTF-8">
            <meta name="viewport" content="width=device-width, initial-scale=1.0">
            <title>{notification_label}: {content.title}</title>
            <style>
                body {{
                    font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif;
                    line-height: 1.6;
                    color: {BRAND_COLORS['text_primary']};
                    margin: 0;
                    padding: 0;
                    background-color: {BRAND_COLORS['bg_light']};
                }}
                .container {{
                    max-width: 600px;
                    margin: 0 auto;
                    padding: 20px;
                }}
                .header {{
                    background: linear-gradient(90deg, {header_gradient_start} 0%, {header_gradient_end} 100%);
                    color: white;
                    padding: 40px 30px;
                    text-align: center;
                    border-radius: 8px 8px 0 0;
                }}
                .logo {{
                    max-width: 200px;
                    height: auto;
                    margin-bottom: 20px;
                }}
                .header h1 {{
                    margin: 0;
                    font-size: 24px;
                    font-weight: 500;
                }}
                .header .subtitle {{
                    margin: 10px 0 0 0;
                    font-size: 14px;
                    opacity: 0.9;
                    font-family: 'Courier New', monospace;
                }}
                .content {{
                    background: #ffffff;
                    padding: 40px 30px;
                    border: 1px solid {BRAND_COLORS['border']};
                    border-top: none;
                    border-bottom: none;
                }}
                .info-box {{
                    background: {BRAND_COLORS['bg_info']};
                    border-left: 4px solid {BRAND_COLORS['button_primary']};
                    padding: 20px;
                    margin: 20px 0;
                    border-radius: 4px;
                }}
                .details-table {{
                    width: 100%;
                    margin: 20px 0;
                    font-size: 14px;
                }}
                .details-table td {{
                    padding: 10px 0;
                    border-bottom: 1px solid #f0f0f0;
                }}
                .details-table td:first-child {{
                    color: {BRAND_COLORS['text_secondary']};
                    font-weight: 500;
                }}
                .details-table td:last-child {{
                    text-align: right;
                }}
                .urgency-badge {{
                    display: inline-block;
                    padding: 4px 12px;
                    border-radius: 4px;
                    font-size: 12px;
                    font-weight: 600;
                    text-transform: uppercase;
                    background-color: {urgency_badge_color};
                    color: white;
                }}
                .button-container {{
                    margin: 30px 0;
                    text-align: center;
                }}
                .button-row {{
                    display: flex;
                    gap: 15px;
                    justify-content: center;
                }}
                .button {{
                    display: inline-block;
                    padding: 14px 32px;
                    text-decoration: none;
                    border-radius: 6px;
                    font-weight: 600;
                    font-size: 16px;
                    text-align: center;
                    min-width: 140px;
                }}
                .button-approve {{
                    background-color: {BRAND_COLORS['success']};
                    color: white !important;
                }}
                .button-reject {{
                    background-color: {BRAND_COLORS['error']};
                    color: white !important;
                }}
                .footer {{
                    background: #fafafa;
                    text-align: center;
                    padding: 30px;
                    border: 1px solid {BRAND_COLORS['border']};
                    border-top: none;
                    border-radius: 0 0 8px 8px;
                    color: #8c8c8c;
                    font-size: 12px;
                }}
                .footer a {{
                    color: {BRAND_COLORS['button_primary']};
                    text-decoration: none;
                }}
                .footer a:hover {{
                    text-decoration: underline;
                }}
            </style>
        </head>
        <body>
            <div class="container">
                <div class="header">
                    <img src="{LASSARE_WORDMARK_URL}" alt="Lassare" class="logo" />
                    <h1>{notification_label}</h1>
                    <p class="subtitle">{content.request_id}</p>
                </div>
                <div class="content">
                    {staging_banner_html}
                    {escalation_banner_html}
                    <h2 style="margin: 0 0 15px 0; font-size: 20px; font-weight: 600;">{content.title}</h2>
                    <p style="margin: 0 0 20px 0; font-size: 15px; color: #4a5568; line-height: 1.7;">
                        {content.description}
                    </p>

                    <table class="details-table">
                        <tr>
                            <td>Created</td>
                            <td>{created_ts}</td>
                        </tr>
                        <tr>
                            <td>Expires</td>
                            <td>{expires_ts}</td>
                        </tr>
                        <tr>
                            <td>Urgency</td>
                            <td><span class="urgency-badge">{content.urgency.value}</span></td>
                        </tr>
                    </table>

                    {metadata_html}

                    <div class="button-container">
                        <p style="margin: 0 0 20px 0; font-size: 16px; color: #4a5568; font-weight: 500;">
                            Choose your action:
                        </p>
                        <table style="width: 100%; max-width: 320px; margin: 0 auto;">
                            <tr>
                                <td style="padding: 0 8px 0 0; width: 50%;">
                                    <a href="{approve_url}" class="button button-approve">✓ Approve</a>
                                </td>
                                <td style="padding: 0 0 0 8px; width: 50%;">
                                    <a href="{reject_url}" class="button button-reject">✗ Reject</a>
                                </td>
                            </tr>
                        </table>
                    </div>
                </div>
                <div class="footer">
                    <p style="margin: 0 0 10px 0; font-weight: 500;">Lassare</p>
                    <p style="margin: 0;">Human Approval for AI Agents</p>
                    <p style="margin: 10px 0 0 0;">
                        <a href="https://lassare.com">lassare.com</a>
                    </p>
                    <p style="margin: 15px 0 0 0; font-size: 11px; color: #bfbfbf;">
                        This is an automated message. Please do not reply.
                    </p>
                </div>
            </div>
        </body>
        </html>
        """

        return html

    def _build_text_email(self, content: NotificationContent, recipient_email: str) -> str:
        """
        Build plain text email body (fallback).

        Args:
            content: Notification content
            recipient_email: Email address of the recipient (for JWT token)

        Returns:
            Plain text email body
        """
        # Generate JWT tokens for approval links
        approve_token = self._generate_approval_token(
            content.request_id, "approve", recipient_email, content.expires_at, content.company_id
        )
        reject_token = self._generate_approval_token(
            content.request_id, "reject", recipient_email, content.expires_at, content.company_id
        )

        # Build approval URLs
        approve_url = f"{self.settings.app_web_url}/decision.html?request_id={content.request_id}&action=approve&token={approve_token}"
        reject_url = f"{self.settings.app_web_url}/decision.html?request_id={content.request_id}&action=reject&token={reject_token}"

        urgency_emoji = get_urgency_indicator(content.urgency)
        notification_label = get_notification_type_label(content.notification_type)

        created_ts = self.format_timestamp(content.created_at, content.company_timezone, content.locale)
        expires_ts = self.format_timestamp(content.expires_at, content.company_timezone, content.locale)

        metadata_text = ""
        if content.metadata:
            metadata_lines = [f"  {key}: {value}" for key, value in list(content.metadata.items())[:3]]
            metadata_text = "\n\nContext:\n" + "\n".join(metadata_lines)

        # Staging environment banner
        staging_banner = ""
        if content.environment == "staging":
            staging_banner = "STAGING ENVIRONMENT\n" + "=" * 30 + "\n\n"

        # Escalation banner with time remaining
        escalation_banner = ""
        if content.notification_type == NotificationType.ESCALATION:
            time_remaining = get_time_remaining(content.expires_at)
            if time_remaining:
                escalation_banner = f"⚠️ ESCALATION - Expires in {time_remaining}\n" + "=" * 40 + "\n\n"

        text = f"""
{staging_banner}{escalation_banner}{urgency_emoji} {notification_label}: {content.title}

{content.description}

Request Details:
  Request ID: {content.request_id}
  Created: {created_ts}
  Expires: {expires_ts}
  Urgency: {content.urgency.value}
{metadata_text}

Actions:
  ✅ Approve: {approve_url}
  ❌ Reject: {reject_url}

---
This is an automated notification from Lassare
        """

        return text.strip()


# Utility function for creating Email connector instance
def create_email_connector(
    ses_client: Any | None = None,
    from_email: str | None = None,
    from_name: str | None = None,
    email_repo: EmailSuppressionRepository | None = None,
) -> EmailConnector:
    """
    Create Email connector instance.

    Args:
        ses_client: AWS SES client (defaults to boto3.client('ses'))
        from_email: Sender email (defaults to env var SES_FROM_EMAIL or notifications@lassare.com)
        from_name: Sender name (defaults to env var SES_FROM_NAME or Lassare Notifications)
        email_repo: Email suppression repository (defaults to new instance)

    Returns:
        EmailConnector instance
    """
    import os

    if not from_email:
        from_email = os.getenv("SES_FROM_EMAIL", "tech@example.com")

    if not from_name:
        from_name = os.getenv("SES_FROM_NAME", "Lassare")

    return EmailConnector(ses_client=ses_client, from_email=from_email, from_name=from_name, email_repo=email_repo)
