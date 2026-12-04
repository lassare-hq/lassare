"""
Terms Change Notification Lambda (Phase 59 refactor)

Sends email notifications to users 30 days before Terms of Service,
Privacy Policy, or Data Processing Agreement changes take effect.

Workflow:
1. CloudWatch Events triggers this Lambda daily
2. Lambda checks if any policy changes are 30 days away
3. For Terms/Privacy: Queries all active users
4. For DPA: Queries only admin users (company representatives)
5. Sends notification emails via SES

Refactored to use shared _create_email_template

Environment Variables:
- PORTAL_TABLE_NAME: DynamoDB table name
- ENVIRONMENT: Environment name (dev, staging, prod) - used to derive website URL
- TERMS_EFFECTIVE_DATE: ISO 8601 date when new terms take effect (optional)
- PRIVACY_EFFECTIVE_DATE: ISO 8601 date when new privacy policy takes effect (optional)
- DPA_EFFECTIVE_DATE: ISO 8601 date when new DPA takes effect (optional)
- UPCOMING_TERMS_VERSION: Version string for upcoming terms (optional)
- UPCOMING_PRIVACY_VERSION: Version string for upcoming privacy policy (optional)
- UPCOMING_DPA_VERSION: Version string for upcoming DPA (optional)
- SES_SENDER_EMAIL: Sender email address
- SES_REGION: AWS region for SES
"""

import json
import logging
import os
from datetime import UTC, datetime, timedelta
from typing import Any

import boto3
from botocore.exceptions import ClientError

from portal.backend.src.services.email_service import _create_email_template

# Initialize logger
logger = logging.getLogger()
logger.setLevel(os.getenv("LOG_LEVEL", "INFO"))

# Initialize AWS services
dynamodb = boto3.resource("dynamodb")
table_name = os.getenv("PORTAL_TABLE_NAME") or os.getenv("DYNAMODB_TABLE_NAME")
table = dynamodb.Table(table_name)

ses_client = boto3.client("ses", region_name=os.getenv("SES_REGION", "us-east-1"))

# Configuration
NOTIFICATION_DAYS_BEFORE = 30
SES_SENDER_EMAIL = os.getenv("SES_SENDER_EMAIL", "Lassare <notifications@lassare.com>")
PORTAL_URL = os.getenv("PORTAL_URL", "https://portal.lassare.com")

# Derive website URL from environment (same pattern as portal config)
ENVIRONMENT = os.getenv("ENVIRONMENT", "dev")
if ENVIRONMENT == "prod":
    WEBSITE_BASE_URL = "https://lassare.com"
elif ENVIRONMENT == "staging":
    WEBSITE_BASE_URL = "https://www-staging.lassare.com"
else:
    WEBSITE_BASE_URL = "https://www-dev.lassare.com"


def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """
    Terms change notification handler.

    Triggered daily by CloudWatch Events.
    Checks for upcoming policy changes and notifies affected users.

    Returns:
        Summary of notifications sent
    """
    try:
        logger.info("Terms change notification Lambda invoked")

        # Check for upcoming terms changes
        terms_effective_date = os.getenv("TERMS_EFFECTIVE_DATE")
        privacy_effective_date = os.getenv("PRIVACY_EFFECTIVE_DATE")
        dpa_effective_date = os.getenv("DPA_EFFECTIVE_DATE")
        upcoming_terms_version = os.getenv("UPCOMING_TERMS_VERSION")
        upcoming_privacy_version = os.getenv("UPCOMING_PRIVACY_VERSION")
        upcoming_dpa_version = os.getenv("UPCOMING_DPA_VERSION")

        notifications_sent = 0
        errors = 0

        # Check if terms change is 30 days away
        if terms_effective_date and upcoming_terms_version:
            if is_notification_due(terms_effective_date):
                logger.info(f"Terms change due in ~30 days: v{upcoming_terms_version} on {terms_effective_date}")
                sent, errs = notify_users_about_change(
                    change_type="Terms of Service",
                    new_version=upcoming_terms_version,
                    effective_date=terms_effective_date,
                )
                notifications_sent += sent
                errors += errs

        # Check if privacy policy change is 30 days away
        if privacy_effective_date and upcoming_privacy_version:
            if is_notification_due(privacy_effective_date):
                logger.info(f"Privacy change due in ~30 days: v{upcoming_privacy_version} on {privacy_effective_date}")
                sent, errs = notify_users_about_change(
                    change_type="Privacy Policy",
                    new_version=upcoming_privacy_version,
                    effective_date=privacy_effective_date,
                )
                notifications_sent += sent
                errors += errs

        # Check if DPA change is 30 days away (notify admins only)
        if dpa_effective_date and upcoming_dpa_version:
            if is_notification_due(dpa_effective_date):
                logger.info(f"DPA change due in ~30 days: v{upcoming_dpa_version} on {dpa_effective_date}")
                sent, errs = notify_admins_about_dpa_change(
                    new_version=upcoming_dpa_version,
                    effective_date=dpa_effective_date,
                )
                notifications_sent += sent
                errors += errs

        result = {
            "success": True,
            "notifications_sent": notifications_sent,
            "errors": errors,
            "message": f"Sent {notifications_sent} notifications with {errors} errors",
        }

        logger.info("Terms change notification completed", extra=result)
        return result

    except Exception as e:
        logger.error(f"Terms change notification failed: {e}", exc_info=True)
        return {
            "success": False,
            "error": str(e),
        }


def is_notification_due(effective_date_str: str) -> bool:
    """
    Check if a policy change notification is due (30 days before effective date).

    We send notifications if the effective date is between 29-31 days away
    to account for daily scheduling variance.

    Args:
        effective_date_str: ISO 8601 date string (e.g., "2026-02-15")

    Returns:
        True if notification should be sent today
    """
    try:
        effective_date = datetime.fromisoformat(effective_date_str.replace("Z", "+00:00"))
        if effective_date.tzinfo is None:
            effective_date = effective_date.replace(tzinfo=UTC)

        now = datetime.now(UTC)
        days_until = (effective_date - now).days

        # Send notification if 29-31 days away (to handle scheduling variance)
        return 29 <= days_until <= 31

    except (ValueError, TypeError) as e:
        logger.warning(f"Invalid effective date format: {effective_date_str}: {e}")
        return False


def notify_users_about_change(
    change_type: str,
    new_version: str,
    effective_date: str,
) -> tuple[int, int]:
    """
    Notify all users about an upcoming policy change.

    Args:
        change_type: "Terms of Service" or "Privacy Policy"
        new_version: Version string for the new policy
        effective_date: ISO 8601 date when change takes effect

    Returns:
        Tuple of (notifications_sent, errors)
    """
    notifications_sent = 0
    errors = 0

    try:
        # Scan for all active users
        # Note: In production with many users, consider using pagination
        # or a more efficient query pattern (e.g., GSI on company)
        response = table.scan(
            FilterExpression="entity_type = :user_type AND active = :active",
            ExpressionAttributeValues={
                ":user_type": "user",
                ":active": True,
            },
            ProjectionExpression="email, fullName, company_id, user_id",
        )

        users = response.get("Items", [])

        # Handle pagination
        while "LastEvaluatedKey" in response:
            response = table.scan(
                FilterExpression="entity_type = :user_type AND active = :active",
                ExpressionAttributeValues={
                    ":user_type": "user",
                    ":active": True,
                },
                ProjectionExpression="email, fullName, company_id, user_id",
                ExclusiveStartKey=response["LastEvaluatedKey"],
            )
            users.extend(response.get("Items", []))

        logger.info(f"Found {len(users)} active users to notify about {change_type} change")

        for user in users:
            try:
                send_policy_change_email(
                    email=user["email"],
                    full_name=user.get("fullName"),
                    change_type=change_type,
                    new_version=new_version,
                    effective_date=effective_date,
                )
                notifications_sent += 1
            except Exception as e:
                logger.error(f"Failed to send notification to {user.get('email')}: {e}")
                errors += 1

        return notifications_sent, errors

    except ClientError as e:
        logger.error(f"Failed to query users: {e}", exc_info=True)
        return 0, 1


def notify_admins_about_dpa_change(
    new_version: str,
    effective_date: str,
) -> tuple[int, int]:
    """
    Notify admin users about an upcoming DPA change.

    DPA is a contract between Lassare (Processor) and customers (Controllers),
    so only company admins need to be notified - not all users.

    Args:
        new_version: Version string for the new DPA
        effective_date: ISO 8601 date when change takes effect

    Returns:
        Tuple of (notifications_sent, errors)
    """
    notifications_sent = 0
    errors = 0

    try:
        # Scan for admin users only (role = "admin")
        response = table.scan(
            FilterExpression="entity_type = :user_type AND active = :active AND #role = :admin_role",
            ExpressionAttributeNames={
                "#role": "role",  # role is a reserved word in DynamoDB
            },
            ExpressionAttributeValues={
                ":user_type": "user",
                ":active": True,
                ":admin_role": "admin",
            },
            ProjectionExpression="email, fullName, company_id, user_id",
        )

        admins = response.get("Items", [])

        # Handle pagination
        while "LastEvaluatedKey" in response:
            response = table.scan(
                FilterExpression="entity_type = :user_type AND active = :active AND #role = :admin_role",
                ExpressionAttributeNames={
                    "#role": "role",
                },
                ExpressionAttributeValues={
                    ":user_type": "user",
                    ":active": True,
                    ":admin_role": "admin",
                },
                ProjectionExpression="email, fullName, company_id, user_id",
                ExclusiveStartKey=response["LastEvaluatedKey"],
            )
            admins.extend(response.get("Items", []))

        logger.info(f"Found {len(admins)} admin users to notify about DPA change")

        for admin in admins:
            try:
                send_dpa_change_email(
                    email=admin["email"],
                    full_name=admin.get("fullName"),
                    new_version=new_version,
                    effective_date=effective_date,
                )
                notifications_sent += 1
            except Exception as e:
                logger.error(f"Failed to send DPA notification to {admin.get('email')}: {e}")
                errors += 1

        return notifications_sent, errors

    except ClientError as e:
        logger.error(f"Failed to query admin users: {e}", exc_info=True)
        return 0, 1


def send_dpa_change_email(
    email: str,
    full_name: str | None,
    new_version: str,
    effective_date: str,
) -> None:
    """
    Send DPA change notification email to an admin user.

    Uses shared _create_email_template for consistent branding.

    Args:
        email: Admin's email address
        full_name: Admin's full name (optional)
        new_version: Version string for the new DPA
        effective_date: ISO 8601 date when change takes effect
    """
    # Format effective date for display
    try:
        eff_date = datetime.fromisoformat(effective_date.replace("Z", "+00:00"))
        formatted_date = eff_date.strftime("%B %d, %Y")
    except ValueError:
        formatted_date = effective_date

    greeting = f"Hi {full_name}," if full_name else "Hi,"
    dpa_url = f"{WEBSITE_BASE_URL}/en/dpa"

    subject = "Important: Data Processing Agreement Update"

    # Build content HTML using shared template structure
    content_html = f"""
        <p>{greeting}</p>

        <p>As an administrator of your organization's Lassare account, we're writing to inform you
        that our <strong>Data Processing Agreement (DPA)</strong> will be updated.</p>

        <div class="info-box">
            <p style="margin: 0;"><strong>Effective Date:</strong> {formatted_date}</p>
            <p style="margin: 10px 0 0 0;"><strong>New Version:</strong> {new_version}</p>
        </div>

        <p>The DPA governs how Lassare processes personal data on behalf of your organization.
        Please review the updated agreement and share it with your legal/compliance team if needed.</p>

        <p>By continuing to use Lassare after {formatted_date}, your organization agrees to the updated DPA.</p>

        <p>If you have questions about the DPA or need a signed copy for your records,
        please contact us at <a href="mailto:hello@lassare.com" style="color: #1890ff;">hello@lassare.com</a>.</p>
    """

    # Use shared template
    body_html = _create_email_template(
        title="Data Processing Agreement Update",
        content_html=content_html,
        theme="primary",
        cta_button={"text": "Review DPA", "url": dpa_url},
        footer_type="portal",
    )

    body_text = f"""
{greeting}

As an administrator of your organization's Lassare account, we're writing to inform you
that our Data Processing Agreement (DPA) will be updated.

Effective Date: {formatted_date}
New Version: {new_version}

The DPA governs how Lassare processes personal data on behalf of your organization.
Please review the updated agreement:
{dpa_url}

By continuing to use Lassare after {formatted_date}, your organization agrees to the updated DPA.

If you have questions about the DPA or need a signed copy for your records,
please contact us at hello@lassare.com

---
Lassare Customer Portal
{PORTAL_URL}
"""

    try:
        response = ses_client.send_email(
            Source=SES_SENDER_EMAIL,
            Destination={"ToAddresses": [email]},
            Message={
                "Subject": {"Data": subject, "Charset": "UTF-8"},
                "Body": {
                    "Text": {"Data": body_text, "Charset": "UTF-8"},
                    "Html": {"Data": body_html, "Charset": "UTF-8"},
                },
            },
        )

        logger.debug(
            f"DPA change email sent to {email}",
            extra={"email": email, "message_id": response["MessageId"]},
        )

    except ClientError as e:
        logger.error(f"Failed to send DPA change email via SES: {e}", exc_info=True)
        raise


def send_policy_change_email(
    email: str,
    full_name: str | None,
    change_type: str,
    new_version: str,
    effective_date: str,
) -> None:
    """
    Send policy change notification email to a user.

    Uses shared _create_email_template for consistent branding.

    Args:
        email: User's email address
        full_name: User's full name (optional)
        change_type: "Terms of Service" or "Privacy Policy"
        new_version: Version string for the new policy
        effective_date: ISO 8601 date when change takes effect
    """
    # Format effective date for display
    try:
        eff_date = datetime.fromisoformat(effective_date.replace("Z", "+00:00"))
        formatted_date = eff_date.strftime("%B %d, %Y")
    except ValueError:
        formatted_date = effective_date

    greeting = f"Hi {full_name}," if full_name else "Hi,"
    policy_url = f"{WEBSITE_BASE_URL}/en/terms" if "Terms" in change_type else f"{WEBSITE_BASE_URL}/en/privacy"

    subject = f"Important: {change_type} Update - Action Required"

    # Build content HTML using shared template structure
    content_html = f"""
        <p>{greeting}</p>

        <p>We're writing to inform you that our <strong>{change_type}</strong> will be updated.</p>

        <div class="info-box" style="background: #fff7e6; border-left: 4px solid #fa8c16;">
            <p style="margin: 0;"><strong>Effective Date:</strong> {formatted_date}</p>
            <p style="margin: 10px 0 0 0;"><strong>New Version:</strong> {new_version}</p>
        </div>

        <p>Please take a moment to review the updated {change_type.lower()} before the effective date.</p>

        <p>By continuing to use Lassare after {formatted_date}, you agree to the updated {change_type.lower()}.</p>

        <p>If you have any questions or concerns, please contact us at
        <a href="mailto:hello@lassare.com" style="color: #1890ff;">hello@lassare.com</a>.</p>

        <p style="margin-top: 24px; font-size: 13px; color: #8c8c8c;">
            If you no longer wish to use Lassare, you can close your account before the effective date
            by contacting our support team.
        </p>
    """

    # Use shared template - warning theme for policy changes
    body_html = _create_email_template(
        title=f"{change_type} Update",
        content_html=content_html,
        theme="warning",
        cta_button={"text": f"Review {change_type}", "url": policy_url},
        footer_type="portal",
    )

    body_text = f"""
{greeting}

We're writing to inform you that our {change_type} will be updated.

Effective Date: {formatted_date}
New Version: {new_version}

Please review the updated {change_type.lower()} at:
{policy_url}

By continuing to use Lassare after {formatted_date}, you agree to the updated {change_type.lower()}.

If you have any questions, contact us at hello@lassare.com

If you no longer wish to use Lassare, you can close your account before the effective date
by contacting our support team.

---
Lassare Customer Portal
{PORTAL_URL}
"""

    try:
        response = ses_client.send_email(
            Source=SES_SENDER_EMAIL,
            Destination={"ToAddresses": [email]},
            Message={
                "Subject": {"Data": subject, "Charset": "UTF-8"},
                "Body": {
                    "Text": {"Data": body_text, "Charset": "UTF-8"},
                    "Html": {"Data": body_html, "Charset": "UTF-8"},
                },
            },
        )

        logger.debug(
            f"Policy change email sent to {email}",
            extra={"email": email, "message_id": response["MessageId"]},
        )

    except ClientError as e:
        logger.error(f"Failed to send policy change email via SES: {e}", exc_info=True)
        raise


# For local testing
if __name__ == "__main__":
    import os

    # Set env vars for testing
    os.environ["DYNAMODB_TABLE_NAME"] = "lassare-portal-dev"
    os.environ["LOG_LEVEL"] = "DEBUG"
    os.environ["SES_SENDER_EMAIL"] = "Lassare <notifications@lassare.com>"
    os.environ["PORTAL_URL"] = "https://portal-dev.lassare.com"

    # Simulate a terms change 30 days from now
    from datetime import timedelta

    future_date = (datetime.now(UTC) + timedelta(days=30)).strftime("%Y-%m-%d")
    os.environ["TERMS_EFFECTIVE_DATE"] = future_date
    os.environ["UPCOMING_TERMS_VERSION"] = "2026-02"

    result = handler({}, None)
    print(json.dumps(result, indent=2))
