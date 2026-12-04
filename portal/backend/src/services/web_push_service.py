"""
Web Push Notification Service

Sends browser push notifications to user subscriptions using the Web Push protocol.
Part of Phase 43: Notification Bell Optimization.

Uses pywebpush library for VAPID-authenticated push delivery.

VAPID Keys:
- Private key stored in AWS Secrets Manager: lassare/{env}/vapid-private-key
- Public key provided to frontend via environment variable

Usage:
    from portal.backend.src.services.web_push_service import WebPushService

    # Send push to all user's browsers
    await WebPushService.send_to_user(
        user_id="usr_abc123",
        title="New Approval Request",
        body="Review the deployment to production",
        url="/requests/req_xyz789",
    )
"""

import json
import logging
import os
from typing import Any

import boto3
from botocore.exceptions import ClientError

logger = logging.getLogger(__name__)

# Environment configuration
AWS_REGION = os.environ.get("AWS_REGION", "us-east-1")
ENVIRONMENT = os.environ.get("ENVIRONMENT", "dev")
PORTAL_TABLE_NAME = os.environ.get("PORTAL_TABLE_NAME", f"lassare-portal-{ENVIRONMENT}")

# VAPID configuration
VAPID_CLAIMS_EMAIL = os.environ.get("VAPID_CLAIMS_EMAIL", "mailto:notifications@lassare.com")
VAPID_PRIVATE_KEY_SECRET_NAME = f"lassare/{ENVIRONMENT}/vapid-private-key"

# Notification icon
NOTIFICATION_ICON = "https://portal.lassare.com/icons/lassare-icon-192.png"


class WebPushService:
    """
    Service for sending Web Push notifications.

    Sends push notifications to all of a user's browser subscriptions.
    Handles VAPID authentication and automatic subscription cleanup on failure.
    """

    _vapid_private_key: str | None = None
    _secrets_client = None

    @classmethod
    def _get_secrets_client(cls):
        """Get or create Secrets Manager client."""
        if cls._secrets_client is None:
            cls._secrets_client = boto3.client("secretsmanager", region_name=AWS_REGION)
        return cls._secrets_client

    @classmethod
    def _get_vapid_private_key(cls) -> str | None:
        """
        Get VAPID private key from AWS Secrets Manager.

        Caches the key for reuse across invocations.

        Returns:
            VAPID private key string or None if not configured
        """
        if cls._vapid_private_key is not None:
            return cls._vapid_private_key

        try:
            client = cls._get_secrets_client()
            response = client.get_secret_value(SecretId=VAPID_PRIVATE_KEY_SECRET_NAME)
            secret_data = json.loads(response["SecretString"])
            cls._vapid_private_key = secret_data.get("private_key")

            if cls._vapid_private_key:
                logger.info("Loaded VAPID private key from Secrets Manager")
            else:
                logger.warning("VAPID private key secret exists but 'private_key' field is empty")

            return cls._vapid_private_key

        except ClientError as e:
            error_code = e.response.get("Error", {}).get("Code", "Unknown")
            if error_code == "ResourceNotFoundException":
                logger.warning(
                    f"VAPID private key not found in Secrets Manager: {VAPID_PRIVATE_KEY_SECRET_NAME}. "
                    "Web Push notifications are disabled."
                )
            else:
                logger.error(f"Failed to get VAPID private key: {e}")
            return None

        except Exception as e:
            logger.error(f"Failed to get VAPID private key: {e}", exc_info=True)
            return None

    @classmethod
    def is_configured(cls) -> bool:
        """Check if Web Push is properly configured."""
        return cls._get_vapid_private_key() is not None

    @classmethod
    async def send_to_user(
        cls,
        user_id: str,
        title: str,
        body: str,
        url: str | None = None,
        tag: str | None = None,
        notification_id: str | None = None,
        icon: str | None = None,
    ) -> dict[str, Any]:
        """
        Send push notification to all of a user's browser subscriptions.

        Args:
            user_id: User ID to send notification to
            title: Notification title
            body: Notification body text
            url: URL to open when notification is clicked
            tag: Tag to replace existing notifications with same tag
            notification_id: Associated notification ID (for tracking)
            icon: Custom icon URL (defaults to Lassare icon)

        Returns:
            Dict with:
                - sent: Number of successful sends
                - failed: Number of failed sends
                - removed: Number of invalid subscriptions removed
        """
        # Import here to avoid circular imports
        from portal.backend.src.repositories.push_subscription_repo import (
            PushSubscriptionRepository,
        )
        from pywebpush import WebPushException, webpush

        result = {"sent": 0, "failed": 0, "removed": 0}

        # Check if Web Push is configured
        vapid_private_key = cls._get_vapid_private_key()
        if not vapid_private_key:
            logger.debug("Web Push not configured, skipping push notifications")
            return result

        # Get user's subscriptions
        repo = PushSubscriptionRepository()
        subscriptions = repo.get_by_user(user_id)

        if not subscriptions:
            logger.debug(f"No push subscriptions for user {user_id}")
            return result

        # Build notification payload
        payload = {
            "title": title,
            "body": body,
            "icon": icon or NOTIFICATION_ICON,
            "data": {
                "url": url,
                "notificationId": notification_id,
            },
        }
        if tag:
            payload["tag"] = tag

        payload_json = json.dumps(payload)

        # VAPID claims
        vapid_claims = {
            "sub": VAPID_CLAIMS_EMAIL,
        }

        # Send to each subscription
        for subscription in subscriptions:
            try:
                webpush(
                    subscription_info=subscription.to_webpush_dict(),
                    data=payload_json,
                    vapid_private_key=vapid_private_key,
                    vapid_claims=vapid_claims,
                )

                # Update last used timestamp
                repo.update_last_used(user_id, subscription.endpoint_hash)
                result["sent"] += 1

                logger.debug(
                    f"Push notification sent to subscription {subscription.endpoint_hash}",
                    extra={"user_id": user_id},
                )

            except WebPushException as e:
                # Check if subscription is invalid/expired
                if e.response and e.response.status_code in (404, 410):
                    # Subscription no longer valid, remove it
                    repo.delete(user_id, subscription.endpoint_hash)
                    result["removed"] += 1
                    logger.info(
                        f"Removed invalid push subscription {subscription.endpoint_hash}",
                        extra={"user_id": user_id, "status_code": e.response.status_code},
                    )
                else:
                    result["failed"] += 1
                    logger.warning(
                        f"Failed to send push notification: {e}",
                        extra={
                            "user_id": user_id,
                            "endpoint_hash": subscription.endpoint_hash,
                        },
                    )

            except Exception as e:
                result["failed"] += 1
                logger.error(
                    f"Unexpected error sending push notification: {e}",
                    exc_info=True,
                    extra={
                        "user_id": user_id,
                        "endpoint_hash": subscription.endpoint_hash,
                    },
                )

        logger.info(
            f"Push notifications for user {user_id}: sent={result['sent']}, "
            f"failed={result['failed']}, removed={result['removed']}",
            extra={"user_id": user_id, "result": result},
        )

        return result

    @classmethod
    async def send_to_users(
        cls,
        user_ids: list[str],
        title: str,
        body: str,
        url: str | None = None,
        tag: str | None = None,
    ) -> dict[str, Any]:
        """
        Send push notification to multiple users.

        Args:
            user_ids: List of user IDs
            title: Notification title
            body: Notification body text
            url: URL to open when notification is clicked
            tag: Tag to replace existing notifications with same tag

        Returns:
            Aggregated results across all users
        """
        total_result = {"sent": 0, "failed": 0, "removed": 0, "users_notified": 0}

        for user_id in user_ids:
            result = await cls.send_to_user(
                user_id=user_id,
                title=title,
                body=body,
                url=url,
                tag=tag,
            )
            total_result["sent"] += result["sent"]
            total_result["failed"] += result["failed"]
            total_result["removed"] += result["removed"]
            if result["sent"] > 0:
                total_result["users_notified"] += 1

        return total_result


# Convenience function for common notification types
async def send_approval_request_push(
    user_id: str,
    request_id: str,
    title: str,
    description: str,
) -> dict[str, Any]:
    """Send push notification for new approval request."""
    return await WebPushService.send_to_user(
        user_id=user_id,
        title=f"Approval Required: {title}",
        body=description[:100] + ("..." if len(description) > 100 else ""),
        url=f"/requests/{request_id}",
        tag=f"approval-{request_id}",
        notification_id=request_id,
    )


async def send_approval_decision_push(
    user_id: str,
    request_id: str,
    decision: str,  # "approved" or "denied"
    title: str,
) -> dict[str, Any]:
    """Send push notification for approval decision."""
    verb = "Approved" if decision == "approved" else "Denied"
    return await WebPushService.send_to_user(
        user_id=user_id,
        title=f"Request {verb}: {title}",
        body=f"Your approval request has been {decision}.",
        url=f"/requests/{request_id}",
        tag=f"decision-{request_id}",
        notification_id=request_id,
    )
