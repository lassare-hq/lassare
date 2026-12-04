"""
Timeout Monitor Lambda

- Create timeout-monitor Lambda in src/lambdas/timeout_monitor.py
- Add structured CloudWatch logging for batch processing (ops debugging)

Responsibilities:
- Scheduled Lambda triggered by EventBridge (every 5 minutes)
- Calls TimeoutService.monitor_requests() to process pending requests
- Checks reminder_at, escalate_at, expires_at for each pending request
- Updates request status to "expired" when expires_at is reached
- Sends reminders and triggers escalations as needed
- Emits CloudWatch metrics for monitoring

Observability:
- Structured logs with log_type=timeout_monitor_batch for CloudWatch filtering
- Batch stats: requests checked, expired, reminded, escalated
- Processing duration, errors encountered
- Per-company breakdown for multi-tenant debugging

Urgency-based timeout and escalation behavior
"""

import json
import logging
import os
import time

from src.repositories.request_repo import DecisionRequestRepository
from src.repositories.settings_repo import CompanySettingsRepository, ProjectSettingsRepository
from src.services.agent_callback_service import AgentCallbackService
from src.services.config_service import ConfigService
from src.services.escalation_service import EscalationService
from src.services.notification_service import NotificationService
from src.services.timeout_service import TimeoutService
from src.utils.observability import get_metrics_service, initialize_xray_tracing

# Configure logging
logger = logging.getLogger()
logger.setLevel(logging.INFO)


def _log_batch_event(
    event_type: str,
    batch_size: int,
    stats: dict | None = None,
    duration_ms: float | None = None,
    error: str | None = None,
    extra: dict | None = None,
) -> None:
    """
    Log structured timeout monitor batch event for CloudWatch filtering and ops debugging.

    All batch events logged with consistent structure for:
    - Ops debugging (processing issues, slow batches)
    - Capacity planning (batch sizes, processing times)
    - Health monitoring (error rates, backlog depth)

    Args:
        event_type: Type of event (batch_start, batch_complete, batch_error)
        batch_size: Configured batch size limit
        stats: Processing statistics (reminders_sent, escalations_triggered, etc.)
        duration_ms: Total processing duration
        error: Error message if failed
        extra: Additional context
    """
    log_data = {
        "log_type": "timeout_monitor_batch",
        "event_type": event_type,
        "batch_size_limit": batch_size,
    }

    if stats:
        log_data["stats"] = stats
        log_data["total_processed"] = sum(v for v in stats.values() if isinstance(v, int))
    if duration_ms is not None:
        log_data["duration_ms"] = round(duration_ms, 2)
    if error:
        log_data["error"] = error
    if extra:
        log_data.update(extra)

    # Use appropriate log level based on event type
    if event_type == "batch_error":
        logger.error(json.dumps(log_data))
    elif event_type == "batch_complete" and stats and stats.get("errors", 0) > 0:
        # Partial success with some errors - warn level
        logger.warning(json.dumps(log_data))
    else:
        logger.info(json.dumps(log_data))

# Initialize X-Ray tracing
if os.environ.get("AWS_XRAY_DAEMON_ADDRESS"):
    initialize_xray_tracing(service_name="Lassare-TimeoutMonitor")

# Global metrics service
metrics = get_metrics_service()


def _create_timeout_service() -> TimeoutService:
    """
    Create TimeoutService with all dependencies.

    Initializes:
    - DecisionRequestRepository
    - NotificationService
    - EscalationService
    - AgentCallbackService
    """
    # Initialize repositories
    request_repo = DecisionRequestRepository()
    company_settings_repo = CompanySettingsRepository()
    project_settings_repo = ProjectSettingsRepository()

    # Initialize services
    config_service = ConfigService(
        company_settings_repo=company_settings_repo,
        project_settings_repo=project_settings_repo,
    )

    notification_service = NotificationService(
        config_service=config_service,
    )

    callback_service = AgentCallbackService()

    escalation_service = EscalationService(
        config_service=config_service,
        notification_service=notification_service,
        callback_service=callback_service,
    )

    timeout_service = TimeoutService(
        request_repo=request_repo,
        notification_service=notification_service,
        escalation_service=escalation_service,
        callback_service=callback_service,
    )

    return timeout_service


def lambda_handler(event: dict, context: dict) -> dict:
    """
    AWS Lambda handler for scheduled timeout monitoring.

    Triggered by EventBridge rule every 5 minutes.

    Args:
        event: EventBridge scheduled event
        context: Lambda context object

    Returns:
        Dict with processing statistics

    Event Structure (EventBridge scheduled):
        {
            "version": "0",
            "id": "...",
            "detail-type": "Scheduled Event",
            "source": "aws.events",
            "time": "2025-12-08T10:00:00Z",
            "region": "us-east-1",
            "resources": ["arn:aws:events:..."],
            "detail": {}
        }
    """
    start_time = time.time()

    # Get batch size from environment
    batch_size = int(os.environ.get("TIMEOUT_MONITOR_BATCH_SIZE", "100"))
    environment = os.environ.get("ENVIRONMENT", "unknown")

    # Log batch start
    _log_batch_event(
        event_type="batch_start",
        batch_size=batch_size,
        extra={"environment": environment},
    )

    try:
        # Create timeout service with dependencies
        timeout_service = _create_timeout_service()

        # Process pending requests
        stats = timeout_service.monitor_requests(batch_size=batch_size)

        duration_ms = (time.time() - start_time) * 1000

        # Log batch completion with stats
        _log_batch_event(
            event_type="batch_complete",
            batch_size=batch_size,
            stats=stats,
            duration_ms=duration_ms,
            extra={
                "environment": environment,
                "has_more": stats.get("has_more", False),  # Indicates if backlog exists
            },
        )

        # Emit summary metrics
        metrics.put_metric("timeout_monitor.invocations", 1)
        metrics.put_metric("timeout_monitor.requests_processed", sum(v for v in stats.values() if isinstance(v, int)))
        metrics.put_metric("timeout_monitor.duration_ms", duration_ms)

        # Emit individual stat metrics for dashboards
        metrics.put_metric("timeout_monitor.reminders_sent", stats.get("reminders_sent", 0))
        metrics.put_metric("timeout_monitor.escalations_triggered", stats.get("escalations_triggered", 0))
        metrics.put_metric("timeout_monitor.requests_expired", stats.get("requests_expired", 0))
        metrics.put_metric("timeout_monitor.requests_failed", stats.get("requests_failed", 0))
        metrics.put_metric("timeout_monitor.errors", stats.get("errors", 0))

        return {
            "statusCode": 200,
            "body": {
                "message": "Timeout monitoring completed",
                "stats": stats,
                "duration_ms": round(duration_ms, 2),
            },
        }

    except Exception as e:
        duration_ms = (time.time() - start_time) * 1000

        # Log batch error
        _log_batch_event(
            event_type="batch_error",
            batch_size=batch_size,
            duration_ms=duration_ms,
            error=str(e),
            extra={"environment": environment},
        )

        logger.exception(f"Error in timeout monitoring: {e}")
        metrics.put_metric("timeout_monitor.errors", 1)
        metrics.put_metric("timeout_monitor.failures", 1)

        return {
            "statusCode": 500,
            "body": {
                "message": "Error in timeout monitoring",
                "error": str(e),
                "duration_ms": round(duration_ms, 2),
            },
        }


# Export handler for Lambda
__all__ = ["lambda_handler"]
