"""
Unit tests for WebSocket Lambda handlers

Unit tests for WebSocket Lambda handlers

Tests:
- websocket_connect.py: Authentication and connection storage
- websocket_disconnect.py: Connection cleanup
- websocket_default.py: Message routing and acknowledgments
- websocket_answer.py: Decision push to connected agents
"""

import json
import os
from datetime import UTC, datetime
from unittest.mock import MagicMock, Mock, patch

import pytest


class TestWebSocketConnectHandler:
    """Tests for websocket_connect.py Lambda handler."""

    @pytest.fixture
    def mock_table(self):
        """Mock DynamoDB table."""
        return Mock()

    @pytest.fixture
    def mock_validated_key(self):
        """Mock validated API key response."""
        key = Mock()
        key.company_id = "comp_123"
        key.key_id = "key_456"
        key.environment = "all"
        return key

    @pytest.fixture
    def connect_event(self):
        """Sample WebSocket $connect event."""
        return {
            "requestContext": {
                "connectionId": "abc123xyz",
                "eventType": "CONNECT",
                "routeKey": "$connect",
            },
            "headers": {
                "Authorization": "Bearer lsk_dev_test_key",
            },
        }

    @patch("src.lambdas.websocket_connect.validate_api_key")
    @patch("src.lambdas.websocket_connect._get_table")
    @patch("src.lambdas.websocket_connect._emit_connect_metric")
    def test_connect_success(
        self, mock_emit_metric, mock_get_table, mock_validate, mock_table, mock_validated_key, connect_event
    ):
        """Test successful WebSocket connection with valid API key."""
        from src.lambdas.websocket_connect import handler

        mock_validate.return_value = mock_validated_key
        mock_get_table.return_value = mock_table

        result = handler(connect_event, None)

        assert result["statusCode"] == 200
        mock_validate.assert_called_once()
        mock_table.put_item.assert_called_once()

        # Verify connection record structure
        put_call = mock_table.put_item.call_args
        item = put_call[1]["Item"]
        assert item["PK"] == "CONNECTION#abc123xyz"
        assert item["SK"] == "META"
        assert item["company_id"] == "comp_123"
        assert item["key_environment"] == "all"
        assert "ttl" in item

    @patch("src.lambdas.websocket_connect.validate_api_key")
    @patch("src.lambdas.websocket_connect._emit_connect_metric")
    def test_connect_no_api_key(self, mock_emit_metric, mock_validate, connect_event):
        """Test connection rejection when no API key provided."""
        from src.lambdas.websocket_connect import handler

        # Remove API key
        connect_event["headers"] = {}

        result = handler(connect_event, None)

        assert result["statusCode"] == 401
        body = json.loads(result["body"])
        assert "API key required" in body["error"]
        mock_validate.assert_not_called()

    @patch("src.lambdas.websocket_connect.validate_api_key")
    @patch("src.lambdas.websocket_connect._emit_connect_metric")
    def test_connect_invalid_api_key(self, mock_emit_metric, mock_validate, connect_event):
        """Test connection rejection with invalid API key."""
        from src.lambdas.websocket_connect import handler

        mock_validate.return_value = None

        result = handler(connect_event, None)

        assert result["statusCode"] == 401
        body = json.loads(result["body"])
        assert "Invalid API key" in body["error"]

    @patch("src.lambdas.websocket_connect.validate_api_key")
    @patch("src.lambdas.websocket_connect._emit_connect_metric")
    def test_connect_via_protocol_header(self, mock_emit_metric, mock_validate, mock_validated_key):
        """Test API key extraction from Sec-WebSocket-Protocol header."""
        from src.lambdas.websocket_connect import handler

        event = {
            "requestContext": {
                "connectionId": "abc123xyz",
                "eventType": "CONNECT",
                "routeKey": "$connect",
            },
            "headers": {
                "Sec-WebSocket-Protocol": "Bearer.lsk_dev_test_key",
            },
        }

        mock_validate.return_value = mock_validated_key

        with patch("src.lambdas.websocket_connect._get_table") as mock_get_table:
            mock_get_table.return_value = Mock()
            result = handler(event, None)

        assert result["statusCode"] == 200
        mock_validate.assert_called_with("lsk_dev_test_key")


class TestWebSocketDisconnectHandler:
    """Tests for websocket_disconnect.py Lambda handler."""

    @pytest.fixture
    def disconnect_event(self):
        """Sample WebSocket $disconnect event."""
        return {
            "requestContext": {
                "connectionId": "abc123xyz",
                "eventType": "DISCONNECT",
                "routeKey": "$disconnect",
            },
        }

    @patch("src.lambdas.websocket_disconnect._get_table")
    @patch("src.lambdas.websocket_disconnect._emit_disconnect_metric")
    def test_disconnect_cleanup(self, mock_emit_metric, mock_get_table, disconnect_event):
        """Test connection cleanup on disconnect."""
        from src.lambdas.websocket_disconnect import handler

        mock_table = Mock()
        mock_get_table.return_value = mock_table

        result = handler(disconnect_event, None)

        assert result["statusCode"] == 200
        mock_table.delete_item.assert_called_once_with(
            Key={
                "PK": "CONNECTION#abc123xyz",
                "SK": "META",
            }
        )

    @patch("src.lambdas.websocket_disconnect._get_table")
    @patch("src.lambdas.websocket_disconnect._emit_disconnect_metric")
    def test_disconnect_handles_missing_connection(self, mock_emit_metric, mock_get_table, disconnect_event):
        """Test graceful handling of already-deleted connection."""
        from src.lambdas.websocket_disconnect import handler

        mock_table = Mock()
        mock_get_table.return_value = mock_table
        # Simulate no error even if item doesn't exist
        mock_table.delete_item.return_value = {}

        result = handler(disconnect_event, None)

        assert result["statusCode"] == 200


class TestWebSocketDefaultHandler:
    """Tests for websocket_default.py Lambda handler."""

    @pytest.fixture
    def default_event(self):
        """Sample WebSocket $default event with pause_for_human message."""
        return {
            "requestContext": {
                "connectionId": "abc123xyz",
                "eventType": "MESSAGE",
                "routeKey": "$default",
                "domainName": "test.execute-api.us-east-1.amazonaws.com",
                "stage": "dev",
            },
            "body": json.dumps({
                "type": "pause_for_human",
                "id": "msg_123",
                "payload": {
                    "project_id": "proj_123",
                    "policy_id": "pol_456",
                    "title": "Approve deployment",
                },
            }),
        }

    @patch("src.lambdas.websocket_default._emit_message_metric")
    @patch("src.lambdas.websocket_default._get_api_gateway_client")
    @patch("src.lambdas.websocket_default._get_connection_info")
    @patch("src.lambdas.websocket_default._get_services")
    @patch("src.lambdas.websocket_default.get_limit_service")
    def test_pause_for_human_message(
        self, mock_limit, mock_get_services, mock_get_conn, mock_get_client, mock_emit_metric, default_event
    ):
        """Test handling pause_for_human message type."""
        from src.lambdas.websocket_default import handler

        mock_get_conn.return_value = {"company_id": "comp_123", "key_environment": "all"}
        mock_limit_result = Mock()
        mock_limit_result.allowed = True
        mock_limit.return_value.check_limits.return_value = mock_limit_result

        mock_policy = MagicMock()
        mock_policy.environment = "production"
        mock_policy.policy_id = "pol_456"
        mock_policy.approver_ids = []
        mock_policy.escalation_approver_ids = []
        mock_policy.urgency = "standard"
        mock_policy.reminder_enabled = False
        mock_policy.project_name = "Test Project"

        mock_request_service = MagicMock()
        mock_decision_request = MagicMock()
        mock_decision_request.request_id = "req_123"
        mock_decision_request.expires_at = "2026-01-02T15:00:00Z"
        mock_request_service.create_decision_request.return_value = mock_decision_request

        mock_policy_resolver = MagicMock()
        mock_policy_resolver.resolve_policy.return_value = mock_policy
        mock_get_services.return_value = (mock_request_service, MagicMock(), mock_policy_resolver)

        mock_client = Mock()
        mock_get_client.return_value = mock_client

        result = handler(default_event, None)

        assert result["statusCode"] == 200

        # Verify acknowledgment sent
        mock_client.post_to_connection.assert_called()
        ack_call = mock_client.post_to_connection.call_args
        ack_data = json.loads(ack_call[1]["Data"])
        assert ack_data["type"] == "created"
        assert "request_id" in ack_data["payload"]

    @patch("src.lambdas.websocket_default._get_api_gateway_client")
    @patch("src.lambdas.websocket_default._get_connection_info")
    @patch("src.lambdas.websocket_default._get_request")
    def test_get_status_message(self, mock_get_request, mock_get_conn, mock_get_client):
        """Test handling get_status message type."""
        from src.lambdas.websocket_default import handler

        event = {
            "requestContext": {
                "connectionId": "abc123xyz",
                "eventType": "MESSAGE",
                "routeKey": "$default",
                "domainName": "test.execute-api.us-east-1.amazonaws.com",
                "stage": "dev",
            },
            "body": json.dumps({
                "type": "get_status",
                "id": "msg_456",
                "payload": {
                    "request_id": "req_789",
                },
            }),
        }

        mock_get_conn.return_value = {"company_id": "comp_123"}
        mock_get_request.return_value = {
            "request_id": "req_789",
            "status": "pending",
            "expires_at": "2026-01-02T15:00:00Z",
        }
        mock_client = Mock()
        mock_get_client.return_value = mock_client

        result = handler(event, None)

        assert result["statusCode"] == 200
        mock_get_request.assert_called_with("req_789")

    @patch("src.lambdas.websocket_default._get_api_gateway_client")
    def test_invalid_message_format(self, mock_get_client):
        """Test handling invalid message format."""
        from src.lambdas.websocket_default import handler

        event = {
            "requestContext": {
                "connectionId": "abc123xyz",
                "eventType": "MESSAGE",
                "routeKey": "$default",
                "domainName": "test.execute-api.us-east-1.amazonaws.com",
                "stage": "dev",
            },
            "body": "not valid json",
        }

        mock_client = Mock()
        mock_get_client.return_value = mock_client

        result = handler(event, None)

        assert result["statusCode"] == 400  # Error for invalid JSON
        # Verify error sent to client
        mock_client.post_to_connection.assert_called()
        error_data = json.loads(mock_client.post_to_connection.call_args[1]["Data"])
        assert error_data["type"] == "error"


class TestEnvironmentScopeCheck:
    """Tests for API key environment scope check at request time (websocket_default.py)."""

    @pytest.fixture
    def pause_event(self):
        """Sample pause_for_human event."""
        return {
            "requestContext": {
                "connectionId": "abc123xyz",
                "eventType": "MESSAGE",
                "routeKey": "$default",
                "domainName": "test.execute-api.us-east-1.amazonaws.com",
                "stage": "dev",
            },
            "body": json.dumps({
                "type": "pause_for_human",
                "id": "msg_env_test",
                "payload": {
                    "project_id": "proj_123",
                    "policy_id": "pol_456",
                    "title": "Approve deployment",
                },
            }),
        }

    @patch("src.lambdas.websocket_default._emit_message_metric")
    @patch("src.lambdas.websocket_default._get_api_gateway_client")
    @patch("src.lambdas.websocket_default._get_connection_info")
    @patch("src.lambdas.websocket_default._get_services")
    @patch("src.lambdas.websocket_default.get_limit_service")
    def test_staging_key_staging_project_allowed(
        self, mock_limit, mock_get_services, mock_get_conn, mock_get_client, mock_emit_metric, pause_event
    ):
        """Staging-scoped key accessing staging project should succeed."""
        from src.lambdas.websocket_default import handler

        mock_get_conn.return_value = {"company_id": "comp_123", "key_environment": "staging"}
        mock_limit_result = Mock()
        mock_limit_result.allowed = True
        mock_limit.return_value.check_limits.return_value = mock_limit_result

        # Mock policy resolver to return staging environment
        mock_policy = MagicMock()
        mock_policy.environment = "staging"
        mock_policy.policy_id = "pol_456"
        mock_policy.approver_ids = []
        mock_policy.escalation_approver_ids = []
        mock_policy.urgency = "standard"
        mock_policy.reminder_enabled = False
        mock_policy.project_name = "Test Project"

        mock_request_service = MagicMock()
        mock_decision_request = MagicMock()
        mock_decision_request.request_id = "req_123"
        mock_decision_request.expires_at = "2026-01-02T15:00:00Z"
        mock_request_service.create_decision_request.return_value = mock_decision_request

        mock_policy_resolver = MagicMock()
        mock_policy_resolver.resolve_policy.return_value = mock_policy
        mock_get_services.return_value = (mock_request_service, MagicMock(), mock_policy_resolver)

        mock_client = Mock()
        mock_get_client.return_value = mock_client

        result = handler(pause_event, None)

        assert result["statusCode"] == 200
        ack_data = json.loads(mock_client.post_to_connection.call_args[1]["Data"])
        assert ack_data["type"] == "created"

    @patch("src.lambdas.websocket_default._emit_message_metric")
    @patch("src.lambdas.websocket_default._get_api_gateway_client")
    @patch("src.lambdas.websocket_default._get_connection_info")
    @patch("src.lambdas.websocket_default._get_services")
    @patch("src.lambdas.websocket_default.get_limit_service")
    def test_staging_key_production_project_rejected(
        self, mock_limit, mock_get_services, mock_get_conn, mock_get_client, mock_emit_metric, pause_event
    ):
        """Staging-scoped key accessing production project should be rejected."""
        from src.lambdas.websocket_default import handler

        mock_get_conn.return_value = {"company_id": "comp_123", "key_environment": "staging"}
        mock_limit_result = Mock()
        mock_limit_result.allowed = True
        mock_limit.return_value.check_limits.return_value = mock_limit_result

        # Mock policy resolver to return production environment
        mock_policy = MagicMock()
        mock_policy.environment = "production"
        mock_policy.policy_id = "pol_456"

        mock_policy_resolver = MagicMock()
        mock_policy_resolver.resolve_policy.return_value = mock_policy
        mock_get_services.return_value = (MagicMock(), MagicMock(), mock_policy_resolver)

        mock_client = Mock()
        mock_get_client.return_value = mock_client

        result = handler(pause_event, None)

        # Should fail with environment_mismatch error
        error_data = json.loads(mock_client.post_to_connection.call_args[1]["Data"])
        assert error_data["type"] == "error"
        assert error_data["payload"]["code"] == "environment_mismatch"

    @patch("src.lambdas.websocket_default._emit_message_metric")
    @patch("src.lambdas.websocket_default._get_api_gateway_client")
    @patch("src.lambdas.websocket_default._get_connection_info")
    @patch("src.lambdas.websocket_default._get_services")
    @patch("src.lambdas.websocket_default.get_limit_service")
    def test_all_key_any_project_allowed(
        self, mock_limit, mock_get_services, mock_get_conn, mock_get_client, mock_emit_metric, pause_event
    ):
        """All-scoped key should access any project environment."""
        from src.lambdas.websocket_default import handler

        mock_get_conn.return_value = {"company_id": "comp_123", "key_environment": "all"}
        mock_limit_result = Mock()
        mock_limit_result.allowed = True
        mock_limit.return_value.check_limits.return_value = mock_limit_result

        mock_policy = MagicMock()
        mock_policy.environment = "production"
        mock_policy.policy_id = "pol_456"
        mock_policy.approver_ids = []
        mock_policy.escalation_approver_ids = []
        mock_policy.urgency = "standard"
        mock_policy.reminder_enabled = False
        mock_policy.project_name = "Test Project"

        mock_request_service = MagicMock()
        mock_decision_request = MagicMock()
        mock_decision_request.request_id = "req_123"
        mock_decision_request.expires_at = "2026-01-02T15:00:00Z"
        mock_request_service.create_decision_request.return_value = mock_decision_request

        mock_policy_resolver = MagicMock()
        mock_policy_resolver.resolve_policy.return_value = mock_policy
        mock_get_services.return_value = (mock_request_service, MagicMock(), mock_policy_resolver)

        mock_client = Mock()
        mock_get_client.return_value = mock_client

        result = handler(pause_event, None)

        assert result["statusCode"] == 200
        ack_data = json.loads(mock_client.post_to_connection.call_args[1]["Data"])
        assert ack_data["type"] == "created"

    @patch("src.lambdas.websocket_default._emit_message_metric")
    @patch("src.lambdas.websocket_default._get_api_gateway_client")
    @patch("src.lambdas.websocket_default._get_connection_info")
    @patch("src.lambdas.websocket_default._get_services")
    @patch("src.lambdas.websocket_default.get_limit_service")
    def test_legacy_connection_defaults_to_all(
        self, mock_limit, mock_get_services, mock_get_conn, mock_get_client, mock_emit_metric, pause_event
    ):
        """Legacy connections without key_environment should default to 'all' (permissive)."""
        from src.lambdas.websocket_default import handler

        # No key_environment in connection_info (legacy connection)
        mock_get_conn.return_value = {"company_id": "comp_123"}
        mock_limit_result = Mock()
        mock_limit_result.allowed = True
        mock_limit.return_value.check_limits.return_value = mock_limit_result

        mock_policy = MagicMock()
        mock_policy.environment = "production"
        mock_policy.policy_id = "pol_456"
        mock_policy.approver_ids = []
        mock_policy.escalation_approver_ids = []
        mock_policy.urgency = "standard"
        mock_policy.reminder_enabled = False
        mock_policy.project_name = "Test Project"

        mock_request_service = MagicMock()
        mock_decision_request = MagicMock()
        mock_decision_request.request_id = "req_123"
        mock_decision_request.expires_at = "2026-01-02T15:00:00Z"
        mock_request_service.create_decision_request.return_value = mock_decision_request

        mock_policy_resolver = MagicMock()
        mock_policy_resolver.resolve_policy.return_value = mock_policy
        mock_get_services.return_value = (mock_request_service, MagicMock(), mock_policy_resolver)

        mock_client = Mock()
        mock_get_client.return_value = mock_client

        result = handler(pause_event, None)

        assert result["statusCode"] == 200
        ack_data = json.loads(mock_client.post_to_connection.call_args[1]["Data"])
        assert ack_data["type"] == "created"


class TestHandleAsk:
    """Tests for _handle_ask function in websocket_default.py."""

    @pytest.fixture
    def ask_event(self):
        """Sample WebSocket $default event with ask message."""
        return {
            "requestContext": {
                "connectionId": "abc123xyz",
                "eventType": "MESSAGE",
                "routeKey": "$default",
                "domainName": "test.execute-api.us-east-1.amazonaws.com",
                "stage": "dev",
            },
            "body": json.dumps({
                "type": "ask",
                "id": "msg_123",
                "payload": {
                    "question": "What is the deployment strategy?",
                    "context": "We need to deploy to production",
                    "metadata": {"project": "api-gateway"},
                    "timeout_seconds": 3600,
                },
            }),
        }

    @pytest.fixture
    def connection_with_slack(self):
        """Connection info with Slack already resolved (fast path)."""
        return {
            "company_id": "comp_123",
            "key_id": "key_456",
            "slack_user_id": "U12345678",
            "ask_message_cleanup": "daily",
            "timezone": "UTC",
        }

    @pytest.fixture
    def connection_without_slack(self):
        """Connection info without Slack configured (lazy-load will be attempted)."""
        return {
            "company_id": "comp_123",
            "key_id": "key_456",
        }

    @patch("src.lambdas.websocket_default._emit_message_metric")
    @patch("src.lambdas.websocket_default._get_api_gateway_client")
    @patch("src.lambdas.websocket_default._get_connection_info")
    @patch("src.lambdas.websocket_default._get_services")
    @patch("src.services.ask_slack_service.send_question_dm_sync")
    def test_handle_ask_success(
        self,
        mock_send_dm,
        mock_get_services,
        mock_get_conn,
        mock_get_client,
        mock_emit_metric,
        ask_event,
        connection_with_slack,
    ):
        """Test successful ask with Slack info already on connection (fast path)."""
        from src.lambdas.websocket_default import handler

        # Setup mocks
        mock_get_conn.return_value = connection_with_slack
        mock_send_dm.return_value = {"ok": True, "channel": "D123", "ts": "1234567890.123456"}

        # Mock request service
        mock_request_service = MagicMock()
        mock_decision_request = MagicMock()
        mock_decision_request.expires_at = "2026-01-02T15:00:00Z"
        mock_request_service.create_decision_request.return_value = mock_decision_request
        mock_get_services.return_value = (mock_request_service, MagicMock(), MagicMock())

        mock_client = Mock()
        mock_get_client.return_value = mock_client

        result = handler(ask_event, None)

        assert result["statusCode"] == 200

        # Verify Slack DM was sent with correct user
        mock_send_dm.assert_called_once()
        dm_call = mock_send_dm.call_args
        assert dm_call[1]["user_slack_id"] == "U12345678"
        assert dm_call[1]["question_text"] == "What is the deployment strategy?"

        # Verify acknowledgment sent
        mock_client.post_to_connection.assert_called()
        ack_call = mock_client.post_to_connection.call_args
        ack_data = json.loads(ack_call[1]["Data"])
        assert ack_data["type"] == "created"
        assert ack_data["payload"]["status"] == "pending"
        assert "request_id" in ack_data["payload"]

    @patch("src.lambdas.websocket_default._emit_message_metric")
    @patch("src.lambdas.websocket_default._get_api_gateway_client")
    @patch("src.lambdas.websocket_default._get_connection_info")
    @patch("src.lambdas.websocket_default._resolve_slack_info")
    def test_handle_ask_no_slack_configured(
        self,
        mock_resolve,
        mock_get_conn,
        mock_get_client,
        mock_emit_metric,
        ask_event,
        connection_without_slack,
    ):
        """Test ask fails when Slack not configured (lazy-load returns nothing)."""
        from src.lambdas.websocket_default import handler

        mock_get_conn.return_value = connection_without_slack
        mock_resolve.return_value = None  # No Slack configured in Portal
        mock_client = Mock()
        mock_get_client.return_value = mock_client

        result = handler(ask_event, None)

        assert result["statusCode"] == 400

        # Verify error sent to client
        mock_client.post_to_connection.assert_called()
        error_data = json.loads(mock_client.post_to_connection.call_args[1]["Data"])
        assert error_data["type"] == "error"
        assert error_data["payload"]["code"] == "slack_not_configured"

    @patch("src.lambdas.websocket_default._emit_message_metric")
    @patch("src.lambdas.websocket_default._get_api_gateway_client")
    @patch("src.lambdas.websocket_default._get_connection_info")
    def test_handle_ask_missing_question(
        self,
        mock_get_conn,
        mock_get_client,
        mock_emit_metric,
        connection_with_slack,
    ):
        """Test ask fails when question is missing."""
        from src.lambdas.websocket_default import handler

        event = {
            "requestContext": {
                "connectionId": "abc123xyz",
                "domainName": "test.execute-api.us-east-1.amazonaws.com",
                "stage": "dev",
            },
            "body": json.dumps({
                "type": "ask",
                "id": "msg_123",
                "payload": {
                    "context": "Some context without question",
                },
            }),
        }

        mock_get_conn.return_value = connection_with_slack
        mock_client = Mock()
        mock_get_client.return_value = mock_client

        result = handler(event, None)

        assert result["statusCode"] == 400

        error_data = json.loads(mock_client.post_to_connection.call_args[1]["Data"])
        assert error_data["type"] == "error"
        assert error_data["payload"]["code"] == "missing_question"

    @patch("src.lambdas.websocket_default._emit_message_metric")
    @patch("src.lambdas.websocket_default._get_api_gateway_client")
    @patch("src.lambdas.websocket_default._get_connection_info")
    def test_handle_ask_question_too_long(
        self,
        mock_get_conn,
        mock_get_client,
        mock_emit_metric,
        connection_with_slack,
    ):
        """Test ask fails when question exceeds 4000 characters."""
        from src.lambdas.websocket_default import handler

        event = {
            "requestContext": {
                "connectionId": "abc123xyz",
                "domainName": "test.execute-api.us-east-1.amazonaws.com",
                "stage": "dev",
            },
            "body": json.dumps({
                "type": "ask",
                "id": "msg_123",
                "payload": {
                    "question": "x" * 4001,  # Too long
                },
            }),
        }

        mock_get_conn.return_value = connection_with_slack
        mock_client = Mock()
        mock_get_client.return_value = mock_client

        result = handler(event, None)

        assert result["statusCode"] == 400

        error_data = json.loads(mock_client.post_to_connection.call_args[1]["Data"])
        assert error_data["type"] == "error"
        assert error_data["payload"]["code"] == "question_too_long"

    @patch("src.lambdas.websocket_default._emit_message_metric")
    @patch("src.lambdas.websocket_default._get_api_gateway_client")
    @patch("src.lambdas.websocket_default._get_connection_info")
    @patch("src.lambdas.websocket_default._get_services")
    @patch("src.services.ask_slack_service.send_question_dm_sync")
    def test_handle_ask_slack_send_failure(
        self,
        mock_send_dm,
        mock_get_services,
        mock_get_conn,
        mock_get_client,
        mock_emit_metric,
        ask_event,
        connection_with_slack,
    ):
        """Test ask fails when Slack DM send fails."""
        from src.lambdas.websocket_default import handler

        mock_get_conn.return_value = connection_with_slack
        mock_send_dm.return_value = {"ok": False, "error": "channel_not_found"}

        # Mock request service
        mock_request_service = MagicMock()
        mock_decision_request = MagicMock()
        mock_decision_request.expires_at = "2026-01-02T15:00:00Z"
        mock_request_service.create_decision_request.return_value = mock_decision_request
        mock_get_services.return_value = (mock_request_service, MagicMock(), MagicMock())

        mock_client = Mock()
        mock_get_client.return_value = mock_client

        result = handler(ask_event, None)

        assert result["statusCode"] == 400

        error_data = json.loads(mock_client.post_to_connection.call_args[1]["Data"])
        assert error_data["type"] == "error"
        assert error_data["payload"]["code"] == "slack_send_failed"
        assert "channel_not_found" in error_data["payload"]["message"]

    @patch("src.lambdas.websocket_default._emit_message_metric")
    @patch("src.lambdas.websocket_default._get_api_gateway_client")
    @patch("src.lambdas.websocket_default._get_connection_info")
    def test_handle_ask_connection_not_found(
        self,
        mock_get_conn,
        mock_get_client,
        mock_emit_metric,
        ask_event,
    ):
        """Test ask fails when connection info not found."""
        from src.lambdas.websocket_default import handler

        mock_get_conn.return_value = None
        mock_client = Mock()
        mock_get_client.return_value = mock_client

        result = handler(ask_event, None)

        assert result["statusCode"] == 400

        error_data = json.loads(mock_client.post_to_connection.call_args[1]["Data"])
        assert error_data["type"] == "error"
        assert error_data["payload"]["code"] == "connection_not_found"

    @patch("src.lambdas.websocket_default._emit_message_metric")
    @patch("src.lambdas.websocket_default._get_api_gateway_client")
    @patch("src.lambdas.websocket_default._get_connection_info")
    @patch("src.lambdas.websocket_default._get_services")
    @patch("src.services.ask_slack_service.send_question_dm_sync")
    def test_handle_ask_with_metadata(
        self,
        mock_send_dm,
        mock_get_services,
        mock_get_conn,
        mock_get_client,
        mock_emit_metric,
        connection_with_slack,
    ):
        """Test ask includes metadata in Slack message."""
        from src.lambdas.websocket_default import handler

        event = {
            "requestContext": {
                "connectionId": "abc123xyz",
                "domainName": "test.execute-api.us-east-1.amazonaws.com",
                "stage": "dev",
            },
            "body": json.dumps({
                "type": "ask",
                "id": "msg_123",
                "payload": {
                    "question": "What's the architecture?",
                    "metadata": {
                        "project": "api-gateway",
                        "file": "src/main.py",
                        "agent": "claude-code",
                    },
                },
            }),
        }

        mock_get_conn.return_value = connection_with_slack
        mock_send_dm.return_value = {"ok": True, "channel": "D123", "ts": "123.456"}

        mock_request_service = MagicMock()
        mock_decision_request = MagicMock()
        mock_decision_request.expires_at = "2026-01-02T15:00:00Z"
        mock_request_service.create_decision_request.return_value = mock_decision_request
        mock_get_services.return_value = (mock_request_service, MagicMock(), MagicMock())

        mock_client = Mock()
        mock_get_client.return_value = mock_client

        result = handler(event, None)

        assert result["statusCode"] == 200

        # Verify metadata passed to Slack DM
        dm_call = mock_send_dm.call_args
        assert dm_call[1]["metadata"]["project"] == "api-gateway"
        assert dm_call[1]["metadata"]["file"] == "src/main.py"

    @patch("src.lambdas.websocket_default._emit_message_metric")
    @patch("src.lambdas.websocket_default._get_api_gateway_client")
    @patch("src.lambdas.websocket_default._get_connection_info")
    @patch("src.lambdas.websocket_default._get_services")
    @patch("src.lambdas.websocket_default._get_table")
    @patch("src.lambdas.websocket_default._resolve_slack_info")
    @patch("src.services.ask_slack_service.send_question_dm_sync")
    def test_handle_ask_lazy_loads_slack_info(
        self,
        mock_send_dm,
        mock_resolve,
        mock_get_table,
        mock_get_services,
        mock_get_conn,
        mock_get_client,
        mock_emit_metric,
        ask_event,
        connection_without_slack,
    ):
        """Test ask lazy-loads Slack info when not on connection."""
        from src.lambdas.websocket_default import handler

        mock_get_conn.return_value = connection_without_slack
        mock_resolve.return_value = {
            "slack_user_id": "U99999999",
            "ask_message_cleanup": "hourly",
            "timezone": "America/New_York",
        }
        mock_get_table.return_value = Mock()  # For connection update
        mock_send_dm.return_value = {"ok": True, "channel": "D999", "ts": "999.999"}

        mock_request_service = MagicMock()
        mock_decision_request = MagicMock()
        mock_decision_request.expires_at = "2026-01-02T15:00:00Z"
        mock_request_service.create_decision_request.return_value = mock_decision_request
        mock_get_services.return_value = (mock_request_service, MagicMock(), MagicMock())

        mock_client = Mock()
        mock_get_client.return_value = mock_client

        result = handler(ask_event, None)

        assert result["statusCode"] == 200

        # Verify lazy-load was triggered
        mock_resolve.assert_called_once_with("comp_123", "key_456")

        # Verify Slack DM was sent with resolved user
        mock_send_dm.assert_called_once()
        dm_call = mock_send_dm.call_args
        assert dm_call[1]["user_slack_id"] == "U99999999"

    @patch("src.lambdas.websocket_default._emit_message_metric")
    @patch("src.lambdas.websocket_default._get_api_gateway_client")
    @patch("src.lambdas.websocket_default._get_connection_info")
    @patch("src.lambdas.websocket_default._get_services")
    @patch("src.lambdas.websocket_default._get_table")
    @patch("src.lambdas.websocket_default._resolve_slack_info")
    @patch("src.services.approve_slack_service.send_approval_dm_sync")
    def test_handle_approve_lazy_loads_slack_info(
        self,
        mock_send_dm,
        mock_resolve,
        mock_get_table,
        mock_get_services,
        mock_get_conn,
        mock_get_client,
        mock_emit_metric,
        connection_without_slack,
    ):
        """Test approve lazy-loads Slack info when not on connection."""
        from src.lambdas.websocket_default import handler

        event = {
            "requestContext": {
                "connectionId": "abc123xyz",
                "domainName": "test.execute-api.us-east-1.amazonaws.com",
                "stage": "dev",
            },
            "body": json.dumps({
                "type": "approve",
                "id": "msg_456",
                "payload": {
                    "action": "Deploy to production",
                    "context": "Feature X is ready",
                },
            }),
        }

        mock_get_conn.return_value = connection_without_slack
        mock_resolve.return_value = {
            "slack_user_id": "U99999999",
            "ask_message_cleanup": "daily",
            "timezone": "UTC",
        }
        mock_get_table.return_value = Mock()
        mock_send_dm.return_value = {"ok": True, "channel": "D999", "ts": "999.999"}

        mock_request_service = MagicMock()
        mock_decision_request = MagicMock()
        mock_decision_request.expires_at = "2026-01-02T15:00:00Z"
        mock_request_service.create_decision_request.return_value = mock_decision_request
        mock_get_services.return_value = (mock_request_service, MagicMock(), MagicMock())

        mock_client = Mock()
        mock_get_client.return_value = mock_client

        result = handler(event, None)

        assert result["statusCode"] == 200
        mock_resolve.assert_called_once_with("comp_123", "key_456")

    @patch("src.lambdas.websocket_default._get_table")
    @patch("src.lambdas.websocket_default._resolve_slack_info")
    def test_ensure_slack_info_updates_connection(self, mock_resolve, mock_get_table):
        """Test _ensure_slack_info updates CONNECTION record with resolved Slack info."""
        from src.lambdas.websocket_default import _ensure_slack_info

        mock_table = Mock()
        mock_get_table.return_value = mock_table
        mock_resolve.return_value = {
            "slack_user_id": "U77777777",
            "ask_message_cleanup": "immediate",
            "timezone": "Europe/London",
        }

        connection_info = {"company_id": "comp_123", "key_id": "key_456"}
        result = _ensure_slack_info("conn_abc", connection_info)

        # Verify returned info is enriched
        assert result["slack_user_id"] == "U77777777"
        assert result["ask_message_cleanup"] == "immediate"
        assert result["timezone"] == "Europe/London"

        # Verify CONNECTION record was updated
        mock_table.update_item.assert_called_once()
        update_call = mock_table.update_item.call_args
        assert update_call[1]["Key"] == {"PK": "CONNECTION#conn_abc", "SK": "META"}
        assert update_call[1]["ExpressionAttributeValues"][":sid"] == "U77777777"

    @patch("src.lambdas.websocket_default._resolve_slack_info")
    def test_ensure_slack_info_fast_path(self, mock_resolve):
        """Test _ensure_slack_info skips lookup when slack_user_id already present."""
        from src.lambdas.websocket_default import _ensure_slack_info

        connection_info = {
            "company_id": "comp_123",
            "key_id": "key_456",
            "slack_user_id": "U12345678",
        }
        result = _ensure_slack_info("conn_abc", connection_info)

        assert result["slack_user_id"] == "U12345678"
        mock_resolve.assert_not_called()

    @patch("src.lambdas.websocket_default._get_portal_table")
    def test_resolve_slack_info_missing_user(self, mock_get_portal):
        """Test _resolve_slack_info returns None when user has no Slack configured."""
        from src.lambdas.websocket_default import _resolve_slack_info

        mock_portal_table = Mock()
        mock_get_portal.return_value = mock_portal_table

        # API key record has created_by but user has no slackUserId
        mock_portal_table.get_item.side_effect = [
            {"Item": {"created_by": "user_123"}},  # APIKEY record
            {"Item": {}},  # USER record — no slackUserId
        ]

        result = _resolve_slack_info("comp_123", "key_456")
        assert result is None


class TestWebSocketAnswerHandler:
    """Tests for websocket_answer.py Lambda handler."""

    @pytest.fixture
    def answer_event(self):
        """Sample decision push event."""
        return {
            "request_id": "req_789",
            "status": "approved",
            "decision": {
                "approved": True,
                "decided_by": "user@example.com",
                "comment": "Looks good!",
            },
        }

    @patch.dict(os.environ, {"WEBSOCKET_ENDPOINT": "https://test.execute-api.us-east-1.amazonaws.com/dev"})
    @patch("src.lambdas.websocket_answer._get_api_gateway_client")
    @patch("src.lambdas.websocket_answer._get_request")
    def test_push_decision_success(self, mock_get_request, mock_get_client, answer_event):
        """Test successful decision push to connected agent."""
        from src.lambdas.websocket_answer import handler

        # Mock request with connection_id
        mock_get_request.return_value = {
            "request_id": "req_789",
            "connection_id": "abc123xyz",
            "status": "pending",
        }
        mock_client = Mock()
        mock_get_client.return_value = mock_client

        result = handler(answer_event, None)

        assert result["statusCode"] == 200

        # Verify message pushed
        mock_client.post_to_connection.assert_called_once()
        push_call = mock_client.post_to_connection.call_args
        assert push_call[1]["ConnectionId"] == "abc123xyz"

        push_data = json.loads(push_call[1]["Data"])
        assert push_data["type"] == "resolved"
        assert push_data["payload"]["request_id"] == "req_789"
        assert push_data["payload"]["status"] == "approved"

    @patch.dict(os.environ, {"WEBSOCKET_ENDPOINT": "https://test.execute-api.us-east-1.amazonaws.com/dev"})
    @patch("src.lambdas.websocket_answer._cleanup_stale_connection")
    @patch("src.lambdas.websocket_answer._get_api_gateway_client")
    @patch("src.lambdas.websocket_answer._get_request")
    def test_push_gone_exception(self, mock_get_request, mock_get_client, mock_cleanup, answer_event):
        """Test handling GoneException when connection is stale."""
        from botocore.exceptions import ClientError
        from src.lambdas.websocket_answer import handler

        # Mock request with connection_id
        mock_get_request.return_value = {
            "request_id": "req_789",
            "connection_id": "abc123xyz",
        }
        mock_client = Mock()
        mock_get_client.return_value = mock_client

        # Simulate GoneException
        error_response = {"Error": {"Code": "GoneException"}}
        mock_client.post_to_connection.side_effect = ClientError(error_response, "PostToConnection")

        result = handler(answer_event, None)

        # Should still return 500 because push failed
        # But cleanup should be called
        mock_cleanup.assert_called_once_with("abc123xyz")

    @patch("src.lambdas.websocket_answer._get_request")
    def test_push_missing_connection_id(self, mock_get_request):
        """Test handling request without connection_id (polling client)."""
        from src.lambdas.websocket_answer import handler

        # Request has no connection_id (REST polling client)
        mock_get_request.return_value = {
            "request_id": "req_789",
            "connection_id": None,
        }

        event = {
            "request_id": "req_789",
            "status": "approved",
        }

        result = handler(event, None)

        # Should succeed - client is using REST polling, not WebSocket
        assert result["statusCode"] == 200


class TestWebSocketPushUtility:
    """Tests for websocket_push.py utility module."""

    @patch.dict(os.environ, {"WEBSOCKET_ENDPOINT": "https://test.execute-api.us-east-1.amazonaws.com/dev"})
    @patch("src.utils.websocket_push._get_api_gateway_client")
    @patch("src.utils.websocket_push._get_connection_id")
    def test_push_decision_to_websocket(self, mock_get_conn, mock_get_client):
        """Test push_decision_to_websocket utility."""
        from src.utils.websocket_push import push_decision_to_websocket

        mock_get_conn.return_value = "abc123xyz"
        mock_client = Mock()
        mock_get_client.return_value = mock_client

        push_decision_to_websocket(
            request_id="req_789",
            status="approved",
            decision={
                "decision": "approve",
                "decided_by": "user@example.com",
            },
        )

        mock_client.post_to_connection.assert_called_once()
        push_call = mock_client.post_to_connection.call_args
        assert push_call[1]["ConnectionId"] == "abc123xyz"

    @patch.dict(os.environ, {"WEBSOCKET_ENDPOINT": "https://test.execute-api.us-east-1.amazonaws.com/dev"})
    @patch("src.utils.websocket_push._cleanup_stale_connection")
    @patch("src.utils.websocket_push._get_api_gateway_client")
    @patch("src.utils.websocket_push._get_connection_id")
    def test_push_handles_gone_exception(self, mock_get_conn, mock_get_client, mock_cleanup):
        """Test graceful handling of stale connections."""
        from botocore.exceptions import ClientError
        from src.utils.websocket_push import push_decision_to_websocket

        mock_get_conn.return_value = "abc123xyz"
        mock_client = Mock()
        mock_get_client.return_value = mock_client

        error_response = {"Error": {"Code": "GoneException"}}
        mock_client.post_to_connection.side_effect = ClientError(error_response, "PostToConnection")

        # Should not raise - handle gracefully
        result = push_decision_to_websocket(
            request_id="req_789",
            status="approved",
            decision={},
        )

        # Returns False when connection is gone
        assert result is False
        mock_cleanup.assert_called_once_with("abc123xyz")
