"""
Admin Notification Service

Handles sending notifications to company admins for:
- Team activity events (invitation expired, member joined/left)
- Security alerts (MFA disabled, brute force, password changes)
- Webhook failures (circuit breaker opened, delivery failures)

All notifications respect user preferences stored in User.preferences["notifications"].

Delivery channels:
- In-app: Always created (shown in notification bell)
- Email: Based on user's preferred_channel preference ("email" or "both")
- Slack: Based on user's preferred_channel preference ("slack" or "both") - requires webhook URL

Architecture:
- Team activity & security alerts -> sent to admins only
- Webhook failures -> sent to all users with production access
- User's own security emails (password changed, MFA) -> always sent (handled by email_service.py)
"""

import logging
import secrets

from portal.backend.src.models.notification import Notification, NotificationPriority, NotificationType
from portal.backend.src.models.user import User
from portal.backend.src.repositories.notification_repo import NotificationRepository
from portal.backend.src.repositories.user_repo import UserRepository
from portal.backend.src.services.email_service import _create_email_template, send_email

logger = logging.getLogger(__name__)


class AdminNotificationService:
    """Service for sending notifications to admins via multiple channels."""

    def __init__(self):
        self.user_repo = UserRepository()
        self.notification_repo = NotificationRepository()

    # =========================================================================
    # Team Activity Notifications
    # =========================================================================

    def notify_invitation_expired(
        self,
        company_id: str,
        invitee_email: str,
        invited_by_email: str,
        expired_at: str,
    ) -> int:
        """Notify admins when a team invitation expires without being accepted.

        Args:
            company_id: Company ID
            invitee_email: Email of the person who was invited
            invited_by_email: Email of the admin who sent the invitation
            expired_at: When the invitation expired (ISO format)

        Returns:
            Number of admins notified
        """
        return self._send_team_activity_notification(
            company_id=company_id,
            subject="Team Invitation Expired",
            headline="Invitation Not Accepted",
            message=f"The invitation sent to <strong>{invitee_email}</strong> has expired after 7 days without being accepted.",
            details={
                "Invitee": invitee_email,
                "Invited by": invited_by_email,
                "Expired at": expired_at,
            },
            action_url="/team/members",
            action_label="Send New Invitation",
            color_theme="warning",
            notification_type=NotificationType.TEAM_INVITATION,
        )

    def notify_member_joined(
        self,
        company_id: str,
        new_member_email: str,
        new_member_name: str,
        role: str,
        environment_access: list[str],
    ) -> int:
        """Notify admins when a new team member joins.

        Args:
            company_id: Company ID
            new_member_email: Email of the new member
            new_member_name: Display name of the new member
            role: Role assigned (admin/developer)
            environment_access: List of environments they can access

        Returns:
            Number of admins notified
        """
        env_str = ", ".join(environment_access) if environment_access else "None"

        return self._send_team_activity_notification(
            company_id=company_id,
            subject="New Team Member Joined",
            headline="Welcome to the Team!",
            message=f"<strong>{new_member_name}</strong> ({new_member_email}) has joined your team.",
            details={
                "Name": new_member_name,
                "Email": new_member_email,
                "Role": role.capitalize(),
                "Environment Access": env_str,
            },
            action_url="/team/members",
            action_label="View Team",
            color_theme="success",
            notification_type=NotificationType.TEAM_MEMBER_JOINED,
        )

    def notify_member_left(
        self,
        company_id: str,
        member_email: str,
        member_name: str,
        reason: str = "left",  # "left", "removed", "removed_self"
        removed_by: str | None = None,
    ) -> int:
        """Notify admins when a team member leaves or is removed.

        Args:
            company_id: Company ID
            member_email: Email of the member who left
            member_name: Display name of the member
            reason: Why they left ("left", "removed", "removed_self")
            removed_by: Email of admin who removed them (if applicable)

        Returns:
            Number of admins notified
        """
        if reason == "removed" and removed_by:
            message = f"<strong>{member_name}</strong> ({member_email}) was removed from your team by {removed_by}."
            headline = "Team Member Removed"
        elif reason == "removed_self":
            message = f"<strong>{member_name}</strong> ({member_email}) has removed themselves from your team."
            headline = "Team Member Left"
        else:
            message = f"<strong>{member_name}</strong> ({member_email}) has left your team."
            headline = "Team Member Left"

        details = {
            "Name": member_name,
            "Email": member_email,
        }
        if removed_by:
            details["Removed by"] = removed_by

        return self._send_team_activity_notification(
            company_id=company_id,
            subject=headline,
            headline=headline,
            message=message,
            details=details,
            action_url="/team/members",
            action_label="View Team",
            color_theme="warning",
            notification_type=NotificationType.TEAM_MEMBER_REMOVED,
        )

    def notify_api_keys_review_needed(
        self,
        company_id: str,
        removed_user_email: str,
        removed_user_name: str,
        api_key_names: list[str],
    ) -> int:
        """Notify admins that removed user had created API keys that may need review.

        Args:
            company_id: Company ID
            removed_user_email: Email of the removed user
            removed_user_name: Display name of the removed user
            api_key_names: List of API key names created by this user

        Returns:
            Number of admins notified
        """
        key_count = len(api_key_names)
        key_list = ", ".join(api_key_names[:3])
        if key_count > 3:
            key_list += f" (+{key_count - 3} more)"

        message = (
            f"<strong>{removed_user_name}</strong> ({removed_user_email}) was removed "
            f"from your team. They had created {key_count} API key(s) that may need review: {key_list}"
        )

        details = {
            "Removed User": f"{removed_user_name} ({removed_user_email})",
            "API Keys Created": key_count,
            "Key Names": key_list,
        }

        return self._send_team_activity_notification(
            company_id=company_id,
            subject="API Keys Review Needed",
            headline="API Keys Review Needed",
            message=message,
            details=details,
            action_url="/settings/api-keys",
            action_label="Review API Keys",
            color_theme="warning",
            notification_type=NotificationType.SECURITY_ALERT,
        )

    # =========================================================================
    # Security Alert Notifications
    # =========================================================================

    def notify_mfa_disabled(
        self,
        company_id: str,
        user_email: str,
        user_name: str,
        disabled_at: str,
        ip_address: str | None = None,
    ) -> int:
        """Notify admins when a team member disables MFA (critical security event).

        Args:
            company_id: Company ID
            user_email: Email of user who disabled MFA
            user_name: Display name of the user
            disabled_at: When MFA was disabled (ISO format)
            ip_address: IP address of the request

        Returns:
            Number of admins notified
        """
        details = {
            "User": f"{user_name} ({user_email})",
            "Disabled at": disabled_at,
        }
        if ip_address:
            details["IP Address"] = ip_address

        return self._send_security_alert(
            company_id=company_id,
            subject="Security Alert: Team Member Disabled MFA",
            headline="MFA Disabled",
            message=f"<strong>{user_name}</strong> ({user_email}) has disabled multi-factor authentication on their account. This may be a security concern.",
            details=details,
            action_url="/team/members",
            action_label="Review Team Security",
            is_critical=True,
        )

    def notify_brute_force_detected(
        self,
        company_id: str,
        target_email: str,
        attempt_count: int,
        ip_address: str,
        detected_at: str,
    ) -> int:
        """Notify admins when brute force login attempts are detected (critical).

        Args:
            company_id: Company ID
            target_email: Email being targeted
            attempt_count: Number of failed attempts
            ip_address: Source IP address
            detected_at: When detected (ISO format)

        Returns:
            Number of admins notified
        """
        return self._send_security_alert(
            company_id=company_id,
            subject="Security Alert: Brute Force Attack Detected",
            headline="Suspicious Login Activity",
            message=f"Multiple failed login attempts detected for <strong>{target_email}</strong>. This may indicate a brute force attack.",
            details={
                "Target account": target_email,
                "Failed attempts": str(attempt_count),
                "Source IP": ip_address,
                "Detected at": detected_at,
            },
            action_url="/settings/audit",
            action_label="View Audit Log",
            is_critical=True,
        )

    def notify_password_changed(
        self,
        company_id: str,
        user_email: str,
        user_name: str,
        changed_at: str,
        ip_address: str | None = None,
    ) -> int:
        """Notify admins when a team member changes their password (all events).

        Only sent if admin has securityAlertLevel = "all".

        Args:
            company_id: Company ID
            user_email: Email of user who changed password
            user_name: Display name of the user
            changed_at: When password was changed (ISO format)
            ip_address: IP address of the request

        Returns:
            Number of admins notified
        """
        details = {
            "User": f"{user_name} ({user_email})",
            "Changed at": changed_at,
        }
        if ip_address:
            details["IP Address"] = ip_address

        return self._send_security_alert(
            company_id=company_id,
            subject="Team Security: Password Changed",
            headline="Password Changed",
            message=f"<strong>{user_name}</strong> ({user_email}) has changed their password.",
            details=details,
            action_url="/settings/audit",
            action_label="View Audit Log",
            is_critical=False,  # Only sent to admins with "all" level
        )

    def notify_new_country_login(
        self,
        company_id: str,
        user_email: str,
        user_name: str,
        country: str,
        ip_address: str,
        logged_in_at: str,
    ) -> int:
        """Notify admins when a team member logs in from a new country (all events).

        Only sent if admin has securityAlertLevel = "all".

        Args:
            company_id: Company ID
            user_email: Email of user who logged in
            user_name: Display name of the user
            country: Country name
            ip_address: IP address
            logged_in_at: When login occurred (ISO format)

        Returns:
            Number of admins notified
        """
        return self._send_security_alert(
            company_id=company_id,
            subject="Team Security: Login from New Location",
            headline="New Location Login",
            message=f"<strong>{user_name}</strong> ({user_email}) logged in from a new location: <strong>{country}</strong>.",
            details={
                "User": f"{user_name} ({user_email})",
                "Country": country,
                "IP Address": ip_address,
                "Logged in at": logged_in_at,
            },
            action_url="/settings/audit",
            action_label="View Audit Log",
            is_critical=False,  # Only sent to admins with "all" level
        )

    # =========================================================================
    # Webhook Failure Notifications
    # =========================================================================

    def notify_circuit_breaker_opened(
        self,
        company_id: str,
        webhook_id: str,
        webhook_name: str,
        webhook_url: str,
        project_id: str,
        project_name: str,
        failure_count: int,
        last_error: str,
        opened_at: str,
    ) -> int:
        """Notify users with production access when a circuit breaker opens.

        Args:
            company_id: Company ID
            webhook_id: Webhook ID
            webhook_name: Webhook display name
            webhook_url: Webhook URL
            project_id: Project ID
            project_name: Project name
            failure_count: Number of consecutive failures
            last_error: Last error message
            opened_at: When circuit breaker opened (ISO format)

        Returns:
            Number of users notified
        """
        return self._send_webhook_failure_notification(
            company_id=company_id,
            subject=f"Webhook Alert: Circuit Breaker Opened - {webhook_name}",
            headline="Circuit Breaker Opened",
            message=f"The webhook <strong>{webhook_name}</strong> in project <strong>{project_name}</strong> has stopped sending notifications after {failure_count} consecutive failures.",
            details={
                "Webhook": webhook_name,
                "URL": webhook_url,
                "Project": project_name,
                "Consecutive failures": str(failure_count),
                "Last error": last_error,
                "Opened at": opened_at,
            },
            action_url=f"/projects/{project_id}/webhooks",
            action_label="View Webhook",
            notification_type=NotificationType.CIRCUIT_BREAKER,
        )

    def notify_webhook_delivery_failed(
        self,
        company_id: str,
        webhook_id: str,
        webhook_name: str,
        webhook_url: str,
        project_id: str,
        project_name: str,
        error_message: str,
        http_status: int | None,
        failed_at: str,
    ) -> int:
        """Notify users with production access when a webhook delivery fails.

        Note: Consider rate limiting this to avoid spam on repeated failures.

        Args:
            company_id: Company ID
            webhook_id: Webhook ID
            webhook_name: Webhook display name
            webhook_url: Webhook URL
            project_id: Project ID
            project_name: Project name
            error_message: Error message
            http_status: HTTP status code (if available)
            failed_at: When delivery failed (ISO format)

        Returns:
            Number of users notified
        """
        details = {
            "Webhook": webhook_name,
            "URL": webhook_url,
            "Project": project_name,
            "Error": error_message,
            "Failed at": failed_at,
        }
        if http_status:
            details["HTTP Status"] = str(http_status)

        return self._send_webhook_failure_notification(
            company_id=company_id,
            subject=f"Webhook Delivery Failed - {webhook_name}",
            headline="Webhook Delivery Failed",
            message=f"Failed to deliver notification to webhook <strong>{webhook_name}</strong> in project <strong>{project_name}</strong>.",
            details=details,
            action_url=f"/projects/{project_id}/webhooks",
            action_label="View Webhook",
            notification_type=NotificationType.WEBHOOK_FAILURE,
        )

    # =========================================================================
    # Internal Helper Methods
    # =========================================================================

    def _send_team_activity_notification(
        self,
        company_id: str,
        subject: str,
        headline: str,
        message: str,
        details: dict,
        action_url: str,
        action_label: str,
        color_theme: str = "primary",
        notification_type: NotificationType = NotificationType.TEAM_MEMBER_JOINED,
    ) -> int:
        """Send team activity notification to admins who have it enabled.

        Args:
            company_id: Company ID
            subject: Email subject
            headline: Email headline
            message: Email message (HTML allowed)
            details: Dict of details to show
            action_url: URL for action button
            action_label: Label for action button
            color_theme: Color theme (primary, success, warning, error)
            notification_type: Type of notification for in-app display

        Returns:
            Number of admins notified
        """
        # Get all admins in the company
        admins = self._get_admins(company_id)

        notified = 0
        for admin in admins:
            # Check if admin has team_activity enabled
            prefs = self._get_notification_preferences(admin)
            if not prefs.get("teamActivity", True):
                logger.debug(f"Skipping team activity notification for {admin.email} - disabled")
                continue

            # Always create in-app notification
            self._create_in_app_notification(
                user=admin,
                company_id=company_id,
                notification_type=notification_type,
                title=headline,
                message=self._strip_html(message),
                priority=NotificationPriority.MEDIUM,
                action_url=action_url,
                action_label=action_label,
                metadata=details,
            )

            # Send to external channels based on preference
            self._send_to_channels(
                user=admin,
                subject=subject,
                headline=headline,
                message=message,
                details=details,
                action_url=action_url,
                action_label=action_label,
                color_theme=color_theme,
            )
            notified += 1

        return notified

    def _send_security_alert(
        self,
        company_id: str,
        subject: str,
        headline: str,
        message: str,
        details: dict,
        action_url: str,
        action_label: str,
        is_critical: bool,
    ) -> int:
        """Send security alert to admins based on their alert level preference.

        Args:
            company_id: Company ID
            subject: Email subject
            headline: Email headline
            message: Email message (HTML allowed)
            details: Dict of details to show
            action_url: URL for action button
            action_label: Label for action button
            is_critical: If True, sent to all admins. If False, only to admins with "all" level.

        Returns:
            Number of admins notified
        """
        # Get all admins in the company
        admins = self._get_admins(company_id)

        notified = 0
        for admin in admins:
            # Check admin's security alert level
            prefs = self._get_notification_preferences(admin)
            alert_level = prefs.get("securityAlertLevel", "critical")

            # Critical events always sent, non-critical only if level is "all"
            if not is_critical and alert_level != "all":
                logger.debug(f"Skipping non-critical security alert for {admin.email} - level is {alert_level}")
                continue

            # Always create in-app notification
            self._create_in_app_notification(
                user=admin,
                company_id=company_id,
                notification_type=NotificationType.SECURITY_ALERT,
                title=headline,
                message=self._strip_html(message),
                priority=NotificationPriority.URGENT if is_critical else NotificationPriority.HIGH,
                action_url=action_url,
                action_label=action_label,
                metadata=details,
            )

            # Send to external channels based on preference
            self._send_to_channels(
                user=admin,
                subject=subject,
                headline=headline,
                message=message,
                details=details,
                action_url=action_url,
                action_label=action_label,
                color_theme="error" if is_critical else "warning",
            )
            notified += 1

        return notified

    def _send_webhook_failure_notification(
        self,
        company_id: str,
        subject: str,
        headline: str,
        message: str,
        details: dict,
        action_url: str,
        action_label: str,
        notification_type: NotificationType = NotificationType.WEBHOOK_FAILURE,
    ) -> int:
        """Send webhook failure notification to users with production access.

        Args:
            company_id: Company ID
            subject: Email subject
            headline: Email headline
            message: Email message (HTML allowed)
            details: Dict of details to show
            action_url: URL for action button
            action_label: Label for action button
            notification_type: Type of notification for in-app display

        Returns:
            Number of users notified
        """
        # Get all users with production access
        users = self._get_users_with_production_access(company_id)

        notified = 0
        for user in users:
            # Check if user has webhook_failures enabled
            prefs = self._get_notification_preferences(user)
            if not prefs.get("webhookFailures", True):
                logger.debug(f"Skipping webhook failure notification for {user.email} - disabled")
                continue

            # Always create in-app notification
            self._create_in_app_notification(
                user=user,
                company_id=company_id,
                notification_type=notification_type,
                title=headline,
                message=self._strip_html(message),
                priority=NotificationPriority.HIGH,
                action_url=action_url,
                action_label=action_label,
                metadata=details,
            )

            # Send to external channels based on preference
            self._send_to_channels(
                user=user,
                subject=subject,
                headline=headline,
                message=message,
                details=details,
                action_url=action_url,
                action_label=action_label,
                color_theme="error",
            )
            notified += 1

        return notified

    def _get_admins(self, company_id: str) -> list[User]:
        """Get all admin users in a company."""
        try:
            users = self.user_repo.list_by_company(company_id)
            return [u for u in users if u.role == "admin"]
        except Exception as e:
            logger.error(f"Failed to get admins for company {company_id}: {e}")
            return []

    def _get_users_with_production_access(self, company_id: str) -> list[User]:
        """Get all users with production environment access."""
        try:
            users = self.user_repo.list_by_company(company_id)
            return [
                u for u in users
                if u.role == "admin" or (u.environment_access and "production" in u.environment_access)
            ]
        except Exception as e:
            logger.error(f"Failed to get users with prod access for company {company_id}: {e}")
            return []

    def _get_notification_preferences(self, user: User) -> dict:
        """Get email notification preferences for a user."""
        try:
            prefs = user.preferences or {}
            notifications = prefs.get("notifications", {})
            email_prefs = notifications.get("email", {})
            return email_prefs
        except Exception:
            return {}

    def _send_notification_email(
        self,
        to_email: str,
        subject: str,
        headline: str,
        message: str,
        details: dict,
        action_url: str,
        action_label: str,
        color_theme: str = "primary",
    ) -> None:
        """Send a notification email using the standard template.

        Args:
            to_email: Recipient email
            subject: Email subject
            headline: Email headline
            message: Email message (HTML allowed)
            details: Dict of details to show as key-value pairs
            action_url: URL for action button (relative path, will be prefixed with portal URL)
            action_label: Label for action button
            color_theme: Color theme (primary, success, warning, error)
        """
        # Build details HTML
        details_html = ""
        if details:
            details_html = "<table style='margin-top: 16px; width: 100%;'>"
            for key, value in details.items():
                details_html += f"""
                <tr>
                    <td style='padding: 4px 8px 4px 0; color: #6b7280; vertical-align: top; width: 140px;'>{key}:</td>
                    <td style='padding: 4px 0; color: #1f2937;'>{value}</td>
                </tr>
                """
            details_html += "</table>"

        # Build full message with details
        full_message = f"{message}{details_html}"

        # Create and send email using standard template
        html_content = _create_email_template(
            headline=headline,
            content=full_message,
            action_url=action_url,
            action_label=action_label,
            color_theme=color_theme,
        )

        send_email(
            to_email=to_email,
            subject=f"[Lassare] {subject}",
            html_body=html_content,
        )

    def _create_in_app_notification(
        self,
        user: User,
        company_id: str,
        notification_type: NotificationType,
        title: str,
        message: str,
        priority: NotificationPriority,
        action_url: str,
        action_label: str,
        metadata: dict,
    ) -> None:
        """Create an in-app notification for the user.

        Args:
            user: User to notify
            company_id: Company ID
            notification_type: Type of notification
            title: Notification title
            message: Notification message (plain text)
            priority: Priority level
            action_url: URL for action
            action_label: Label for action
            metadata: Additional context data
        """
        try:
            notification = Notification(
                notification_id=f"notif_{secrets.token_urlsafe(16)}",
                user_id=user.user_id,
                company_id=company_id,
                type=notification_type,
                title=title,
                message=message,
                priority=priority,
                action_url=action_url,
                action_label=action_label,
                metadata=metadata,
            )
            self.notification_repo.create(notification)
            logger.debug(f"Created in-app notification for {user.email}: {title}")
        except Exception as e:
            logger.error(f"Failed to create in-app notification for {user.email}: {e}")

    def _send_to_channels(
        self,
        user: User,
        subject: str,
        headline: str,
        message: str,
        details: dict,
        action_url: str,
        action_label: str,
        color_theme: str,
    ) -> None:
        """Send notification to external channels based on user preferences.

        Supports two Slack modes:
        1. OAuth-based: Uses company's connected Slack app (preferred)
        2. Webhook-based: Uses user-provided webhook URL (legacy)

        Args:
            user: User to notify
            subject: Email subject
            headline: Email headline
            message: Email message (HTML allowed)
            details: Dict of details to show
            action_url: URL for action button
            action_label: Label for action button
            color_theme: Color theme
        """
        prefs = self._get_notification_preferences(user)

        # Get channel preferences
        # Support both old format (preferredChannel at root) and new format (in slack object)
        slack_prefs = prefs.get("slack", {})
        slack_enabled = slack_prefs.get("enabled", False)

        # Check for OAuth-based Slack (channel_id or use_dm)
        slack_channel_id = slack_prefs.get("channelId") or slack_prefs.get("channel_id")
        slack_use_dm = slack_prefs.get("useDm") or slack_prefs.get("use_dm", False)

        # Check for webhook-based Slack (legacy)
        slack_webhook_url = slack_prefs.get("webhookUrl") or slack_prefs.get("webhook_url")

        # Determine preferred channel (backward compatible)
        preferred_channel = prefs.get("preferredChannel", "email")
        if preferred_channel == "email" and slack_enabled:
            preferred_channel = "both"  # Migrate old format

        email_sent = False
        slack_sent = False

        # Send email if channel is "email" or "both"
        if preferred_channel in ("email", "both"):
            try:
                self._send_notification_email(
                    to_email=user.email,
                    subject=subject,
                    headline=headline,
                    message=message,
                    details=details,
                    action_url=action_url,
                    action_label=action_label,
                    color_theme=color_theme,
                )
                logger.info(f"Sent email notification to {user.email}: {subject}")
                email_sent = True
            except Exception as e:
                logger.error(f"Failed to send email to {user.email}: {e}")

        # Send Slack if channel is "slack" or "both"
        if preferred_channel in ("slack", "both"):
            try:
                if slack_channel_id or slack_use_dm:
                    # OAuth-based Slack (preferred)
                    self._send_slack_oauth(
                        user=user,
                        channel_id=slack_channel_id,
                        use_dm=slack_use_dm,
                        headline=headline,
                        message=self._strip_html(message),
                        details=details,
                        action_url=action_url,
                        color_theme=color_theme,
                    )
                    slack_sent = True
                    logger.info(f"Sent OAuth Slack notification for {user.email}: {headline}")
                elif slack_webhook_url:
                    # Webhook-based Slack (legacy)
                    self._send_slack_webhook(
                        webhook_url=slack_webhook_url,
                        headline=headline,
                        message=self._strip_html(message),
                        details=details,
                        action_url=action_url,
                        color_theme=color_theme,
                    )
                    slack_sent = True
                    logger.info(f"Sent webhook Slack notification for {user.email}: {headline}")
                else:
                    logger.warning(f"Slack enabled but no channel/webhook configured for {user.email}")
            except Exception as e:
                logger.error(f"Failed to send Slack notification for {user.email}: {e}")

        # Fallback logic: if only Slack was requested but failed, try email
        if preferred_channel == "slack" and not slack_sent and not email_sent:
            logger.info(f"Attempting email fallback for {user.email}")
            try:
                self._send_notification_email(
                    to_email=user.email,
                    subject=f"{subject} (Slack delivery failed)",
                    headline=headline,
                    message=f"<p style='color: #f59e0b; margin-bottom: 16px;'>⚠️ Slack delivery failed. Please check your Slack settings.</p>{message}",
                    details=details,
                    action_url=action_url,
                    action_label=action_label,
                    color_theme=color_theme,
                )
                logger.info(f"Sent fallback email to {user.email}")
            except Exception as e2:
                logger.error(f"Fallback email also failed for {user.email}: {e2}")

    def _build_slack_blocks(
        self,
        headline: str,
        message: str,
        details: dict,
        action_url: str,
        color_theme: str,
    ) -> list[dict]:
        """Build Slack Block Kit blocks for notification message.

        Args:
            headline: Message headline
            message: Message body (plain text)
            details: Dict of details to show
            action_url: URL for action button
            color_theme: Color theme (for button style)

        Returns:
            List of Slack blocks
        """
        from portal.backend.src.config import get_portal_settings

        blocks = [
            {
                "type": "header",
                "text": {
                    "type": "plain_text",
                    "text": headline,
                    "emoji": True,
                },
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": message,
                },
            },
        ]

        # Add details section if present
        if details:
            details_text = "\n".join([f"*{k}:* {v}" for k, v in details.items()])
            blocks.append({
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": details_text,
                },
            })

        # Add action button if URL provided
        if action_url:
            settings = get_portal_settings()
            full_url = f"{settings.portal_url}{action_url}" if action_url.startswith("/") else action_url

            blocks.append({
                "type": "actions",
                "elements": [
                    {
                        "type": "button",
                        "text": {
                            "type": "plain_text",
                            "text": "View in Portal",
                            "emoji": True,
                        },
                        "url": full_url,
                        "style": "primary",
                    }
                ],
            })

        return blocks

    def _send_slack_oauth(
        self,
        user: User,
        channel_id: str | None,
        use_dm: bool,
        headline: str,
        message: str,
        details: dict,
        action_url: str,
        color_theme: str,
    ) -> None:
        """Send notification via OAuth-connected Slack app.

        Uses the company's connected Slack app to post messages.

        Args:
            user: User to notify (for DM lookup and company context)
            channel_id: Slack channel ID to post to (or None if use_dm)
            use_dm: If True, send DM to user's linked Slack account
            headline: Message headline
            message: Message body (plain text)
            details: Dict of details to show
            action_url: URL for action button
            color_theme: Color theme
        """
        import json
        import os

        import boto3
        from portal.backend.src.repositories.company_repo import CompanyRepository
        from slack_sdk import WebClient

        # Get company's Slack workspace
        company_repo = CompanyRepository()
        company = company_repo.get(user.company_id)

        if not company or not company.slack_workspace_id:
            raise ValueError(f"Company {user.company_id} has no Slack workspace configured")

        workspace_id = company.slack_workspace_id

        # Get bot token from Gateway's DynamoDB table
        gateway_table_name = os.environ.get("GATEWAY_TABLE_NAME", "lassare-main-dev")
        dynamodb = boto3.resource("dynamodb")
        gateway_table = dynamodb.Table(gateway_table_name)

        response = gateway_table.get_item(
            Key={"PK": f"SLACK#{workspace_id}", "SK": "AUTH"}
        )

        workspace_auth = response.get("Item")
        if not workspace_auth:
            raise ValueError(f"No Slack auth found for workspace {workspace_id}")

        if workspace_auth.get("auth_status") != "active":
            raise ValueError(f"Slack workspace {workspace_id} is not active")

        # Get bot token from Secrets Manager
        bot_token_arn = workspace_auth.get("bot_token_arn")
        if not bot_token_arn:
            raise ValueError(f"No bot_token_arn for workspace {workspace_id}")

        secrets_client = boto3.client("secretsmanager")
        secret_response = secrets_client.get_secret_value(SecretId=bot_token_arn)
        secret_data = json.loads(secret_response["SecretString"])
        bot_token = secret_data.get("bot_token")

        if not bot_token:
            raise ValueError(f"Bot token not found in secret {bot_token_arn}")

        # Create Slack client
        client = WebClient(token=bot_token)

        # Determine target channel
        target_channel = channel_id
        if use_dm:
            # For DM, we need to find the user's Slack user ID
            # This would require looking up the user's linked Slack account
            # For now, fall back to channel_id or raise error
            if not channel_id:
                raise ValueError("DM requested but no fallback channel configured")
            logger.warning(f"DM requested for {user.email} but no Slack user ID linked, using channel")
            target_channel = channel_id

        if not target_channel:
            raise ValueError("No Slack target (channel or DM) configured")

        # Build Slack message blocks
        blocks = self._build_slack_blocks(headline, message, details, action_url, color_theme)

        # Map color theme to attachment color
        color_map = {
            "primary": "#1890ff",
            "success": "#52c41a",
            "warning": "#faad14",
            "error": "#ff4d4f",
        }
        color = color_map.get(color_theme, "#1890ff")

        # Send message
        client.chat_postMessage(
            channel=target_channel,
            text=f"{headline}: {message}",  # Fallback text
            attachments=[{"color": color, "blocks": blocks}],
        )

        logger.info(f"Sent OAuth Slack message to {target_channel} for {user.email}")

    def _send_slack_webhook(
        self,
        webhook_url: str,
        headline: str,
        message: str,
        details: dict,
        action_url: str,
        color_theme: str,
        fallback_warning: str = "",
    ) -> None:
        """Send notification to Slack webhook (legacy method).

        Args:
            webhook_url: Slack incoming webhook URL
            headline: Message headline
            message: Message body (plain text)
            details: Dict of details to show
            action_url: URL for action button
            color_theme: Color theme (maps to Slack attachment color)
            fallback_warning: Optional warning message to prepend
        """
        import httpx

        # Map color theme to Slack attachment color
        color_map = {
            "primary": "#1890ff",
            "success": "#52c41a",
            "warning": "#faad14",
            "error": "#ff4d4f",
        }
        color = color_map.get(color_theme, "#1890ff")

        # Build details text
        details_text = ""
        if details:
            details_text = "\n".join([f"*{k}:* {v}" for k, v in details.items()])

        # Build full message
        full_message = message
        if fallback_warning:
            full_message = f"{fallback_warning}\n\n{message}"

        # Build Slack payload using Block Kit
        payload = {
            "attachments": [
                {
                    "color": color,
                    "blocks": [
                        {
                            "type": "header",
                            "text": {
                                "type": "plain_text",
                                "text": headline,
                                "emoji": True,
                            },
                        },
                        {
                            "type": "section",
                            "text": {
                                "type": "mrkdwn",
                                "text": full_message,
                            },
                        },
                    ],
                }
            ]
        }

        # Add details section if present
        if details_text:
            payload["attachments"][0]["blocks"].append({
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": details_text,
                },
            })

        # Add action button if URL provided
        if action_url:
            # Build full URL
            from portal.backend.src.config import get_portal_settings
            settings = get_portal_settings()
            full_url = f"{settings.portal_url}{action_url}" if action_url.startswith("/") else action_url

            payload["attachments"][0]["blocks"].append({
                "type": "actions",
                "elements": [
                    {
                        "type": "button",
                        "text": {
                            "type": "plain_text",
                            "text": "View in Portal",
                            "emoji": True,
                        },
                        "url": full_url,
                        "style": "primary",
                    }
                ],
            })

        # Send to Slack
        with httpx.Client(timeout=10.0) as client:
            response = client.post(webhook_url, json=payload)
            response.raise_for_status()

    def _strip_html(self, html: str) -> str:
        """Strip HTML tags from a string for plain text display.

        Args:
            html: HTML string

        Returns:
            Plain text string
        """
        import re
        # Remove HTML tags
        text = re.sub(r"<[^>]+>", "", html)
        # Decode common HTML entities
        text = text.replace("&nbsp;", " ")
        text = text.replace("&amp;", "&")
        text = text.replace("&lt;", "<")
        text = text.replace("&gt;", ">")
        text = text.replace("&quot;", '"')
        return text.strip()


# Singleton instance
admin_notification_service = AdminNotificationService()
