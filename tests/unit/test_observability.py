"""
Unit tests for CloudWatch Observability (MetricsService)

Tests metric emission, dashboard configuration, and alarm setup.
"""

from unittest.mock import Mock

import pytest

from src.utils.observability import MetricsService, MetricUnit


class TestMetricsService:
    """Test MetricsService CloudWatch integration"""

    def setup_method(self):
        """Initialize MetricsService with mocked CloudWatch client"""
        self.mock_cloudwatch = Mock()
        self.metrics = MetricsService(namespace="Lassare/Test")
        # Inject mock client directly
        self.metrics._cloudwatch = self.mock_cloudwatch

    def test_put_metric_basic(self):
        """Test basic metric emission"""
        self.metrics.put_metric(metric_name="test.metric", value=1.0, unit=MetricUnit.COUNT)

        self.mock_cloudwatch.put_metric_data.assert_called_once()
        call_args = self.mock_cloudwatch.put_metric_data.call_args

        assert call_args[1]["Namespace"] == "Lassare/Test"
        assert len(call_args[1]["MetricData"]) == 1
        metric_data = call_args[1]["MetricData"][0]
        assert metric_data["MetricName"] == "test.metric"
        assert metric_data["Value"] == 1.0
        assert metric_data["Unit"] == "Count"

    def test_put_metric_with_dimensions(self):
        """Test metric with dimensions"""
        self.metrics.put_metric(
            metric_name="api.requests",
            value=1.0,
            unit=MetricUnit.COUNT,
            dimensions={"endpoint": "/v1/pause", "status_code": "200"},
        )

        call_args = self.mock_cloudwatch.put_metric_data.call_args
        dimensions = call_args[1]["MetricData"][0]["Dimensions"]

        assert len(dimensions) == 2
        dim_dict = {d["Name"]: d["Value"] for d in dimensions}
        assert dim_dict["endpoint"] == "/v1/pause"
        assert dim_dict["status_code"] == "200"


class TestAPIMetrics:
    """Test API metrics"""

    def setup_method(self):
        """Initialize MetricsService"""
        self.mock_cloudwatch = Mock()
        self.metrics = MetricsService()
        self.metrics._cloudwatch = self.mock_cloudwatch

    def test_record_api_request(self):
        """Test API request metric recording"""
        self.metrics.record_api_request(endpoint="/v1/pause", status_code=200, company_id="comp_123", latency_ms=125.5)

        # Should emit multiple metrics
        assert self.mock_cloudwatch.put_metric_data.call_count >= 2

        # Verify request count metric
        calls = self.mock_cloudwatch.put_metric_data.call_args_list
        metric_names = []
        for call_obj in calls:
            for metric in call_obj[1]["MetricData"]:
                metric_names.append(metric["MetricName"])

        assert "api.requests.count" in metric_names
        assert "api.latency.ms" in metric_names

    def test_record_4xx_error(self):
        """Test 4xx error metric"""
        self.metrics.record_api_error(
            endpoint="/v1/pause", error_code="BAD_REQUEST", status_code=400, company_id="comp_123"
        )

        calls = self.mock_cloudwatch.put_metric_data.call_args_list
        metric_names = []
        for call_obj in calls:
            for metric in call_obj[1]["MetricData"]:
                metric_names.append(metric["MetricName"])

        assert "api.errors.4xx.count" in metric_names

    def test_record_5xx_error(self):
        """Test 5xx error metric"""
        self.metrics.record_api_error(
            endpoint="/v1/decision", error_code="INTERNAL_ERROR", status_code=500, company_id="comp_123"
        )

        calls = self.mock_cloudwatch.put_metric_data.call_args_list
        metric_names = []
        for call_obj in calls:
            for metric in call_obj[1]["MetricData"]:
                metric_names.append(metric["MetricName"])

        assert "api.errors.5xx.count" in metric_names


class TestBusinessKPIMetrics:
    """Test Business KPI metrics"""

    def setup_method(self):
        """Initialize MetricsService"""
        self.mock_cloudwatch = Mock()
        self.metrics = MetricsService()
        self.metrics._cloudwatch = self.mock_cloudwatch

    def test_record_decision_approval(self):
        """Test decision approval metric"""
        self.metrics.record_decision(
            decision_type="approve", company_id="comp_123", urgency="high", decision_time_seconds=120.5
        )

        calls = self.mock_cloudwatch.put_metric_data.call_args_list
        metric_names = []
        for call_obj in calls:
            for metric in call_obj[1]["MetricData"]:
                metric_names.append(metric["MetricName"])

        assert "decisions.submitted.count" in metric_names

    def test_record_request_timeout(self):
        """Test request timeout metric"""
        self.metrics.record_request_timeout(company_id="comp_123", urgency="medium")

        calls = self.mock_cloudwatch.put_metric_data.call_args_list
        metric_names = []
        for call_obj in calls:
            for metric in call_obj[1]["MetricData"]:
                metric_names.append(metric["MetricName"])

        assert "requests.expired.count" in metric_names


class TestQueueMetrics:
    """Test Queue metrics"""

    def setup_method(self):
        """Initialize MetricsService"""
        self.mock_cloudwatch = Mock()
        self.metrics = MetricsService()
        self.metrics._cloudwatch = self.mock_cloudwatch

    def test_record_queue_depth(self):
        """Test SQS queue depth metric"""
        self.metrics.record_queue_depth(queue_name="slack_notifications", depth=42)

        call_args = self.mock_cloudwatch.put_metric_data.call_args
        metric = call_args[1]["MetricData"][0]

        assert metric["MetricName"] == "sqs.slack_notifications.depth"
        assert metric["Value"] == 42
        assert metric["Unit"] == "Count"

    def test_record_dlq_depth(self):
        """Test DLQ depth metric"""
        self.metrics.record_dlq_depth(queue_name="email_notifications", depth=0)

        call_args = self.mock_cloudwatch.put_metric_data.call_args
        metric = call_args[1]["MetricData"][0]

        assert metric["MetricName"] == "sqs.email_notifications.dlq.depth"
        assert metric["Value"] == 0


class TestWebhookMetrics:
    """Test Webhook metrics"""

    def setup_method(self):
        """Initialize MetricsService"""
        self.mock_cloudwatch = Mock()
        self.metrics = MetricsService()
        self.metrics._cloudwatch = self.mock_cloudwatch

    def test_record_webhook_delivery_success(self):
        """Test webhook delivery latency"""
        self.metrics.record_webhook_delivery(
            webhook_id="webhook_123", event_type="decision_made", latency_ms=1500.0, success=True
        )

        calls = self.mock_cloudwatch.put_metric_data.call_args_list
        metric_names = []
        for call_obj in calls:
            for metric in call_obj[1]["MetricData"]:
                metric_names.append(metric["MetricName"])

        assert "webhook.delivery.latency" in metric_names

    def test_record_webhook_delivery_failure(self):
        """Test webhook delivery failure"""
        self.metrics.record_webhook_delivery(
            webhook_id="webhook_123",
            event_type="decision_made",
            latency_ms=5000.0,
            success=False,
            failure_reason="timeout",
        )

        calls = self.mock_cloudwatch.put_metric_data.call_args_list
        metric_names = []
        for call_obj in calls:
            for metric in call_obj[1]["MetricData"]:
                metric_names.append(metric["MetricName"])

        assert "webhook.delivery.failures" in metric_names


class TestMetricUnits:
    """Test metric unit enum"""

    def test_metric_units_defined(self):
        """Verify all required metric units are defined"""
        assert MetricUnit.COUNT == "Count"
        assert MetricUnit.MILLISECONDS == "Milliseconds"
        assert MetricUnit.PERCENT == "Percent"
        assert MetricUnit.BYTES == "Bytes"


class TestRequestLifecycleMetrics:
    """Test request lifecycle metrics"""

    def setup_method(self):
        """Initialize MetricsService"""
        self.mock_cloudwatch = Mock()
        self.metrics = MetricsService()
        self.metrics._cloudwatch = self.mock_cloudwatch

    def test_record_request_created(self):
        """Test request creation metric"""
        self.metrics.record_request_created(company_id="comp_123", urgency="critical", channel="slack")

        call_args = self.mock_cloudwatch.put_metric_data.call_args
        metric = call_args[1]["MetricData"][0]
        assert metric["MetricName"] == "requests.created.count"

    def test_record_request_completed_duration_buckets(self):
        """Test request completion with duration bucketing"""
        test_cases = [(30, "<1min"), (120, "1-5min"), (600, "5-15min"), (1800, "15-60min"), (7200, ">60min")]

        for duration, expected_bucket in test_cases:
            self.mock_cloudwatch.reset_mock()
            self.metrics.record_request_completed(company_id="comp_123", status="approved", duration_seconds=duration)

            call_args = self.mock_cloudwatch.put_metric_data.call_args
            metric = call_args[1]["MetricData"][0]
            dimensions = {d["Name"]: d["Value"] for d in metric["Dimensions"]}
            assert dimensions["duration_bucket"] == expected_bucket

    def test_record_pending_requests_gauge(self):
        """Test pending requests gauge metric"""
        self.metrics.record_pending_requests_gauge(company_id="comp_123", count=42)

        call_args = self.mock_cloudwatch.put_metric_data.call_args
        metric = call_args[1]["MetricData"][0]
        assert metric["MetricName"] == "requests.pending.gauge"
        assert metric["Value"] == 42.0


class TestNotificationMetrics:
    """Test notification metrics"""

    def setup_method(self):
        """Initialize MetricsService"""
        self.mock_cloudwatch = Mock()
        self.metrics = MetricsService()
        self.metrics._cloudwatch = self.mock_cloudwatch

    def test_record_notification_sent(self):
        """Test notification sent metric"""
        self.metrics.record_notification_sent(channel="slack", company_id="comp_123", latency_ms=300.0, success=True)

        # Should emit 2 metrics: count + latency
        assert self.mock_cloudwatch.put_metric_data.call_count == 2

        calls = self.mock_cloudwatch.put_metric_data.call_args_list
        metric_names = []
        for call_obj in calls:
            for metric in call_obj[1]["MetricData"]:
                metric_names.append(metric["MetricName"])

        assert "notification.sent.count" in metric_names
        assert "notification.latency.ms" in metric_names


class TestSlackMetrics:
    """Test Slack-specific metrics"""

    def setup_method(self):
        """Initialize MetricsService"""
        self.mock_cloudwatch = Mock()
        self.metrics = MetricsService()
        self.metrics._cloudwatch = self.mock_cloudwatch

    def test_record_slack_rate_limit(self):
        """Test Slack rate limit metric"""
        self.metrics.record_slack_rate_limit(workspace_id="T123456")

        call_args = self.mock_cloudwatch.put_metric_data.call_args
        metric = call_args[1]["MetricData"][0]
        assert metric["MetricName"] == "slack.rate_limit.hit"

    def test_record_slack_workspace_deauth(self):
        """Test Slack workspace deauthorization metric"""
        self.metrics.record_slack_workspace_deauth(workspace_id="T123456", company_id="comp_123")

        call_args = self.mock_cloudwatch.put_metric_data.call_args
        metric = call_args[1]["MetricData"][0]
        assert metric["MetricName"] == "slack.workspace.deauthorized"


class TestEmailMetrics:
    """Test email-specific metrics"""

    def setup_method(self):
        """Initialize MetricsService"""
        self.mock_cloudwatch = Mock()
        self.metrics = MetricsService()
        self.metrics._cloudwatch = self.mock_cloudwatch

    def test_record_email_bounce_hard(self):
        """Test hard bounce metric"""
        self.metrics.record_email_bounce(bounce_type="hard", company_id="comp_123")

        call_args = self.mock_cloudwatch.put_metric_data.call_args
        metric = call_args[1]["MetricData"][0]
        assert metric["MetricName"] == "email.bounce.hard"

    def test_record_email_bounce_soft(self):
        """Test soft bounce metric"""
        self.metrics.record_email_bounce(bounce_type="soft", company_id="comp_123")

        call_args = self.mock_cloudwatch.put_metric_data.call_args
        metric = call_args[1]["MetricData"][0]
        assert metric["MetricName"] == "email.bounce.soft"

    def test_record_email_complaint(self):
        """Test email complaint metric"""
        self.metrics.record_email_complaint(company_id="comp_123")

        call_args = self.mock_cloudwatch.put_metric_data.call_args
        metric = call_args[1]["MetricData"][0]
        assert metric["MetricName"] == "email.complaints"

    def test_record_ses_quota_utilization(self):
        """Test SES quota utilization metric"""
        self.metrics.record_ses_quota_utilization(utilization_percent=75.5)

        call_args = self.mock_cloudwatch.put_metric_data.call_args
        metric = call_args[1]["MetricData"][0]
        assert metric["MetricName"] == "ses.quota.utilization"
        assert metric["Value"] == 75.5
        assert metric["Unit"] == "Percent"


class TestCircuitBreakerMetrics:
    """Test circuit breaker metrics"""

    def setup_method(self):
        """Initialize MetricsService"""
        self.mock_cloudwatch = Mock()
        self.metrics = MetricsService()
        self.metrics._cloudwatch = self.mock_cloudwatch

    def test_record_circuit_state(self):
        """Test circuit breaker state recording"""
        test_cases = [("CLOSED", 0), ("HALF_OPEN", 1), ("OPEN", 2)]

        for state, expected_value in test_cases:
            self.mock_cloudwatch.reset_mock()
            self.metrics.record_circuit_state(webhook_id="wh_123", state=state)

            call_args = self.mock_cloudwatch.put_metric_data.call_args
            metric = call_args[1]["MetricData"][0]
            assert metric["MetricName"] == "webhook.circuit_state"
            assert metric["Value"] == float(expected_value)
            assert metric["Unit"] == "None"


class TestGlobalMetricsService:
    """Test global metrics service instance"""

    def test_get_metrics_service_singleton(self):
        """Test get_metrics_service returns singleton"""
        from src.utils.observability import get_metrics_service

        service1 = get_metrics_service()
        service2 = get_metrics_service()
        assert service1 is service2

    def test_set_metrics_service(self):
        """Test set_metrics_service replaces global instance"""
        from src.utils.observability import get_metrics_service, set_metrics_service

        custom_service = MetricsService(namespace="CustomNamespace")
        set_metrics_service(custom_service)

        retrieved_service = get_metrics_service()
        assert retrieved_service is custom_service
        assert retrieved_service.namespace == "CustomNamespace"


class TestDashboardDefinitions:
    """Test dashboard definitions structure"""

    def test_dashboard_definitions_exist(self):
        """Test all dashboard definitions are present"""
        from src.utils.observability import DASHBOARD_DEFINITIONS

        expected_dashboards = ["api_performance", "business_kpis", "notification_health", "system_health"]

        for dashboard_name in expected_dashboards:
            assert dashboard_name in DASHBOARD_DEFINITIONS

    def test_dashboard_structure(self):
        """Test dashboard structure is valid"""
        from src.utils.observability import DASHBOARD_DEFINITIONS

        for _dashboard_name, dashboard in DASHBOARD_DEFINITIONS.items():
            assert "name" in dashboard
            assert "widgets" in dashboard
            assert isinstance(dashboard["widgets"], list)
            assert len(dashboard["widgets"]) > 0

            for widget in dashboard["widgets"]:
                assert "type" in widget
                assert "metrics" in widget


class TestAlarmDefinitions:
    """Test alarm definitions structure"""

    def test_alarm_definitions_exist(self):
        """Test alarm definitions are present"""
        from src.utils.observability import ALARM_DEFINITIONS

        assert len(ALARM_DEFINITIONS) > 0

    def test_alarm_structure(self):
        """Test alarm structure is valid"""
        from src.utils.observability import ALARM_DEFINITIONS

        required_fields = [
            "name",
            "metric",
            "statistic",
            "threshold",
            "comparison",
            "evaluation_periods",
            "period",
            "description",
        ]

        for alarm in ALARM_DEFINITIONS:
            for field in required_fields:
                assert field in alarm, f"Alarm missing {field}: {alarm.get('name')}"

    def test_critical_alarms_present(self):
        """Test critical alarms are defined"""
        from src.utils.observability import ALARM_DEFINITIONS

        alarm_names = [alarm["name"] for alarm in ALARM_DEFINITIONS]

        critical_alarms = [
            "Lassare-API-Latency-High",
            "Lassare-API-5xx-Errors-High",
            "Lassare-DLQ-Not-Empty",
            "Lassare-SES-Quota-High",
        ]

        for alarm_name in critical_alarms:
            assert alarm_name in alarm_names, f"Critical alarm missing: {alarm_name}"


class TestDisabledMode:
    """Test metrics service with disabled mode"""

    def test_disabled_metrics_service(self):
        """Test that disabled service doesn't emit metrics"""
        service = MetricsService(enabled=False)
        assert service.enabled is False
        assert service.cloudwatch is None

        # Should not raise any errors
        service.put_metric("test.metric", 1.0, MetricUnit.COUNT)
        service.record_api_request("/v1/pause", 200, "comp_123", 100.0)


class TestEdgeCases:
    """Test edge cases and error handling"""

    def setup_method(self):
        """Initialize MetricsService"""
        self.mock_cloudwatch = Mock()
        self.metrics = MetricsService()
        self.metrics._cloudwatch = self.mock_cloudwatch

    def test_put_metric_with_empty_dimensions(self):
        """Test metric with empty dimensions dict"""
        self.metrics.put_metric(metric_name="test.metric", value=1.0, unit=MetricUnit.COUNT, dimensions={})

        call_args = self.mock_cloudwatch.put_metric_data.call_args
        # Should handle empty dimensions gracefully
        assert (
            "Dimensions" not in call_args[1]["MetricData"][0]
            or len(call_args[1]["MetricData"][0].get("Dimensions", [])) == 0
        )

    def test_cloudwatch_api_error_handling(self):
        """Test handling of CloudWatch API errors"""
        from botocore.exceptions import ClientError

        self.mock_cloudwatch.put_metric_data.side_effect = ClientError(
            {"Error": {"Code": "ServiceUnavailable", "Message": "Service unavailable"}}, "PutMetricData"
        )

        # Should not crash - just log the error (prints but doesn't raise)
        self.metrics.put_metric("test.metric", 1.0, MetricUnit.COUNT)

        # Verify the method was called despite the error
        self.mock_cloudwatch.put_metric_data.assert_called_once()

    def test_request_size_recording(self):
        """Test request size metric"""
        self.metrics.record_request_size(endpoint="/v1/pause", size_bytes=5000)

        call_args = self.mock_cloudwatch.put_metric_data.call_args
        metric = call_args[1]["MetricData"][0]
        assert metric["MetricName"] == "api.request_size.bytes"
        assert metric["Value"] == 5000.0
        assert metric["Unit"] == "Bytes"

    def test_record_escalation(self):
        """Test escalation metric"""
        self.metrics.record_escalation(company_id="comp_123", urgency="standard")

        call_args = self.mock_cloudwatch.put_metric_data.call_args
        metric = call_args[1]["MetricData"][0]
        assert metric["MetricName"] == "requests.escalated.count"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
