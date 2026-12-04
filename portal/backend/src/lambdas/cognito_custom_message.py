"""
Cognito CustomMessage Lambda Trigger

Lambda function that customizes Cognito email templates.

Handles:
- ForgotPassword: Branded password reset email with verification code
- AdminCreateUser: Branded temporary password email (if used)
- ResendCode: Branded verification code resend

Integration: Configured as CustomMessage trigger in Cognito User Pool (Terraform)

Note: Templates use full HTML document structure with background-color on <body>
to ensure consistent rendering across email clients (matching SES email templates).
"""

import json
import logging
import os
from typing import Any

# Initialize logger
logger = logging.getLogger()
logger.setLevel(os.getenv("LOG_LEVEL", "INFO"))


def _wrap_email_html(content: str) -> str:
    """
    Wrap email content in proper HTML document structure.

    This ensures the background color fills the entire email viewport,
    matching the SES email template rendering.

    Args:
        content: The email body HTML content

    Returns:
        Full HTML document with proper structure and body styling
    """
    return f"""<!DOCTYPE html>
<html>
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
</head>
<body style="margin: 0; padding: 0; background-color: #f5f5f5; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif;">
{content}
</body>
</html>"""


def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """
    Cognito CustomMessage trigger handler.

    Event Structure:
    {
        "triggerSource": "CustomMessage_ForgotPassword" | "CustomMessage_AdminCreateUser" | "CustomMessage_ResendCode",
        "request": {
            "userAttributes": {
                "email": "user@example.com",
                ...
            },
            "codeParameter": "{####}",  # Verification code placeholder
            "usernameParameter": "username"
        },
        "response": {
            "emailSubject": "",  # Set by Lambda
            "emailMessage": ""   # Set by Lambda
        }
    }

    Returns:
        Modified event with response.emailSubject and response.emailMessage
    """
    try:
        logger.info("CustomMessage trigger invoked", extra={"event": json.dumps(event)})

        trigger_source = event["triggerSource"]
        user_attributes = event["request"]["userAttributes"]
        email = user_attributes.get("email", "")
        code_parameter = event["request"].get("codeParameter", "{####}")

        # CDN assets
        cdn_base = os.getenv("CDN_BASE_URL", "https://assets-dev.lassare.com")
        wordmark_url = f"{cdn_base}/logos/lassare-wordmark-white-nopadding-1200w.png"
        portal_url = os.getenv("PORTAL_URL", "https://portal-dev.lassare.com")

        # Route to appropriate template based on trigger
        if trigger_source == "CustomMessage_SignUp":
            # Initial signup verification email
            event["response"]["emailSubject"] = "Verify your Lassare account"
            event["response"]["emailMessage"] = create_signup_verification_email(
                wordmark_url, portal_url, code_parameter
            )
        elif trigger_source == "CustomMessage_ForgotPassword":
            event["response"]["emailSubject"] = "Reset your Lassare password"
            event["response"]["emailMessage"] = create_forgot_password_email(
                wordmark_url, portal_url, code_parameter
            )
        elif trigger_source == "CustomMessage_AdminCreateUser":
            event["response"]["emailSubject"] = "Your Lassare account has been created"
            event["response"]["emailMessage"] = create_admin_invite_email(
                wordmark_url, portal_url, email, code_parameter
            )
        elif trigger_source == "CustomMessage_ResendCode":
            event["response"]["emailSubject"] = "Your Lassare verification code"
            event["response"]["emailMessage"] = create_resend_code_email(
                wordmark_url, portal_url, code_parameter
            )
        else:
            logger.warning(f"Unhandled trigger source: {trigger_source}")
            # Return event unmodified - Cognito will use default template
            return event

        logger.info(
            "CustomMessage template created",
            extra={"trigger": trigger_source, "email": email},
        )

        return event

    except Exception as e:
        logger.error(f"CustomMessage trigger failed: {e}", exc_info=True)
        # Return unmodified event - Cognito will use default template
        return event


def create_signup_verification_email(wordmark_url: str, portal_url: str, code: str) -> str:
    """
    Create branded signup verification email.

    Args:
        wordmark_url: CDN URL for Lassare wordmark
        portal_url: Portal base URL
        code: Verification code placeholder {####}

    Returns:
        Full HTML email document with inline styles
    """
    content = f"""
<div style="max-width: 600px; margin: 0 auto; padding: 20px 20px 40px 20px;">
  <div style="background: linear-gradient(90deg, #D64025 0%, #B8351E 100%); color: white; padding: 40px 30px; text-align: center; border-radius: 8px 8px 0 0;">
    <img src="{wordmark_url}" alt="Lassare" style="max-width: 200px; height: auto; margin-bottom: 20px; display: block; margin-left: auto; margin-right: auto;" />
    <h1 style="margin: 0; font-size: 28px; font-weight: 500; color: white;">Verify Your Email</h1>
  </div>
  <div style="background: #ffffff; padding: 40px 30px; border: 1px solid #e8e8e8; border-top: none; border-bottom: none;">
    <p style="font-size: 16px; color: #262626; margin: 0 0 20px 0; line-height: 1.6;">Thanks for signing up for Lassare! Please use the verification code below to complete your registration:</p>
    <div style="background: #f0f5ff; border: 2px solid #1890ff; padding: 30px 20px; margin: 30px 0; text-align: center; border-radius: 6px;">
      <p style="margin: 0 0 10px 0; font-size: 14px; color: #595959;">Your verification code:</p>
      <p style="margin: 0; font-size: 36px; font-weight: 700; color: #1890ff; letter-spacing: 6px; font-family: 'Courier New', Courier, monospace;">{code}</p>
    </div>
    <p style="font-size: 14px; color: #595959; margin: 20px 0 0 0; line-height: 1.6;">This code will expire in <strong>24 hours</strong>.</p>
    <p style="font-size: 13px; color: #8c8c8c; margin: 30px 0 0 0; line-height: 1.6;">If you didn't create a Lassare account, you can safely ignore this email.</p>
  </div>
  <div style="background: #fafafa; text-align: center; padding: 30px; border: 1px solid #e8e8e8; border-top: none; border-radius: 0 0 8px 8px; color: #8c8c8c; font-size: 12px;">
    <p style="margin: 0 0 15px 0; font-weight: 500;">Lassare Customer Portal</p>
    <p style="margin: 0;">
      <a href="{portal_url}" style="color: #1890ff; text-decoration: none;">Visit Portal</a> •
      <a href="https://docs.lassare.com" style="color: #1890ff; text-decoration: none;">Documentation</a> •
      <a href="mailto:support@lassare.com" style="color: #1890ff; text-decoration: none;">Support</a>
    </p>
    <p style="margin: 15px 0 0 0; font-size: 11px; color: #bfbfbf;">This is an automated message. Please do not reply directly to this email.</p>
  </div>
</div>
"""
    return _wrap_email_html(content)


def create_forgot_password_email(wordmark_url: str, portal_url: str, code: str) -> str:
    """
    Create branded password reset email.

    Args:
        wordmark_url: CDN URL for Lassare wordmark
        portal_url: Portal base URL
        code: Password reset code placeholder {####}

    Returns:
        Full HTML email document with inline styles
    """
    content = f"""
<div style="max-width: 600px; margin: 0 auto; padding: 20px 20px 40px 20px;">
  <div style="background: linear-gradient(90deg, #D64025 0%, #B8351E 100%); color: white; padding: 40px 30px; text-align: center; border-radius: 8px 8px 0 0;">
    <img src="{wordmark_url}" alt="Lassare" style="max-width: 200px; height: auto; margin-bottom: 20px; display: block; margin-left: auto; margin-right: auto;" />
    <h1 style="margin: 0; font-size: 28px; font-weight: 500; color: white;">Reset Your Password</h1>
  </div>
  <div style="background: #ffffff; padding: 40px 30px; border: 1px solid #e8e8e8; border-top: none; border-bottom: none;">
    <p style="font-size: 16px; color: #262626; margin: 0 0 20px 0; line-height: 1.6;">You requested to reset your password for your Lassare account. Please use the verification code below to complete the password reset:</p>
    <div style="background: #f0f5ff; border: 2px solid #1890ff; padding: 30px 20px; margin: 30px 0; text-align: center; border-radius: 6px;">
      <p style="margin: 0 0 10px 0; font-size: 14px; color: #595959;">Your password reset code:</p>
      <p style="margin: 0; font-size: 36px; font-weight: 700; color: #1890ff; letter-spacing: 6px; font-family: 'Courier New', Courier, monospace;">{code}</p>
    </div>
    <p style="font-size: 14px; color: #595959; margin: 20px 0 0 0; line-height: 1.6;">This code will expire in <strong>1 hour</strong>.</p>
    <div style="background: #fff7e6; border-left: 4px solid #fa8c16; padding: 20px; margin: 30px 0 0 0; border-radius: 4px;">
      <p style="margin: 0 0 10px 0; font-size: 14px; color: #d46b08; font-weight: 600;">Security Notice</p>
      <p style="margin: 0; font-size: 13px; color: #8c6e3d; line-height: 1.6;">If you didn't request a password reset, please ignore this email or contact support if you're concerned about your account security.</p>
    </div>
  </div>
  <div style="background: #fafafa; text-align: center; padding: 30px; border: 1px solid #e8e8e8; border-top: none; border-radius: 0 0 8px 8px; color: #8c8c8c; font-size: 12px;">
    <p style="margin: 0 0 15px 0; font-weight: 500;">Lassare Customer Portal</p>
    <p style="margin: 0;">
      <a href="{portal_url}" style="color: #1890ff; text-decoration: none;">Visit Portal</a> •
      <a href="https://docs.lassare.com" style="color: #1890ff; text-decoration: none;">Documentation</a> •
      <a href="mailto:support@lassare.com" style="color: #1890ff; text-decoration: none;">Support</a>
    </p>
    <p style="margin: 15px 0 0 0; font-size: 11px; color: #bfbfbf;">This is an automated message. Please do not reply directly to this email.</p>
  </div>
</div>
"""
    return _wrap_email_html(content)


def create_admin_invite_email(wordmark_url: str, portal_url: str, email: str, temp_password: str) -> str:
    """
    Create branded admin-created user invitation email.

    Args:
        wordmark_url: CDN URL for Lassare wordmark
        portal_url: Portal base URL
        email: User email address
        temp_password: Temporary password placeholder

    Returns:
        Full HTML email document with inline styles
    """
    content = f"""
<div style="max-width: 600px; margin: 0 auto; padding: 20px 20px 40px 20px;">
  <div style="background: linear-gradient(90deg, #D64025 0%, #B8351E 100%); color: white; padding: 40px 30px; text-align: center; border-radius: 8px 8px 0 0;">
    <img src="{wordmark_url}" alt="Lassare" style="max-width: 200px; height: auto; margin-bottom: 20px; display: block; margin-left: auto; margin-right: auto;" />
    <h1 style="margin: 0; font-size: 28px; font-weight: 500; color: white;">Welcome to Lassare!</h1>
  </div>
  <div style="background: #ffffff; padding: 40px 30px; border: 1px solid #e8e8e8; border-top: none; border-bottom: none;">
    <p style="font-size: 16px; color: #262626; margin: 0 0 20px 0; line-height: 1.6;">An administrator has created an account for you on the Lassare Customer Portal. Here are your credentials:</p>
    <div style="background: #f0f5ff; border: 2px solid #1890ff; padding: 20px; margin: 20px 0; border-radius: 6px;">
      <p style="margin: 0 0 12px 0; font-size: 14px; color: #595959;"><strong>Username:</strong> {email}</p>
      <p style="margin: 0; font-size: 14px; color: #595959;"><strong>Temporary Password:</strong> <code style="background: #fff; padding: 2px 6px; border: 1px solid #d9d9d9; border-radius: 3px; font-family: 'Courier New', Courier, monospace;">{temp_password}</code></p>
    </div>
    <div style="background: #fff7e6; border-left: 4px solid #fa8c16; padding: 16px; margin: 20px 0; border-radius: 4px;">
      <p style="margin: 0; font-size: 13px; color: #8c6e3d; line-height: 1.6;"><strong>Important:</strong> You will be required to change this password on your first login.</p>
    </div>
    <center style="margin: 30px 0;">
      <a href="{portal_url}/auth/signin" style="display: inline-block; background-color: #1890ff; color: white; padding: 14px 32px; text-decoration: none; border-radius: 6px; font-weight: 600; font-size: 16px;">Sign In to Portal</a>
    </center>
  </div>
  <div style="background: #fafafa; text-align: center; padding: 30px; border: 1px solid #e8e8e8; border-top: none; border-radius: 0 0 8px 8px;">
    <p style="margin: 0 0 15px 0; font-weight: 500; color: #8c8c8c; font-size: 12px;">Lassare Customer Portal</p>
    <p style="margin: 0; font-size: 12px; color: #8c8c8c;">
      <a href="{portal_url}" style="color: #1890ff; text-decoration: none;">Visit Portal</a> •
      <a href="https://docs.lassare.com" style="color: #1890ff; text-decoration: none;">Documentation</a> •
      <a href="mailto:support@lassare.com" style="color: #1890ff; text-decoration: none;">Support</a>
    </p>
  </div>
</div>
"""
    return _wrap_email_html(content)


def create_resend_code_email(wordmark_url: str, portal_url: str, code: str) -> str:
    """
    Create branded verification code resend email.

    Args:
        wordmark_url: CDN URL for Lassare wordmark
        portal_url: Portal base URL
        code: Verification code placeholder {####}

    Returns:
        Full HTML email document with inline styles
    """
    content = f"""
<div style="max-width: 600px; margin: 0 auto; padding: 20px 20px 40px 20px;">
  <div style="background: linear-gradient(90deg, #D64025 0%, #B8351E 100%); color: white; padding: 40px 30px; text-align: center; border-radius: 8px 8px 0 0;">
    <img src="{wordmark_url}" alt="Lassare" style="max-width: 200px; height: auto; margin-bottom: 20px; display: block; margin-left: auto; margin-right: auto;" />
    <h1 style="margin: 0; font-size: 28px; font-weight: 500; color: white;">Verification Code</h1>
  </div>
  <div style="background: #ffffff; padding: 40px 30px; border: 1px solid #e8e8e8; border-top: none; border-bottom: none;">
    <p style="font-size: 16px; color: #262626; margin: 0 0 20px 0; line-height: 1.6;">You requested a new verification code for your Lassare account. Please use the code below:</p>
    <div style="background: #f0f5ff; border: 2px solid #1890ff; padding: 30px 20px; margin: 30px 0; text-align: center; border-radius: 6px;">
      <p style="margin: 0 0 10px 0; font-size: 14px; color: #595959;">Your verification code:</p>
      <p style="margin: 0; font-size: 36px; font-weight: 700; color: #1890ff; letter-spacing: 6px; font-family: 'Courier New', Courier, monospace;">{code}</p>
    </div>
    <p style="font-size: 14px; color: #595959; margin: 20px 0 0 0; line-height: 1.6;">This code will expire in <strong>24 hours</strong>.</p>
    <p style="font-size: 13px; color: #8c8c8c; margin: 30px 0 0 0; line-height: 1.6;">If you didn't request this code, you can safely ignore this email.</p>
  </div>
  <div style="background: #fafafa; text-align: center; padding: 30px; border: 1px solid #e8e8e8; border-top: none; border-radius: 0 0 8px 8px;">
    <p style="margin: 0 0 15px 0; font-weight: 500; color: #8c8c8c; font-size: 12px;">Lassare Customer Portal</p>
    <p style="margin: 0; font-size: 12px; color: #8c8c8c;">
      <a href="{portal_url}" style="color: #1890ff; text-decoration: none;">Visit Portal</a> •
      <a href="https://docs.lassare.com" style="color: #1890ff; text-decoration: none;">Documentation</a> •
      <a href="mailto:support@lassare.com" style="color: #1890ff; text-decoration: none;">Support</a>
    </p>
  </div>
</div>
"""
    return _wrap_email_html(content)


# For local testing
if __name__ == "__main__":
    # Mock event for ForgotPassword testing
    test_event = {
        "version": "1",
        "triggerSource": "CustomMessage_ForgotPassword",
        "region": "us-east-1",
        "userPoolId": "us-east-1_XXXXXXXXX",
        "userName": "test-user",
        "request": {
            "userAttributes": {
                "email": "test@example.com",
            },
            "codeParameter": "{####}",
            "usernameParameter": "test-user",
        },
        "response": {
            "emailSubject": "",
            "emailMessage": "",
        },
    }

    # Set env vars for testing
    os.environ["LOG_LEVEL"] = "DEBUG"
    os.environ["CDN_BASE_URL"] = "https://assets-dev.lassare.com"
    os.environ["PORTAL_URL"] = "https://portal-dev.lassare.com"

    result = handler(test_event, None)
    print("Subject:", result["response"]["emailSubject"])
    print("\nMessage Preview:")
    print(result["response"]["emailMessage"][:500] + "...")
