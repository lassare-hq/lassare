"""
FastAPI Dependency Injection Setup

- FastAPI dependency injection setup
- Service factory functions
- Database connection management
- Auth context helpers

Provides injectable dependencies for:
- Repositories (DynamoDB)
- Services (Audit, Request, Decision, Notification)
- Auth context (user_id, company_id)
"""

from typing import Any

import boto3
from fastapi import Depends, Request

from src.repositories.audit_repo import AuditRepository
from src.repositories.request_repo import DecisionRequestRepository, HumanApproverRepository
from src.repositories.settings_repo import CompanySettingsRepository, ProjectSettingsRepository
from src.services.audit_service import AuditService
from src.services.config_service import ConfigService
from src.services.decision_service import DecisionService
from src.services.notification_service import NotificationService
from src.services.request_service import RequestService
from src.utils.config import get_settings
from src.utils.exceptions import ForbiddenError
from src.utils.pii_redaction import PIIRedactor

# ============================================================================
# Database Dependencies
# ============================================================================

_dynamodb_resource: Any | None = None


def get_dynamodb_resource() -> boto3.resource:
    """
    Get or create DynamoDB resource (singleton).

    Returns:
        boto3 DynamoDB resource
    """
    global _dynamodb_resource
    if _dynamodb_resource is None:
        _dynamodb_resource = boto3.resource("dynamodb")
    return _dynamodb_resource


def get_dynamodb_table():
    """
    Get DynamoDB table for single-table design.

    Returns:
        DynamoDB Table resource
    """
    resource = get_dynamodb_resource()
    settings = get_settings()
    return resource.Table(settings.dynamodb_table_name)


# ============================================================================
# Repository Dependencies
# ============================================================================


def get_audit_repository() -> AuditRepository:
    """Get AuditRepository instance."""
    return AuditRepository()


def get_decision_request_repository() -> DecisionRequestRepository:
    """Get DecisionRequestRepository instance."""
    return DecisionRequestRepository()


def get_human_approver_repository() -> HumanApproverRepository:
    """Get HumanApproverRepository instance."""
    return HumanApproverRepository()


def get_company_settings_repository() -> CompanySettingsRepository:
    """Get CompanySettingsRepository instance."""
    return CompanySettingsRepository()


def get_project_settings_repository() -> ProjectSettingsRepository:
    """Get ProjectSettingsRepository instance."""
    return ProjectSettingsRepository()


# ============================================================================
# Service Dependencies
# ============================================================================


def get_pii_redactor() -> PIIRedactor:
    """Get PIIRedactor instance (singleton)."""
    return PIIRedactor()


def get_audit_service(
    audit_repo: AuditRepository = Depends(get_audit_repository), pii_redactor: PIIRedactor = Depends(get_pii_redactor)
) -> AuditService:
    """Get AuditService instance with dependencies."""
    return AuditService(audit_repo=audit_repo, pii_redactor=pii_redactor)


def get_config_service(
    company_settings_repo: CompanySettingsRepository = Depends(get_company_settings_repository),
    project_settings_repo: ProjectSettingsRepository = Depends(get_project_settings_repository),
) -> ConfigService:
    """Get ConfigService instance."""
    return ConfigService(company_settings_repo=company_settings_repo, project_settings_repo=project_settings_repo)


def get_request_service(
    request_repo: DecisionRequestRepository = Depends(get_decision_request_repository),
    approver_repo: HumanApproverRepository = Depends(get_human_approver_repository),
    audit_repo: AuditRepository = Depends(get_audit_repository),
    audit_service: AuditService = Depends(get_audit_service),
) -> RequestService:
    """Get RequestService instance with dependencies."""
    return RequestService(
        request_repo=request_repo, approver_repo=approver_repo, audit_repo=audit_repo, audit_service=audit_service
    )


def get_decision_service(
    request_repo: DecisionRequestRepository = Depends(get_decision_request_repository),
    approver_repo: HumanApproverRepository = Depends(get_human_approver_repository),
    audit_service: AuditService = Depends(get_audit_service),
) -> DecisionService:
    """Get DecisionService instance with dependencies."""
    return DecisionService(request_repo=request_repo, approver_repo=approver_repo, audit_service=audit_service)


def get_notification_service(config_service: ConfigService = Depends(get_config_service)) -> NotificationService:
    """Get NotificationService instance."""
    return NotificationService(config_service=config_service)


# ============================================================================
# Auth Context Dependencies
# ============================================================================


def get_current_user_id(request: Request) -> str:
    """
    Get current user ID from request state.

    Requires: AuthenticationMiddleware

    Args:
        request: FastAPI request

    Returns:
        User ID from JWT sub claim

    Raises:
        AttributeError: If auth middleware not applied
    """
    return request.state.user_id


def get_current_company_id(request: Request) -> str:
    """
    Get current company ID from request state.

    Requires: AuthenticationMiddleware

    Args:
        request: FastAPI request

    Returns:
        Company ID from JWT company_id claim

    Raises:
        AttributeError: If auth middleware not applied
    """
    return request.state.company_id


def get_current_user_email(request: Request) -> str:
    """
    Get current user email from request state.

    Requires: AuthenticationMiddleware

    Args:
        request: FastAPI request

    Returns:
        User email from JWT email claim

    Raises:
        AttributeError: If auth middleware not applied
    """
    return request.state.email


def get_current_user_roles(request: Request) -> list[str]:
    """
    Get current user roles from request state.

    Requires: AuthenticationMiddleware

    Args:
        request: FastAPI request

    Returns:
        List of user roles from JWT roles claim
    """
    return request.state.roles


def get_current_user(request: Request) -> dict[str, Any]:
    """
    Get current user info as a dictionary from request state.

    Requires: AuthenticationMiddleware

    Args:
        request: FastAPI request

    Returns:
        Dict with user info (sub, email, company_id, roles, is_admin)

    Raises:
        AttributeError: If auth middleware not applied
    """
    return {
        "sub": getattr(request.state, "user_id", None),
        "email": getattr(request.state, "email", None),
        "company_id": getattr(request.state, "company_id", None),
        "roles": getattr(request.state, "roles", []),
        "is_admin": getattr(request.state, "is_admin", False),
    }


def require_admin(request: Request) -> None:
    """
    Require admin role for endpoint.

    Usage in routes:
        @router.get("/admin", dependencies=[Depends(require_admin)])
        def admin_endpoint():
            ...

    Args:
        request: FastAPI request

    Raises:
        ForbiddenError: If user doesn't have admin role
    """
    is_admin = getattr(request.state, "is_admin", False)
    if not is_admin:
        raise ForbiddenError("Admin role required for this operation")


# ============================================================================
# Utility Dependencies
# ============================================================================


def get_request_id(request: Request) -> str:
    """
    Get request ID from request state.

    Requires: LoggingMiddleware

    Args:
        request: FastAPI request

    Returns:
        Request ID (UUID)
    """
    return getattr(request.state, "request_id", "unknown")


# ============================================================================
# Export all dependencies
# ============================================================================

__all__ = [
    # Database
    "get_dynamodb_resource",
    "get_dynamodb_table",
    # Repositories
    "get_audit_repository",
    "get_decision_request_repository",
    "get_human_approver_repository",
    "get_company_settings_repository",
    "get_project_settings_repository",
    # Services
    "get_audit_service",
    "get_config_service",
    "get_request_service",
    "get_decision_service",
    "get_notification_service",
    # Auth context
    "get_current_user",
    "get_current_user_id",
    "get_current_company_id",
    "get_current_user_email",
    "get_current_user_roles",
    "require_admin",
    # Utilities
    "get_request_id",
    "get_pii_redactor",
]
