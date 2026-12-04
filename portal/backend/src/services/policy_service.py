"""
Policy Service

Business logic for approval policy management.

Key Features:
- Policy CRUD operations
- Approver validation (must be verified)
- Default policy enforcement
- Policy-to-approver consistency checks

"""

import logging
from datetime import UTC, datetime
from typing import Any

from portal.backend.src.api.middleware.environment_access import (
    can_assign_approver_to_policy,
    get_approver_environment,
)
from portal.backend.src.config import get_portal_settings
from portal.backend.src.models.approver import Approver, ApproverStatus, ApproverType
from portal.backend.src.models.policy import (
    EscalationConfig,
    Policy,
    PolicyStatus,
    UrgencyLevel,
)
from portal.backend.src.repositories.policy_repository import (
    get_policy_repository,
)
from portal.backend.src.repositories.project_repository import ProjectRepository
from portal.backend.src.repositories.webhook_repository import WebhookRepository
from portal.backend.src.services.approver_service import (
    ApproverNotFoundError,
    get_approver_service,
)

logger = logging.getLogger(__name__)
settings = get_portal_settings()


class PolicyServiceError(Exception):
    """Base exception for PolicyService errors."""
    pass


class PolicyNotFoundError(PolicyServiceError):
    """Raised when policy is not found."""
    pass


class PolicyExistsError(PolicyServiceError):
    """Raised when policy already exists."""
    pass


class InvalidApproverError(PolicyServiceError):
    """Raised when an approver reference is invalid."""

    def __init__(self, message: str, invalid_approvers: list[str]):
        super().__init__(message)
        self.invalid_approvers = invalid_approvers


class DefaultPolicyError(PolicyServiceError):
    """Raised when trying to delete the only default policy."""
    pass


class PolicyApproverTypeError(PolicyServiceError):
    """Raised when policy has invalid approver type configuration."""
    pass


class EscalationValidationError(PolicyServiceError):
    """Raised when escalation configuration is invalid."""
    pass


class PolicyValidationResult:
    """
    Result of policy validation with warnings.

    Allows returning warnings that don't block policy creation,
    such as Person policies without escalation.
    """

    def __init__(self) -> None:
        self.warnings: list[str] = []

    def add_warning(self, message: str) -> None:
        self.warnings.append(message)


class PolicyService:
    """
    Approval policy management service.

    Handles policy CRUD with approver validation.
    Uses DynamoDB for persistent storage via PolicyRepository.
    """

    def __init__(self) -> None:
        self.approver_service = get_approver_service()
        self.project_repo = ProjectRepository()
        self.policy_repo = get_policy_repository()
        self.webhook_repo = WebhookRepository()  # For environment lookup

    # ========================================================================
    # Policy CRUD Operations
    # ========================================================================

    def create_policy(
        self,
        company_id: str,
        project_id: str,
        policy_id: str,
        display_name: str,
        approvers: list[str],
        created_by: str,
        description: str | None = None,
        escalation: EscalationConfig | None = None,
        urgency: UrgencyLevel = UrgencyLevel.STANDARD,
        reminder_enabled: bool = True,
        is_default: bool = False,
    ) -> Policy:
        """
        Create a new approval policy.

        Args:
            company_id: Company ID
            project_id: Project ID
            policy_id: Unique policy ID (slug format)
            display_name: Human-readable name
            approvers: List of approver IDs (must be verified)
            created_by: Email of admin creating the policy
            description: Optional description
            escalation: Optional escalation configuration
            urgency: Urgency level
            is_default: Whether this is the default policy

        Returns:
            Created policy

        Raises:
            PolicyExistsError: If policy_id already exists
            InvalidApproverError: If any approver is not verified
            ValueError: If validation fails
        """
        # Validate policy_id format
        self._validate_policy_id(policy_id)

        # Check for duplicate
        existing = self.policy_repo.get_by_id(project_id, policy_id)
        if existing and existing.status == PolicyStatus.ACTIVE:
            raise PolicyExistsError(f"Policy '{policy_id}' already exists in project")

        # Get project environment for approver compatibility check
        project_environment = None
        try:
            all_projects = self.project_repo.list_by_company(company_id)
            project = next((p for p in all_projects if p.project_id == project_id), None)
            if project:
                project_environment = project.environment_id
        except Exception as e:
            logger.warning(f"Failed to get project environment for approver validation: {e}")

        # Validate all approvers are verified and environment-compatible
        self._validate_approvers(company_id, approvers, project_environment)

        # Validate escalation approvers if present
        if escalation and escalation.approvers:
            self._validate_approvers(company_id, escalation.approvers, project_environment)

        # Validate approver type rules (Person OR System, escalation requirements)
        validation_result = self._validate_approver_type_rules(
            company_id, approvers, escalation
        )

        # Log warnings (API layer can include these in response)
        for warning in validation_result.warnings:
            logger.warning(
                f"Policy validation warning: {warning}",
                extra={
                    "company_id": company_id,
                    "project_id": project_id,
                    "policy_id": policy_id,
                },
            )

        now = datetime.now(UTC).isoformat()

        # Convert escalation to dict if it's a model instance to avoid Pydantic type issues
        escalation_data = escalation.model_dump() if hasattr(escalation, 'model_dump') else escalation

        policy = Policy(
            policy_id=policy_id,
            project_id=project_id,
            company_id=company_id,
            display_name=display_name,
            description=description,
            approvers=approvers,
            escalation=escalation_data,
            urgency=urgency,
            reminder_enabled=reminder_enabled,
            status=PolicyStatus.ACTIVE,
            is_default=is_default,
            created_at=now,
            created_by=created_by,
        )

        # Store policy in DynamoDB
        if existing:
            # Reactivate soft-deleted policy
            self.policy_repo.update(policy)
        else:
            self.policy_repo.create(policy)

        # If this is being set as default, unset other defaults
        if is_default:
            self._unset_other_defaults(project_id, policy_id)

        logger.info(
            f"Created policy {policy_id}",
            extra={
                "company_id": company_id,
                "project_id": project_id,
                "policy_id": policy_id,
                "approver_count": len(approvers),
                "is_default": is_default,
            },
        )

        return policy

    def get_policy(
        self, project_id: str, policy_id: str, include_removed: bool = False
    ) -> Policy:
        """
        Get policy by ID.

        Args:
            project_id: Project ID
            policy_id: Policy ID
            include_removed: If True, return even if soft-deleted (for audit)

        Returns:
            Policy

        Raises:
            PolicyNotFoundError: If policy not found or is removed
        """
        policy = self.policy_repo.get_by_id(project_id, policy_id)
        if not policy:
            raise PolicyNotFoundError(f"Policy '{policy_id}' not found in project")

        # Check if removed (unless explicitly requested)
        if not include_removed and policy.status == PolicyStatus.REMOVED:
            raise PolicyNotFoundError(f"Policy '{policy_id}' not found in project")

        return policy

    def list_policies(
        self, project_id: str, include_removed: bool = False
    ) -> list[Policy]:
        """
        List all policies for a project.

        Args:
            project_id: Project ID
            include_removed: If True, include soft-deleted policies (for audit)

        Returns:
            List of policies (default first, then alphabetically)
        """
        policies = self.policy_repo.list_by_project(project_id, include_removed)

        # Sort: default first, then alphabetically by display_name
        policies.sort(
            key=lambda p: (
                0 if p.is_default else 1,
                p.display_name.lower(),
            )
        )

        return policies

    def update_policy(
        self,
        company_id: str,
        project_id: str,
        policy_id: str,
        display_name: str | None = None,
        description: str | None = None,
        approvers: list[str] | None = None,
        escalation: EscalationConfig | None = None,
        urgency: UrgencyLevel | None = None,
        reminder_enabled: bool | None = None,
        is_default: bool | None = None,
    ) -> Policy:
        """
        Update an existing policy.

        Args:
            company_id: Company ID
            project_id: Project ID
            policy_id: Policy ID
            display_name: New display name (optional)
            description: New description (optional)
            approvers: New approvers (optional, requires validation)
            escalation: New escalation config (optional)
            urgency: New urgency level (optional)
            is_default: Set as default (optional)

        Returns:
            Updated policy

        Raises:
            PolicyNotFoundError: If policy not found
            InvalidApproverError: If any approver is not verified
        """
        policy = self.get_policy(project_id, policy_id)

        # Get project environment for approver compatibility check
        project_environment = None
        if approvers is not None or (escalation is not None and escalation.approvers):
            try:
                all_projects = self.project_repo.list_by_company(company_id)
                project = next((p for p in all_projects if p.project_id == project_id), None)
                if project:
                    project_environment = project.environment_id
            except Exception as e:
                logger.warning(f"Failed to get project environment for approver validation: {e}")

        # Validate new approvers if provided
        if approvers is not None:
            self._validate_approvers(company_id, approvers, project_environment)
            policy.approvers = approvers

        # Validate escalation approvers if provided
        if escalation is not None:
            if escalation.approvers:
                self._validate_approvers(company_id, escalation.approvers, project_environment)
            policy.escalation = escalation

        # Validate approver type rules on final policy state
        # This ensures the combined approvers + escalation is valid
        if approvers is not None or escalation is not None:
            final_approvers = approvers if approvers is not None else policy.approvers
            final_escalation = escalation if escalation is not None else policy.escalation
            validation_result = self._validate_approver_type_rules(
                company_id, final_approvers, final_escalation
            )
            for warning in validation_result.warnings:
                logger.warning(
                    f"Policy validation warning: {warning}",
                    extra={
                        "company_id": company_id,
                        "project_id": project_id,
                        "policy_id": policy_id,
                    },
                )

        if display_name is not None:
            policy.display_name = display_name

        if description is not None:
            policy.description = description

        if urgency is not None:
            policy.urgency = urgency

        if reminder_enabled is not None:
            policy.reminder_enabled = reminder_enabled

        if is_default is not None:
            policy.is_default = is_default
            if is_default:
                self._unset_other_defaults(project_id, policy_id)

        policy.updated_at = datetime.now(UTC).isoformat()

        # Store updated policy in DynamoDB
        self.policy_repo.update(policy)

        logger.info(
            f"Updated policy {policy_id}",
            extra={
                "company_id": company_id,
                "project_id": project_id,
                "policy_id": policy_id,
            },
        )

        return policy

    def delete_policy(
        self, project_id: str, policy_id: str, removed_by: str
    ) -> None:
        """
        Soft-delete a policy (marks as removed for audit trail).

        Args:
            project_id: Project ID
            policy_id: Policy ID
            removed_by: Email of user deleting the policy

        Raises:
            PolicyNotFoundError: If policy not found
            DefaultPolicyError: If trying to delete the only default policy
        """
        policy = self.get_policy(project_id, policy_id)

        # Check if this is the only active policy
        policies = self.list_policies(project_id)
        if len(policies) == 1:
            raise DefaultPolicyError(
                "Cannot delete the only policy. Create another policy first."
            )

        # Check if this is the default and there's no other default
        if policy.is_default:
            has_other_default = any(
                p.is_default and p.policy_id != policy_id for p in policies
            )
            if not has_other_default:
                raise DefaultPolicyError(
                    "Cannot delete the default policy. Set another policy as default first."
                )

        # Soft delete: update status instead of removing
        now = datetime.now(UTC).isoformat()
        policy.status = PolicyStatus.REMOVED
        policy.is_default = False  # Remove default flag if set
        policy.removed_at = now
        policy.removed_by = removed_by
        policy.updated_at = now

        # Store updated policy (soft-deleted) in DynamoDB
        self.policy_repo.update(policy)

        logger.info(
            f"Soft-deleted policy {policy_id}",
            extra={
                "project_id": project_id,
                "policy_id": policy_id,
                "removed_by": removed_by,
            },
        )

    def get_default_policy(self, project_id: str) -> Policy | None:
        """
        Get the default policy for a project.

        Args:
            project_id: Project ID

        Returns:
            Default policy or None if no policies exist
        """
        policies = self.list_policies(project_id)

        # Find explicit default
        for policy in policies:
            if policy.is_default:
                return policy

        # If no explicit default, return first policy
        return policies[0] if policies else None

    # ========================================================================
    # Approver Validation
    # ========================================================================

    def _validate_approvers(
        self,
        company_id: str,
        approver_ids: list[str],
        project_environment: str | None = None,
    ) -> None:
        """
        Validate that all approvers exist, are verified, and are environment-compatible.

        Args:
            company_id: Company ID
            approver_ids: List of approver IDs to validate
            project_environment: Phase 46 - Project's environment for compatibility check

        Raises:
            InvalidApproverError: If any approver is invalid, not verified, or incompatible
        """
        if not approver_ids:
            raise ValueError("At least one approver is required")

        invalid_approvers = []

        for approver_id in approver_ids:
            try:
                approver = self.approver_service.get_approver(company_id, approver_id)
                if approver.status != ApproverStatus.VERIFIED:
                    invalid_approvers.append(
                        f"{approver_id} (status: {approver.status.value})"
                    )
                # Check environment compatibility
                elif project_environment:
                    # Get webhook environment for system approvers
                    webhook_env = None
                    if approver.webhook_id:
                        webhook = self.webhook_repo.get_by_webhook_id(company_id, approver.webhook_id)
                        if webhook:
                            webhook_env = webhook.environment_id

                    # Use middleware helper for environment compatibility check
                    approver_env = get_approver_environment(
                        {
                            "approverType": approver.approver_type.value,
                            "environmentId": approver.environment_id,
                        },
                        webhook_env,
                    )

                    if not can_assign_approver_to_policy(approver_env, project_environment):
                        env_desc = approver_env or "all environments"
                        invalid_approvers.append(
                            f"{approver_id} (environment mismatch: {env_desc} → {project_environment})"
                        )
            except ApproverNotFoundError:
                invalid_approvers.append(f"{approver_id} (not found)")

        if invalid_approvers:
            raise InvalidApproverError(
                f"Invalid approvers: {', '.join(invalid_approvers)}. "
                "All approvers must be verified and compatible with the project's environment.",
                invalid_approvers=[a.split(" ")[0] for a in invalid_approvers],
            )

    def _validate_approver_type_rules(
        self,
        company_id: str,
        approver_ids: list[str],
        escalation: EscalationConfig | None = None,
    ) -> PolicyValidationResult:
        """
        Validate approver type rules.

        Rules enforced:
        - Policy can have Person(s) OR exactly 1 System approver (not mixed)
        - System policies must have exactly 1 approver
        - Escalation targets must be Person only
        - System policies require escalation (error if missing)
        - Person policies without escalation get warning (not error)

        Args:
            company_id: Company ID
            approver_ids: List of primary approver IDs
            escalation: Optional escalation configuration

        Returns:
            PolicyValidationResult with any warnings

        Raises:
            PolicyApproverTypeError: If approver type rules violated
            EscalationValidationError: If escalation configuration invalid
        """
        result = PolicyValidationResult()

        # Build approver lookup for type checking
        approvers_lookup: dict[str, Approver] = {}
        for approver_id in approver_ids:
            try:
                approver = self.approver_service.get_approver(company_id, approver_id)
                approvers_lookup[approver_id] = approver
            except ApproverNotFoundError:
                pass  # Already validated in _validate_approvers

        # Also load escalation approvers for type checking
        if escalation and escalation.approvers:
            for approver_id in escalation.approvers:
                if approver_id not in approvers_lookup:
                    try:
                        approver = self.approver_service.get_approver(company_id, approver_id)
                        approvers_lookup[approver_id] = approver
                    except ApproverNotFoundError:
                        pass

        # Check for mixed approver types (Person + System)
        has_person = False
        has_system = False
        for approver_id in approver_ids:
            approver = approvers_lookup.get(approver_id)
            if approver:
                if approver.approver_type == ApproverType.PERSON:
                    has_person = True
                elif approver.approver_type == ApproverType.SYSTEM:
                    has_system = True

        if has_person and has_system:
            raise PolicyApproverTypeError(
                "Policy cannot contain both Person and System approvers. "
                "Use either Person approver(s) OR a single System approver."
            )

        # System policies must have exactly 1 approver
        if has_system and len(approver_ids) > 1:
            raise PolicyApproverTypeError(
                "System Approver policy must have exactly one approver. "
                "System approvers cannot be combined with other approvers."
            )

        # Escalation targets must be Person only
        if escalation and escalation.approvers:
            for approver_id in escalation.approvers:
                approver = approvers_lookup.get(approver_id)
                if approver and approver.approver_type == ApproverType.SYSTEM:
                    raise EscalationValidationError(
                        f"Escalation target '{approver_id}' must be a Person approver. "
                        "System approvers cannot be escalation targets."
                    )

        # System policies require escalation
        if has_system:
            if not escalation or not escalation.approvers:
                raise EscalationValidationError(
                    "System Approver policies require escalation. "
                    "Add at least one Person approver as an escalation target "
                    "to handle cases where the external system fails to respond."
                )

        # Person policies without escalation get warning (not error)
        if has_person and not has_system:
            if not escalation or not escalation.approvers:
                result.add_warning(
                    "Recommended: Add an escalation target in case approvers are unavailable. "
                    "Without escalation, requests may expire without a decision if all approvers "
                    "are unreachable."
                )

        return result

    def validate_policy_approvers(
        self, company_id: str, project_id: str, policy_id: str
    ) -> dict[str, Any]:
        """
        Validate that all approvers in a policy are still valid.

        Useful for checking policy health.

        Args:
            company_id: Company ID
            project_id: Project ID
            policy_id: Policy ID

        Returns:
            Validation result dict
        """
        policy = self.get_policy(project_id, policy_id)

        result = {
            "policy_id": policy_id,
            "valid": True,
            "invalid_approvers": [],
            "warnings": [],
        }

        # Check primary approvers
        for approver_id in policy.approvers:
            try:
                approver = self.approver_service.get_approver(company_id, approver_id)
                if approver.status != ApproverStatus.VERIFIED:
                    result["valid"] = False
                    result["invalid_approvers"].append({
                        "approver_id": approver_id,
                        "reason": f"Status is {approver.status.value}, must be verified",
                    })
            except ApproverNotFoundError:
                result["valid"] = False
                result["invalid_approvers"].append({
                    "approver_id": approver_id,
                    "reason": "Approver not found (may have been removed)",
                })

        # Check escalation approvers
        if policy.escalation and policy.escalation.approvers:
            for approver_id in policy.escalation.approvers:
                try:
                    approver = self.approver_service.get_approver(company_id, approver_id)
                    if approver.status != ApproverStatus.VERIFIED:
                        result["warnings"].append({
                            "approver_id": approver_id,
                            "reason": f"Escalation approver status is {approver.status.value}",
                        })
                except ApproverNotFoundError:
                    result["warnings"].append({
                        "approver_id": approver_id,
                        "reason": "Escalation approver not found",
                    })

        return result

    # ========================================================================
    # Validation Helpers
    # ========================================================================

    def _validate_policy_id(self, policy_id: str) -> None:
        """Validate policy_id format."""
        import re

        if not policy_id:
            raise ValueError("policy_id is required")

        if len(policy_id) > 50:
            raise ValueError("policy_id must be 50 characters or less")

        if not re.match(r"^[a-z0-9][a-z0-9-]*[a-z0-9]$|^[a-z0-9]$", policy_id):
            raise ValueError(
                "policy_id must be lowercase alphanumeric with hyphens, "
                "cannot start or end with hyphen"
            )

    # ========================================================================
    # Helper Operations
    # ========================================================================

    def _unset_other_defaults(self, project_id: str, except_policy_id: str) -> None:
        """Unset is_default for all policies except the specified one."""
        policies = self.policy_repo.list_by_project(project_id, include_removed=False)
        for policy in policies:
            if policy.policy_id != except_policy_id and policy.is_default:
                policy.is_default = False
                policy.updated_at = datetime.now(UTC).isoformat()
                self.policy_repo.update(policy)


# Singleton instance
_policy_service: PolicyService | None = None


def get_policy_service() -> PolicyService:
    """Get singleton PolicyService instance."""
    global _policy_service
    if _policy_service is None:
        _policy_service = PolicyService()
    return _policy_service
