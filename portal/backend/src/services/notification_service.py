"""
Notification Service

Implements email notifications for:
- Account closure initiated
- Account closure cancelled (by the company or by a Lassare admin)

Uses AWS SES for email delivery.

Future Enhancements:
- Slack notifications for critical events
- In-app notification banners
- Notification preferences per user
"""

import logging
import os

import boto3
from botocore.exceptions import ClientError

logger = logging.getLogger(__name__)

# SES client - uses SES_REGION (us-east-1 where SES is configured)
ses_client = boto3.client("ses", region_name=os.environ.get("SES_REGION", "us-east-1"))
FROM_EMAIL = os.environ.get("NOTIFICATION_FROM_EMAIL", "Lassare <notifications@lassare.com>")
PORTAL_URL = os.environ.get("PORTAL_URL", "https://app.lassare.com")


class NotificationService:
    """
    Service for sending email notifications via AWS SES.

    Handles account closure notifications.
    """

    @staticmethod
    def send_closure_initiated_email(
        recipient_email: str,
        company_name: str,
        closure_date: str,
        grace_period_end: str,
        cancel_url: str,
    ) -> bool:
        """
        Send account closure initiated email.

        Sent to ALL company admins when closure is initiated.

        Args:
            recipient_email: Admin email address
            company_name: Company name
            closure_date: When closure was requested
            grace_period_end: When permanent deletion will occur
            cancel_url: URL to cancel closure

        Returns:
            True if email sent successfully, False otherwise
        """
        from portal.backend.src.services.email_service import _create_email_template

        subject = f"Account closure requested for {company_name}"

        content_html = f"""
            <p>An account closure request has been submitted for your Lassare account.</p>

            <div style="background: #fff2f0; border: 1px solid #ffccc7; padding: 20px; margin: 20px 0; border-radius: 6px;">
                <p style="margin: 0; font-weight: 600; color: #cf1322;">Important Notice</p>
                <p style="margin: 10px 0 0 0; color: #595959;">
                    Your account and all associated data will be permanently deleted after the 30-day grace period.
                </p>
            </div>

            <div style="background: #fafafa; padding: 20px; border-radius: 6px; margin: 20px 0;">
                <table style="width: 100%; font-size: 14px; border-collapse: collapse;">
                    <tr>
                        <td style="padding: 10px 0; color: #595959; border-bottom: 1px solid #f0f0f0;">Closure Requested:</td>
                        <td style="padding: 10px 0; font-weight: 500; border-bottom: 1px solid #f0f0f0;">{closure_date.split('T')[0]}</td>
                    </tr>
                    <tr>
                        <td style="padding: 10px 0; color: #595959; border-bottom: 1px solid #f0f0f0;">Permanent Deletion:</td>
                        <td style="padding: 10px 0; font-weight: 600; color: #cf1322; border-bottom: 1px solid #f0f0f0;">{grace_period_end.split('T')[0]}</td>
                    </tr>
                    <tr>
                        <td style="padding: 10px 0; color: #595959;">Status:</td>
                        <td style="padding: 10px 0; font-weight: 500;">Pending Closure</td>
                    </tr>
                </table>
            </div>

            <p>During the grace period, your API access will continue to work normally. You can cancel the closure request at any time before the permanent deletion date.</p>

            <p style="margin-top: 30px; font-size: 13px; color: #8c8c8c;">
                If you did not request this closure, please cancel it immediately and contact us at
                <a href="mailto:support@lassare.com" style="color: #1890ff;">support@lassare.com</a>
            </p>
        """

        html_body = _create_email_template(
            title="Account Closure Requested",
            content_html=content_html,
            theme="error",
            cta_button={"text": "Cancel Closure", "url": cancel_url},
        )

        text_body = f"""
        Account Closure Requested for {company_name}

        An account closure request has been submitted for your Lassare account.

        IMPORTANT: Your account and all associated data will be permanently deleted after the 30-day grace period.

        Closure Requested: {closure_date.split('T')[0]}
        Permanent Deletion Date: {grace_period_end.split('T')[0]}
        Status: Pending Closure (30-day grace period)

        During the grace period, your API access will continue to work normally.
        You can cancel the closure request at any time before the permanent deletion date.

        Cancel Account Closure: {cancel_url}

        If you did not request this closure, please cancel it immediately and contact support@lassare.com

        ---
        Lassare Customer Portal
        {PORTAL_URL}
        """

        return NotificationService._send_email(recipient_email, subject, html_body, text_body)

    @staticmethod
    def send_closure_cancelled_email(
        recipient_email: str,
        company_name: str,
    ) -> bool:
        """
        Send account closure cancelled email.

        Sent to ALL company admins when closure is cancelled.

        Args:
            recipient_email: Admin email address
            company_name: Company name

        Returns:
            True if email sent successfully, False otherwise
        """
        from portal.backend.src.services.email_service import _create_email_template

        subject = f"Account closure cancelled for {company_name}"

        content_html = """
            <p>Good news! The account closure request for your Lassare account has been cancelled.</p>

            <div style="background: #f6ffed; border: 1px solid #b7eb8f; padding: 20px; margin: 20px 0; border-radius: 6px;">
                <p style="margin: 0; font-weight: 600; color: #52c41a;">Your account is active</p>
                <p style="margin: 10px 0 0 0; color: #595959;">
                    Your account and all data will be preserved. No further action is required.
                </p>
            </div>

            <p style="margin-top: 20px; font-size: 13px; color: #8c8c8c;">
                If you have any questions, please contact us at
                <a href="mailto:support@lassare.com" style="color: #1890ff;">support@lassare.com</a>
            </p>
        """

        html_body = _create_email_template(
            title="Account Closure Cancelled",
            content_html=content_html,
            theme="success",
            cta_button={"text": "Go to Dashboard", "url": PORTAL_URL},
        )

        text_body = f"""
        Account Closure Cancelled for {company_name}

        Good news! The account closure request for your Lassare account has been cancelled.

        Your account is active. Your account and all data will be preserved. No further action is required.

        If you have any questions, please contact support@lassare.com

        Go to Dashboard: {PORTAL_URL}

        ---
        Lassare Customer Portal
        {PORTAL_URL}
        """

        return NotificationService._send_email(recipient_email, subject, html_body, text_body)

    @staticmethod
    def send_closure_cancelled_by_admin_email(
        recipient_email: str,
        company_name: str,
        reason: str | None = None,
    ) -> bool:
        """
        Send account closure cancelled by admin email.

        Sent to ALL company admins when Lassare support cancels a pending closure.

        Args:
            recipient_email: Admin email address
            company_name: Company name
            reason: Optional reason provided by admin for cancelling

        Returns:
            True if email sent successfully, False otherwise
        """
        from portal.backend.src.services.email_service import _create_email_template

        subject = f"Account closure cancelled by Lassare Support for {company_name}"

        reason_html = ""
        reason_text = ""
        if reason:
            reason_html = f"""
                <div style="background: #f0f5ff; border: 1px solid #adc6ff; padding: 15px; margin: 15px 0; border-radius: 6px;">
                    <p style="margin: 0; font-weight: 600; color: #1890ff;">Support message:</p>
                    <p style="margin: 10px 0 0 0; color: #595959;">{reason}</p>
                </div>
            """
            reason_text = f"\nSupport message: {reason}\n"

        content_html = f"""
            <p>Your pending account closure request for <strong>{company_name}</strong> has been cancelled by Lassare Support.</p>

            {reason_html}

            <div style="background: #f6ffed; border: 1px solid #b7eb8f; padding: 20px; margin: 20px 0; border-radius: 6px;">
                <p style="margin: 0; font-weight: 600; color: #52c41a;">Your account is active</p>
                <p style="margin: 10px 0 0 0; color: #595959;">
                    Your account and all data have been preserved. You can continue using Lassare normally.
                </p>
            </div>

            <p style="margin-top: 20px; font-size: 13px; color: #8c8c8c;">
                If you have any questions or still wish to close your account, please contact us at
                <a href="mailto:support@lassare.com" style="color: #1890ff;">support@lassare.com</a>
            </p>
        """

        html_body = _create_email_template(
            title="Account Closure Cancelled by Support",
            content_html=content_html,
            theme="success",
            cta_button={"text": "Go to Dashboard", "url": PORTAL_URL},
        )

        text_body = f"""
        Account Closure Cancelled by Lassare Support for {company_name}

        Your pending account closure request has been cancelled by Lassare Support.
        {reason_text}
        Your account is active. Your account and all data have been preserved. You can continue using Lassare normally.

        If you have any questions or still wish to close your account, please contact support@lassare.com

        Go to Dashboard: {PORTAL_URL}

        ---
        Lassare Customer Portal
        {PORTAL_URL}
        """

        return NotificationService._send_email(recipient_email, subject, html_body, text_body)

    @staticmethod
    def _send_email(recipient: str, subject: str, html_body: str, text_body: str) -> bool:
        """
        Send email via AWS SES.

        Args:
            recipient: Recipient email address
            subject: Email subject
            html_body: HTML email body
            text_body: Plain text email body

        Returns:
            True if sent successfully, False otherwise
        """
        try:
            response = ses_client.send_email(
                Source=FROM_EMAIL,
                Destination={"ToAddresses": [recipient]},
                Message={
                    "Subject": {"Data": subject, "Charset": "UTF-8"},
                    "Body": {
                        "Text": {"Data": text_body, "Charset": "UTF-8"},
                        "Html": {"Data": html_body, "Charset": "UTF-8"},
                    },
                },
            )

            logger.info(
                "Email sent successfully",
                extra={
                    "recipient": recipient,
                    "subject": subject,
                    "message_id": response.get("MessageId"),
                },
            )

            return True

        except ClientError as e:
            logger.error(
                f"Failed to send email: {e.response['Error']['Message']}",
                extra={"recipient": recipient, "subject": subject, "error_code": e.response["Error"]["Code"]},
            )
            return False

        except Exception as e:
            logger.error(f"Failed to send email: {e}", exc_info=True, extra={"recipient": recipient, "subject": subject})
            return False
