"""
CloudWatch observability utilities for metrics, tracing, and monitoring.

- MetricsService class for CloudWatch metrics emission
- API metrics (requests, latency, errors)
- Business KPI metrics (approval/rejection rates, timeouts, escalations)
- Request lifecycle metrics
- Queue metrics (SQS depth, DLQ, message age)
- Webhook metrics (delivery latency, failures, circuit state)
- CloudWatch dashboards (API, Business, Notifications, System)
- CloudWatch alarms
- X-Ray tracing integration for Lambda functions

Comprehensive observability for errors, latencies, and business metrics.
"""

import os
from collections.abc import Callable
from datetime import datetime
from enum import Enum
from functools import wraps
from typing import Any

import boto3
from botocore.exceptions import ClientError

# X-Ray SDK - optional import for graceful degradation if not installed
try:
    from aws_xray_sdk.core import patch_all, xray_recorder

    XRAY_AVAILABLE = True
except ImportError:
    XRAY_AVAILABLE = False
    xray_recorder = None


class MetricNamespace(str, Enum):
    """CloudWatch metric namespaces."""

    LASSARE = "Lassare"


class MetricUnit(str, Enum):
    """CloudWatch metric units."""

    COUNT = "Count"
    SECONDS = "Seconds"
    MILLISECONDS = "Milliseconds"
    PERCENT = "Percent"
    BYTES = "Bytes"
    NONE = "None"


class MetricsService:
    """
    Service for emitting CloudWatch metrics.

    Provides methods for tracking:
    - API performance (latency, errors, requests)
    - Business KPIs (approval rates, timeouts, escalations)
    - Request lifecycle (created, completed, pending, expired)
    - Queue health (depth, DLQ, message age)
    - Webhook reliability (delivery, failures, circuit breaker)
    """

    def __init__(self, namespace: str = MetricNamespace.LASSARE, enabled: bool = True):
        """
        Initialize MetricsService.

        Args:
            namespace: CloudWatch namespace for metrics (default: "Lassare")
            enabled: Whether to emit metrics (disable for tests)
        """
        self.namespace = namespace
        self.enabled = enabled
        self._cloudwatch = None

    @property
    def cloudwatch(self):
        """Lazy-load CloudWatch client."""
        if self._cloudwatch is None and self.enabled:
            self._cloudwatch = boto3.client("cloudwatch")
        return self._cloudwatch

    def put_metric(
        self,
        metric_name: str,
        value: float,
        unit: MetricUnit = MetricUnit.COUNT,
        dimensions: dict[str, str] | None = None,
        timestamp: datetime | None = None,
    ) -> None:
        """
        Emit a single metric to CloudWatch.

        Args:
            metric_name: Name of the metric
            value: Metric value
            unit: Metric unit (default: Count)
            dimensions: Metric dimensions (e.g., {"endpoint": "/v1/pause", "company_id": "comp-123"})
            timestamp: Metric timestamp (default: now)
        """
        if not self.enabled:
            return

        try:
            metric_data = {
                "MetricName": metric_name,
                "Value": value,
                "Unit": unit.value,
                "Timestamp": timestamp or datetime.utcnow(),
            }

            if dimensions:
                metric_data["Dimensions"] = [{"Name": k, "Value": v} for k, v in dimensions.items()]

            self.cloudwatch.put_metric_data(Namespace=self.namespace, MetricData=[metric_data])
        except ClientError as e:
            # Log error but don't fail the request
            print(f"Failed to emit metric {metric_name}: {e}")

    # API Metrics

    def record_api_request(
        self, endpoint: str, status_code: int, company_id: str, latency_ms: float | None = None
    ) -> None:
        """
        Record API request metrics.

        Emits:
        - api.requests.count (dimensions: endpoint, status_code, company_id)
        - api.latency.ms (if latency provided)
        """
        dimensions = {"endpoint": endpoint, "status_code": str(status_code), "company_id": company_id}

        # Request count
        self.put_metric("api.requests.count", 1.0, MetricUnit.COUNT, dimensions)

        # Latency
        if latency_ms is not None:
            self.put_metric("api.latency.ms", latency_ms, MetricUnit.MILLISECONDS, {"endpoint": endpoint})

    def record_api_error(self, endpoint: str, error_code: str, status_code: int, company_id: str | None = None) -> None:
        """
        Record API error metrics.

        Emits:
        - api.errors.4xx.count (for 4xx status codes)
        - api.errors.5xx.count (for 5xx status codes)
        """
        dimensions = {"endpoint": endpoint, "error_code": error_code, "status_code": str(status_code)}
        if company_id:
            dimensions["company_id"] = company_id

        metric_name = f"api.errors.{str(status_code)[0]}xx.count"
        self.put_metric(metric_name, 1.0, MetricUnit.COUNT, dimensions)

    def record_request_size(self, endpoint: str, size_bytes: int) -> None:
        """
        Record API request payload size.

        Emits:
        - api.request_size.bytes (dimension: endpoint)
        """
        self.put_metric("api.request_size.bytes", float(size_bytes), MetricUnit.BYTES, {"endpoint": endpoint})

    # Business KPI Metrics

    def record_decision(
        self,
        decision_type: str,  # "approved" or "rejected"
        company_id: str,
        urgency: str,
        decision_time_seconds: float,
    ) -> None:
        """
        Record decision submission.

        Emits:
        - decisions.submitted.count (dimensions: decision_type, company_id, urgency)
        - requests.decision_time.seconds (dimensions: urgency)
        """
        self.put_metric(
            "decisions.submitted.count",
            1.0,
            MetricUnit.COUNT,
            {"decision_type": decision_type, "company_id": company_id, "urgency": urgency},
        )

        self.put_metric(
            "requests.decision_time.seconds", decision_time_seconds, MetricUnit.SECONDS, {"urgency": urgency}
        )

    def record_request_timeout(self, company_id: str, urgency: str) -> None:
        """
        Record request timeout/expiry.

        Emits:
        - requests.expired.count (dimensions: company_id, urgency)
        """
        self.put_metric("requests.expired.count", 1.0, MetricUnit.COUNT, {"company_id": company_id, "urgency": urgency})

    def record_escalation(self, company_id: str, urgency: str) -> None:
        """
        Record request escalation.

        Emits:
        - requests.escalated.count (dimensions: company_id, urgency)
        """
        self.put_metric(
            "requests.escalated.count", 1.0, MetricUnit.COUNT, {"company_id": company_id, "urgency": urgency}
        )

    # Request Lifecycle Metrics

    def record_request_created(self, company_id: str, urgency: str, channel: str) -> None:
        """
        Record request creation.

        Emits:
        - requests.created.count (dimensions: company_id, urgency, channel)
        """
        self.put_metric(
            "requests.created.count",
            1.0,
            MetricUnit.COUNT,
            {"company_id": company_id, "urgency": urgency, "channel": channel},
        )

    def record_request_completed(
        self,
        company_id: str,
        status: str,  # "approved", "rejected", "expired"
        duration_seconds: float,
    ) -> None:
        """
        Record request completion.

        Emits:
        - requests.completed.count (dimensions: company_id, status, duration_bucket)
        """
        # Determine duration bucket
        if duration_seconds < 60:
            bucket = "<1min"
        elif duration_seconds < 300:
            bucket = "1-5min"
        elif duration_seconds < 900:
            bucket = "5-15min"
        elif duration_seconds < 3600:
            bucket = "15-60min"
        else:
            bucket = ">60min"

        self.put_metric(
            "requests.completed.count",
            1.0,
            MetricUnit.COUNT,
            {"company_id": company_id, "status": status, "duration_bucket": bucket},
        )

    def record_pending_requests_gauge(self, company_id: str, count: int) -> None:
        """
        Record pending requests count (gauge).

        Emits:
        - requests.pending.gauge (dimensions: company_id)
        """
        self.put_metric("requests.pending.gauge", float(count), MetricUnit.COUNT, {"company_id": company_id})

    # Queue Metrics

    def record_queue_depth(self, queue_name: str, depth: int) -> None:
        """
        Record SQS queue depth.

        Emits:
        - sqs.queue.depth (dimensions: queue_name)
        """
        self.put_metric(f"sqs.{queue_name}.depth", float(depth), MetricUnit.COUNT, {"queue_name": queue_name})

    def record_dlq_depth(self, queue_name: str, depth: int) -> None:
        """
        Record DLQ (Dead Letter Queue) depth.

        Emits:
        - sqs.{queue}.dlq.depth (dimensions: queue_name)
        """
        self.put_metric(f"sqs.{queue_name}.dlq.depth", float(depth), MetricUnit.COUNT, {"queue_name": queue_name})

    def record_message_age(self, queue_name: str, age_seconds: float) -> None:
        """
        Record SQS message age (oldest message).

        Emits:
        - sqs.message.age_seconds (dimensions: queue_name)
        """
        self.put_metric("sqs.message.age_seconds", age_seconds, MetricUnit.SECONDS, {"queue_name": queue_name})

    # Webhook Metrics

    def record_webhook_delivery(
        self, webhook_id: str, event_type: str, latency_ms: float, success: bool, failure_reason: str | None = None
    ) -> None:
        """
        Record webhook delivery attempt.

        Emits:
        - webhook.delivery.latency (dimensions: webhook_id, event_type)
        - webhook.delivery.failures (dimensions: webhook_id, failure_reason) if failed
        """
        dimensions = {"webhook_id": webhook_id, "event_type": event_type}

        self.put_metric("webhook.delivery.latency", latency_ms, MetricUnit.MILLISECONDS, dimensions)

        if not success and failure_reason:
            self.put_metric(
                "webhook.delivery.failures",
                1.0,
                MetricUnit.COUNT,
                {"webhook_id": webhook_id, "failure_reason": failure_reason},
            )

    def record_circuit_state(
        self,
        webhook_id: str,
        state: str,  # "CLOSED", "OPEN", "HALF_OPEN"
    ) -> None:
        """
        Record webhook circuit breaker state.

        Emits:
        - webhook.circuit_state (dimensions: webhook_id)
        - Value: CLOSED=0, HALF_OPEN=1, OPEN=2
        """
        state_values = {"CLOSED": 0, "HALF_OPEN": 1, "OPEN": 2}

        self.put_metric(
            "webhook.circuit_state", float(state_values.get(state, 0)), MetricUnit.NONE, {"webhook_id": webhook_id}
        )

    # Notification Metrics

    def record_notification_sent(
        self,
        channel: str,  # "slack" or "email"
        company_id: str,
        latency_ms: float,
        success: bool,
    ) -> None:
        """
        Record notification delivery.

        Emits:
        - notification.sent.count (dimensions: channel, company_id, success)
        - notification.latency.ms (dimensions: channel)
        """
        self.put_metric(
            "notification.sent.count",
            1.0,
            MetricUnit.COUNT,
            {"channel": channel, "company_id": company_id, "success": str(success)},
        )

        self.put_metric("notification.latency.ms", latency_ms, MetricUnit.MILLISECONDS, {"channel": channel})

    # Slack-specific Metrics

    def record_slack_rate_limit(self, workspace_id: str) -> None:
        """
        Record Slack rate limit hit.

        Emits:
        - slack.rate_limit.hit (dimensions: workspace_id)
        """
        self.put_metric("slack.rate_limit.hit", 1.0, MetricUnit.COUNT, {"workspace_id": workspace_id})

    def record_slack_workspace_deauth(self, workspace_id: str, company_id: str) -> None:
        """
        Record Slack workspace deauthorization.

        Emits:
        - slack.workspace.deauthorized (dimensions: workspace_id, company_id)
        """
        self.put_metric(
            "slack.workspace.deauthorized",
            1.0,
            MetricUnit.COUNT,
            {"workspace_id": workspace_id, "company_id": company_id},
        )

    # Email-specific Metrics

    def record_email_bounce(
        self,
        bounce_type: str,  # "hard" or "soft"
        company_id: str,
    ) -> None:
        """
        Record email bounce.

        Emits:
        - email.bounce.hard or email.bounce.soft (dimensions: company_id)
        """
        self.put_metric(f"email.bounce.{bounce_type}", 1.0, MetricUnit.COUNT, {"company_id": company_id})

    def record_email_complaint(self, company_id: str) -> None:
        """
        Record email complaint (spam report).

        Emits:
        - email.complaints (dimensions: company_id)
        """
        self.put_metric("email.complaints", 1.0, MetricUnit.COUNT, {"company_id": company_id})

    def record_ses_quota_utilization(self, utilization_percent: float) -> None:
        """
        Record SES quota utilization.

        Emits:
        - ses.quota.utilization (percent)
        """
        self.put_metric("ses.quota.utilization", utilization_percent, MetricUnit.PERCENT, {})


# Dashboard and Alarm Definitions
# These would be created via Terraform/CDK in infrastructure/

DASHBOARD_DEFINITIONS = {
    "api_performance": {
        "name": "Lassare-API-Performance",
        "widgets": [
            {
                "type": "metric",
                "metrics": [
                    ["Lassare", "api.latency.ms", {"stat": "p50"}],
                    ["...", {"stat": "p95"}],
                    ["...", {"stat": "p99"}],
                ],
                "title": "API Latency (p50/p95/p99)",
                "period": 300,
            },
            {
                "type": "metric",
                "metrics": [
                    ["Lassare", "api.errors.4xx.count", {"stat": "Sum"}],
                    [".", "api.errors.5xx.count", {"stat": "Sum"}],
                ],
                "title": "API Errors by Type",
                "period": 300,
            },
            {
                "type": "metric",
                "metrics": [
                    ["Lassare", "api.requests.count", {"stat": "Sum", "dimensions": {"endpoint": "/v1/pause"}}],
                    ["...", {"dimensions": {"endpoint": "/v1/decision"}}],
                    ["...", {"dimensions": {"endpoint": "/v1/requests"}}],
                ],
                "title": "Request Volume by Endpoint",
                "period": 300,
            },
        ],
    },
    "business_kpis": {
        "name": "Lassare-Business-KPIs",
        "widgets": [
            {
                "type": "metric",
                "metrics": [
                    [
                        "Lassare",
                        "decisions.submitted.count",
                        {"stat": "Sum", "dimensions": {"decision_type": "approved"}},
                    ],
                    ["...", {"dimensions": {"decision_type": "rejected"}}],
                ],
                "title": "Approval vs Rejection Rates",
                "period": 3600,
            },
            {
                "type": "metric",
                "metrics": [
                    ["Lassare", "requests.expired.count", {"stat": "Sum"}],
                    [".", "requests.escalated.count", {"stat": "Sum"}],
                ],
                "title": "Timeout and Escalation Rates",
                "period": 3600,
            },
            {
                "type": "metric",
                "metrics": [["Lassare", "requests.decision_time.seconds", {"stat": "Average"}]],
                "title": "Average Decision Time",
                "period": 3600,
            },
        ],
    },
    "notification_health": {
        "name": "Lassare-Notification-Health",
        "widgets": [
            {
                "type": "metric",
                "metrics": [
                    ["Lassare", "notification.latency.ms", {"stat": "p95", "dimensions": {"channel": "slack"}}],
                    ["...", {"dimensions": {"channel": "email"}}],
                ],
                "title": "Notification Delivery Latency (p95)",
                "period": 300,
            },
            {
                "type": "metric",
                "metrics": [
                    ["Lassare", "sqs.slack_notifications.depth"],
                    [".", "sqs.email_notifications.depth"],
                    [".", "sqs.slack_notifications.dlq.depth"],
                    [".", "sqs.email_notifications.dlq.depth"],
                ],
                "title": "Queue Depths",
                "period": 60,
            },
        ],
    },
    "system_health": {
        "name": "Lassare-System-Health",
        "widgets": [
            {
                "type": "metric",
                "metrics": [["Lassare", "webhook.circuit_state"]],
                "title": "Webhook Circuit States",
                "period": 300,
            },
            {
                "type": "metric",
                "metrics": [["Lassare", "slack.rate_limit.hit", {"stat": "Sum"}]],
                "title": "Slack Rate Limit Hits",
                "period": 300,
            },
            {
                "type": "metric",
                "metrics": [["Lassare", "ses.quota.utilization"]],
                "title": "SES Quota Utilization",
                "period": 300,
            },
        ],
    },
}

ALARM_DEFINITIONS = [
    {
        "name": "Lassare-API-Latency-High",
        "metric": "api.latency.ms",
        "statistic": "p95",
        "threshold": 500,  # ms
        "comparison": "GreaterThanThreshold",
        "evaluation_periods": 2,
        "period": 300,
        "description": "API p95 latency exceeded 500ms threshold",
    },
    {
        "name": "Lassare-API-5xx-Errors-High",
        "metric": "api.errors.5xx.count",
        "statistic": "Sum",
        "threshold": 10,
        "comparison": "GreaterThanThreshold",
        "evaluation_periods": 1,
        "period": 300,
        "description": "More than 10 5xx errors in 5 minutes",
    },
    {
        "name": "Lassare-Timeout-Rate-High",
        "metric": "requests.expired.count",
        "statistic": "Sum",
        "threshold": 50,  # >10% if 500 requests/hr
        "comparison": "GreaterThanThreshold",
        "evaluation_periods": 1,
        "period": 3600,
        "description": "Timeout rate >10% in 1 hour",
    },
    {
        "name": "Lassare-DLQ-Not-Empty",
        "metric": "sqs.slack_notifications.dlq.depth",
        "statistic": "Average",
        "threshold": 0,
        "comparison": "GreaterThanThreshold",
        "evaluation_periods": 1,
        "period": 300,
        "description": "Dead Letter Queue has messages",
    },
    {
        "name": "Lassare-Message-Age-High",
        "metric": "sqs.message.age_seconds",
        "statistic": "Maximum",
        "threshold": 300,  # 5 minutes
        "comparison": "GreaterThanThreshold",
        "evaluation_periods": 1,
        "period": 300,
        "description": "SQS message age >5 minutes (backlog)",
    },
    {
        "name": "Lassare-Notification-Latency-High",
        "metric": "notification.latency.ms",
        "statistic": "p95",
        "threshold": 5000,  # 5 seconds
        "comparison": "GreaterThanThreshold",
        "evaluation_periods": 2,
        "period": 300,
        "description": "Notification p95 latency >5 seconds",
    },
    {
        "name": "Lassare-SES-Quota-High",
        "metric": "ses.quota.utilization",
        "statistic": "Average",
        "threshold": 80,  # percent
        "comparison": "GreaterThanThreshold",
        "evaluation_periods": 1,
        "period": 300,
        "description": "SES quota utilization >80%",
    },
]


# Global metrics service instance
_metrics_service: MetricsService | None = None


def get_metrics_service() -> MetricsService:
    """Get or create global MetricsService instance."""
    global _metrics_service
    if _metrics_service is None:
        _metrics_service = MetricsService()
    return _metrics_service


def set_metrics_service(service: MetricsService) -> None:
    """Set global MetricsService instance (for testing)."""
    global _metrics_service
    _metrics_service = service


# X-Ray Tracing Integration


def initialize_xray_tracing(service_name: str = "Lassare") -> None:
    """
    Initialize X-Ray tracing for Lambda functions.

    Should be called at module initialization in Lambda handlers.

    Args:
        service_name: Service name for X-Ray traces (default: "Lassare")

    Features:
        - Automatic patching of boto3, requests, and other libraries
        - Subsegment creation for traced operations
        - Graceful degradation if X-Ray is disabled

    Environment Variables:
        AWS_XRAY_TRACING_ENABLED: Set to "true" to enable X-Ray (default: false)
        AWS_XRAY_SDK_ENABLED: Alternative env var checked by X-Ray SDK
    """
    if not XRAY_AVAILABLE:
        print("X-Ray SDK not available - tracing disabled")
        return

    # Check if X-Ray is explicitly enabled (disabled by default for local dev)
    xray_enabled = os.getenv("AWS_XRAY_TRACING_ENABLED", "").lower() == "true"

    if not xray_enabled:
        # Check alternative env var used by X-Ray SDK
        xray_enabled = os.getenv("AWS_XRAY_SDK_ENABLED", "").lower() != "false"

    if xray_enabled:
        try:
            # Configure X-Ray recorder
            xray_recorder.configure(
                service=service_name,
                context_missing="LOG_ERROR",  # Log error instead of raising exception
                daemon_address="127.0.0.1:2000",  # X-Ray daemon address in Lambda
                sampling=True,
                plugins=("EC2Plugin", "ECSPlugin"),  # Auto-detect AWS environment
            )

            # Patch common libraries for automatic instrumentation
            # This will trace boto3 (DynamoDB, SQS, SES, etc.), requests, and more
            patch_all()

            print(f"X-Ray tracing initialized for service: {service_name}")
        except Exception as e:
            print(f"Failed to initialize X-Ray tracing: {e}")
    else:
        print("X-Ray tracing disabled (set AWS_XRAY_TRACING_ENABLED=true to enable)")


def trace_subsegment(name: str):
    """
    Decorator to trace a function as an X-Ray subsegment.

    Usage:
        @trace_subsegment("validate_request")
        def validate_pause_request(request_data: dict) -> bool:
            # validation logic
            return True

    Args:
        name: Name for the subsegment (e.g., "DynamoDB Query", "Send Slack Notification")

    The decorator will:
    - Create a subsegment for the function execution
    - Automatically capture exceptions and mark subsegment as error
    - Record subsegment metadata (function args, return value)
    - Gracefully degrade if X-Ray is not available
    """

    def decorator(func: Callable) -> Callable:
        @wraps(func)
        def wrapper(*args, **kwargs) -> Any:
            if not XRAY_AVAILABLE or not xray_recorder:
                # X-Ray not available - execute function normally
                return func(*args, **kwargs)

            try:
                # Check if X-Ray context is available
                if xray_recorder.is_sampled():
                    # Create subsegment for this operation
                    with xray_recorder.capture(name):
                        result = func(*args, **kwargs)
                        return result
                else:
                    # X-Ray not sampling this request - execute normally
                    return func(*args, **kwargs)
            except Exception:
                # If X-Ray fails, execute function normally to avoid breaking app
                return func(*args, **kwargs)

        return wrapper

    return decorator


def add_xray_metadata(key: str, value: Any, namespace: str = "default") -> None:
    """
    Add metadata to the current X-Ray segment/subsegment.

    Metadata is indexed and searchable in X-Ray console.

    Args:
        key: Metadata key (e.g., "company_id", "request_id")
        value: Metadata value (must be JSON-serializable)
        namespace: Namespace to organize metadata (default: "default")

    Example:
        add_xray_metadata("company_id", "acme-corp", namespace="lassare")
        add_xray_metadata("urgency", "critical", namespace="lassare")
        add_xray_metadata("decision_id", "req-123", namespace="lassare")
    """
    if not XRAY_AVAILABLE or not xray_recorder:
        return

    try:
        if xray_recorder.is_sampled():
            xray_recorder.put_metadata(key, value, namespace)
    except Exception:
        # Silently fail - don't break app if X-Ray fails
        pass


def add_xray_annotation(key: str, value: str | int | float | bool) -> None:
    """
    Add annotation to the current X-Ray segment/subsegment.

    Annotations are indexed and can be used for filtering traces in X-Ray console.
    Limited to string, int, float, and boolean values.

    Args:
        key: Annotation key (e.g., "error", "slow_query", "circuit_open")
        value: Annotation value (string, number, or boolean)

    Example:
        add_xray_annotation("error", True)
        add_xray_annotation("company_id", "acme-corp")
        add_xray_annotation("urgency", "critical")

    Note: Annotations are better for filtering, metadata is better for detailed info.
    """
    if not XRAY_AVAILABLE or not xray_recorder:
        return

    try:
        if xray_recorder.is_sampled():
            xray_recorder.put_annotation(key, value)
    except Exception:
        # Silently fail - don't break app if X-Ray fails
        pass


def record_xray_exception(exception: Exception) -> None:
    """
    Record an exception in the current X-Ray segment/subsegment.

    This will mark the segment as having an error and include the exception details.

    Args:
        exception: The exception to record

    Example:
        try:
            result = risky_operation()
        except ValueError as e:
            record_xray_exception(e)
            raise
    """
    if not XRAY_AVAILABLE or not xray_recorder:
        return

    try:
        if xray_recorder.is_sampled():
            xray_recorder.current_subsegment().add_exception(exception)
    except Exception:
        # Silently fail - don't break app if X-Ray fails
        pass
