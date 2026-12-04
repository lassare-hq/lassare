"""
Approver Verification Service

Verification flow for approvers.
Creates VerifiedEmail records for company-level email verification.

Key Features:
- Send verification to all configured channels (email, Slack)
- Generate secure verification tokens (7-day expiry)
- Track per-channel verification status
- Handle verification callbacks (email links, Slack buttons)
- Create company-level VerifiedEmail records

"""

import logging
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode

from jose import JWTError, jwt
from portal.backend.src.config import get_portal_settings
from portal.backend.src.models.approver import (
    Approver,
    ApproverStatus,
    ChannelType,
)
from portal.backend.src.models.verified_email import VerificationMethod
from portal.backend.src.repositories.verified_email_repo import VerifiedEmailRepository
from portal.backend.src.services.activity_service import activity_service
from portal.backend.src.services.approver_service import (
    InvalidStatusTransitionError,
    get_approver_service,
)
from portal.backend.src.services.email_service import _create_email_template, send_email

logger = logging.getLogger(__name__)
settings = get_portal_settings()

# Verification token expiry
VERIFICATION_EXPIRY_DAYS = 7

# JWT algorithm for verification tokens
JWT_ALGORITHM = "HS256"


class VerificationTokenError(Exception):
    """Raised when verification token is invalid or expired."""

    pass


class ApproverVerificationService:
    """
    Handles approver verification flow.

    Sends verification messages to all configured channels and processes callbacks.
    Also creates company-level VerifiedEmail records when emails are verified.
    """

    def __init__(self) -> None:
        self.approver_service = get_approver_service()
        self.verified_email_repo = VerifiedEmailRepository()

    # ========================================================================
    # Send Verification
    # ========================================================================

    def send_verification(
        self,
        company_id: str,
        approver_id: str,
        company_name: str,
    ) -> dict[str, Any]:
        """
        Send verification to all channels for an approver.

        For person approvers: Sends verification emails/Slack messages.
        For system approvers: Use verify_system_approver() with webhook test instead.

        Args:
            company_id: Company ID
            approver_id: Approver ID
            company_name: Company name for email templates

        Returns:
            Dict with channel send results

        Raises:
            ApproverNotFoundError: If approver not found
            InvalidStatusTransitionError: If verification cannot be sent
        """
        # Check if this is a system approver - they verify via webhook test
        approver = self.approver_service.get_approver(company_id, approver_id)
        if approver.is_system():
            raise InvalidStatusTransitionError(
                "System approvers are verified via webhook test, not email/Slack verification. "
                "Use the 'Test Webhook' button to verify this approver."
            )

        # Initiate verification (updates status to pending_verify)
        approver = self.approver_service.initiate_verification(company_id, approver_id)

        results = {
            "approver_id": approver_id,
            "channels_sent": [],
            "channels_failed": [],
            "verification_expires_at": approver.verification_expires_at,
        }

        # Send to each channel
        for i, channel in enumerate(approver.channels):
            channel_type = channel.get("type")

            try:
                if channel_type == ChannelType.EMAIL.value:
                    self._send_email_verification(
                        approver=approver,
                        channel_index=i,
                        channel=channel,
                        company_name=company_name,
                    )
                    results["channels_sent"].append({
                        "index": i,
                        "type": channel_type,
                        "target": channel.get("email"),
                    })

                elif channel_type == ChannelType.SLACK_USER.value:
                    self._send_slack_user_verification(
                        approver=approver,
                        channel_index=i,
                        channel=channel,
                        company_name=company_name,
                    )
                    results["channels_sent"].append({
                        "index": i,
                        "type": channel_type,
                        "target": channel.get("slack_user_id"),
                    })

                elif channel_type == ChannelType.SLACK_CHANNEL.value:
                    self._send_slack_channel_verification(
                        approver=approver,
                        channel_index=i,
                        channel=channel,
                        company_name=company_name,
                    )
                    results["channels_sent"].append({
                        "index": i,
                        "type": channel_type,
                        "target": channel.get("slack_channel_id"),
                    })

                # Microsoft Teams channels (auto-verified like Slack)
                elif channel_type == ChannelType.TEAMS_USER.value:
                    self._send_teams_user_verification(
                        approver=approver,
                        channel_index=i,
                        channel=channel,
                        company_name=company_name,
                    )
                    results["channels_sent"].append({
                        "index": i,
                        "type": channel_type,
                        "target": channel.get("teams_user_id") or channel.get("teamsUserId"),
                    })

                elif channel_type == ChannelType.TEAMS_CHANNEL.value:
                    self._send_teams_channel_verification(
                        approver=approver,
                        channel_index=i,
                        channel=channel,
                        company_name=company_name,
                    )
                    results["channels_sent"].append({
                        "index": i,
                        "type": channel_type,
                        "target": channel.get("teams_channel_id") or channel.get("teamsChannelId"),
                    })

            except Exception as e:
                logger.error(
                    f"Failed to send verification to channel {i}",
                    extra={
                        "company_id": company_id,
                        "approver_id": approver_id,
                        "channel_index": i,
                        "channel_type": channel_type,
                        "error": str(e),
                    },
                    exc_info=True,
                )
                results["channels_failed"].append({
                    "index": i,
                    "type": channel_type,
                    "error": str(e),
                })

        logger.info(
            f"Sent verification to {len(results['channels_sent'])} channels for approver {approver_id}",
            extra={
                "company_id": company_id,
                "approver_id": approver_id,
                "channels_sent": len(results["channels_sent"]),
                "channels_failed": len(results["channels_failed"]),
            },
        )

        return results

    def _send_email_verification(
        self,
        approver: Approver,
        channel_index: int,
        channel: dict[str, Any],
        company_name: str,
    ) -> None:
        """
        Send email verification to an approver.

        Args:
            approver: Approver instance
            channel_index: Index of channel in channels array
            channel: Channel configuration
            company_name: Company name for email template
        """
        email = channel.get("email")
        token = self._generate_verification_token(
            company_id=approver.company_id,
            approver_id=approver.approver_id,
            channel_index=channel_index,
            channel_type=ChannelType.EMAIL.value,
        )

        # Build verification URL
        verification_url = self._build_verification_url(token)

        # Send email
        subject = f"[Lassare] You've been added as an approver for {company_name}"
        html_body = self._render_verification_email(
            display_name=approver.display_name,
            company_name=company_name,
            verification_url=verification_url,
            expires_at=approver.verification_expires_at,
        )

        send_email(
            to_email=email,
            subject=subject,
            html_body=html_body,
            company_id=approver.company_id,  # Use custom domain if configured
        )

        logger.info(
            f"Sent email verification to {email}",
            extra={
                "company_id": approver.company_id,
                "approver_id": approver.approver_id,
                "email": email,
            },
        )

    def _send_slack_user_verification(
        self,
        approver: Approver,
        channel_index: int,
        channel: dict[str, Any],
        company_name: str,
    ) -> None:
        """
        Handle Slack user verification.

        Slack channels are auto-verified because:
        1. Gateway (Feature 001) handles all Slack messaging via its Slack app
        2. Workspace admin already authorized the Slack app installation
        3. Slack user IDs are validated by Slack's API
        4. Verification happens implicitly when Gateway successfully delivers first message

        This method marks the channel as verified immediately.

        Args:
            approver: Approver instance
            channel_index: Index of channel in channels array
            channel: Channel configuration
            company_name: Company name (unused, kept for interface consistency)
        """
        slack_user_id = channel.get("slack_user_id")
        slack_workspace_id = channel.get("slack_workspace_id")

        # Slack channels are auto-verified - Gateway handles actual delivery
        # Mark as verified immediately since Slack app authorization already validates access
        self.approver_service.verify_channel(
            company_id=approver.company_id,
            approver_id=approver.approver_id,
            channel_index=channel_index,
        )

        logger.info(
            f"Auto-verified Slack user channel for {slack_user_id}",
            extra={
                "company_id": approver.company_id,
                "approver_id": approver.approver_id,
                "slack_user_id": slack_user_id,
                "slack_workspace_id": slack_workspace_id,
                "auto_verified": True,
            },
        )

    def _send_slack_channel_verification(
        self,
        approver: Approver,
        channel_index: int,
        channel: dict[str, Any],
        company_name: str,
    ) -> None:
        """
        Handle Slack channel verification.

        Slack channels are auto-verified because:
        1. Gateway (Feature 001) handles all Slack messaging via its Slack app
        2. Workspace admin already authorized the Slack app installation
        3. Channel IDs are validated by Slack's API
        4. Verification happens implicitly when Gateway successfully delivers first message

        This method marks the channel as verified immediately.

        Args:
            approver: Approver instance
            channel_index: Index of channel in channels array
            channel: Channel configuration
            company_name: Company name (unused, kept for interface consistency)
        """
        slack_channel_id = channel.get("slack_channel_id")
        slack_workspace_id = channel.get("slack_workspace_id")

        # Slack channels are auto-verified - Gateway handles actual delivery
        # Mark as verified immediately since Slack app authorization already validates access
        self.approver_service.verify_channel(
            company_id=approver.company_id,
            approver_id=approver.approver_id,
            channel_index=channel_index,
        )

        logger.info(
            f"Auto-verified Slack channel for {slack_channel_id}",
            extra={
                "company_id": approver.company_id,
                "approver_id": approver.approver_id,
                "slack_channel_id": slack_channel_id,
                "slack_workspace_id": slack_workspace_id,
                "auto_verified": True,
            },
        )

    # ========================================================================
    # Microsoft Teams Verification
    # ========================================================================

    def _send_teams_user_verification(
        self,
        approver: Approver,
        channel_index: int,
        channel: dict[str, Any],
        company_name: str,
    ) -> None:
        """
        Handle Microsoft Teams user (DM) verification.

        Teams channels are auto-verified because:
        1. Gateway (Feature 001) will handle all Teams messaging via its Teams app
        2. Tenant admin already authorized the Teams app installation
        3. Azure AD user IDs are validated by Microsoft's API
        4. Verification happens implicitly when Gateway successfully delivers first message

        This method marks the channel as verified immediately.

        Args:
            approver: Approver instance
            channel_index: Index of channel in channels array
            channel: Channel configuration
            company_name: Company name (unused, kept for interface consistency)
        """
        teams_user_id = channel.get("teams_user_id") or channel.get("teamsUserId")
        teams_tenant_id = channel.get("teams_tenant_id") or channel.get("teamsTenantId")

        # Teams channels are auto-verified - Gateway handles actual delivery
        # Mark as verified immediately since Teams app authorization already validates access
        self.approver_service.verify_channel(
            company_id=approver.company_id,
            approver_id=approver.approver_id,
            channel_index=channel_index,
        )

        logger.info(
            f"Auto-verified Teams user channel for {teams_user_id}",
            extra={
                "company_id": approver.company_id,
                "approver_id": approver.approver_id,
                "teams_user_id": teams_user_id,
                "teams_tenant_id": teams_tenant_id,
                "auto_verified": True,
            },
        )

    def _send_teams_channel_verification(
        self,
        approver: Approver,
        channel_index: int,
        channel: dict[str, Any],
        company_name: str,
    ) -> None:
        """
        Handle Microsoft Teams channel verification.

        Teams channels are auto-verified because:
        1. Gateway (Feature 001) will handle all Teams messaging via its Teams app
        2. Tenant admin already authorized the Teams app installation
        3. Teams channel IDs are validated by Microsoft's API
        4. Verification happens implicitly when Gateway successfully delivers first message

        This method marks the channel as verified immediately.

        Args:
            approver: Approver instance
            channel_index: Index of channel in channels array
            channel: Channel configuration
            company_name: Company name (unused, kept for interface consistency)
        """
        teams_channel_id = channel.get("teams_channel_id") or channel.get("teamsChannelId")
        teams_team_id = channel.get("teams_team_id") or channel.get("teamsTeamId")
        teams_tenant_id = channel.get("teams_tenant_id") or channel.get("teamsTenantId")

        # Teams channels are auto-verified - Gateway handles actual delivery
        # Mark as verified immediately since Teams app authorization already validates access
        self.approver_service.verify_channel(
            company_id=approver.company_id,
            approver_id=approver.approver_id,
            channel_index=channel_index,
        )

        logger.info(
            f"Auto-verified Teams channel for {teams_channel_id}",
            extra={
                "company_id": approver.company_id,
                "approver_id": approver.approver_id,
                "teams_channel_id": teams_channel_id,
                "teams_team_id": teams_team_id,
                "teams_tenant_id": teams_tenant_id,
                "auto_verified": True,
            },
        )

    # ========================================================================
    # Verification Callbacks
    # ========================================================================

    def verify_email_token(self, token: str) -> dict[str, Any]:
        """
        Verify an email verification token.

        Called when user clicks verification link in email.

        Args:
            token: JWT verification token

        Returns:
            Result dict with approver details

        Raises:
            VerificationTokenError: If token is invalid or expired
        """
        payload = self._decode_verification_token(token)

        company_id = payload["company_id"]
        approver_id = payload["approver_id"]
        channel_index = payload["channel_index"]

        # Verify the channel
        approver = self.approver_service.verify_channel(
            company_id=company_id,
            approver_id=approver_id,
            channel_index=channel_index,
        )

        # Create company-level VerifiedEmail record
        # This enables email reuse across approvers without re-verification
        channel = approver.channels[channel_index] if channel_index < len(approver.channels) else None
        if channel and channel.get("type") == ChannelType.EMAIL.value:
            email = channel.get("email")
            if email:
                try:
                    _, was_created = self.verified_email_repo.create_if_not_exists(
                        company_id=company_id,
                        email=email,
                        verified_by=approver.created_by,
                        verification_method=VerificationMethod.LINK_CLICK,
                        first_approver_id=approver_id,
                    )
                    logger.info(
                        "Created/updated company-level VerifiedEmail record",
                        extra={
                            "company_id": company_id,
                            "email": email,
                            "approver_id": approver_id,
                        },
                    )
                    # Log audit event if newly created (not already existing)
                    if was_created:
                        activity_service.log_verified_email_added(
                            company_id=company_id,
                            user_id="system",
                            user_email=email,  # The email being verified
                            verified_email=email,
                            verification_method="link_click",
                            approver_id=approver_id,
                        )
                except Exception as e:
                    # Don't fail the verification if VerifiedEmail creation fails
                    logger.warning(
                        f"Failed to create VerifiedEmail record: {e}",
                        extra={"company_id": company_id, "email": email},
                    )

        logger.info(
            f"Verified email for approver {approver_id}",
            extra={
                "company_id": company_id,
                "approver_id": approver_id,
                "channel_index": channel_index,
            },
        )

        return {
            "success": True,
            "company_id": company_id,
            "approver_id": approver_id,
            "display_name": approver.display_name,
            "status": approver.status.value,
            "environment_id": approver.environment_id,
            "all_channels_verified": approver.all_channels_verified(),
        }

    def handle_slack_verification_callback(
        self,
        token: str,
        action: str,  # "accept" or "decline"
    ) -> dict[str, Any]:
        """
        Handle Slack button callback for verification.

        Args:
            token: JWT verification token
            action: "accept" or "decline"

        Returns:
            Result dict

        Raises:
            VerificationTokenError: If token is invalid or expired
        """
        payload = self._decode_verification_token(token)

        company_id = payload["company_id"]
        approver_id = payload["approver_id"]
        channel_index = payload["channel_index"]

        if action == "accept":
            approver = self.approver_service.verify_channel(
                company_id=company_id,
                approver_id=approver_id,
                channel_index=channel_index,
            )

            logger.info(
                f"Slack verification accepted for approver {approver_id}",
                extra={
                    "company_id": company_id,
                    "approver_id": approver_id,
                    "channel_index": channel_index,
                },
            )

            return {
                "success": True,
                "action": "accepted",
                "approver_id": approver_id,
                "status": approver.status.value,
                "all_channels_verified": approver.all_channels_verified(),
            }

        elif action == "decline":
            approver = self.approver_service.decline_verification(
                company_id=company_id,
                approver_id=approver_id,
            )

            logger.info(
                f"Slack verification declined for approver {approver_id}",
                extra={
                    "company_id": company_id,
                    "approver_id": approver_id,
                },
            )

            return {
                "success": True,
                "action": "declined",
                "approver_id": approver_id,
                "status": approver.status.value,
            }

        else:
            raise ValueError(f"Invalid action: {action}")

    # ========================================================================
    # System Approver Verification
    # ========================================================================

    def verify_system_approver(
        self,
        company_id: str,
        approver_id: str,
        webhook_test_success: bool,
        webhook_response_code: int | None = None,
        webhook_error: str | None = None,
    ) -> dict[str, Any]:
        """
        Verify a system approver via webhook test result.

        System approvers are verified when their webhook can successfully receive
        a test payload. This method is called after the webhook test completes.

        Args:
            company_id: Company ID
            approver_id: Approver ID
            webhook_test_success: Whether the webhook test succeeded
            webhook_response_code: HTTP response code from webhook test
            webhook_error: Error message if webhook test failed

        Returns:
            Result dict with verification status

        Raises:
            ApproverNotFoundError: If approver not found
            InvalidStatusTransitionError: If approver is not a system approver
        """
        approver = self.approver_service.get_approver(company_id, approver_id)

        # Validate this is a system approver
        if not approver.is_system():
            raise InvalidStatusTransitionError(
                f"Approver '{approver_id}' is a person approver. "
                f"Person approvers are verified via email/Slack confirmation."
            )

        if webhook_test_success:
            # Mark system approver as verified
            now = datetime.now(UTC).isoformat()
            updated = self.approver_service.repo.update_status(
                company_id=company_id,
                approver_id=approver_id,
                new_status=ApproverStatus.VERIFIED,
                verified_at=now,
            )

            logger.info(
                f"System approver {approver_id} verified via webhook test",
                extra={
                    "company_id": company_id,
                    "approver_id": approver_id,
                    "webhook_id": approver.webhook_id,
                    "response_code": webhook_response_code,
                },
            )

            return {
                "success": True,
                "approver_id": approver_id,
                "status": updated.status.value,
                "message": "System approver verified successfully",
            }
        else:
            logger.warning(
                f"System approver {approver_id} webhook test failed",
                extra={
                    "company_id": company_id,
                    "approver_id": approver_id,
                    "webhook_id": approver.webhook_id,
                    "response_code": webhook_response_code,
                    "error": webhook_error,
                },
            )

            return {
                "success": False,
                "approver_id": approver_id,
                "status": approver.status.value,
                "message": f"Webhook test failed: {webhook_error or 'Unknown error'}",
                "response_code": webhook_response_code,
            }

    # ========================================================================
    # Token Management
    # ========================================================================

    def _generate_verification_token(
        self,
        company_id: str,
        approver_id: str,
        channel_index: int,
        channel_type: str,
    ) -> str:
        """
        Generate a JWT verification token.

        Args:
            company_id: Company ID
            approver_id: Approver ID
            channel_index: Channel index
            channel_type: Channel type (email, slack_user, slack_channel)

        Returns:
            JWT token string
        """
        now = datetime.now(UTC)
        expires_at = now + timedelta(days=VERIFICATION_EXPIRY_DAYS)

        payload = {
            "company_id": company_id,
            "approver_id": approver_id,
            "channel_index": channel_index,
            "channel_type": channel_type,
            "iat": int(now.timestamp()),
            "exp": int(expires_at.timestamp()),
            "jti": secrets.token_urlsafe(16),  # Unique token ID
        }

        # Use JWT secret from settings (or Cognito signing key)
        secret = getattr(settings, "jwt_secret", "approver-verification-secret")

        return jwt.encode(payload, secret, algorithm=JWT_ALGORITHM)

    def _decode_verification_token(self, token: str) -> dict[str, Any]:
        """
        Decode and validate a verification token.

        Args:
            token: JWT token string

        Returns:
            Decoded payload

        Raises:
            VerificationTokenError: If token is invalid or expired
        """
        try:
            secret = getattr(settings, "jwt_secret", "approver-verification-secret")

            payload = jwt.decode(
                token,
                secret,
                algorithms=[JWT_ALGORITHM],
                options={"require": ["exp", "company_id", "approver_id", "channel_index"]},
            )

            return payload

        except JWTError as e:
            error_msg = str(e).lower()
            if "expired" in error_msg:
                raise VerificationTokenError("Verification link has expired")
            raise VerificationTokenError(f"Invalid verification token: {e}")

    def _build_verification_url(self, token: str) -> str:
        """
        Build the verification URL for email links.

        Args:
            token: JWT verification token

        Returns:
            Full verification URL
        """
        import os
        # Use API_URL for verification endpoint (backend handles verification)
        base_url = os.getenv("API_URL", "https://portal-api-dev.lassare.com")
        params = urlencode({"token": token})
        return f"{base_url}/v1/approvers/verify?{params}"

    # ========================================================================
    # Email Templates
    # ========================================================================

    def _render_verification_email(
        self,
        display_name: str,
        company_name: str,
        verification_url: str,
        expires_at: str | None,
    ) -> str:
        """
        Render the verification email HTML using standard Lassare branding.

        Args:
            display_name: Approver display name
            company_name: Company name
            verification_url: Verification link URL
            expires_at: Expiry timestamp

        Returns:
            HTML email body
        """
        # Format expiry
        expiry_text = "7 days"
        if expires_at:
            try:
                dt = datetime.fromisoformat(expires_at.replace("Z", "+00:00"))
                expiry_text = dt.strftime("%B %d, %Y at %I:%M %p UTC")
            except ValueError:
                pass

        # Use standard Lassare email template
        # Note: Staging badge removed - email verification is company-wide.
        # Environment badges are shown on actual approval requests instead (Feature 001).
        content_html = f"""
            <p>Hi {display_name},</p>

            <p><strong>{company_name}</strong> has added you as an approver in the Lassare system.
            You'll receive approval requests for business decisions via email.</p>

            <div class="info-box">
                <p style="margin: 0;"><strong>What's next?</strong></p>
                <p style="margin: 10px 0 0 0;">Click the button below to verify your email address. Once verified, you'll be able to receive and respond to approval requests.</p>
            </div>

            <p style="margin-top: 30px; font-size: 14px; color: #595959;">
                This verification link expires on <strong>{expiry_text}</strong>.
            </p>

            <p style="font-size: 13px; color: #8c8c8c;">
                If you didn't expect this email or have questions, contact {company_name} directly.
            </p>
        """

        return _create_email_template(
            title="Approver Verification",
            content_html=content_html,
            theme="primary",
            cta_button={"text": "Verify Email Address", "url": verification_url},
            footer_type="external",  # External approvers, not portal users
        )


# Singleton instance
_verification_service: ApproverVerificationService | None = None


def get_approver_verification_service() -> ApproverVerificationService:
    """Get singleton ApproverVerificationService instance."""
    global _verification_service
    if _verification_service is None:
        _verification_service = ApproverVerificationService()
    return _verification_service
