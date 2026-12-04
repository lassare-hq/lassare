"""
Webhook API Routes

Webhook management endpoints.

Provides:
- POST /v1/webhooks/register - Register new webhook
- GET /v1/webhooks - List webhooks for company
- DELETE /v1/webhooks/{id} - Delete webhook

Webhooks & Extensions
Agent callback notifications
"""

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from src.api.dependencies import get_current_user
from src.models.webhook import WebhookEvent
from src.repositories.webhook_repo import WebhookDeliveryRepository, WebhookRepository
from src.services.webhook_service import WebhookService
from src.utils.exceptions import NotFoundError, RepositoryError, ValidationError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v1", tags=["webhooks"])


# Request/Response models


class RegisterWebhookRequest(BaseModel):
    """Request to register new webhook."""

    targetUrl: str = Field(..., description="HTTPS webhook endpoint")
    events: list[str] = Field(..., description="Events to subscribe to (e.g., ['request.decided', 'request.expired'])")
    description: str = Field(None, description="Optional webhook description")


class WebhookResponse(BaseModel):
    """Webhook response (camelCase for API)."""

    webhookId: str
    companyId: str
    targetUrl: str
    events: list[str]
    active: bool
    createdAt: str
    createdBy: str
    description: str = None
    lastDeliveryAt: str = None
    failureCount: int


# Dependencies


def get_webhook_service() -> WebhookService:
    """Get WebhookService instance."""
    return WebhookService(webhook_repo=WebhookRepository(), delivery_repo=WebhookDeliveryRepository())


# API Endpoints


@router.post("/webhooks/register", response_model=dict[str, Any], status_code=status.HTTP_201_CREATED)
async def register_webhook(
    request: RegisterWebhookRequest,
    current_user: dict = Depends(get_current_user),
    webhook_service: WebhookService = Depends(get_webhook_service),
):
    """
    Register new webhook endpoint.

    Workflow:
    1. Validate target URL (must be HTTPS)
    2. Validate events (must be valid WebhookEvent values)
    3. Generate webhook secret and store in AWS Secrets Manager
    4. Create webhook record in DynamoDB
    5. Return webhook details (excluding secret)

    Args:
        request: RegisterWebhookRequest with targetUrl, events, description
        current_user: Authenticated user from JWT
        webhook_service: WebhookService instance

    Returns:
        Webhook details with webhookId and secretArn

    Raises:
        400: Invalid target URL or events
        500: Registration failed
    """
    try:
        # Parse events (validate enum values)
        try:
            webhook_events = [WebhookEvent(event) for event in request.events]
        except ValueError as e:
            valid_events = [ev.value for ev in WebhookEvent]
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid event type. Valid events: {', '.join(valid_events)}",
            ) from e

        # Register webhook
        webhook = webhook_service.register_webhook(
            company_id=current_user["company_id"],
            target_url=request.targetUrl,
            events=webhook_events,
            created_by=current_user["user_id"],
            description=request.description,
        )

        # Return webhook details (camelCase)
        return {
            "webhookId": webhook.webhook_id,
            "companyId": webhook.company_id,
            "targetUrl": webhook.target_url,
            "events": [e.value for e in webhook.events],
            "active": webhook.active,
            "secretArn": webhook.secret_arn,  # Include ARN for reference
            "createdAt": webhook.created_at,
            "createdBy": webhook.created_by,
            "description": webhook.description,
        }

    except ValidationError as e:
        logger.warning(f"Validation error registering webhook: {e}")
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid webhook configuration") from e
    except RepositoryError as e:
        logger.error(f"Repository error registering webhook: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to process webhook request"
        ) from e
    except Exception as e:
        logger.error(f"Unexpected error registering webhook: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Internal server error"
        ) from e


@router.get("/webhooks", response_model=dict[str, list[dict[str, Any]]])
async def list_webhooks(
    current_user: dict = Depends(get_current_user), webhook_service: WebhookService = Depends(get_webhook_service)
):
    """
    List all webhooks for the current company.

    Args:
        current_user: Authenticated user from JWT
        webhook_service: WebhookService instance

    Returns:
        Dict with 'webhooks' array containing webhook details

    Raises:
        500: Failed to retrieve webhooks
    """
    try:
        # Get webhooks for company (multi-tenancy enforced)
        webhooks = webhook_service.list_webhooks(current_user["company_id"])

        # Format response (camelCase)
        return {
            "webhooks": [
                {
                    "webhookId": wh.webhook_id,
                    "companyId": wh.company_id,
                    "targetUrl": wh.target_url,
                    "events": [e.value for e in wh.events],
                    "active": wh.active,
                    "createdAt": wh.created_at,
                    "createdBy": wh.created_by,
                    "description": wh.description,
                    "lastDeliveryAt": wh.last_delivery_at,
                    "failureCount": wh.failure_count,
                }
                for wh in webhooks
            ]
        }

    except Exception as e:
        logger.error(f"Failed to retrieve webhooks: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to retrieve webhooks"
        ) from e


@router.delete("/webhooks/{webhook_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_webhook(
    webhook_id: str,
    current_user: dict = Depends(get_current_user),
    webhook_service: WebhookService = Depends(get_webhook_service),
):
    """
    Delete webhook and its secret.

    This also deletes the webhook secret from AWS Secrets Manager.

    Args:
        webhook_id: Webhook ID to delete
        current_user: Authenticated user from JWT
        webhook_service: WebhookService instance

    Returns:
        204 No Content on success

    Raises:
        404: Webhook not found or access denied
        500: Failed to delete webhook
    """
    try:
        # Delete webhook (multi-tenancy check enforced in service)
        deleted = webhook_service.delete_webhook(webhook_id=webhook_id, company_id=current_user["company_id"])

        if not deleted:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail=f"Webhook {webhook_id} not found or access denied"
            )

        # Return 204 No Content (FastAPI automatically handles this)
        return None

    except NotFoundError as e:
        logger.warning(f"Webhook not found for deletion: {e}")
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Webhook not found") from e
    except Exception as e:
        logger.error(f"Failed to delete webhook: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to delete webhook"
        ) from e


@router.get("/webhooks/{webhook_id}/deliveries", response_model=dict[str, list[dict[str, Any]]])
async def get_webhook_deliveries(
    webhook_id: str,
    limit: int = 100,
    current_user: dict = Depends(get_current_user),
    webhook_service: WebhookService = Depends(get_webhook_service),
):
    """
    Get delivery history for a webhook (bonus endpoint for debugging).

    Args:
        webhook_id: Webhook ID
        limit: Maximum deliveries to return (default 100)
        current_user: Authenticated user from JWT
        webhook_service: WebhookService instance

    Returns:
        Dict with 'deliveries' array containing delivery attempts

    Raises:
        404: Webhook not found or access denied
        500: Failed to retrieve deliveries
    """
    try:
        # Get webhook (multi-tenancy check)
        webhook_repo = WebhookRepository()
        webhook = webhook_repo.get(webhook_id, current_user["company_id"])

        if not webhook:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail=f"Webhook {webhook_id} not found or access denied"
            )

        # Get deliveries
        delivery_repo = WebhookDeliveryRepository()
        deliveries = delivery_repo.list_by_webhook(webhook_id, limit=limit)

        # Format response (camelCase)
        return {
            "deliveries": [
                {
                    "deliveryId": d.delivery_id,
                    "webhookId": d.webhook_id,
                    "requestId": d.request_id,
                    "eventType": d.event_type.value,
                    "status": d.status.value,
                    "attemptCount": d.attempt_count,
                    "responseCode": d.response_code,
                    "errorMessage": d.error_message,
                    "createdAt": d.created_at,
                    "deliveredAt": d.delivered_at,
                    "latencyMs": d.latency_ms,
                }
                for d in deliveries
            ]
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to retrieve delivery history: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to retrieve delivery history"
        ) from e
