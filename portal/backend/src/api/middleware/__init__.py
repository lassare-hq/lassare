"""
Portal API Middleware

Provides middleware for:
- Error handling with standardized responses
- Request logging and observability
- Authentication and authorization
- PII redaction
- Environment access control
"""

from portal.backend.src.api.middleware.environment_access import (
    EnvironmentAccessDenied,
    can_assign_approver_to_policy,
    can_modify_global_resource,
    filter_compatible_approvers,
    get_allowed_environments,
    get_approver_environment,
    validate_environment_id_for_create,
    validate_resource_access,
    validate_system_approver_access,
)
from portal.backend.src.api.middleware.error_handler import ErrorHandlerMiddleware
from portal.backend.src.api.middleware.logging import (
    LoggingMiddleware,
    get_request_id,
    get_request_latency_ms,
    get_user_context,
)

__all__ = [
    "ErrorHandlerMiddleware",
    "LoggingMiddleware",
    "get_request_id",
    "get_request_latency_ms",
    "get_user_context",
    # Environment access control
    "EnvironmentAccessDenied",
    "validate_resource_access",
    "validate_environment_id_for_create",
    "get_allowed_environments",
    "can_modify_global_resource",
    "validate_system_approver_access",
    "get_approver_environment",
    "can_assign_approver_to_policy",
    "filter_compatible_approvers",
]
