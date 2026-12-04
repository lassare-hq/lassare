"""
Webhook Service

Webhook registration and event delivery.

Provides:
- Webhook registration with AWS Secrets Manager integration
- HMAC-signed webhook delivery
- Circuit breaker pattern for failed webhooks
- Event filtering by subscription

Webhooks & Extensions
Agent callback notifications
"""

import hashlib
import hmac
import json
import logging
import secrets
import uuid
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    pass
from datetime import UTC, datetime

import boto3
import requests
from botocore.exceptions import ClientError

from src.models.webhook import CircuitState, Webhook, WebhookDelivery, WebhookEvent, WebhookStatus
from src.repositories.webhook_repo import WebhookDeliveryRepository, WebhookRepository
from src.services.circuit_breaker_service import CircuitBreakerService
from src.utils.config import get_settings
from src.utils.exceptions import RepositoryError, ValidationError

logger = logging.getLogger(__name__)


class WebhookService:
    """
    Service for webhook registration and delivery.

    Features:
    - Secret generation and storage in AWS Secrets Manager
    - HMAC-SHA256 signed deliveries
    - Circuit breaker for failing webhooks
    - Event-based delivery filtering
    """

    # Circuit breaker threshold
    MAX_CONSECUTIVE_FAILURES = 5

    # HTTP timeout for webhook delivery
    DELIVERY_TIMEOUT_SECONDS = 10

    def __init__(
        self,
        webhook_repo: WebhookRepository | None = None,
        delivery_repo: WebhookDeliveryRepository | None = None,
        retry_service: Any | None = None,  # WebhookRetryService (optional to avoid circular import)
        circuit_breaker_service: CircuitBreakerService | None = None,
    ):
        """Initialize service with repositories."""
        self.webhook_repo = webhook_repo or WebhookRepository()
        self.delivery_repo = delivery_repo or WebhookDeliveryRepository()
        self.retry_service = retry_service  # Set via dependency injection to avoid circular deps
        self.circuit_breaker = circuit_breaker_service or CircuitBreakerService()

        # AWS Secrets Manager client
        settings = get_settings()
        self.secrets_client = boto3.client("secretsmanager", region_name=settings.aws_region)

    def register_webhook(
        self,
        company_id: str,
        target_url: str,
        events: list[WebhookEvent],
        created_by: str,
        description: str | None = None,
    ) -> Webhook:
        """
        Register new webhook with secret generation.

        Workflow:
        1. Generate cryptographically secure secret
        2. Store secret in AWS Secrets Manager
        3. Create Webhook record with secret_arn reference

        Args:
            company_id: Company ID (multi-tenancy)
            target_url: HTTPS webhook endpoint
            events: List of events to subscribe to
            created_by: User ID registering the webhook
            description: Optional webhook description

        Returns:
            Registered Webhook

        Raises:
            ValidationError: If target_url is invalid or events empty
            RepositoryError: If registration fails
        """
        # Validate inputs
        if not target_url.startswith("https://"):
            raise ValidationError("Webhook target_url must use HTTPS")

        if not events:
            raise ValidationError("At least one event subscription required")

        # Generate webhook ID
        webhook_id = f"wh_{uuid.uuid4().hex[:16]}"

        try:
            # Step 1: Generate secret
            webhook_secret = self._generate_webhook_secret()

            # Step 2: Store secret in AWS Secrets Manager
            secret_arn = self._store_secret_in_secrets_manager(
                webhook_id=webhook_id, secret_value=webhook_secret, company_id=company_id
            )

            # Step 3: Create Webhook record
            webhook = Webhook(
                webhookId=webhook_id,
                companyId=company_id,
                targetUrl=target_url,
                events=events,
                secretArn=secret_arn,
                active=True,
                createdAt=datetime.now(UTC).isoformat(),
                createdBy=created_by,
                description=description,
            )

            # Persist to DynamoDB
            created_webhook = self.webhook_repo.create(webhook)

            logger.info(
                f"Registered webhook {webhook_id} for company {company_id}",
                extra={
                    "webhook_id": webhook_id,
                    "company_id": company_id,
                    "events": [e.value for e in events],
                    "target_url": target_url,
                },
            )

            return created_webhook

        except Exception as e:
            logger.error(f"Failed to register webhook: {e}", exc_info=True)

            # Cleanup: Delete secret if webhook creation failed
            if "secret_arn" in locals():
                self._delete_secret(secret_arn)

            raise RepositoryError(f"Failed to register webhook: {e}") from e

    def deliver_event(
        self,
        webhook: Webhook,
        event_type: WebhookEvent,
        request_id: str,
        payload: dict[str, Any],
        project_id: str | None = None,
    ) -> WebhookDelivery:
        """
        Deliver webhook event with HMAC signature.

        Workflow:
        1. Check if webhook is active and not circuit-broken
        2. Retrieve secret from AWS Secrets Manager
        3. Create delivery record (status=PENDING)
        4. Compute HMAC-SHA256 signature
        5. Send HTTP POST with signature header
        6. Update delivery status based on response

        Args:
            webhook: Webhook configuration
            event_type: Event being delivered
            request_id: Decision request ID
            payload: Event payload (will be JSON serialized)
            project_id: Optional project ID for project-level filtering

        Returns:
            WebhookDelivery record with status

        Raises:
            ValidationError: If webhook inactive or circuit broken
        """
        # Check if webhook is active
        if not webhook.active:
            raise ValidationError(f"Webhook {webhook.webhook_id} is inactive")

        # Circuit breaker check
        circuit_state = self.circuit_breaker.check_circuit_state(webhook.webhook_id)
        if circuit_state == CircuitState.OPEN:
            logger.warning(
                f"Circuit OPEN for webhook {webhook.webhook_id}, delivery blocked",
                extra={"webhook_id": webhook.webhook_id, "company_id": webhook.company_id},
            )
            raise ValidationError(f"Webhook {webhook.webhook_id} circuit breaker OPEN - delivery blocked")

        # Check event subscription
        if event_type not in webhook.events:
            logger.debug(
                f"Webhook {webhook.webhook_id} not subscribed to {event_type.value}",
                extra={"webhook_id": webhook.webhook_id, "event_type": event_type.value},
            )
            # Not an error - just skip delivery
            return None

        # Generate delivery ID
        delivery_id = f"del_{uuid.uuid4().hex[:16]}"

        try:
            # Step 1: Retrieve webhook secret
            webhook_secret = self._retrieve_secret(webhook.secret_arn)

            # Step 2: Create delivery record (PENDING)
            # Added project_id for project-level filtering
            delivery = WebhookDelivery(
                deliveryId=delivery_id,
                webhookId=webhook.webhook_id,
                requestId=request_id,
                projectId=project_id,  # project-level filtering
                eventType=event_type,
                payload=payload,
                status=WebhookStatus.PENDING,
                attemptCount=1,
                createdAt=datetime.now(UTC).isoformat(),
            )
            self.delivery_repo.create(delivery)

            # Step 3: Compute signature and send
            response = self._send_webhook(target_url=webhook.target_url, payload=payload, secret=webhook_secret)

            # Step 4: Update delivery status based on response
            if response["success"]:
                self._mark_delivery_success(
                    delivery=delivery,
                    webhook=webhook,
                    response_code=response["status_code"],
                    response_body=response.get("body"),
                    latency_ms=response["latency_ms"],
                )
            else:
                self._mark_delivery_failed(
                    delivery=delivery,
                    webhook=webhook,
                    response_code=response.get("status_code"),
                    error_message=response["error"],
                )

            return delivery

        except Exception as e:
            logger.error(
                f"Failed to deliver webhook {webhook.webhook_id}: {e}",
                exc_info=True,
                extra={"webhook_id": webhook.webhook_id, "delivery_id": delivery_id, "event_type": event_type.value},
            )

            # Mark delivery as failed
            self._mark_delivery_failed(delivery=delivery, webhook=webhook, error_message=str(e))

            return delivery

    def list_webhooks(self, company_id: str) -> list[Webhook]:
        """
        List all webhooks for a company.

        Args:
            company_id: Company ID

        Returns:
            List of Webhook objects
        """
        return self.webhook_repo.list_by_company(company_id)

    def delete_webhook(self, webhook_id: str, company_id: str) -> bool:
        """
        Delete webhook and its secret.

        Args:
            webhook_id: Webhook ID
            company_id: Company ID (multi-tenancy check)

        Returns:
            True if deleted
        """
        # Get webhook (includes multi-tenancy check)
        webhook = self.webhook_repo.get(webhook_id, company_id)
        if not webhook:
            return False

        # Delete secret from Secrets Manager
        try:
            self._delete_secret(webhook.secret_arn)
        except Exception as e:
            logger.warning(f"Failed to delete secret {webhook.secret_arn}: {e}")

        # Delete webhook record
        return self.webhook_repo.delete(webhook_id, company_id)

    # Private helper methods

    def _generate_webhook_secret(self) -> str:
        """
        Generate cryptographically secure webhook secret.

        Returns:
            32-byte hex-encoded secret (64 characters)
        """
        return secrets.token_hex(32)

    def _store_secret_in_secrets_manager(self, webhook_id: str, secret_value: str, company_id: str) -> str:
        """
        Store webhook secret in AWS Secrets Manager.

        Args:
            webhook_id: Webhook ID (used in secret name)
            secret_value: Secret to store
            company_id: Company ID (for tagging)

        Returns:
            Secret ARN

        Raises:
            ClientError: If Secrets Manager operation fails
        """
        secret_name = f"lassare/webhook/{webhook_id}"

        try:
            response = self.secrets_client.create_secret(
                Name=secret_name,
                Description=f"Webhook secret for {webhook_id}",
                SecretString=secret_value,
                Tags=[
                    {"Key": "WebhookId", "Value": webhook_id},
                    {"Key": "CompanyId", "Value": company_id},
                    {"Key": "ManagedBy", "Value": "lassare-webhook-service"},
                ],
            )

            secret_arn = response["ARN"]
            logger.info(f"Stored webhook secret in Secrets Manager: {secret_arn}")

            return secret_arn

        except ClientError as e:
            logger.error(f"Failed to store secret in Secrets Manager: {e}", exc_info=True)
            raise

    def _retrieve_secret(self, secret_arn: str) -> str:
        """
        Retrieve webhook secret from AWS Secrets Manager.

        Args:
            secret_arn: Secret ARN

        Returns:
            Secret value

        Raises:
            ClientError: If secret not found or access denied
        """
        try:
            response = self.secrets_client.get_secret_value(SecretId=secret_arn)
            return response["SecretString"]

        except ClientError as e:
            logger.error(f"Failed to retrieve secret {secret_arn}: {e}", exc_info=True)
            raise

    def _delete_secret(self, secret_arn: str) -> None:
        """
        Delete secret from AWS Secrets Manager.

        Args:
            secret_arn: Secret ARN
        """
        try:
            self.secrets_client.delete_secret(SecretId=secret_arn, ForceDeleteWithoutRecovery=True)
            logger.info(f"Deleted secret {secret_arn}")

        except ClientError as e:
            logger.error(f"Failed to delete secret {secret_arn}: {e}", exc_info=True)
            raise

    def _compute_signature(self, payload: str, secret: str) -> str:
        """
        Compute HMAC-SHA256 signature for webhook payload.

        Args:
            payload: JSON-serialized payload
            secret: Webhook secret

        Returns:
            Hex-encoded signature
        """
        return hmac.new(secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()

    def _send_webhook(self, target_url: str, payload: dict[str, Any], secret: str) -> dict[str, Any]:
        """
        Send HMAC-signed HTTP POST to webhook endpoint.

        Args:
            target_url: Webhook URL
            payload: Event payload
            secret: Webhook secret

        Returns:
            Dict with:
                - success: bool
                - status_code: int (if HTTP response received)
                - body: str (response body, truncated to 1KB)
                - latency_ms: float
                - error: str (if failed)
        """
        start_time = datetime.now(UTC)

        try:
            # Serialize payload
            payload_json = json.dumps(payload, separators=(",", ":"))

            # Compute signature
            signature = self._compute_signature(payload_json, secret)

            # Prepare headers
            headers = {
                "Content-Type": "application/json",
                "X-Lassare-Signature": f"sha256={signature}",
                "User-Agent": "Lassare-Webhook/1.0",
            }

            # Send POST request
            response = requests.post(
                target_url, data=payload_json, headers=headers, timeout=self.DELIVERY_TIMEOUT_SECONDS
            )

            # Calculate latency
            latency_ms = (datetime.now(UTC) - start_time).total_seconds() * 1000

            # Check for success (2xx status codes)
            success = 200 <= response.status_code < 300

            return {
                "success": success,
                "status_code": response.status_code,
                "body": response.text[:1024],  # Truncate to 1KB
                "latency_ms": latency_ms,
            }

        except requests.exceptions.Timeout:
            latency_ms = (datetime.now(UTC) - start_time).total_seconds() * 1000
            return {
                "success": False,
                "latency_ms": latency_ms,
                "error": f"Timeout after {self.DELIVERY_TIMEOUT_SECONDS}s",
            }

        except requests.exceptions.RequestException as e:
            latency_ms = (datetime.now(UTC) - start_time).total_seconds() * 1000
            return {"success": False, "latency_ms": latency_ms, "error": str(e)}

    def _mark_delivery_success(
        self,
        delivery: WebhookDelivery,
        webhook: Webhook,
        response_code: int,
        response_body: str | None,
        latency_ms: float,
    ) -> None:
        """
        Mark delivery as successful and reset webhook failure count.

        Args:
            delivery: WebhookDelivery record
            webhook: Webhook configuration
            response_code: HTTP response code
            response_body: Response body (truncated)
            latency_ms: Delivery latency
        """
        # Update delivery status
        self.delivery_repo.update_status(
            delivery_id=delivery.delivery_id,
            webhook_id=webhook.webhook_id,
            status=WebhookStatus.SUCCESS,
            response_code=response_code,
            response_body=response_body,
            latency_ms=latency_ms,
        )

        # Reset webhook failure count and update last delivery
        self.webhook_repo.update_last_delivery(webhook.webhook_id)

        # Record success in circuit breaker
        # This will reset consecutive failure count and potentially transition HALF_OPEN → CLOSED
        self.circuit_breaker.record_success(webhook.webhook_id)

        logger.info(
            f"Webhook delivery succeeded: {delivery.delivery_id}",
            extra={
                "webhook_id": webhook.webhook_id,
                "delivery_id": delivery.delivery_id,
                "latency_ms": latency_ms,
                "response_code": response_code,
            },
        )

    def _mark_delivery_failed(
        self,
        delivery: WebhookDelivery,
        webhook: Webhook,
        response_code: int | None = None,
        error_message: str | None = None,
    ) -> None:
        """
        Mark delivery as failed and schedule retry if available.

        Args:
            delivery: WebhookDelivery record
            webhook: Webhook configuration
            response_code: HTTP response code (if received)
            error_message: Error message
        """
        # Update delivery status to FAILED initially
        self.delivery_repo.update_status(
            delivery_id=delivery.delivery_id,
            webhook_id=webhook.webhook_id,
            status=WebhookStatus.FAILED,
            response_code=response_code,
            error_message=error_message,
        )

        # Record failure in circuit breaker
        # This will increment failure count and potentially trigger CLOSED → OPEN transition
        circuit_state = self.circuit_breaker.record_failure(webhook.webhook_id)

        # Try to schedule retry if retry_service available
        retry_scheduled = False
        if self.retry_service:
            try:
                retry_scheduled = self.retry_service.schedule_retry(
                    delivery=delivery, webhook_id=webhook.webhook_id, error_message=error_message
                )
            except Exception as e:
                logger.error(f"Failed to schedule retry: {e}", exc_info=True)

        # Only increment failure count if not retrying (permanent failure)
        if not retry_scheduled:
            # Increment webhook failure count
            new_failure_count = webhook.failure_count + 1
            self.webhook_repo.update_failure_count(webhook.webhook_id, new_failure_count)

            logger.warning(
                f"Webhook delivery failed permanently: {delivery.delivery_id}",
                extra={
                    "webhook_id": webhook.webhook_id,
                    "delivery_id": delivery.delivery_id,
                    "error": error_message,
                    "response_code": response_code,
                    "failure_count": new_failure_count,
                    "circuit_state": circuit_state.value,
                },
            )

            # Circuit breaker alert (if OPEN)
            if circuit_state == CircuitState.OPEN:
                logger.error(
                    f"Circuit breaker OPEN for webhook {webhook.webhook_id} - deliveries blocked",
                    extra={
                        "webhook_id": webhook.webhook_id,
                        "company_id": webhook.company_id,
                        "target_url": webhook.target_url,
                    },
                )
        else:
            logger.info(
                f"Webhook delivery failed, retry scheduled: {delivery.delivery_id}",
                extra={
                    "webhook_id": webhook.webhook_id,
                    "delivery_id": delivery.delivery_id,
                    "attempt_count": delivery.attempt_count,
                },
            )
