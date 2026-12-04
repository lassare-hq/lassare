"""
Email Service for Portal Notifications

Sends transactional emails via AWS SES for:
- Team invitations
- Role change notifications
- Approver verification emails

Uses verified lassare.com domain for reliable delivery.
Supports custom sending domains for approver-facing emails.

Standardized email templates with Lassare branding.
"""

import logging
import os
from typing import Literal

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

logger = logging.getLogger(__name__)

# Initialize SES client - uses SES_REGION (us-east-1 where SES is configured)
ses_client = boto3.client("ses", region_name=os.getenv("SES_REGION", "us-east-1"))

# Cache for custom email domain lookups (avoids repeated DynamoDB queries)
_custom_domain_cache: dict[str, dict[str, str] | None] = {}

# Lassare Branding
LASSARE_CDN_BASE = os.getenv("CDN_BASE_URL", "https://assets-dev.lassare.com")
LASSARE_WORDMARK_URL = f"{LASSARE_CDN_BASE}/logos/lassare-wordmark-white-nopadding-1200w.png"

# Official Lassare Color Palette (from assets/COLOR-SYSTEM.md)
COLORS = {
    "primary": {"gradient_start": "#D64025", "gradient_end": "#B8351E", "button": "#1890ff", "button_hover": "#096dd9"},
    "success": {"gradient_start": "#10B981", "gradient_end": "#059669", "button": "#52c41a", "button_hover": "#389e0d"},
    "warning": {"gradient_start": "#F59E0B", "gradient_end": "#D97706", "button": "#fa8c16", "button_hover": "#d46b08"},
    "error": {"gradient_start": "#EF4444", "gradient_end": "#DC2626", "button": "#f5222d", "button_hover": "#cf1322"},
}


def _create_email_template(
    title: str | None = None,
    content_html: str | None = None,
    theme: Literal["primary", "success", "warning", "error"] = "primary",
    cta_button: dict[str, str] | None = None,
    footer_type: Literal["portal", "external"] = "portal",
    # Backward compatibility aliases (deprecated - use new names above)
    headline: str | None = None,
    content: str | None = None,
    action_url: str | None = None,
    action_label: str | None = None,
    color_theme: str | None = None,
) -> str:
    """
    Create standardized HTML email template with Lassare branding.

    Args:
        title: Email header title
        content_html: Main email content (HTML)
        theme: Color theme (primary/success/warning/error)
        cta_button: Optional CTA button {"text": "...", "url": "..."}
        footer_type: "portal" for portal users, "external" for approvers/external recipients

        Deprecated aliases (for backward compatibility):
        headline: Alias for title
        content: Alias for content_html
        action_url/action_label: Creates cta_button
        color_theme: Alias for theme

    Returns:
        Complete HTML email string
    """
    # Handle backward compatibility
    if headline and not title:
        title = headline
    if content and not content_html:
        content_html = content
    if color_theme and theme == "primary":
        theme = color_theme  # type: ignore
    if action_url and action_label and not cta_button:
        portal_base = os.getenv("PORTAL_URL", "https://portal-dev.lassare.com")
        full_url = f"{portal_base}{action_url}" if action_url.startswith("/") else action_url
        cta_button = {"text": action_label, "url": full_url}

    portal_url = os.getenv("PORTAL_URL", "https://portal-dev.lassare.com")
    colors = COLORS[theme]

    cta_html = ""
    if cta_button:
        cta_html = f"""
        <center style="margin: 30px 0;">
            <a href="{cta_button['url']}" class="button">
                {cta_button['text']}
            </a>
        </center>
        """

    return f"""
    <html>
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <style>
            body {{
                font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif;
                line-height: 1.6;
                color: #262626;
                margin: 0;
                padding: 0;
                background-color: #f5f5f5;
            }}
            .container {{
                max-width: 600px;
                margin: 0 auto;
                padding: 20px;
            }}
            .header {{
                background: linear-gradient(90deg, {colors['gradient_start']} 0%, {colors['gradient_end']} 100%);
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
                font-size: 28px;
                font-weight: 500;
                color: white;
            }}
            .content {{
                background: #ffffff;
                padding: 40px 30px;
                border: 1px solid #e8e8e8;
                border-top: none;
                border-bottom: none;
            }}
            .button {{
                display: inline-block;
                background-color: {colors['button']};
                color: white !important;
                padding: 14px 32px;
                text-decoration: none;
                border-radius: 6px;
                font-weight: 600;
                font-size: 16px;
            }}
            .button:hover {{
                background-color: {colors['button_hover']};
            }}
            .info-box {{
                background: #f0f5ff;
                border-left: 4px solid {colors['button']};
                padding: 20px;
                margin: 20px 0;
                border-radius: 4px;
            }}
            .footer {{
                background: #fafafa;
                text-align: center;
                padding: 30px;
                border: 1px solid #e8e8e8;
                border-top: none;
                border-radius: 0 0 8px 8px;
                color: #8c8c8c;
                font-size: 12px;
            }}
            .footer a {{
                color: {colors['button']};
                text-decoration: none;
            }}
            .footer a:hover {{
                text-decoration: underline;
            }}
            ul {{
                padding-left: 20px;
            }}
            ul li {{
                margin: 8px 0;
            }}
        </style>
    </head>
    <body>
        <div class="container">
            <div class="header">
                <img src="{LASSARE_WORDMARK_URL}" alt="Lassare" class="logo" />
                <h1>{title}</h1>
            </div>
            <div class="content">
                {content_html}
                {cta_html}
            </div>
            <div class="footer">
                {f'''<p style="margin: 0 0 15px 0; font-weight: 500;">Lassare Customer Portal</p>
                <p style="margin: 0;">
                    <a href="{portal_url}">Visit Portal</a> •
                    <a href="https://docs.lassare.com">Documentation</a> •
                    <a href="mailto:support@lassare.com">Support</a>
                </p>
                <p style="margin: 15px 0 0 0; font-size: 11px; color: #bfbfbf;">
                    This is an automated message. Please do not reply directly to this email.
                </p>''' if footer_type == "portal" else '''<p style="margin: 0 0 10px 0; font-weight: 500;">Lassare</p>
                <p style="margin: 0;">Human Approval for AI Agents</p>
                <p style="margin: 10px 0 0 0;">
                    <a href="https://lassare.com">lassare.com</a>
                </p>
                <p style="margin: 15px 0 0 0; font-size: 11px; color: #bfbfbf;">
                    This is an automated message. Please do not reply.
                </p>'''}
            </div>
        </div>
    </body>
    </html>
    """


def send_invitation_email(
    email: str,
    invitation_link: str,
    inviter_email: str,
    role: str,
    environment_access: list[str],
    company_name: str,
) -> str:
    """
    Send team invitation email via AWS SES.

    Args:
        email: Invitee email address
        invitation_link: Accept invitation URL with token
        inviter_email: Email of person who sent invitation
        role: Role being assigned (admin/developer)
        environment_access: List of environments user will access
        company_name: Name of the company the user is being invited to

    Returns:
        SES message ID

    Raises:
        ClientError: If SES send fails
    """
    sender = os.getenv("SES_SENDER_EMAIL", "Lassare <notifications@lassare.com>")
    portal_url = os.getenv("PORTAL_URL", "https://portal-dev.lassare.com")

    # Format environment list (coders don't have environment access)
    is_coder = role == "coder"
    env_list = ", ".join(environment_access) if environment_access else "all environments"

    subject = "You've been invited to join a team on Lassare"

    # Use standardized template with Lassare branding
    # Include company name in invitation
    # Role-specific info box
    if is_coder:
        info_box_html = f"""
        <div class="info-box">
            <p style="margin: 0;"><strong>Your Role:</strong> {role.capitalize()}</p>
            <p style="margin: 10px 0 0 0;"><strong>Access:</strong> Ask tool for AI coding assistants</p>
        </div>
        """
        benefits_html = """
        <p>Accept this invitation to:</p>
        <ul>
            <li>Use the Lassare Ask tool with your AI coding assistant</li>
            <li>Let your coding agent reach you when you're away</li>
        </ul>
        """
    else:
        info_box_html = f"""
        <div class="info-box">
            <p style="margin: 0;"><strong>Your Role:</strong> {role.capitalize()}</p>
            <p style="margin: 10px 0 0 0;"><strong>Environment Access:</strong> {env_list}</p>
        </div>
        """
        benefits_html = f"""
        <p>Accept this invitation to:</p>
        <ul>
            <li>Collaborate with your team on API integrations</li>
            <li>Manage API keys and webhooks</li>
            <li>Monitor usage and performance metrics</li>
            <li>Access {env_list}</li>
        </ul>
        """

    content_html = f"""
        <p><strong>{inviter_email}</strong> has invited you to join <strong>{company_name}</strong> on the <strong>Lassare Customer Portal</strong>.</p>

        {info_box_html}

        {benefits_html}

        <p style="margin-top: 30px; font-size: 14px; color: #595959;">
            This invitation will expire in <strong>7 days</strong>.
        </p>

        <p style="font-size: 13px; color: #8c8c8c;">
            If you didn't expect this invitation, you can safely ignore this email.
        </p>
    """

    body_html = _create_email_template(
        title="Team Invitation",
        content_html=content_html,
        theme="primary",
        cta_button={"text": "Accept Invitation", "url": invitation_link},
    )

    # Plain text version (coder-specific)
    if is_coder:
        body_text = f"""
    Team Invitation - Lassare Customer Portal

    {inviter_email} has invited you to join {company_name} on Lassare Customer Portal.

    Your Role: {role.capitalize()}
    Access: Ask tool for AI coding assistants

    Accept this invitation to:
    - Use the Lassare Ask tool with your AI coding assistant
    - Let your coding agent reach you when you're away

    Accept invitation: {invitation_link}

    This invitation will expire in 7 days.

    If you didn't expect this invitation, you can safely ignore this email.

    ---
    Lassare Customer Portal
    {portal_url}
    """
    else:
        body_text = f"""
    Team Invitation - Lassare Customer Portal

    {inviter_email} has invited you to join {company_name} on Lassare Customer Portal.

    Your Role: {role.capitalize()}
    Environment Access: {env_list}

    Accept this invitation to:
    - Collaborate with your team on API integrations
    - Manage API keys and webhooks
    - Monitor usage and performance metrics
    - Access {env_list}

    Accept invitation: {invitation_link}

    This invitation will expire in 7 days.

    If you didn't expect this invitation, you can safely ignore this email.

    ---
    Lassare Customer Portal
    {portal_url}
    """

    try:
        response = ses_client.send_email(
            Source=sender,
            Destination={"ToAddresses": [email]},
            Message={
                "Subject": {"Data": subject, "Charset": "UTF-8"},
                "Body": {
                    "Text": {"Data": body_text, "Charset": "UTF-8"},
                    "Html": {"Data": body_html, "Charset": "UTF-8"},
                },
            },
        )

        message_id = response["MessageId"]
        logger.info(
            f"Team invitation email sent to {email}",
            extra={"email": email, "message_id": message_id, "inviter": inviter_email},
        )

        return message_id

    except ClientError as e:
        logger.error(f"Failed to send invitation email to {email}: {e}", exc_info=True)
        raise


def send_role_change_notification(
    email: str,
    old_role: str | None,
    new_role: str | None,
    old_environment_access: list[str] | None,
    new_environment_access: list[str] | None,
    changed_by_email: str,
) -> str:
    """
    Send role/access change notification via AWS SES.

    Args:
        email: User email address
        old_role: Previous role (None if not changed)
        new_role: New role (None if not changed)
        old_environment_access: Previous environments (None if not changed)
        new_environment_access: New environments (None if not changed)
        changed_by_email: Email of admin who made the change

    Returns:
        SES message ID

    Raises:
        ClientError: If SES send fails
    """
    sender = os.getenv("SES_SENDER_EMAIL", "Lassare <notifications@lassare.com>")
    portal_url = os.getenv("PORTAL_URL", "https://portal-dev.lassare.com")

    # Build change summary
    changes = []
    if new_role and new_role != old_role:
        changes.append(f"Role: {old_role or 'N/A'} → <strong>{new_role}</strong>")

    if new_environment_access and new_environment_access != old_environment_access:
        old_envs = ", ".join(old_environment_access) if old_environment_access else "none"
        new_envs = ", ".join(new_environment_access)
        changes.append(f"Environment Access: {old_envs} → <strong>{new_envs}</strong>")

    if not changes:
        logger.warning(f"No changes detected for role change notification to {email}")
        return ""

    changes_html = "<br>".join(changes)
    changes_text = "\n".join([c.replace("<strong>", "").replace("</strong>", "") for c in changes])

    subject = "Your Lassare team permissions have been updated"

    # Use standardized template with Lassare branding (success theme for positive changes)
    content_html = f"""
        <p>Your team permissions on <strong>Lassare Customer Portal</strong> have been updated by <strong>{changed_by_email}</strong>.</p>

        <div style="background: #f6ffed; border: 1px solid #b7eb8f; padding: 20px; margin: 20px 0; border-radius: 6px;">
            <p style="margin: 0 0 15px 0; font-weight: 600; color: #52c41a;">Changes:</p>
            <p style="margin: 0; line-height: 1.8;">{changes_html}</p>
        </div>

        <p>These changes are effective immediately. Sign in to the portal to explore your updated permissions.</p>

        <p style="margin-top: 30px; font-size: 13px; color: #8c8c8c;">
            If you have questions about this change, contact your team administrator or reply to this email.
        </p>
    """

    body_html = _create_email_template(
        title="Permissions Updated",
        content_html=content_html,
        theme="success",
        cta_button={"text": "Sign In to Portal", "url": f"{portal_url}/auth/signin"},
    )

    body_text = f"""
    Your Lassare Team Permissions Have Been Updated

    Your team permissions on Lassare Customer Portal have been updated by {changed_by_email}.

    Changes:
    {changes_text}

    These changes are effective immediately. Sign in to the portal to explore your updated permissions.

    Sign in: {portal_url}/auth/signin

    If you have questions about this change, contact your team administrator or reply to this email.

    ---
    Lassare Customer Portal
    {portal_url}
    """

    try:
        response = ses_client.send_email(
            Source=sender,
            Destination={"ToAddresses": [email]},
            Message={
                "Subject": {"Data": subject, "Charset": "UTF-8"},
                "Body": {
                    "Text": {"Data": body_text, "Charset": "UTF-8"},
                    "Html": {"Data": body_html, "Charset": "UTF-8"},
                },
            },
        )

        message_id = response["MessageId"]
        logger.info(
            f"Role change notification sent to {email}",
            extra={"email": email, "message_id": message_id, "changed_by": changed_by_email},
        )

        return message_id

    except ClientError as e:
        logger.error(f"Failed to send role change notification to {email}: {e}", exc_info=True)
        raise


async def send_password_change_notification(email: str) -> str:
    """
    Send password change confirmation email via AWS SES.

    Security best practice: Notify users when their password is changed
    so they can take action if it wasn't them.

    Args:
        email: User email address

    Returns:
        SES message ID

    Raises:
        ClientError: If SES send fails
    """
    sender = os.getenv("SES_SENDER_EMAIL", "Lassare <notifications@lassare.com>")
    portal_url = os.getenv("PORTAL_URL", "https://portal-dev.lassare.com")

    subject = "Your Lassare password has been changed"

    # Use standardized template with warning theme for security alerts
    content_html = """
        <p>Your password for <strong>Lassare Customer Portal</strong> has been successfully changed.</p>

        <div style="background: #fff7e6; border: 1px solid #ffd591; padding: 20px; margin: 20px 0; border-radius: 6px;">
            <p style="margin: 0; font-weight: 600; color: #d46b08;">Security Notice</p>
            <p style="margin: 10px 0 0 0; color: #595959;">
                If you made this change, no further action is needed.
            </p>
            <p style="margin: 10px 0 0 0; color: #595959;">
                If you <strong>did not</strong> change your password, please contact support immediately
                at <a href="mailto:support@lassare.com" style="color: #1890ff;">support@lassare.com</a>.
            </p>
        </div>

        <p style="margin-top: 20px; font-size: 13px; color: #8c8c8c;">
            For your security, never share your password with anyone. Lassare staff will never ask for your password.
        </p>
    """

    body_html = _create_email_template(
        title="Password Changed",
        content_html=content_html,
        theme="warning",
        cta_button={"text": "Sign In to Portal", "url": f"{portal_url}/auth/signin"},
    )

    body_text = f"""
    Your Lassare Password Has Been Changed

    Your password for Lassare Customer Portal has been successfully changed.

    SECURITY NOTICE:
    If you made this change, no further action is needed.

    If you DID NOT change your password, please contact support immediately
    at support@lassare.com.

    For your security, never share your password with anyone.
    Lassare staff will never ask for your password.

    Sign in: {portal_url}/auth/signin

    ---
    Lassare Customer Portal
    {portal_url}
    """

    try:
        response = ses_client.send_email(
            Source=sender,
            Destination={"ToAddresses": [email]},
            Message={
                "Subject": {"Data": subject, "Charset": "UTF-8"},
                "Body": {
                    "Text": {"Data": body_text, "Charset": "UTF-8"},
                    "Html": {"Data": body_html, "Charset": "UTF-8"},
                },
            },
        )

        message_id = response["MessageId"]
        logger.info(
            f"Password change notification sent to {email}",
            extra={"email": email, "message_id": message_id},
        )

        return message_id

    except ClientError as e:
        logger.error(f"Failed to send password change notification to {email}: {e}", exc_info=True)
        raise


async def send_mfa_enabled_notification(email: str) -> str:
    """
    Send MFA enabled confirmation email via AWS SES.

    Security best practice: Notify users when MFA is enabled
    so they can take action if it wasn't them.

    Args:
        email: User email address

    Returns:
        SES message ID

    Raises:
        ClientError: If SES send fails
    """
    sender = os.getenv("SES_SENDER_EMAIL", "Lassare <notifications@lassare.com>")
    portal_url = os.getenv("PORTAL_URL", "https://portal-dev.lassare.com")

    subject = "Two-Factor Authentication enabled on your Lassare account"

    content_html = """
        <p>Two-Factor Authentication (MFA) has been <strong>enabled</strong> on your <strong>Lassare Customer Portal</strong> account.</p>

        <div style="background: #f6ffed; border: 1px solid #b7eb8f; padding: 20px; margin: 20px 0; border-radius: 6px;">
            <p style="margin: 0; font-weight: 600; color: #52c41a;">Your account is now more secure</p>
            <p style="margin: 10px 0 0 0; color: #595959;">
                From now on, you'll need to enter a code from your authenticator app when signing in.
            </p>
        </div>

        <div style="background: #fff7e6; border: 1px solid #ffd591; padding: 20px; margin: 20px 0; border-radius: 6px;">
            <p style="margin: 0; font-weight: 600; color: #d46b08;">Wasn't you?</p>
            <p style="margin: 10px 0 0 0; color: #595959;">
                If you <strong>did not</strong> enable MFA, your account may be compromised. Please contact support immediately
                at <a href="mailto:support@lassare.com" style="color: #1890ff;">support@lassare.com</a>.
            </p>
        </div>
    """

    body_html = _create_email_template(
        title="MFA Enabled",
        content_html=content_html,
        theme="success",
        cta_button={"text": "Manage Security Settings", "url": f"{portal_url}/settings/security"},
    )

    body_text = f"""
    Two-Factor Authentication Enabled

    Two-Factor Authentication (MFA) has been enabled on your Lassare Customer Portal account.

    YOUR ACCOUNT IS NOW MORE SECURE
    From now on, you'll need to enter a code from your authenticator app when signing in.

    WASN'T YOU?
    If you did not enable MFA, your account may be compromised.
    Please contact support immediately at support@lassare.com.

    Manage your security settings: {portal_url}/settings/security

    ---
    Lassare Customer Portal
    {portal_url}
    """

    try:
        response = ses_client.send_email(
            Source=sender,
            Destination={"ToAddresses": [email]},
            Message={
                "Subject": {"Data": subject, "Charset": "UTF-8"},
                "Body": {
                    "Text": {"Data": body_text, "Charset": "UTF-8"},
                    "Html": {"Data": body_html, "Charset": "UTF-8"},
                },
            },
        )

        message_id = response["MessageId"]
        logger.info(
            f"MFA enabled notification sent to {email}",
            extra={"email": email, "message_id": message_id},
        )

        return message_id

    except ClientError as e:
        logger.error(f"Failed to send MFA enabled notification to {email}: {e}", exc_info=True)
        raise


def send_welcome_email(email: str, company_name: str, role: str) -> str:
    """
    Send welcome email to newly joined team member via AWS SES.

    Called when a user accepts a team invitation (since PostConfirmation
    trigger doesn't fire for AdminCreateUser with email_verified=true).

    Args:
        email: User email address
        company_name: Name of the company user joined
        role: User's role (admin/developer)

    Returns:
        SES message ID

    Raises:
        ClientError: If SES send fails
    """
    sender = os.getenv("SES_SENDER_EMAIL", "Lassare <notifications@lassare.com>")
    portal_url = os.getenv("PORTAL_URL", "https://portal-dev.lassare.com")

    subject = f"Welcome to {company_name} on Lassare!"

    content_html = f"""
        <p>You've successfully joined <strong>{company_name}</strong> on the Lassare Customer Portal as a <strong>{role.capitalize()}</strong>.</p>

        <p>You can now sign in to the portal to:</p>

        <div class="info-box">
            <ul style="margin: 0; padding-left: 20px;">
                <li>Collaborate with your team on API integrations</li>
                <li>Manage API keys and webhooks</li>
                <li>Monitor usage and performance metrics</li>
                <li>Access your assigned environments</li>
            </ul>
        </div>

        <p style="margin-top: 30px; font-size: 13px; color: #8c8c8c;">
            We're excited to have you on board!
        </p>
    """

    body_html = _create_email_template(
        title="Welcome to the Team!",
        content_html=content_html,
        theme="success",
        cta_button={"text": "Sign In to Portal", "url": f"{portal_url}/auth/signin"},
    )

    body_text = f"""
    Welcome to {company_name} on Lassare!

    You've successfully joined {company_name} on the Lassare Customer Portal as a {role.capitalize()}.

    You can now sign in to the portal to:
    - Collaborate with your team on API integrations
    - Manage API keys and webhooks
    - Monitor usage and performance metrics
    - Access your assigned environments

    Sign in: {portal_url}/auth/signin

    We're excited to have you on board!

    ---
    Lassare Customer Portal
    {portal_url}
    """

    try:
        response = ses_client.send_email(
            Source=sender,
            Destination={"ToAddresses": [email]},
            Message={
                "Subject": {"Data": subject, "Charset": "UTF-8"},
                "Body": {
                    "Text": {"Data": body_text, "Charset": "UTF-8"},
                    "Html": {"Data": body_html, "Charset": "UTF-8"},
                },
            },
        )

        message_id = response["MessageId"]
        logger.info(
            f"Welcome email sent to {email}",
            extra={"email": email, "message_id": message_id, "company": company_name},
        )

        return message_id

    except ClientError as e:
        logger.error(f"Failed to send welcome email to {email}: {e}", exc_info=True)
        raise


def send_approver_verification_revoked_notification(
    email: str,
    display_name: str,
    company_name: str,
    revoked_by_email: str,
) -> str:
    """
    Send notification to an approver when their verification is revoked.

    Args:
        email: Approver email address
        display_name: Approver's display name
        company_name: Name of the company
        revoked_by_email: Email of admin who revoked the verification

    Returns:
        SES message ID

    Raises:
        ClientError: If SES send fails
    """
    sender = os.getenv("SES_SENDER_EMAIL", "Lassare <notifications@lassare.com>")

    subject = f"Your approver verification for {company_name} has been cancelled"

    content_html = f"""
        <p>Hi {display_name},</p>

        <p>Your pending approver verification for <strong>{company_name}</strong> has been cancelled by <strong>{revoked_by_email}</strong>.</p>

        <div style="background: #fff7e6; border: 1px solid #ffd591; padding: 20px; margin: 20px 0; border-radius: 6px;">
            <p style="margin: 0; font-weight: 600; color: #d46b08;">Verification Link No Longer Valid</p>
            <p style="margin: 10px 0 0 0; color: #595959;">
                If you received a verification email earlier, please disregard it. The link is no longer active.
            </p>
        </div>

        <p>If you need to be added as an approver, your administrator will send a new verification invitation.</p>

        <p style="margin-top: 30px; font-size: 13px; color: #8c8c8c;">
            If you have questions, please contact your administrator.
        </p>
    """

    body_html = _create_email_template(
        title="Verification Cancelled",
        content_html=content_html,
        theme="warning",
        footer_type="external",
    )

    body_text = f"""
    Hi {display_name},

    Your pending approver verification for {company_name} has been cancelled by {revoked_by_email}.

    VERIFICATION LINK NO LONGER VALID
    If you received a verification email earlier, please disregard it. The link is no longer active.

    If you need to be added as an approver, your administrator will send a new verification invitation.

    If you have questions, please contact your administrator.

    ---
    Lassare
    Human Approval for AI Agents
    https://lassare.com
    """

    try:
        response = ses_client.send_email(
            Source=sender,
            Destination={"ToAddresses": [email]},
            Message={
                "Subject": {"Data": subject, "Charset": "UTF-8"},
                "Body": {
                    "Text": {"Data": body_text, "Charset": "UTF-8"},
                    "Html": {"Data": body_html, "Charset": "UTF-8"},
                },
            },
        )

        message_id = response["MessageId"]
        logger.info(
            f"Approver verification revoked notification sent to {email}",
            extra={
                "email": email,
                "message_id": message_id,
                "company": company_name,
                "revoked_by": revoked_by_email,
            },
        )

        return message_id

    except ClientError as e:
        logger.error(f"Failed to send verification revoked notification to {email}: {e}", exc_info=True)
        raise


# Note: send_approver_removed_notification was removed.
# With company-level email verification, the email remains trusted even after
# approver removal. Future: May add policy-linked notifications instead.


def get_custom_email_config(company_id: str) -> dict[str, str] | None:
    """
    Get custom email sending configuration for a company.

    Looks up the company's default verified email domain and returns
    the from_email and from_name to use for sending.

    Args:
        company_id: Company ID

    Returns:
        Dict with 'from_email' and 'from_name' if custom domain configured,
        None otherwise (use default Lassare domain)
    """
    # Check cache first
    if company_id in _custom_domain_cache:
        return _custom_domain_cache[company_id]

    try:
        # Get Portal table name
        portal_table_name = os.environ.get(
            "PORTAL_TABLE_NAME",
            f"lassare-portal-{os.environ.get('ENVIRONMENT', 'dev')}",
        )

        dynamodb = boto3.resource("dynamodb")
        table = dynamodb.Table(portal_table_name)

        # Query all email domains for this company
        response = table.query(
            KeyConditionExpression=Key("PK").eq(f"COMPANY#{company_id}")
            & Key("SK").begins_with("EMAIL_DOMAIN#")
        )

        items = response.get("Items", [])

        # Find default verified domain
        for item in items:
            if item.get("isDefault") and item.get("status") == "verified":
                from_prefix = item.get("fromPrefix", "notifications")
                domain = item.get("domain")
                from_email = f"{from_prefix}@{domain}"
                from_name = "Lassare"  # Keep consistent branding

                config = {"from_email": from_email, "from_name": from_name}
                _custom_domain_cache[company_id] = config

                logger.info(
                    f"Using custom email domain for company {company_id}: {from_email}",
                    extra={"company_id": company_id, "from_email": from_email},
                )
                return config

        # No custom domain - cache None to avoid repeated lookups
        _custom_domain_cache[company_id] = None
        return None

    except Exception as e:
        logger.warning(
            f"Failed to fetch custom email config for company {company_id}: {e}",
            extra={"company_id": company_id, "error": str(e)},
        )
        # Cache None to avoid repeated failed lookups
        _custom_domain_cache[company_id] = None
        return None


def send_email(
    to_email: str,
    subject: str,
    html_body: str,
    text_body: str | None = None,
    company_id: str | None = None,
) -> str:
    """
    Send a generic email via AWS SES.

    This is a low-level function for sending emails with custom HTML content.
    For standard notification types, prefer the specific send_* functions.

    Args:
        to_email: Recipient email address
        subject: Email subject line
        html_body: HTML email body
        text_body: Optional plain text body (derived from HTML if not provided)
        company_id: Optional company ID to use custom sending domain

    Returns:
        SES message ID

    Raises:
        ClientError: If SES send fails
    """
    # Use custom domain if company has one configured
    sender = os.getenv("SES_SENDER_EMAIL", "Lassare <notifications@lassare.com>")
    if company_id:
        custom_config = get_custom_email_config(company_id)
        if custom_config:
            sender = custom_config["from_email"]

    # Generate plain text from HTML if not provided
    if text_body is None:
        # Simple HTML tag stripping for plain text fallback
        import re
        text_body = re.sub(r'<[^>]+>', '', html_body)
        text_body = re.sub(r'\s+', ' ', text_body).strip()

    try:
        response = ses_client.send_email(
            Source=sender,
            Destination={"ToAddresses": [to_email]},
            Message={
                "Subject": {"Data": subject, "Charset": "UTF-8"},
                "Body": {
                    "Text": {"Data": text_body, "Charset": "UTF-8"},
                    "Html": {"Data": html_body, "Charset": "UTF-8"},
                },
            },
        )

        message_id = response["MessageId"]
        logger.info(
            f"Email sent to {to_email}",
            extra={"email": to_email, "message_id": message_id, "subject": subject},
        )

        return message_id

    except ClientError as e:
        logger.error(f"Failed to send email to {to_email}: {e}", exc_info=True)
        raise


async def send_mfa_disabled_notification(email: str) -> str:
    """
    Send MFA disabled warning email via AWS SES.

    Security best practice: Notify users when MFA is disabled
    so they can take action if it wasn't them.

    Args:
        email: User email address

    Returns:
        SES message ID

    Raises:
        ClientError: If SES send fails
    """
    sender = os.getenv("SES_SENDER_EMAIL", "Lassare <notifications@lassare.com>")
    portal_url = os.getenv("PORTAL_URL", "https://portal-dev.lassare.com")

    subject = "Two-Factor Authentication disabled on your Lassare account"

    content_html = """
        <p>Two-Factor Authentication (MFA) has been <strong>disabled</strong> on your <strong>Lassare Customer Portal</strong> account.</p>

        <div style="background: #fff2f0; border: 1px solid #ffccc7; padding: 20px; margin: 20px 0; border-radius: 6px;">
            <p style="margin: 0; font-weight: 600; color: #cf1322;">Security Warning</p>
            <p style="margin: 10px 0 0 0; color: #595959;">
                Your account is now less secure. We strongly recommend re-enabling MFA to protect your account.
            </p>
        </div>

        <div style="background: #fff7e6; border: 1px solid #ffd591; padding: 20px; margin: 20px 0; border-radius: 6px;">
            <p style="margin: 0; font-weight: 600; color: #d46b08;">Wasn't you?</p>
            <p style="margin: 10px 0 0 0; color: #595959;">
                If you <strong>did not</strong> disable MFA, your account may be compromised. Please:
            </p>
            <ol style="margin: 10px 0 0 0; color: #595959; padding-left: 20px;">
                <li>Change your password immediately</li>
                <li>Re-enable MFA</li>
                <li>Contact support at <a href="mailto:support@lassare.com" style="color: #1890ff;">support@lassare.com</a></li>
            </ol>
        </div>
    """

    body_html = _create_email_template(
        title="MFA Disabled",
        content_html=content_html,
        theme="error",
        cta_button={"text": "Re-enable MFA", "url": f"{portal_url}/settings/security"},
    )

    body_text = f"""
    Two-Factor Authentication Disabled

    Two-Factor Authentication (MFA) has been disabled on your Lassare Customer Portal account.

    SECURITY WARNING
    Your account is now less secure. We strongly recommend re-enabling MFA to protect your account.

    WASN'T YOU?
    If you did not disable MFA, your account may be compromised. Please:
    1. Change your password immediately
    2. Re-enable MFA
    3. Contact support at support@lassare.com

    Re-enable MFA: {portal_url}/settings/security

    ---
    Lassare Customer Portal
    {portal_url}
    """

    try:
        response = ses_client.send_email(
            Source=sender,
            Destination={"ToAddresses": [email]},
            Message={
                "Subject": {"Data": subject, "Charset": "UTF-8"},
                "Body": {
                    "Text": {"Data": body_text, "Charset": "UTF-8"},
                    "Html": {"Data": body_html, "Charset": "UTF-8"},
                },
            },
        )

        message_id = response["MessageId"]
        logger.info(
            f"MFA disabled notification sent to {email}",
            extra={"email": email, "message_id": message_id},
        )

        return message_id

    except ClientError as e:
        logger.error(f"Failed to send MFA disabled notification to {email}: {e}", exc_info=True)
        raise


# Note: send_approver_scope_change_notification was removed.
# With company-wide email verification, scope change notifications
# are no longer needed. Environment badges are shown on actual approval
# requests in Feature 001 instead.
