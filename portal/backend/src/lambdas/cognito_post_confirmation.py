"""
Cognito Post-Confirmation Lambda Trigger

Lambda function that runs AFTER user confirms their email.

Workflow:
1. User clicks email verification link or enters code
2. Cognito confirms user email
3. This Lambda is triggered AFTER confirmation
4. Lambda updates User record: email_verified=true, cognito_user_id=sub
5. Lambda sends welcome email via SendGrid
6. Returns event to Cognito

Integration: Configured as PostConfirmation trigger in Cognito User Pool (Terraform)
"""

import json
import logging
import os
from datetime import UTC, datetime
from typing import Any

import boto3
from botocore.exceptions import ClientError

# Initialize logger
logger = logging.getLogger()
logger.setLevel(os.getenv("LOG_LEVEL", "INFO"))

# Initialize AWS services
dynamodb = boto3.resource("dynamodb")
# Terraform sets PORTAL_TABLE_NAME (portal/infrastructure/lambda.tf:169)
table_name = os.getenv("PORTAL_TABLE_NAME") or os.getenv("DYNAMODB_TABLE_NAME")
table = dynamodb.Table(table_name)

# SES client - uses SES_REGION (us-east-1 where SES is configured)
ses_client = boto3.client("ses", region_name=os.getenv("SES_REGION", "us-east-1"))
cognito_client = boto3.client("cognito-idp", region_name=os.getenv("AWS_REGION", "us-east-1"))
sns_client = boto3.client("sns")

# Legal compliance: Current terms/privacy versions
CURRENT_TERMS_VERSION = os.getenv("CURRENT_TERMS_VERSION", "2026-02")
CURRENT_PRIVACY_VERSION = os.getenv("CURRENT_PRIVACY_VERSION", "2026-02")


def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """
    Cognito Post-Confirmation trigger handler.

    Event Structure:
    {
        "userName": "cognito-user-sub",
        "request": {
            "userAttributes": {
                "sub": "cognito-user-sub",
                "email": "user@example.com",
                "email_verified": "true"
            }
        }
    }

    Returns:
        Unmodified event (required by Cognito)
    """
    try:
        logger.info("Post-confirmation trigger invoked", extra={"event": json.dumps(event)})

        # Check trigger source - only process signup confirmations
        # PostConfirmation_ConfirmSignUp: User verified email after signup (send welcome email)
        # PostConfirmation_ConfirmForgotPassword: User reset password (DON'T send welcome email)
        trigger_source = event.get("triggerSource", "")
        is_signup_confirmation = trigger_source == "PostConfirmation_ConfirmSignUp"

        if not is_signup_confirmation:
            logger.info(f"Skipping post-confirmation for trigger: {trigger_source}")
            return event

        # Extract user attributes
        user_attributes = event["request"]["userAttributes"]
        cognito_sub = user_attributes["sub"]
        email = user_attributes["email"]

        # Validate required fields
        if not email:
            logger.error("Missing email attribute")
            # Don't raise - allow confirmation to complete
            return event

        # Query DynamoDB for user data by email (NOT by custom attributes)
        # The pre-signup Lambda created the DynamoDB record with email
        user_data = get_user_data_by_email(email)

        if not user_data:
            logger.error(f"User not found in DynamoDB: {email}")
            # Don't raise - allow confirmation to complete
            return event

        # Extract company_id and user_id from DynamoDB
        company_id = user_data.get("company_id")
        user_id = user_data.get("user_id")

        if not company_id or not user_id:
            logger.error(f"Missing company_id or user_id in DynamoDB record for {email}")
            return event

        # Update Cognito user attributes with company_id and user_id
        # This makes them available without querying DynamoDB on every token generation
        try:
            user_pool_id = event.get("userPoolId")
            if user_pool_id:
                cognito_client.admin_update_user_attributes(
                    UserPoolId=user_pool_id,
                    Username=cognito_sub,
                    UserAttributes=[
                        {"Name": "custom:company_id", "Value": company_id},
                        {"Name": "custom:user_id", "Value": user_id},
                    ]
                )
                logger.info(
                    "Updated Cognito user attributes",
                    extra={"company_id": company_id, "user_id": user_id, "cognito_sub": cognito_sub},
                )
        except ClientError as e:
            # Log but don't fail - attributes will be added via pre-token Lambda
            logger.warning(f"Failed to update Cognito attributes: {e}")

        # Update User record with Cognito sub, email verified status, GSI1 keys, and terms acceptance
        try:
            now = datetime.now(UTC).isoformat()
            table.update_item(
                Key={
                    "PK": f"COMPANY#{company_id}",
                    "SK": f"USER#{user_id}"
                },
                UpdateExpression=(
                    "SET updated_at = :timestamp, last_login_at = :timestamp, "
                    "email_verified = :verified, cognito_user_id = :cognito_sub, "
                    "cognitoUserId = :cognito_sub, GSI1PK = :gsi1pk, GSI1SK = :gsi1sk, "
                    "termsVersion = :terms_version, termsAcceptedAt = :terms_accepted, "
                    "privacyVersion = :privacy_version, privacyAcceptedAt = :privacy_accepted"
                ),
                ExpressionAttributeValues={
                    ":timestamp": now,
                    ":verified": True,
                    ":cognito_sub": cognito_sub,
                    ":gsi1pk": f"USER#{cognito_sub}",
                    ":gsi1sk": "METADATA",
                    ":terms_version": CURRENT_TERMS_VERSION,
                    ":terms_accepted": now,
                    ":privacy_version": CURRENT_PRIVACY_VERSION,
                    ":privacy_accepted": now,
                },
                ConditionExpression="attribute_exists(PK)",
            )

            logger.info(
                "Updated User record with cognito_user_id and email_verified",
                extra={"company_id": company_id, "user_id": user_id, "cognito_sub": cognito_sub},
            )

        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                logger.error(f"User not found: {user_id}")
            else:
                logger.error(f"DynamoDB update failed: {e}", exc_info=True)
            # Don't raise - allow confirmation to complete
            return event

        # Send welcome email via SES
        try:
            send_welcome_email(email, company_id)
        except Exception as e:
            # Log but don't fail - email is non-critical
            logger.warning(f"Failed to send welcome email to {email}: {e}")

        # Notify admin of new signup via SNS
        try:
            topic_arn = os.getenv("ADMIN_SNS_TOPIC_ARN")
            if topic_arn:
                # company_name is on the Company record, not the User record
                company_name = "Unknown"
                try:
                    company_resp = table.get_item(Key={"PK": f"COMPANY#{company_id}", "SK": "METADATA"})
                    company_name = company_resp.get("Item", {}).get("company_name", "Unknown")
                except Exception:
                    pass
                environment = os.getenv("ENVIRONMENT", "dev")
                sns_client.publish(
                    TopicArn=topic_arn,
                    Subject=f"[{environment}] New Signup: {company_name}",
                    Message=(
                        f"New signup on {environment}\n\n"
                        f"Company: {company_name}\n"
                        f"Email: {email}\n"
                        f"Company ID: {company_id}\n"
                    ),
                )
                logger.info(f"Admin notification sent for signup: {company_id}")
        except Exception as e:
            logger.warning(f"Failed to send admin signup notification: {e}")

        logger.info(
            "Post-confirmation completed successfully",
            extra={"company_id": company_id, "user_id": user_id, "email": email},
        )

        return event

    except Exception as e:
        logger.error(f"Post-confirmation trigger failed: {e}", exc_info=True)
        # Don't raise - allow confirmation to complete
        return event


def get_user_data_by_email(email: str) -> dict[str, Any] | None:
    """
    Query DynamoDB for user data by email.

    Since email is not indexed, we need to scan the table.
    This is acceptable because:
    1. Post-confirmation happens once per user (on email verification)
    2. Scan with filter is fast for small tables
    3. Alternative would be to add GSI on email

    Args:
        email: User email address

    Returns:
        User data dict or None if not found
    """
    try:
        from boto3.dynamodb.conditions import Attr

        # Scan table for user with matching email
        response = table.scan(
            FilterExpression=Attr('email').eq(email) & Attr('entity_type').eq('user'),
        )

        items = response.get("Items", [])
        if not items:
            logger.warning(f"User not found for email: {email}")
            return None

        if len(items) > 1:
            logger.warning(f"Multiple users found for email {email}, using first")

        return items[0]

    except ClientError as e:
        logger.error(f"Failed to get user data for {email}: {e}", exc_info=True)
        return None


def send_welcome_email(email: str, company_id: str) -> None:
    """
    Send welcome email to newly confirmed user via AWS SES.

    Updated to use standardized Lassare branding.
    WELCOME_EMAIL_MODE env var controls which variant to send:
    - "ask": Simplified for Ask-only users
    - "portal": Full product features (default)

    Args:
        email: User email address
        company_id: Company ID
    """
    sender = os.getenv("SES_SENDER_EMAIL", "Lassare <notifications@lassare.com>")
    portal_url = os.getenv("PORTAL_URL", "https://portal-dev.lassare.com")
    cdn_base = os.getenv("CDN_BASE_URL", "https://assets-dev.lassare.com")
    wordmark_url = f"{cdn_base}/logos/lassare-wordmark-white-nopadding-1200w.png"

    # Check welcome email mode
    welcome_mode = os.getenv("WELCOME_EMAIL_MODE", "portal")

    subject = "Welcome to Lassare!"

    # Choose content based on mode
    if welcome_mode == "ask":
        # Simplified welcome for Ask-only mode
        content_html = """
            <p>Your email has been verified successfully.</p>

            <p>You can now sign in to set up the <strong>MCP server</strong> for your AI coding agent:</p>

            <div class="info-box">
                <ul style="margin: 0; padding-left: 20px;">
                    <li>Generate your API key</li>
                    <li>Connect your AI agent (Claude, Cursor, etc.)</li>
                    <li>Let your agent ask you questions when it needs guidance</li>
                </ul>
            </div>

            <p>We're excited to have you on board!</p>
        """
    else:
        # Full product welcome
        content_html = """
            <p>Your email has been verified successfully.</p>

            <p>You can now sign in to the Customer Portal to:</p>

            <div class="info-box">
                <ul style="margin: 0; padding-left: 20px;">
                    <li>Generate API keys for your environments</li>
                    <li>Configure the MCP server for your AI coding agent</li>
                    <li>View and manage API requests</li>
                    <li>Track usage and performance metrics</li>
                    <li>Manage team members and permissions</li>
                </ul>
            </div>

            <p>We're excited to have you on board!</p>
        """

    body_html = f"""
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
                background: linear-gradient(90deg, #222222 0%, #111111 100%);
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
                background-color: #1890ff;
                color: white !important;
                padding: 14px 32px;
                text-decoration: none;
                border-radius: 6px;
                font-weight: 600;
                font-size: 16px;
            }}
            .button:hover {{
                background-color: #096dd9;
            }}
            .info-box {{
                background: #f0f5ff;
                border-left: 4px solid #1890ff;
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
                color: #1890ff;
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
                <img src="{wordmark_url}" alt="Lassare" class="logo" />
                <h1>Welcome to Lassare!</h1>
            </div>
            <div class="content">
                {content_html}
                <center style="margin: 30px 0;">
                    <a href="{portal_url}/auth/signin" class="button">
                        Sign In to Portal
                    </a>
                </center>
            </div>
            <div class="footer">
                <p style="margin: 0 0 15px 0; font-weight: 500;">Lassare Customer Portal</p>
                <p style="margin: 0;">
                    <a href="{portal_url}">Visit Portal</a> •
                    <a href="https://docs.lassare.com">Documentation</a> •
                    <a href="mailto:support@lassare.com">Support</a>
                </p>
                <p style="margin: 15px 0 0 0; font-size: 11px; color: #bfbfbf;">
                    This is an automated message. Please do not reply directly to this email.
                </p>
            </div>
        </div>
    </body>
    </html>
    """

    body_text = f"""
    Welcome to Lassare!

    Your email has been verified successfully.

    You can now sign in to the Customer Portal to:
    - Generate API keys for your environments
    - View and manage API requests
    - Track usage and performance metrics
    - Manage team members and permissions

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

        logger.info(f"Welcome email sent to {email}", extra={"email": email, "message_id": response["MessageId"]})

    except ClientError as e:
        logger.error(f"Failed to send welcome email via SES: {e}", exc_info=True)
        raise


# For local testing
if __name__ == "__main__":
    # Mock event for testing
    test_event = {
        "version": "1",
        "triggerSource": "PostConfirmation_ConfirmSignUp",
        "region": "us-east-1",
        "userPoolId": "us-east-1_XXXXXXXXX",
        "userName": "test-cognito-sub",
        "request": {
            "userAttributes": {
                "sub": "test-cognito-sub",
                "email": "test@example.com",
                "email_verified": "true",
            }
        },
        "response": {},
    }

    # Set env vars for testing
    os.environ["DYNAMODB_TABLE_NAME"] = "lassare-portal-dev"
    os.environ["LOG_LEVEL"] = "DEBUG"
    os.environ["SES_SENDER_EMAIL"] = "Lassare <notifications@lassare.com>"
    os.environ["PORTAL_URL"] = "https://app-dev.lassare.com"

    result = handler(test_event, None)
    print(json.dumps(result, indent=2))
