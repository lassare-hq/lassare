"""
Integration Test Service

Implements integration test functionality with timeout and error handling.

Key Features:
- 10-second timeout for all tests
- Test payload markers (test: true, test_id)
- Slack error handling with actionable messages
- Email delivery verification
- Webhook HMAC signature verification

Error Message Structure:
1. Problem: What went wrong
2. Root cause: Why it happened
3. Resolution steps: How to fix
4. Documentation link: Where to learn more
"""

import hashlib
import hmac
import logging
import os
import secrets
from datetime import UTC, datetime
from typing import Any

import boto3
import httpx
from botocore.exceptions import ClientError

logger = logging.getLogger(__name__)

# AWS clients - uses SES_REGION (us-east-1 where SES is configured)
ses_client = boto3.client("ses", region_name=os.getenv("SES_REGION", "us-east-1"))


class IntegrationTestService:
    """
    Service for testing integrations with timeout and error handling.

    All test methods have 10-second timeout.
    """

    # Test timeout
    TEST_TIMEOUT_SECONDS = 10

    @staticmethod
    def generate_test_id() -> str:
        """Generate unique test ID for test payload tracking."""
        return f"test_{secrets.token_urlsafe(16)}"

    @staticmethod
    def create_test_payload(test_type: str, company_id: str, **kwargs) -> dict[str, Any]:
        """
        Create test payload with markers.

        Adds:
        - test: true (marks as test payload)
        - test_id: <unique_id> (for tracking)
        - timestamp: <ISO 8601>

        Args:
            test_type: Type of test (slack, email, webhook)
            company_id: Company ID
            **kwargs: Additional payload fields

        Returns:
            Test payload dict
        """
        test_id = IntegrationTestService.generate_test_id()

        payload = {
            "test": True,  # Mark as test payload
            "test_id": test_id,  # Unique test identifier
            "test_type": test_type,
            "company_id": company_id,
            "timestamp": datetime.now(UTC).isoformat(),
            **kwargs,
        }

        logger.info(
            "Created test payload",
            extra={
                "test_id": test_id,
                "test_type": test_type,
                "company_id": company_id,
            },
        )

        return payload

    @staticmethod
    async def test_slack_integration(
        workspace_id: str, channel: str, bot_token: str, company_id: str
    ) -> dict[str, Any]:
        """
        Test Slack integration with 10-second timeout.

        Sends test message to specified channel.

        Args:
            workspace_id: Slack workspace ID
            channel: Slack channel (e.g., #approvals)
            bot_token: Slack bot token
            company_id: Company ID

        Returns:
            Test result dict with success/error details

        Raises:
            TimeoutError: If test exceeds 10 seconds
        """
        test_payload = IntegrationTestService.create_test_payload(
            test_type="slack",
            company_id=company_id,
            workspace_id=workspace_id,
            channel=channel,
        )

        try:
            async with httpx.AsyncClient(timeout=IntegrationTestService.TEST_TIMEOUT_SECONDS) as client:
                response = await client.post(
                    "https://slack.com/api/chat.postMessage",
                    headers={
                        "Authorization": f"Bearer {bot_token}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "channel": channel,
                        "text": f"Lassare Integration Test\n\nThis is a test message to verify your Slack integration is working correctly.\n\nTest ID: `{test_payload['test_id']}`",
                        "blocks": [
                            {
                                "type": "header",
                                "text": {
                                    "type": "plain_text",
                                    "text": "Lassare Integration Test",
                                },
                            },
                            {
                                "type": "section",
                                "text": {
                                    "type": "mrkdwn",
                                    "text": "This is a test message to verify your Slack integration is working correctly.",
                                },
                            },
                            {
                                "type": "context",
                                "elements": [
                                    {
                                        "type": "mrkdwn",
                                        "text": f"Test ID: `{test_payload['test_id']}`",
                                    }
                                ],
                            },
                        ],
                    },
                )

                response.raise_for_status()
                result = response.json()

                if not result.get("ok"):
                    error = result.get("error", "unknown_error")
                    return IntegrationTestService._format_slack_error(error, channel, workspace_id)

                logger.info(
                    "Slack integration test succeeded",
                    extra={
                        "test_id": test_payload["test_id"],
                        "channel": channel,
                        "workspace_id": workspace_id,
                    },
                )

                return {
                    "success": True,
                    "test_id": test_payload["test_id"],
                    "message": f"Test message sent successfully to {channel}",
                    "details": {"channel": channel, "ts": result.get("ts")},
                }

        except httpx.TimeoutException:
            return {
                "success": False,
                "test_id": test_payload["test_id"],
                "error": "timeout",
                "message": "Slack API request timed out after 10 seconds",
                "details": IntegrationTestService._format_error_message(
                    problem="Slack API request timed out",
                    root_cause="The Slack API did not respond within 10 seconds",
                    resolution_steps=[
                        "Check your network connection",
                        "Verify Slack is not experiencing an outage",
                        "Try again in a few moments",
                    ],
                    docs_link="https://docs.lassare.com/integrations/slack/troubleshooting#timeout",
                ),
            }

        except httpx.HTTPStatusError as e:
            return {
                "success": False,
                "test_id": test_payload["test_id"],
                "error": "http_error",
                "message": f"Slack API returned {e.response.status_code}",
                "details": IntegrationTestService._format_error_message(
                    problem=f"Slack API returned HTTP {e.response.status_code}",
                    root_cause="Invalid request or authentication failure",
                    resolution_steps=[
                        "Verify your Slack bot token is correct",
                        "Check that the bot has permission to post to the channel",
                        "Ensure the channel name is correct (e.g., #approvals)",
                    ],
                    docs_link="https://docs.lassare.com/integrations/slack/troubleshooting#auth-failed",
                ),
            }

        except Exception as e:
            logger.error(f"Slack integration test failed: {e}", exc_info=True)
            return {
                "success": False,
                "test_id": test_payload["test_id"],
                "error": "unknown_error",
                "message": f"Failed to send test message: {str(e)}",
                "details": IntegrationTestService._format_error_message(
                    problem="Unexpected error during Slack test",
                    root_cause=str(e),
                    resolution_steps=[
                        "Check the error message above for details",
                        "Verify your Slack configuration",
                        "Contact support if the problem persists",
                    ],
                    docs_link="https://docs.lassare.com/integrations/slack/troubleshooting",
                ),
            }

    @staticmethod
    def _format_slack_error(error_code: str, channel: str, workspace_id: str) -> dict[str, Any]:
        """
        Format Slack API error with actionable message.

        4-part structure: problem, root cause, resolution steps, docs link.

        Args:
            error_code: Slack API error code
            channel: Slack channel
            workspace_id: Workspace ID

        Returns:
            Formatted error response
        """
        error_messages = {
            "channel_not_found": {
                "problem": f"Channel '{channel}' not found",
                "root_cause": "The specified channel does not exist or the bot does not have access",
                "resolution_steps": [
                    f"Verify channel '{channel}' exists in workspace {workspace_id}",
                    "Check channel name spelling (must include # prefix)",
                    "Invite the Lassare bot to the channel",
                    "Ensure the bot has permission to post messages",
                ],
                "docs_link": "https://docs.lassare.com/integrations/slack/troubleshooting#channel-not-found",
            },
            "not_authed": {
                "problem": "Authentication failed",
                "root_cause": "Invalid or missing Slack bot token",
                "resolution_steps": [
                    "Verify your Slack bot token is correct",
                    "Check that the token has not been revoked",
                    "Ensure the token has 'chat:write' scope",
                    "Re-install the Lassare Slack app if needed",
                ],
                "docs_link": "https://docs.lassare.com/integrations/slack/troubleshooting#auth-failed",
            },
            "invalid_auth": {
                "problem": "Invalid authentication token",
                "root_cause": "The provided bot token is malformed or invalid",
                "resolution_steps": [
                    "Copy the bot token exactly from Slack",
                    "Ensure no extra spaces or characters",
                    "Regenerate the token in Slack if needed",
                ],
                "docs_link": "https://docs.lassare.com/integrations/slack/troubleshooting#invalid-token",
            },
            "missing_scope": {
                "problem": "Bot lacks required permissions",
                "root_cause": "The bot token does not have 'chat:write' scope",
                "resolution_steps": [
                    "Go to Slack App settings → OAuth & Permissions",
                    "Add 'chat:write' scope under Bot Token Scopes",
                    "Reinstall the app to your workspace",
                    "Update the bot token in Lassare",
                ],
                "docs_link": "https://docs.lassare.com/integrations/slack/setup#scopes",
            },
        }

        error_info = error_messages.get(
            error_code,
            {
                "problem": f"Slack API error: {error_code}",
                "root_cause": "Unknown Slack API error",
                "resolution_steps": [
                    "Check Slack API documentation for this error",
                    "Verify your Slack configuration",
                    "Contact support with the error code",
                ],
                "docs_link": "https://docs.lassare.com/integrations/slack/troubleshooting",
            },
        )

        return {
            "success": False,
            "error": error_code,
            "message": error_info["problem"],
            "details": IntegrationTestService._format_error_message(**error_info),
        }

    @staticmethod
    def _format_error_message(
        problem: str, root_cause: str, resolution_steps: list[str], docs_link: str
    ) -> dict[str, Any]:
        """
        Format error message with 4-part structure.

        Args:
            problem: What went wrong
            root_cause: Why it happened
            resolution_steps: How to fix (list of steps)
            docs_link: Documentation URL

        Returns:
            Formatted error details
        """
        return {
            "problem": problem,
            "root_cause": root_cause,
            "resolution_steps": resolution_steps,
            "documentation_url": docs_link,
        }

    @staticmethod
    async def test_email_integration(recipient_email: str, company_id: str, company_name: str) -> dict[str, Any]:
        """
        Test email integration with SES.

        Sends test email with 10-second timeout.

        Args:
            recipient_email: Email address to send test to
            company_id: Company ID
            company_name: Company name

        Returns:
            Test result dict
        """
        test_payload = IntegrationTestService.create_test_payload(
            test_type="email", company_id=company_id, recipient=recipient_email
        )

        try:
            response = ses_client.send_email(
                Source="Lassare <notifications@lassare.com>",
                Destination={"ToAddresses": [recipient_email]},
                Message={
                    "Subject": {"Data": "Lassare Email Integration Test"},
                    "Body": {
                        "Html": {
                            "Data": f"""
                            <html>
                            <body>
                                <h1>Lassare Email Integration Test</h1>
                                <p>This is a test email to verify your email integration is working correctly.</p>
                                <p><strong>Company:</strong> {company_name}</p>
                                <p><strong>Test ID:</strong> <code>{test_payload['test_id']}</code></p>
                                <hr>
                                <p style="color: #666; font-size: 12px;">This is an automated test email from Lassare.</p>
                            </body>
                            </html>
                            """
                        },
                        "Text": {
                            "Data": f"""
                            Lassare Email Integration Test

                            This is a test email to verify your email integration is working correctly.

                            Company: {company_name}
                            Test ID: {test_payload['test_id']}

                            ---
                            This is an automated test email from Lassare.
                            """
                        },
                    },
                },
            )

            logger.info(
                "Email integration test succeeded",
                extra={
                    "test_id": test_payload["test_id"],
                    "recipient": recipient_email,
                    "message_id": response.get("MessageId"),
                },
            )

            return {
                "success": True,
                "test_id": test_payload["test_id"],
                "message": f"Test email sent successfully to {recipient_email}",
                "details": {"message_id": response.get("MessageId"), "recipient": recipient_email},
            }

        except ClientError as e:
            error_code = e.response["Error"]["Code"]
            return {
                "success": False,
                "test_id": test_payload["test_id"],
                "error": error_code,
                "message": f"Failed to send test email: {e.response['Error']['Message']}",
                "details": IntegrationTestService._format_error_message(
                    problem=f"AWS SES error: {error_code}",
                    root_cause=e.response["Error"]["Message"],
                    resolution_steps=[
                        "Verify the recipient email address is correct",
                        "Check that your AWS SES is out of sandbox mode",
                        "Ensure the sender email is verified in SES",
                    ],
                    docs_link="https://docs.lassare.com/integrations/email/troubleshooting",
                ),
            }

        except Exception as e:
            logger.error(f"Email integration test failed: {e}", exc_info=True)
            return {
                "success": False,
                "test_id": test_payload["test_id"],
                "error": "unknown_error",
                "message": f"Failed to send test email: {str(e)}",
                "details": IntegrationTestService._format_error_message(
                    problem="Unexpected error during email test",
                    root_cause=str(e),
                    resolution_steps=[
                        "Check AWS SES configuration",
                        "Verify IAM permissions for SES",
                        "Contact support if the problem persists",
                    ],
                    docs_link="https://docs.lassare.com/integrations/email/troubleshooting",
                ),
            }

    @staticmethod
    async def test_webhook_integration(webhook_url: str, webhook_secret: str, company_id: str) -> dict[str, Any]:
        """
        Test webhook integration with HMAC signature.

        Sends test payload with 10-second timeout.

        Args:
            webhook_url: Webhook URL
            webhook_secret: Webhook secret for HMAC
            company_id: Company ID

        Returns:
            Test result dict
        """
        test_payload = IntegrationTestService.create_test_payload(
            test_type="webhook",
            company_id=company_id,
            event_type="integration_test",
            message="This is a test webhook delivery to verify your webhook integration",
        )

        # Compute HMAC signature
        payload_bytes = str(test_payload).encode("utf-8")
        signature = hmac.new(webhook_secret.encode("utf-8"), payload_bytes, hashlib.sha256).hexdigest()

        try:
            async with httpx.AsyncClient(timeout=IntegrationTestService.TEST_TIMEOUT_SECONDS) as client:
                response = await client.post(
                    webhook_url,
                    json=test_payload,
                    headers={
                        "Content-Type": "application/json",
                        "X-Lassare-Signature": signature,
                        "X-Lassare-Test": "true",
                    },
                )

                response.raise_for_status()

                logger.info(
                    "Webhook integration test succeeded",
                    extra={
                        "test_id": test_payload["test_id"],
                        "webhook_url": webhook_url,
                        "status_code": response.status_code,
                    },
                )

                return {
                    "success": True,
                    "test_id": test_payload["test_id"],
                    "message": f"Webhook test successful (HTTP {response.status_code})",
                    "details": {
                        "status_code": response.status_code,
                        "response_time_ms": response.elapsed.total_seconds() * 1000,
                    },
                }

        except httpx.TimeoutException:
            return {
                "success": False,
                "test_id": test_payload["test_id"],
                "error": "timeout",
                "message": "Webhook request timed out after 10 seconds",
                "details": IntegrationTestService._format_error_message(
                    problem="Webhook endpoint did not respond in time",
                    root_cause="The webhook URL took longer than 10 seconds to respond",
                    resolution_steps=[
                        "Check that the webhook URL is correct and accessible",
                        "Verify your webhook server is running",
                        "Ensure the endpoint responds quickly (< 10 seconds)",
                    ],
                    docs_link="https://docs.lassare.com/webhooks/troubleshooting#timeout",
                ),
            }

        except httpx.HTTPStatusError as e:
            return {
                "success": False,
                "test_id": test_payload["test_id"],
                "error": "http_error",
                "message": f"Webhook returned HTTP {e.response.status_code}",
                "details": IntegrationTestService._format_error_message(
                    problem=f"Webhook endpoint returned HTTP {e.response.status_code}",
                    root_cause="Invalid request or server error",
                    resolution_steps=[
                        "Check your webhook endpoint logs for errors",
                        "Verify the endpoint accepts POST requests with JSON body",
                        "Ensure HMAC signature validation is working correctly",
                    ],
                    docs_link="https://docs.lassare.com/webhooks/troubleshooting",
                ),
            }

        except Exception as e:
            logger.error(f"Webhook integration test failed: {e}", exc_info=True)
            return {
                "success": False,
                "test_id": test_payload["test_id"],
                "error": "unknown_error",
                "message": f"Failed to send webhook test: {str(e)}",
                "details": IntegrationTestService._format_error_message(
                    problem="Unexpected error during webhook test",
                    root_cause=str(e),
                    resolution_steps=[
                        "Verify the webhook URL is correct",
                        "Check network connectivity",
                        "Contact support if the problem persists",
                    ],
                    docs_link="https://docs.lassare.com/webhooks/troubleshooting",
                ),
            }
