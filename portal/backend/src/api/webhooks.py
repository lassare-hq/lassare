from portal.backend.src.api.dependencies import get_current_user
from portal.backend.src.api.middleware.rbac import RBACMiddleware

"""
Webhook Management Endpoints (Company-Level)

Implements REST API for Webhook CRUD operations and circuit breaker management.

Endpoints:
- POST /webhooks: Create new webhook (company-scoped)
- GET /webhooks: List all company webhooks
- GET /webhooks/:id: Get specific webhook
- PUT /webhooks/:id: Update webhook
- DELETE /webhooks/:id: Delete webhook
- POST /webhooks/:id/test: Test webhook connectivity
- POST /webhooks/:id/reset-circuit-breaker: Reset circuit breaker
- POST /webhooks/:id/reset-stats: Reset stats and delete test logs
- GET /webhooks/:id/delivery-logs: Get delivery logs with pagination

Authorization:
- Read operations: Any authenticated user
- Write operations (create/update/delete):
  - Staging webhooks: Any authenticated user
  - Production/Global webhooks: Admin only
"""

import logging
import secrets
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from portal.backend.src.models.webhook import (
    Webhook,
    WebhookCreateRequest,
    WebhookUpdateRequest,
)
from portal.backend.src.repositories.webhook_repository import WebhookRepository
from portal.backend.src.services.activity_service import activity_service
from portal.backend.src.services.webhook_service import WebhookService
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Webhooks"])

# Initialize repositories
webhook_repo = WebhookRepository()


# ============================================================================
# Helper: Environment Access Control
# ============================================================================


def validate_webhook_write_access(
    current_user: dict,
    environment_id: str | None,
    action: str = "modify",
) -> None:
    """
    Validate user can create/modify/delete a webhook based on its environment.

    Rules:
    - Admins can do anything
    - Non-admins can only modify staging webhooks
    - Non-admins cannot create/modify/delete production or global webhooks

    Args:
        current_user: Current user dict from JWT
        environment_id: Webhook's environment_id (None = global)
        action: Action being performed (for error message)

    Raises:
        HTTPException 403: If user lacks permission
    """
    user_role = current_user.get("role", "")

    # Admins can do anything
    if user_role == "admin":
        return

    # Non-admins can only modify staging webhooks
    if environment_id != "staging":
        env_display = environment_id if environment_id else "global"
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "error": "insufficient_permissions",
                "message": f"Only admins can {action} {env_display} webhooks",
                "details": "Non-admin users can only manage staging webhooks. "
                "Contact your admin to modify production or global webhooks.",
            },
        )


# ============================================================================
# Helper: Get Current User (TODO: Replace with actual JWT middleware)
# ============================================================================


# ============================================================================
# Request/Response Models
# ============================================================================


class CreateWebhookResponse(BaseModel):
    """Response after creating webhook (includes secret ONCE)"""

    model_config = {"populate_by_name": True}

    webhook: Webhook = Field(..., description="Created webhook details")
    secret: str = Field(..., description="Webhook secret (shown ONCE, save it now!)")


class WebhookResponse(BaseModel):
    """Webhook response model with display info"""

    model_config = {"populate_by_name": True}

    webhook_id: str = Field(..., alias="webhookId")
    company_id: str = Field(..., alias="companyId")
    display_name: str = Field(..., alias="displayName", description="Webhook display name")
    description: str | None = Field(None, description="Webhook description")
    url: str
    events: list[str]
    enabled: bool
    circuit_breaker_open: bool = Field(False, alias="circuitBreakerOpen")
    failure_count: int = Field(0, alias="failureCount")
    last_failure_at: str | None = Field(None, alias="lastFailureAt")
    last_success_at: str | None = Field(None, alias="lastSuccessAt")
    created_at: str = Field(..., alias="createdAt")
    updated_at: str = Field(..., alias="updatedAt")
    total_deliveries: int = Field(0, alias="totalDeliveries")
    successful_deliveries: int = Field(0, alias="successfulDeliveries")
    failed_deliveries: int = Field(0, alias="failedDeliveries")
    # Environment-scoped resources
    environment_id: str | None = Field(None, alias="environmentId")
    linked_webhook_id: str | None = Field(None, alias="linkedWebhookId")


class WebhookListResponse(BaseModel):
    """Response for list webhooks endpoint"""

    model_config = {"populate_by_name": True}

    webhooks: list[Webhook] = Field(..., description="List of webhooks")
    total: int = Field(..., description="Total count")


class WebhookListWithDetailsResponse(BaseModel):
    """Response for list all webhooks endpoint"""

    model_config = {"populate_by_name": True}

    webhooks: list[WebhookResponse] = Field(..., description="List of webhooks")
    total: int = Field(..., description="Total count")


class DeliveryLogEntry(BaseModel):
    """Simplified delivery log entry matching Gateway's actual output"""

    model_config = {"populate_by_name": True}

    log_id: str = Field(..., alias="logId", description="Delivery log ID")
    webhook_id: str = Field(..., alias="webhookId", description="Webhook ID")
    project_id: str | None = Field(None, alias="projectId", description="Project ID")
    request_id: str | None = Field(None, alias="requestId", description="Request ID")
    event_type: str = Field(..., alias="eventType", description="Event type")
    status: str = Field(..., description="Delivery status: success/failure")
    http_status_code: int | None = Field(None, alias="httpStatusCode", description="HTTP status code")
    response_time_ms: int | None = Field(None, alias="responseTimeMs", description="Response time in ms")
    error_message: str | None = Field(None, alias="errorMessage", description="Error message if failed")
    attempt_number: int = Field(1, alias="attemptNumber", description="Attempt number")
    created_at: str = Field(..., alias="createdAt", description="Created timestamp")
    delivered_at: str | None = Field(None, alias="deliveredAt", description="Delivered timestamp")
    source: str = Field("gateway", description="Source: gateway or test")
    payload: dict | None = Field(None, description="Request payload (only present on errors)")


class DeliveryLogListResponse(BaseModel):
    """Response for delivery logs endpoint"""

    model_config = {"populate_by_name": True}

    logs: list[DeliveryLogEntry] = Field(..., description="Delivery log entries")
    total: int = Field(..., description="Total count")
    next_token: str | None = Field(None, alias="nextToken", description="Pagination token")


# Circuit Breaker Event Models
class CircuitBreakerEvent(BaseModel):
    """Circuit breaker state transition event."""

    model_config = {"populate_by_name": True}

    webhook_id: str = Field(..., alias="webhookId", description="Webhook ID")
    event_type: str = Field(..., alias="eventType", description="Event type: opened, closed, half_open, reset")
    timestamp: str = Field(..., description="ISO 8601 timestamp of the event")
    previous_state: str | None = Field(None, alias="previousState", description="Previous circuit state")
    new_state: str = Field(..., alias="newState", description="New circuit state after transition")
    failure_count: int = Field(0, alias="failureCount", description="Consecutive failure count at transition")
    failure_rate: float | None = Field(None, alias="failureRate", description="Failure rate if rate threshold triggered")
    reason: str = Field(..., description="Human-readable reason for the transition")
    request_id: str | None = Field(None, alias="requestId", description="Request ID that triggered the transition")


class CircuitBreakerEventsResponse(BaseModel):
    """Response for circuit breaker events endpoint."""

    model_config = {"populate_by_name": True}

    webhook_id: str = Field(..., alias="webhookId", description="Webhook ID")
    events: list[CircuitBreakerEvent] = Field(..., description="Circuit breaker events")
    total: int = Field(..., description="Total events returned")


# ============================================================================
# POST /webhooks - Create Company-Level Webhook
# ============================================================================


@router.post(
    "/webhooks",
    response_model=CreateWebhookResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_company_webhook(
    request: WebhookCreateRequest,
    current_user: dict = Depends(get_current_user),
) -> CreateWebhookResponse:
    """
    Create new company-level webhook.

    Generates webhook secret (64-character hex) and returns it ONCE.
    Customer must save secret for HMAC signature verification.

    Args:
        request: Webhook configuration (displayName, description, url, events)
        current_user: Current authenticated user (from JWT)

    Returns:
        Created webhook with secret (shown ONCE)

    Raises:
        HTTPException 400: Invalid URL format or event types
        HTTPException 403: User lacks permission or coder role
    """
    # Block coders from webhook endpoints
    RBACMiddleware.require_developer_or_admin(current_user)

    try:
        company_id = current_user["company_id"]

        # Environment access control: Non-admins can only create staging webhooks
        validate_webhook_write_access(current_user, request.environment_id, "create")

        # Validate URL is HTTPS
        if not request.url.startswith("https://"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "error": "invalid_input",
                    "message": "Webhook URL must use HTTPS for security",
                    "details": "HTTP URLs are not allowed",
                    "documentationUrl": "https://docs.lassare.com/webhooks/security",
                },
            )

        # Validate event types
        valid_events = {"approved", "rejected", "expired", "pending", "all"}
        if not set(request.events).issubset(valid_events):
            invalid = set(request.events) - valid_events
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "error": "invalid_input",
                    "message": f"Invalid event types: {', '.join(invalid)}",
                    "details": f"Valid events: {', '.join(valid_events)}",
                    "documentationUrl": "https://docs.lassare.com/webhooks/events",
                },
            )

        # Generate webhook ID
        webhook_id = f"webhook_{secrets.token_urlsafe(16)}"

        # Handle user-provided secrets vs generated
        # Shared mode: Use outbound_auth_value OR user-provided secret
        if request.auth_mode == "shared_secret" or request.use_outbound_secret_for_callback:
            # Shared secret mode - use same secret for both directions
            if request.secret:
                # User provided their own secret
                if len(request.secret) < 32:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail={
                            "error": "invalid_input",
                            "message": "Secret must be at least 32 characters for security",
                            "details": f"Provided secret is {len(request.secret)} characters, minimum is 32",
                        },
                    )
                shared_secret = request.secret
            elif request.outbound_auth_value:
                # Use their provided outbound secret
                shared_secret = request.outbound_auth_value
            else:
                # Generate new secret
                shared_secret = WebhookService.generate_callback_secret()

            outbound_auth_value = shared_secret
            callback_secret = shared_secret
            webhook_secret_to_return = shared_secret
        else:
            # Separate credentials mode
            outbound_auth_value = request.outbound_auth_value

            # Callback secret - use provided or generate
            if request.callback_secret:
                if len(request.callback_secret) < 32:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail={
                            "error": "invalid_input",
                            "message": "Callback secret must be at least 32 characters for security",
                            "details": f"Provided callback secret is {len(request.callback_secret)} characters, minimum is 32",
                        },
                    )
                callback_secret = request.callback_secret
            else:
                callback_secret = WebhookService.generate_callback_secret()

            webhook_secret_to_return = callback_secret

        # TODO: Encrypt outbound_auth_value before storing

        # Create webhook model
        now = datetime.now(UTC).isoformat()
        webhook = Webhook(
            webhook_id=webhook_id,
            company_id=company_id,
            display_name=request.display_name,
            description=request.description,
            url=request.url,
            events=request.events,
            enabled=True,
            circuit_breaker_open=False,
            failure_count=0,
            created_at=now,
            updated_at=now,
            total_deliveries=0,
            successful_deliveries=0,
            failed_deliveries=0,
            # Phase 42b authentication configuration
            auth_mode=request.auth_mode or "shared_secret",
            outbound_auth_type=request.outbound_auth_type or "hmac",
            outbound_auth_value=outbound_auth_value,
            outbound_auth_header=request.outbound_auth_header or "X-Signature",
            callback_secret=callback_secret,
            use_outbound_secret_for_callback=request.use_outbound_secret_for_callback if request.use_outbound_secret_for_callback is not None else True,
            require_timestamp=request.require_timestamp or False,
            timestamp_tolerance_seconds=request.timestamp_tolerance_seconds or 300,
            # Webhook type and payload template
            webhook_type=request.webhook_type or "notification",
            payload_template=request.payload_template,
            callback_optional_fields=request.callback_optional_fields or [],
            # Environment-scoped resources
            environment_id=request.environment_id,
        )

        # Save to DynamoDB
        created_webhook = webhook_repo.create(webhook)

        logger.info(
            f"Created company webhook: {webhook_id}",
            extra={
                "company_id": company_id,
                "webhook_id": webhook_id,
                "display_name": request.display_name,
                "url": request.url,
                "events": request.events,
            },
        )

        # Log activity
        activity_service.log_webhook_created(
            company_id=company_id,
            user_id=current_user["user_id"],
            user_email=current_user["email"],
            webhook_id=webhook_id,
            webhook_url=request.url,
            display_name=request.display_name,
            project_id=None,  # Company-level webhook
            environment=request.environment_id,
        )

        # Return webhook with secret (shown ONCE)
        return CreateWebhookResponse(
            webhook=created_webhook,
            secret=webhook_secret_to_return,  # Only time the secret is returned
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to create webhook: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "error": "internal_error",
                "message": "Failed to create webhook",
                "details": str(e),
                "documentationUrl": "https://docs.lassare.com/errors",
            },
        )


# ============================================================================
# GET /webhooks - List All Company Webhooks
# ============================================================================


@router.get("/webhooks", response_model=WebhookListWithDetailsResponse, response_model_by_alias=True)
async def list_all_webhooks(
    current_user: dict = Depends(get_current_user),
    limit: int = Query(50, ge=1, le=100, description="Max results per page"),
    offset: int = Query(0, ge=0, description="Results to skip (pagination)"),
) -> WebhookListWithDetailsResponse:
    """
    List all webhooks for the current company.

    Args:
        current_user: Current authenticated user (from JWT)
        limit: Max results (1-100, default 50)
        offset: Skip N results (pagination)

    Returns:
        List of all company webhooks (secret field redacted)

    Raises:
        HTTPException 403: Coder role restricted
        HTTPException 500: Database query failed
    """
    # Block coders from webhook endpoints
    RBACMiddleware.require_developer_or_admin(current_user)

    try:
        company_id = current_user["company_id"]

        webhooks = webhook_repo.list_by_company(
            company_id=company_id,
            limit=limit,
            offset=offset,
        )

        # Build response
        webhook_responses = []
        for webhook in webhooks:
            webhook_responses.append(
                WebhookResponse(
                    webhook_id=webhook.webhook_id,
                    company_id=webhook.company_id,
                    display_name=webhook.display_name or webhook.url[:50],  # Fallback to URL if no name
                    description=webhook.description,
                    url=webhook.url,
                    events=webhook.events,
                    enabled=webhook.enabled,
                    circuit_breaker_open=webhook.circuit_breaker_open,
                    failure_count=webhook.failure_count,
                    last_failure_at=webhook.last_failure_at,
                    last_success_at=webhook.last_success_at,
                    created_at=webhook.created_at,
                    updated_at=webhook.updated_at,
                    total_deliveries=webhook.total_deliveries,
                    successful_deliveries=webhook.successful_deliveries,
                    failed_deliveries=webhook.failed_deliveries,
                    # Environment-scoped resources
                    environment_id=webhook.environment_id,
                    linked_webhook_id=webhook.linked_webhook_id,
                )
            )

        logger.info(
            f"Listed {len(webhooks)} company webhooks",
            extra={
                "company_id": company_id,
                "count": len(webhooks),
            },
        )

        return WebhookListWithDetailsResponse(
            webhooks=webhook_responses,
            total=len(webhooks),
        )

    except Exception as e:
        logger.error(f"Failed to list webhooks: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "error": "internal_error",
                "message": "Failed to list webhooks",
                "details": str(e),
                "documentationUrl": "https://docs.lassare.com/errors",
            },
        )


# ============================================================================
# GET /webhooks/{id} - Get Webhook Details
# ============================================================================


@router.get("/webhooks/{webhook_id}", response_model=Webhook, response_model_by_alias=True)
async def get_webhook(
    webhook_id: str,
    current_user: dict = Depends(get_current_user),
) -> Webhook:
    """
    Get webhook details by ID.

    Args:
        webhook_id: Webhook ID (from URL)
        current_user: Current authenticated user (from JWT)

    Returns:
        Webhook details (secret redacted)

    Raises:
        HTTPException 403: User lacks permission or coder role
        HTTPException 404: Webhook not found
    """
    # Block coders from webhook endpoints
    RBACMiddleware.require_developer_or_admin(current_user)

    try:
        company_id = current_user["company_id"]

        # Use get_by_webhook_id which handles both new and legacy formats
        webhook = webhook_repo.get_by_webhook_id(
            company_id=company_id,
            webhook_id=webhook_id,
        )

        if not webhook:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={
                    "error": "not_found",
                    "message": f"Webhook not found: {webhook_id}",
                    "details": "Webhook may have been deleted or you lack permission",
                    "documentationUrl": "https://docs.lassare.com/webhooks",
                },
            )

        # Redact secrets (never expose after creation)
        if webhook.outbound_auth_value:
            webhook.outbound_auth_value = "***REDACTED***"
        webhook.callback_secret = "***REDACTED***"

        logger.info(
            f"Retrieved webhook {webhook_id}",
            extra={
                "company_id": company_id,
                "webhook_id": webhook_id,
            },
        )

        return webhook

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get webhook: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "error": "internal_error",
                "message": "Failed to retrieve webhook",
                "details": str(e),
                "documentationUrl": "https://docs.lassare.com/errors",
            },
        )


# ============================================================================
# PUT /webhooks/{id} - Update Webhook
# ============================================================================


@router.put("/webhooks/{webhook_id}", response_model=Webhook, response_model_by_alias=True)
async def update_webhook(
    webhook_id: str,
    request: WebhookUpdateRequest,
    current_user: dict = Depends(get_current_user),
) -> Webhook:
    """
    Update webhook configuration.

    Can update: URL, events, enabled status.
    Cannot update: secret (generate new webhook instead).

    Args:
        webhook_id: Webhook ID (from URL)
        request: Fields to update
        current_user: Current authenticated user (from JWT)

    Returns:
        Updated webhook (secret redacted)

    Raises:
        HTTPException 400: Invalid URL or events
        HTTPException 403: User lacks permission or coder role
        HTTPException 404: Webhook not found
    """
    # Block coders from webhook endpoints
    RBACMiddleware.require_developer_or_admin(current_user)

    try:
        company_id = current_user["company_id"]

        # Get existing webhook to check environment access
        existing_webhook = webhook_repo.get_by_webhook_id(company_id, webhook_id)
        if not existing_webhook:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={
                    "error": "not_found",
                    "message": f"Webhook not found: {webhook_id}",
                    "details": "Webhook may have been deleted or you lack permission",
                    "documentationUrl": "https://docs.lassare.com/webhooks",
                },
            )

        # Environment access control: Check current webhook environment
        validate_webhook_write_access(current_user, existing_webhook.environment_id, "update")

        # Also check new environment if changing
        if request.environment_id is not None and request.environment_id != existing_webhook.environment_id:
            validate_webhook_write_access(current_user, request.environment_id, "move webhook to")

        # Validate URL if provided
        if request.url and not request.url.startswith("https://"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "error": "invalid_input",
                    "message": "Webhook URL must use HTTPS for security",
                    "details": "HTTP URLs are not allowed",
                    "documentationUrl": "https://docs.lassare.com/webhooks/security",
                },
            )

        # Validate events if provided
        if request.events:
            valid_events = {"approved", "rejected", "expired", "pending", "all"}
            if not set(request.events).issubset(valid_events):
                invalid = set(request.events) - valid_events
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail={
                        "error": "invalid_input",
                        "message": f"Invalid event types: {', '.join(invalid)}",
                        "details": f"Valid events: {', '.join(valid_events)}",
                        "documentationUrl": "https://docs.lassare.com/webhooks/events",
                    },
                )

        # Update webhook in DynamoDB (without knowing project_id)
        update_data = request.dict(exclude_unset=True)
        updated_webhook = webhook_repo.update_by_webhook_id(
            company_id=company_id,
            webhook_id=webhook_id,
            updates=update_data,
        )

        if not updated_webhook:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={
                    "error": "not_found",
                    "message": f"Webhook not found: {webhook_id}",
                    "details": "Webhook may have been deleted or you lack permission",
                    "documentationUrl": "https://docs.lassare.com/webhooks",
                },
            )

        # Redact secrets
        if updated_webhook.outbound_auth_value:
            updated_webhook.outbound_auth_value = "***REDACTED***"
        updated_webhook.callback_secret = "***REDACTED***"

        # Log activity
        activity_service.log_webhook_updated(
            company_id=company_id,
            user_id=current_user["user_id"],
            user_email=current_user["email"],
            webhook_id=webhook_id,
            display_name=updated_webhook.display_name,
            changes=update_data,
            project_id=updated_webhook.project_id,
            environment=updated_webhook.environment_id,
        )

        logger.info(
            f"Updated webhook {webhook_id}",
            extra={
                "company_id": company_id,
                "webhook_id": webhook_id,
                "updates": update_data,
            },
        )

        # Record circuit breaker event if enabled status changed
        if "enabled" in update_data:
            try:
                import os

                import boto3

                gateway_table_name = os.environ.get("GATEWAY_TABLE_NAME")
                if not gateway_table_name:
                    env = os.environ.get("ENVIRONMENT", "dev")
                    gateway_table_name = f"lassare-main-{env}"

                dynamodb = boto3.resource("dynamodb", region_name="us-east-1")
                gateway_table = dynamodb.Table(gateway_table_name)

                event_timestamp = datetime.now(UTC).isoformat()
                user_email = current_user.get("email", "unknown")
                is_enabled = update_data["enabled"]

                gateway_table.put_item(
                    Item={
                        "PK": f"WEBHOOK#{webhook_id}",
                        "SK": f"CB_EVENT#{event_timestamp}",
                        "entity_type": "CircuitBreakerEvent",
                        "webhook_id": webhook_id,
                        "event_type": "enabled" if is_enabled else "disabled",
                        "timestamp": event_timestamp,
                        "previous_state": "disabled" if is_enabled else "enabled",
                        "new_state": "enabled" if is_enabled else "disabled",
                        "failure_count": 0,
                        "reason": f"Manually {'enabled' if is_enabled else 'disabled'} by {user_email}",
                    }
                )
                logger.info(f"Recorded webhook {'enabled' if is_enabled else 'disabled'} event for {webhook_id}")
            except Exception as e:
                logger.warning(f"Failed to record webhook enable/disable event: {e}")

        return updated_webhook

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to update webhook: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "error": "internal_error",
                "message": "Failed to update webhook",
                "details": str(e),
                "documentationUrl": "https://docs.lassare.com/errors",
            },
        )


# ============================================================================
# DELETE /webhooks/{id} - Soft Delete Webhook
# ============================================================================


@router.delete("/webhooks/{webhook_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_webhook(
    webhook_id: str,
    current_user: dict = Depends(get_current_user),
):
    """
    Soft delete webhook (sets is_deleted=True and enabled=False).

    The webhook record is preserved for delivery log access.
    Delivery logs are retained for 30 days with TTL auto-deletion.

    Args:
        webhook_id: Webhook ID (from URL)
        current_user: Current authenticated user (from JWT)

    Returns:
        No content (204 status)

    Raises:
        HTTPException 403: User lacks permission or coder role
        HTTPException 404: Webhook not found
    """
    # Block coders from webhook endpoints
    RBACMiddleware.require_developer_or_admin(current_user)

    try:
        company_id = current_user["company_id"]

        # Get webhook first to capture project_id for audit
        webhook = webhook_repo.get_by_webhook_id_only(
            company_id=company_id,
            webhook_id=webhook_id,
        )

        if not webhook:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={
                    "error": "not_found",
                    "message": f"Webhook not found: {webhook_id}",
                    "details": "Webhook may have been already deleted or you lack permission",
                    "documentationUrl": "https://docs.lassare.com/webhooks",
                },
            )

        # Environment access control: Non-admins can only delete staging webhooks
        validate_webhook_write_access(current_user, webhook.environment_id, "delete")

        # Check if already deleted
        if webhook.is_deleted:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={
                    "error": "not_found",
                    "message": f"Webhook not found: {webhook_id}",
                    "details": "Webhook has already been deleted",
                    "documentationUrl": "https://docs.lassare.com/webhooks",
                },
            )

        # Soft delete webhook (sets is_deleted=True and enabled=False)
        deleted = webhook_repo.soft_delete_by_webhook_id(
            company_id=company_id,
            webhook_id=webhook_id,
        )

        if not deleted:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={
                    "error": "not_found",
                    "message": f"Webhook not found: {webhook_id}",
                    "details": "Webhook may have been already deleted or you lack permission",
                    "documentationUrl": "https://docs.lassare.com/webhooks",
                },
            )

        # Log activity with project_id
        activity_service.log_webhook_deleted(
            company_id=company_id,
            user_id=current_user["user_id"],
            user_email=current_user["email"],
            webhook_id=webhook_id,
            display_name=webhook.display_name,
            webhook_url=webhook.url,
            project_id=webhook.project_id,
            environment=webhook.environment_id,
        )

        logger.info(
            f"Soft deleted webhook {webhook_id}",
            extra={
                "company_id": company_id,
                "webhook_id": webhook_id,
            },
        )

        # Return 204 No Content
        return None

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to delete webhook: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "error": "internal_error",
                "message": "Failed to delete webhook",
                "details": str(e),
                "documentationUrl": "https://docs.lassare.com/errors",
            },
        )


# ============================================================================
# POST /webhooks/{id}/reset-circuit-breaker - Reset Circuit Breaker
# ============================================================================


@router.post("/webhooks/{webhook_id}/reset-circuit-breaker", response_model=Webhook, response_model_by_alias=True)
async def reset_circuit_breaker(
    webhook_id: str,
    current_user: dict = Depends(get_current_user),
) -> Webhook:
    """
    Manually reset webhook circuit breaker.

    Resets failure_count to 0 and circuit_breaker_open to false.
    Use after fixing webhook endpoint issues.

    Args:
        webhook_id: Webhook ID (from URL)
        current_user: Current authenticated user (from JWT)

    Returns:
        Updated webhook with circuit breaker reset

    Raises:
        HTTPException 403: User lacks permission or coder role
        HTTPException 404: Webhook not found
    """
    # Block coders from webhook endpoints
    RBACMiddleware.require_developer_or_admin(current_user)

    try:
        company_id = current_user["company_id"]

        user_role = current_user.get("role")

        # Admin operation logging
        logger.info(
            f"Resetting circuit breaker for webhook {webhook_id}",
            extra={
                "company_id": company_id,
                "webhook_id": webhook_id,
                "user_id": current_user.get("user_id"),
                "user_role": user_role,
            },
        )

        # Reset circuit breaker in DynamoDB (atomic update, without knowing project_id)
        updated_webhook = webhook_repo.reset_circuit_breaker_by_webhook_id(
            company_id=company_id,
            webhook_id=webhook_id,
        )

        if not updated_webhook:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={
                    "error": "not_found",
                    "message": f"Webhook not found: {webhook_id}",
                    "details": "Webhook may have been deleted or you lack permission",
                    "documentationUrl": "https://docs.lassare.com/webhooks",
                },
            )

        # Redact secrets
        if updated_webhook.outbound_auth_value:
            updated_webhook.outbound_auth_value = "***REDACTED***"
        updated_webhook.callback_secret = "***REDACTED***"

        logger.info(
            f"Circuit breaker reset successfully for webhook {webhook_id}",
            extra={
                "company_id": company_id,
                "webhook_id": webhook_id,
                "new_failure_count": 0,
                "circuit_breaker_open": False,
            },
        )

        # Log circuit_breaker_reset event
        try:
            activity_service.log_circuit_breaker_reset(
                company_id=company_id,
                user_id=current_user.get("user_id", ""),
                user_email=current_user.get("email", ""),
                webhook_id=webhook_id,
                project_id=updated_webhook.project_id,
            )
        except Exception as e:
            logger.warning(f"Failed to log circuit breaker reset: {e}")

        # Record circuit breaker event in Gateway table for history
        try:
            import os

            import boto3

            gateway_table_name = os.environ.get("GATEWAY_TABLE_NAME")
            if not gateway_table_name:
                env = os.environ.get("ENVIRONMENT", "dev")
                gateway_table_name = f"lassare-main-{env}"

            dynamodb = boto3.resource("dynamodb", region_name="us-east-1")
            gateway_table = dynamodb.Table(gateway_table_name)

            event_timestamp = datetime.now(UTC).isoformat()
            user_email = current_user.get("email", "unknown")

            gateway_table.put_item(
                Item={
                    "PK": f"WEBHOOK#{webhook_id}",
                    "SK": f"CB_EVENT#{event_timestamp}",
                    "entity_type": "CircuitBreakerEvent",
                    "webhook_id": webhook_id,
                    "event_type": "reset",
                    "timestamp": event_timestamp,
                    "previous_state": "open",
                    "new_state": "closed",
                    "failure_count": 0,
                    "reason": f"Manually reset by {user_email}",
                }
            )
            logger.info(f"Recorded circuit breaker reset event for webhook {webhook_id}")
        except Exception as e:
            logger.warning(f"Failed to record circuit breaker event: {e}")

        return updated_webhook

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to reset circuit breaker: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "error": "internal_error",
                "message": "Failed to reset circuit breaker",
                "details": str(e),
                "documentationUrl": "https://docs.lassare.com/errors",
            },
        )


# ============================================================================
# POST /webhooks/{id}/open-circuit-breaker - Open Circuit Breaker (for testing)
# ============================================================================


@router.post("/webhooks/{webhook_id}/open-circuit-breaker", response_model=Webhook, response_model_by_alias=True)
async def open_circuit_breaker(
    webhook_id: str,
    current_user: dict = Depends(get_current_user),
) -> Webhook:
    """
    Manually open webhook circuit breaker (for testing).

    Sets circuit_breaker_open to true without requiring actual failures.
    Use to test circuit breaker behavior in staging environments.

    Args:
        webhook_id: Webhook ID (from URL)
        current_user: Current authenticated user (from JWT)

    Returns:
        Updated webhook with circuit breaker opened

    Raises:
        HTTPException 403: User lacks permission or coder role
        HTTPException 404: Webhook not found
    """
    # Block coders from webhook endpoints
    RBACMiddleware.require_developer_or_admin(current_user)

    try:
        company_id = current_user["company_id"]

        user_role = current_user.get("role")

        logger.info(
            f"Opening circuit breaker for webhook {webhook_id}",
            extra={
                "company_id": company_id,
                "webhook_id": webhook_id,
                "user_id": current_user.get("user_id"),
                "user_role": user_role,
            },
        )

        updated_webhook = webhook_repo.open_circuit_breaker_by_webhook_id(
            company_id=company_id,
            webhook_id=webhook_id,
        )

        if not updated_webhook:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={
                    "error": "not_found",
                    "message": f"Webhook not found: {webhook_id}",
                    "details": "Webhook may have been deleted or you lack permission",
                    "documentationUrl": "https://docs.lassare.com/webhooks",
                },
            )

        # Redact secrets
        if updated_webhook.outbound_auth_value:
            updated_webhook.outbound_auth_value = "***REDACTED***"
        updated_webhook.callback_secret = "***REDACTED***"

        logger.info(
            f"Circuit breaker opened successfully for webhook {webhook_id}",
            extra={
                "company_id": company_id,
                "webhook_id": webhook_id,
                "circuit_breaker_open": True,
            },
        )

        return updated_webhook

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to open circuit breaker: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "error": "internal_error",
                "message": "Failed to open circuit breaker",
                "details": str(e),
                "documentationUrl": "https://docs.lassare.com/errors",
            },
        )


# ============================================================================
# Preview Payload - Render webhook template with form values
# ============================================================================


class PreviewPayloadRequest(BaseModel):
    """Request for payload preview."""

    model_config = {"populate_by_name": True}

    title: str = Field(default="Test Approval Request", description="Request title")
    description: str = Field(default="", description="Request description")
    urgency: str = Field(default="standard", description="Urgency level")
    context_payload: dict | None = Field(
        default=None,
        alias="contextPayload",
        description="Custom context payload (metadata)"
    )


class PreviewPayloadResponse(BaseModel):
    """Response with rendered payload."""

    model_config = {"populate_by_name": True}

    payload: dict = Field(..., description="Rendered payload that will be sent")


@router.post("/webhooks/{webhook_id}/preview-payload", response_model=PreviewPayloadResponse)
async def preview_webhook_payload(
    webhook_id: str,
    request: PreviewPayloadRequest,
    current_user: dict = Depends(get_current_user),
) -> PreviewPayloadResponse:
    """
    Preview the rendered webhook payload without sending it.

    Uses the same rendering logic as actual webhook delivery, ensuring
    the preview exactly matches what will be sent.

    Args:
        webhook_id: Webhook ID
        request: Form values to render in the template
        current_user: Current authenticated user

    Returns:
        Rendered payload and whether custom template was used
    """
    # Block coders from webhook endpoints
    RBACMiddleware.require_developer_or_admin(current_user)

    import json
    import re
    from datetime import UTC, datetime, timedelta

    try:
        company_id = current_user["company_id"]

        # Get webhook
        webhook = webhook_repo.get_by_webhook_id_only(company_id, webhook_id)
        if not webhook:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"error": "not_found", "message": f"Webhook not found: {webhook_id}"},
            )

        # Get project for real project_name
        from portal.backend.src.repositories.project_repository import ProjectRepository
        project_repo = ProjectRepository()
        project = None
        if webhook.project_id and webhook.environment_id:
            project = project_repo.get_by_id(company_id, webhook.environment_id, webhook.project_id)
        project_name = project.project_name if project else (webhook.project_id or "test-project")
        environment = webhook.environment_id or "staging"

        now = datetime.now(UTC)
        expires_at = now + timedelta(hours=2)
        test_id = f"preview_{webhook_id[:8]}"

        # Build variables for template rendering (same as Gateway's WebhookConnector)
        variables = {
            "request_id": test_id,
            "company_id": company_id,
            "project_id": webhook.project_id,
            "project_name": project_name,
            "title": request.title,
            "description": request.description,
            "urgency": request.urgency,
            "agent_id": "test-agent",
            "requester": "test-agent",
            "environment": environment,
            "created_at": now.isoformat(),
            "expires_at": expires_at.isoformat(),
            "webhook_id": webhook_id,
            "status": "pending",
            "event": "request.created",
            "timestamp": now.isoformat(),
        }

        # Add context_payload fields as metadata.* variables
        if request.context_payload:
            for key, value in request.context_payload.items():
                variables[f"metadata.{key}"] = str(value) if not isinstance(value, str) else value

        # Webhooks must have a payload template configured
        if not webhook.payload_template:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={"error": "no_template", "message": "Webhook has no payload template configured"},
            )

        # Render the template
        rendered = webhook.payload_template
        for key, value in variables.items():
            placeholder = f"{{{{{key}}}}}"
            rendered = rendered.replace(placeholder, str(value))

        # Handle remaining unreplaced variables
        rendered = re.sub(r'\{\{[^}]+\}\}', '', rendered)

        try:
            payload = json.loads(rendered)
        except json.JSONDecodeError:
            # If template is invalid, show error in payload
            payload = {
                "error": "Invalid JSON template after rendering",
                "rendered": rendered[:500],
            }

        return PreviewPayloadResponse(payload=payload)

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to preview payload: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"error": "preview_failed", "message": str(e)},
        )


# ============================================================================
# POST /webhooks/{id}/test - Test Webhook
# ============================================================================


class TestWebhookResponse(BaseModel):
    """Response for webhook test endpoint."""

    model_config = {"populate_by_name": True}

    success: bool = Field(..., description="Whether test was successful")
    message: str = Field(..., description="Test result message")
    test_id: str = Field(..., alias="testId", description="Unique test identifier for tracking")
    delivery_time_ms: int | None = Field(None, alias="deliveryTimeMs", description="Delivery time in milliseconds")
    status_code: int | None = Field(None, alias="statusCode", description="HTTP status code from webhook endpoint")


@router.post("/webhooks/{webhook_id}/test", response_model=TestWebhookResponse)
async def test_webhook(
    webhook_id: str,
    current_user: dict = Depends(get_current_user),
) -> TestWebhookResponse:
    """
    Send test event to webhook URL with HMAC signature.

    Sends a test payload to verify webhook integration is working.
    Updates delivery stats and logs (marked with source="test").
    Can trigger circuit breaker after 3 consecutive failures.

    Args:
        webhook_id: Webhook ID
        current_user: Current authenticated user

    Returns:
        Test result with success status and delivery time

    Raises:
        HTTPException 403: Coder role restricted
        HTTPException 404: Webhook not found
        HTTPException 500: Test failed
    """
    # Block coders from webhook endpoints
    RBACMiddleware.require_developer_or_admin(current_user)

    from portal.backend.src.services.webhook_service import WebhookService

    try:
        company_id = current_user["company_id"]

        # Get webhook (by webhook_id only since we don't have project_id in the URL)
        webhook = webhook_repo.get_by_webhook_id_only(company_id, webhook_id)
        if not webhook:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={
                    "error": "not_found",
                    "message": f"Webhook not found: {webhook_id}",
                    "documentationUrl": "https://docs.lassare.com/webhooks",
                },
            )

        # Use webhook service for test delivery (updates stats, logs, circuit breaker)
        webhook_service = WebhookService()

        # Get the appropriate secret for testing (outbound auth value or callback secret)
        test_secret = webhook.outbound_auth_value or webhook.callback_secret

        success, message, status_code, delivery_time_ms = await webhook_service.test_webhook_delivery(
            webhook_id=webhook_id,
            company_id=company_id,
            project_id=webhook.project_id,
            url=webhook.url,
            secret=test_secret,
            payload_template=webhook.payload_template,  # Use configured template if any
        )

        test_id = f"test_{webhook_id[:8]}"

        if success:
            logger.info(
                f"Webhook test successful: {webhook_id}",
                extra={
                    "webhook_id": webhook_id,
                    "status_code": status_code,
                    "delivery_time_ms": delivery_time_ms,
                },
            )
        else:
            logger.warning(
                f"Webhook test failed: {webhook_id}",
                extra={
                    "webhook_id": webhook_id,
                    "status_code": status_code,
                    "error_message": message,
                },
            )

        return TestWebhookResponse(
            success=success,
            message=f"{message} - Delivery time: {delivery_time_ms}ms",
            test_id=test_id,
            delivery_time_ms=delivery_time_ms,
            status_code=status_code,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to test webhook {webhook_id}: {e}", exc_info=True)
        return TestWebhookResponse(
            success=False,
            message=f"Test failed: {str(e)}",
            test_id=f"test_{webhook_id[:8]}",
            delivery_time_ms=None,
            status_code=None,
        )


# ============================================================================
# POST /webhooks/{id}/reset-stats - Reset Stats and Clean Test Logs
# ============================================================================


class ResetStatsResponse(BaseModel):
    """Response for reset stats endpoint."""

    model_config = {"populate_by_name": True}

    success: bool = Field(..., description="Whether reset was successful")
    message: str = Field(..., description="Result message")
    stats_reset: bool = Field(..., alias="statsReset", description="Whether stats were reset")
    test_logs_deleted: int = Field(..., alias="testLogsDeleted", description="Number of test logs deleted")


@router.post("/webhooks/{webhook_id}/reset-stats", response_model=ResetStatsResponse)
async def reset_webhook_stats(
    webhook_id: str,
    current_user: dict = Depends(get_current_user),
) -> ResetStatsResponse:
    """
    Reset webhook delivery stats and optionally delete test logs.

    Resets all delivery counters (total, success, failed), circuit breaker state,
    and deletes delivery logs marked with source="test".

    Useful for cleaning up after testing.

    Args:
        webhook_id: Webhook ID
        current_user: Current authenticated user

    Returns:
        Reset result with counts

    Raises:
        HTTPException 403: Coder role restricted
        HTTPException 404: Webhook not found
    """
    # Block coders from webhook endpoints
    RBACMiddleware.require_developer_or_admin(current_user)

    try:
        company_id = current_user["company_id"]

        # Get webhook to verify access and get project_id
        webhook = webhook_repo.get_by_webhook_id_only(company_id, webhook_id)
        if not webhook:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={
                    "error": "not_found",
                    "message": f"Webhook not found: {webhook_id}",
                },
            )

        # Reset stats
        webhook_repo.reset_stats(company_id, webhook_id)

        # Delete test logs
        deleted_count = webhook_repo.delete_test_logs(company_id, webhook_id)

        logger.info(
            f"Reset stats for webhook {webhook_id}",
            extra={
                "webhook_id": webhook_id,
                "test_logs_deleted": deleted_count,
            },
        )

        return ResetStatsResponse(
            success=True,
            message=f"Stats reset and {deleted_count} test logs deleted",
            statsReset=True,
            testLogsDeleted=deleted_count,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to reset stats for webhook {webhook_id}: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to reset stats: {str(e)}",
        )


# ============================================================================
# GET /webhooks/{id}/delivery-logs - Get Delivery Logs
# ============================================================================


@router.get("/webhooks/{webhook_id}/delivery-logs", response_model=DeliveryLogListResponse)
async def get_delivery_logs(
    webhook_id: str,
    current_user: dict = Depends(get_current_user),
    limit: int = Query(50, ge=1, le=100, description="Max results per page"),
    next_token: str | None = Query(None, alias="nextToken", description="Pagination token"),
) -> DeliveryLogListResponse:
    """
    Get webhook delivery logs with pagination.

    Returns last 30 days of delivery attempts.

    Args:
        webhook_id: Webhook ID (from URL)
        current_user: Current authenticated user (from JWT)
        limit: Max results (1-100, default 50)
        next_token: Pagination token from previous response

    Returns:
        Delivery log entries with pagination token

    Raises:
        HTTPException 403: User lacks permission or coder role
        HTTPException 404: Webhook not found
    """
    # Block coders from webhook endpoints
    RBACMiddleware.require_developer_or_admin(current_user)

    try:
        company_id = current_user["company_id"]

        # Security: Verify webhook belongs to user's company before querying logs
        webhook = webhook_repo.get_by_webhook_id_only(company_id, webhook_id)
        if not webhook:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={
                    "error": "WEBHOOK_NOT_FOUND",
                    "message": f"Webhook {webhook_id} not found",
                },
            )

        # Query delivery logs from DynamoDB (30-day retention)
        logs, next_page_token = webhook_repo.get_delivery_logs(
            company_id=company_id,
            webhook_id=webhook_id,
            limit=limit,
            next_token=next_token,
        )

        logger.info(
            f"Retrieved {len(logs)} delivery logs for webhook {webhook_id}",
            extra={
                "company_id": company_id,
                "webhook_id": webhook_id,
                "count": len(logs),
                "has_more": next_page_token is not None,
            },
        )

        return DeliveryLogListResponse(
            logs=logs,
            total=len(logs),
            next_token=next_page_token,
        )

    except Exception as e:
        logger.error(f"Failed to get delivery logs: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "error": "internal_error",
                "message": "Failed to retrieve delivery logs",
                "details": str(e),
                "documentationUrl": "https://docs.lassare.com/errors",
            },
        )


# ============================================================================
# GET /webhooks/{id}/circuit-events - Get Circuit Breaker Events
# ============================================================================


@router.get("/webhooks/{webhook_id}/circuit-events", response_model=CircuitBreakerEventsResponse)
async def get_circuit_breaker_events(
    webhook_id: str,
    current_user: dict = Depends(get_current_user),
    limit: int = Query(50, ge=1, le=100, description="Max results per page"),
) -> CircuitBreakerEventsResponse:
    """
    Get circuit breaker event history for a webhook.

    Returns circuit breaker state transitions: opened, closed, half_open, reset.
    Useful for troubleshooting webhook delivery issues.

    Each event includes:
    - Event type and timestamp
    - Previous and new state
    - Failure count and reason
    - Request ID that triggered the transition (if applicable)

    Args:
        webhook_id: Webhook ID (from URL)
        current_user: Current authenticated user (from JWT)
        limit: Max results (1-100, default 50)

    Returns:
        Circuit breaker events sorted by timestamp descending
    """
    # Block coders from webhook endpoints
    RBACMiddleware.require_developer_or_admin(current_user)

    import os

    import boto3
    from boto3.dynamodb.conditions import Key

    try:
        company_id = current_user["company_id"]

        # Verify webhook belongs to user's company
        webhook = webhook_repo.get_by_webhook_id_only(company_id, webhook_id)
        if not webhook:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={
                    "error": "not_found",
                    "message": f"Webhook not found: {webhook_id}",
                },
            )

        # Query circuit breaker events from Gateway DynamoDB
        # PK=WEBHOOK#{webhook_id}, SK begins_with CB_EVENT#
        gateway_table_name = os.environ.get("GATEWAY_TABLE_NAME")
        if not gateway_table_name:
            env = os.environ.get("ENVIRONMENT", "dev")
            gateway_table_name = f"lassare-main-{env}"

        dynamodb = boto3.resource("dynamodb", region_name="us-east-1")
        gateway_table = dynamodb.Table(gateway_table_name)

        response = gateway_table.query(
            KeyConditionExpression=Key("PK").eq(f"WEBHOOK#{webhook_id}")
            & Key("SK").begins_with("CB_EVENT#"),
            Limit=limit,
            ScanIndexForward=False,  # Newest first
        )

        items = response.get("Items", [])

        # Convert to response model
        events = []
        for item in items:
            events.append(
                CircuitBreakerEvent(
                    webhookId=item.get("webhook_id", webhook_id),
                    eventType=item.get("event_type", ""),
                    timestamp=item.get("timestamp", ""),
                    previousState=item.get("previous_state"),
                    newState=item.get("new_state", ""),
                    failureCount=item.get("failure_count", 0),
                    failureRate=item.get("failure_rate"),
                    reason=item.get("reason", ""),
                    requestId=item.get("request_id"),
                )
            )

        logger.info(
            f"Retrieved {len(events)} circuit breaker events for webhook {webhook_id}",
            extra={
                "company_id": company_id,
                "webhook_id": webhook_id,
                "count": len(events),
            },
        )

        return CircuitBreakerEventsResponse(
            webhookId=webhook_id,
            events=events,
            total=len(events),
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get circuit breaker events: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "error": "internal_error",
                "message": "Failed to retrieve circuit breaker events",
                "details": str(e),
                "documentationUrl": "https://docs.lassare.com/errors",
            },
        )
