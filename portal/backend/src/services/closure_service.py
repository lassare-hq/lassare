"""
Closure Service

Account closure business logic.

Handles:
- Closure initiation with validation
- Closure cancellation
- Deletion cascade execution
"""

import logging
from datetime import UTC, datetime, timedelta

import boto3
from botocore.exceptions import ClientError
from portal.backend.src.config import get_portal_settings
from portal.backend.src.models.company import Company, CompanyStatus
from portal.backend.src.repositories.company_repo import CompanyRepository
from portal.backend.src.repositories.user_repo import UserRepository
from portal.backend.src.utils.exceptions import (
    AuthorizationError,
    NotFoundError,
    ValidationError,
)

logger = logging.getLogger(__name__)
settings = get_portal_settings()

# Grace period configuration
CLOSURE_GRACE_PERIOD_DAYS = 30


class ClosureService:
    """
    Service for account closure operations.

    Provides business logic for:
    - Validating closure prerequisites
    - Initiating closure with password verification
    - Cancelling pending closure
    - Processing deletion cascade
    """

    def __init__(self):
        """Initialize closure service."""
        self.company_repo = CompanyRepository()
        self.user_repo = UserRepository()
        self.cognito_client = boto3.client(
            "cognito-idp",
            region_name=settings.aws_region,
        )

    def validate_closure_requirements(self, company_id: str) -> dict:
        """
        Check if company can initiate closure.

        Validates:
        - Company exists and is active
        - Not already pending closure
        - Not suspended

        Args:
            company_id: Company ID

        Returns:
            Dict with:
            - can_close: bool
            - error: Optional error message

        Raises:
            NotFoundError: If company not found
        """
        company = self.company_repo.get(company_id)
        if not company:
            raise NotFoundError(f"Company not found: {company_id}")

        can_close, error = company.can_initiate_closure()

        return {
            "can_close": can_close,
            "error": error,
            "company_name": company.company_name,
            "user_count": self._get_user_count(company_id),
        }

    def _get_user_count(self, company_id: str) -> int:
        """Get number of users in company."""
        try:
            users = self.user_repo.list_by_company(company_id)
            return len(users)
        except Exception:
            return 0

    def verify_password(self, user_id: str, password: str) -> bool:
        """
        Verify user password against Cognito.

        Args:
            user_id: Cognito user ID (sub)
            password: Password to verify

        Returns:
            True if password is valid, False otherwise
        """
        try:
            # Get user's email from Cognito
            user = self.cognito_client.admin_get_user(
                UserPoolId=settings.cognito_user_pool_id,
                Username=user_id,
            )

            email = None
            for attr in user.get("UserAttributes", []):
                if attr["Name"] == "email":
                    email = attr["Value"]
                    break

            if not email:
                logger.warning(f"Could not find email for user {user_id}")
                return False

            # Attempt to authenticate with password
            self.cognito_client.admin_initiate_auth(
                UserPoolId=settings.cognito_user_pool_id,
                ClientId=settings.cognito_client_id,
                AuthFlow="ADMIN_USER_PASSWORD_AUTH",
                AuthParameters={
                    "USERNAME": email,
                    "PASSWORD": password,
                },
            )

            return True

        except ClientError as e:
            error_code = e.response.get("Error", {}).get("Code", "")
            if error_code in ("NotAuthorizedException", "UserNotFoundException"):
                logger.info(f"Password verification failed for user {user_id}: {error_code}")
                return False
            logger.error(f"Cognito error during password verification: {e}")
            return False
        except Exception as e:
            logger.error(f"Failed to verify password: {e}", exc_info=True)
            return False

    def initiate_closure(
        self,
        company_id: str,
        admin_user_id: str,
        cognito_user_id: str,
        password: str,
        company_name_confirmation: str,
        reason: str | None = None,
    ) -> Company:
        """
        Initiate account closure.

        Validates:
        - User is company owner
        - Password is correct
        - Company name matches exactly
        - Company can be closed

        Args:
            company_id: Company ID
            admin_user_id: Portal user ID (for owner check)
            cognito_user_id: Cognito user ID (for password verification)
            password: Admin's password for verification
            company_name_confirmation: Company name (must match exactly)
            reason: Optional reason for closure

        Returns:
            Updated company with pending_closure status

        Raises:
            NotFoundError: If company not found
            AuthorizationError: If user is not owner
            ValidationError: If password or company name incorrect
            ValidationError: If company cannot be closed
        """
        # Fetch company
        company = self.company_repo.get(company_id)
        if not company:
            raise NotFoundError(f"Company not found: {company_id}")

        # Verify user is company owner
        logger.info(f"Checking owner: admin_user_id={admin_user_id!r}, company.owner_user_id={company.owner_user_id!r}")
        if company.owner_user_id != admin_user_id:
            logger.error(f"User is not owner: user_id={admin_user_id!r}, owner_user_id={company.owner_user_id!r}")
            raise AuthorizationError(f"Only the company owner can close accounts (you={admin_user_id}, owner={company.owner_user_id})")

        # Validate closure requirements
        can_close, error = company.can_initiate_closure()
        if not can_close:
            raise ValidationError(error or "Account cannot be closed")

        # Verify password - use Cognito user ID
        if not self.verify_password(cognito_user_id, password):
            raise ValidationError("Incorrect password")

        # Verify company name matches exactly
        if company_name_confirmation != company.company_name:
            raise ValidationError(
                f"Company name does not match. Expected: {company.company_name}"
            )

        # Calculate effective date (30 days from now)
        effective_date = datetime.now(UTC) + timedelta(days=CLOSURE_GRACE_PERIOD_DAYS)
        effective_at = effective_date.isoformat()

        # Update company status
        updated_company = self.company_repo.initiate_closure(
            company_id=company_id,
            user_id=admin_user_id,
            effective_at=effective_at,
            reason=reason,
        )

        logger.info(
            f"Account closure initiated for {company_id}",
            extra={
                "company_id": company_id,
                "user_id": admin_user_id,
                "effective_at": effective_at,
            },
        )

        return updated_company

    def cancel_closure(
        self,
        company_id: str,
        admin_user_id: str,
    ) -> Company:
        """
        Cancel pending account closure.

        Args:
            company_id: Company ID
            admin_user_id: User ID cancelling closure

        Returns:
            Updated company with active status

        Raises:
            NotFoundError: If company not found
            AuthorizationError: If user is not admin
            ValidationError: If company is not pending closure
        """
        # Fetch company
        company = self.company_repo.get(company_id)
        if not company:
            raise NotFoundError(f"Company not found: {company_id}")

        # Verify user is company owner
        if company.owner_user_id != admin_user_id:
            logger.error(f"User is not owner: user_id={admin_user_id}, owner_user_id={company.owner_user_id}")
            raise AuthorizationError("Only the company owner can cancel closure")

        # Validate company is pending closure
        if company.status != CompanyStatus.PENDING_CLOSURE:
            raise ValidationError("Account is not pending closure")

        # Cancel closure
        updated_company = self.company_repo.cancel_closure(company_id)

        logger.info(
            f"Account closure cancelled for {company_id}",
            extra={
                "company_id": company_id,
                "user_id": admin_user_id,
            },
        )

        return updated_company

    def get_closure_status(self, company_id: str) -> dict:
        """
        Get closure status for company.

        Args:
            company_id: Company ID

        Returns:
            Dict with:
            - is_pending_closure: bool
            - closure_requested_at: Optional timestamp
            - closure_effective_at: Optional timestamp
            - days_until_deletion: Optional int
            - closure_requested_by: Optional user ID
        """
        company = self.company_repo.get(company_id)
        if not company:
            raise NotFoundError(f"Company not found: {company_id}")

        return {
            "is_pending_closure": company.is_pending_closure(),
            "closure_requested_at": company.closure_requested_at,
            "closure_effective_at": company.closure_effective_at,
            "days_until_deletion": company.get_days_until_deletion(),
            "closure_requested_by": company.closure_requested_by,
            "closure_reason": company.closure_reason,
        }

    def process_pending_closures(self) -> list[str]:
        """
        Process all pending closures whose grace period has expired.

        Called by the daily Lambda job.

        Returns:
            List of company IDs that were deleted
        """
        now = datetime.now(UTC).isoformat()

        # Get companies with expired grace period
        pending_companies = self.company_repo.list_pending_closures(
            effective_before=now
        )

        deleted_ids = []
        for company in pending_companies:
            try:
                self._execute_deletion_cascade(company_id=company.company_id)
                deleted_ids.append(company.company_id)
            except Exception as e:
                logger.error(
                    f"Failed to delete company {company.company_id}: {e}",
                    exc_info=True,
                )

        logger.info(
            f"Processed {len(deleted_ids)} pending closures",
            extra={"deleted_count": len(deleted_ids), "deleted_ids": deleted_ids},
        )

        return deleted_ids

    def _execute_deletion_cascade(self, company_id: str) -> None:
        """
        Execute permanent deletion cascade.

        Deletion order:
        1. Delete API keys
        2. Delete approvers and policies
        3. Delete projects and webhooks
        4. Delete invitations
        5. Delete usage metrics
        6. Delete users (including Cognito)
        7. Mark company as deleted

        Args:
            company_id: Company ID to delete
        """
        logger.info(f"Starting deletion cascade for {company_id}")

        # 1. Delete API keys
        self._delete_api_keys(company_id)

        # 2. Delete approvers and policies
        self._delete_approvers_and_policies(company_id)

        # 3. Delete projects and webhooks
        self._delete_projects_and_webhooks(company_id)

        # 4. Delete invitations
        self._delete_invitations(company_id)

        # 5. Delete usage metrics
        self._delete_usage_metrics(company_id)

        # 6. Delete users (including Cognito)
        self._delete_users(company_id)

        # 7. Mark company as deleted (retain record for audit)
        self.company_repo.mark_deleted(company_id)

        logger.info(f"Completed deletion cascade for {company_id}")

    def _delete_api_keys(self, company_id: str) -> None:
        """Delete all API keys for company."""
        try:
            from portal.backend.src.repositories.api_key_repository import ApiKeyRepository

            repo = ApiKeyRepository()
            keys = repo.list_by_company(company_id)
            for key in keys:
                repo.delete(company_id, key.key_id)
            logger.info(f"Deleted {len(keys)} API keys for {company_id}")
        except Exception as e:
            logger.error(f"Failed to delete API keys for {company_id}: {e}")

    def _delete_approvers_and_policies(self, company_id: str) -> None:
        """Delete all approvers and policies for company."""
        try:
            from portal.backend.src.repositories.approver_repository import ApproverRepository
            from portal.backend.src.repositories.policy_repository import PolicyRepository

            # Delete policies first (they reference approvers)
            policy_repo = PolicyRepository()
            policies = policy_repo.list_by_company(company_id)
            for policy in policies:
                policy_repo.delete(company_id, policy.policy_id)
            logger.info(f"Deleted {len(policies)} policies for {company_id}")

            # Then delete approvers
            approver_repo = ApproverRepository()
            approvers = approver_repo.list_by_company(company_id, include_removed=True)
            for approver in approvers:
                approver_repo.delete(company_id, approver.approver_id)
            logger.info(f"Deleted {len(approvers)} approvers for {company_id}")
        except Exception as e:
            logger.error(f"Failed to delete approvers/policies for {company_id}: {e}")

    def _delete_projects_and_webhooks(self, company_id: str) -> None:
        """Delete all projects and webhooks for company."""
        try:
            from portal.backend.src.repositories.project_repository import ProjectRepository
            from portal.backend.src.repositories.webhook_repository import WebhookRepository

            # Delete webhooks first
            webhook_repo = WebhookRepository()
            webhooks = webhook_repo.list_by_company(company_id)
            for webhook in webhooks:
                webhook_repo.delete(company_id, webhook.webhook_id)
            logger.info(f"Deleted {len(webhooks)} webhooks for {company_id}")

            # Then delete projects
            project_repo = ProjectRepository()
            projects = project_repo.list_by_company(company_id)
            for project in projects:
                project_repo.delete(company_id, project.project_id)
            logger.info(f"Deleted {len(projects)} projects for {company_id}")
        except Exception as e:
            logger.error(f"Failed to delete projects/webhooks for {company_id}: {e}")

    def _delete_invitations(self, company_id: str) -> None:
        """Delete all pending invitations for company."""
        try:
            from portal.backend.src.repositories.invitation_repository import InvitationRepository

            repo = InvitationRepository()
            invitations = repo.list_by_company(company_id)
            for invite in invitations:
                repo.delete(company_id, invite.invitation_id)
            logger.info(f"Deleted {len(invitations)} invitations for {company_id}")
        except Exception as e:
            logger.error(f"Failed to delete invitations for {company_id}: {e}")

    def _delete_usage_metrics(self, company_id: str) -> None:
        """Delete usage metrics for company."""
        try:
            from portal.backend.src.repositories.usage_repository import UsageRepository

            repo = UsageRepository()
            repo.delete_all_for_company(company_id)
            logger.info(f"Deleted usage metrics for {company_id}")
        except Exception as e:
            logger.error(f"Failed to delete usage metrics for {company_id}: {e}")

    def _delete_users(self, company_id: str) -> None:
        """Delete all users for company (including Cognito users)."""
        try:
            users = self.user_repo.list_by_company(company_id)

            for user in users:
                # First, sign out user globally to invalidate all tokens
                try:
                    self.cognito_client.admin_user_global_sign_out(
                        UserPoolId=settings.cognito_user_pool_id,
                        Username=user.user_id,
                    )
                    logger.info(f"Signed out user {user.user_id} globally")
                except ClientError as e:
                    error_code = e.response.get("Error", {}).get("Code", "")
                    if error_code != "UserNotFoundException":
                        logger.warning(f"Failed to sign out Cognito user {user.user_id}: {e}")

                # Then delete from Cognito
                try:
                    self.cognito_client.admin_delete_user(
                        UserPoolId=settings.cognito_user_pool_id,
                        Username=user.user_id,
                    )
                except ClientError as e:
                    error_code = e.response.get("Error", {}).get("Code", "")
                    if error_code != "UserNotFoundException":
                        logger.warning(f"Failed to delete Cognito user {user.user_id}: {e}")

                # Delete from DynamoDB
                self.user_repo.delete(company_id, user.user_id)

            logger.info(f"Deleted {len(users)} users for {company_id}")
        except Exception as e:
            logger.error(f"Failed to delete users for {company_id}: {e}")


# Singleton instance
closure_service = ClosureService()
