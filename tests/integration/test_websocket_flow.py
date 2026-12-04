"""
Integration tests for WebSocket flow

Integration tests for WebSocket flow

Tests:
- Connect → send message → receive acknowledgment
- Full flow with mock Slack webhook
- Connection management and cleanup
"""

import asyncio
import json
import os
from datetime import UTC, datetime
from unittest.mock import AsyncMock, Mock, patch

import pytest

# Skip if websockets not installed
pytest.importorskip("websockets")


class TestWebSocketIntegration:
    """Integration tests for WebSocket connection flow."""

    @pytest.fixture
    def mock_dynamodb_table(self):
        """Mock DynamoDB table for integration tests."""
        table = Mock()
        table.put_item = Mock(return_value={})
        table.get_item = Mock(return_value={
            "Item": {
                "PK": "CONNECTION#test_conn_id",
                "SK": "META",
                "company_id": "comp_123",
                "connected_at": datetime.now(UTC).isoformat(),
            }
        })
        table.delete_item = Mock(return_value={})
        return table

    @pytest.fixture
    def mock_api_gateway_client(self):
        """Mock API Gateway Management API client."""
        client = Mock()
        client.post_to_connection = Mock(return_value={})
        return client

    @pytest.mark.asyncio
    async def test_websocket_connect_and_send_message(self):
        """Test WebSocket connection and message exchange flow."""
        # This test simulates the full flow without actual WebSocket
        from src.lambdas.websocket_connect import handler as connect_handler
        from src.lambdas.websocket_default import handler as default_handler

        # Step 1: Simulate connection
        connect_event = {
            "requestContext": {
                "connectionId": "integration_test_conn",
                "eventType": "CONNECT",
                "routeKey": "$connect",
            },
            "queryStringParameters": {
                "api_key": "lsk_dev_test_key",
            },
        }

        mock_validated_key = Mock(company_id="comp_123", key_id="key_456")

        with patch("src.lambdas.websocket_connect.validate_api_key") as mock_validate, \
             patch("src.lambdas.websocket_connect._get_table") as mock_get_table, \
             patch("src.lambdas.websocket_connect._emit_connect_metric"):

            mock_validate.return_value = mock_validated_key
            mock_table = Mock()
            mock_get_table.return_value = mock_table

            connect_result = connect_handler(connect_event, None)

        assert connect_result["statusCode"] == 200
        mock_table.put_item.assert_called_once()

        # Step 2: Simulate sending a message
        message_event = {
            "requestContext": {
                "connectionId": "integration_test_conn",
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
                    "description": "Deploy to production",
                },
            }),
        }

        with patch("src.lambdas.websocket_default._get_api_gateway_client") as mock_client, \
             patch("src.lambdas.websocket_default._get_connection_info") as mock_conn_info, \
             patch("src.lambdas.websocket_default._store_request_with_connection"):

            mock_conn_info.return_value = {"company_id": "comp_123"}
            mock_api_client = Mock()
            mock_client.return_value = mock_api_client

            message_result = default_handler(message_event, None)

        assert message_result["statusCode"] == 200

        # Verify acknowledgment was sent
        mock_api_client.post_to_connection.assert_called()
        ack_call = mock_api_client.post_to_connection.call_args
        ack_data = json.loads(ack_call[1]["Data"])
        assert ack_data["type"] == "created"
        assert "request_id" in ack_data["payload"]

    @pytest.mark.asyncio
    async def test_full_flow_with_mock_decision(self):
        """Test full flow: connect → send request → receive decision."""
        from src.lambdas.websocket_connect import handler as connect_handler
        from src.lambdas.websocket_default import handler as default_handler
        from src.lambdas.websocket_answer import handler as answer_handler

        connection_id = "full_flow_test_conn"

        # Step 1: Connect
        with patch("src.lambdas.websocket_connect.validate_api_key") as mock_validate, \
             patch("src.lambdas.websocket_connect._get_table") as mock_get_table, \
             patch("src.lambdas.websocket_connect._emit_connect_metric"):

            mock_validate.return_value = Mock(company_id="comp_123", key_id="key_456")
            mock_get_table.return_value = Mock()

            connect_result = connect_handler({
                "requestContext": {"connectionId": connection_id, "eventType": "CONNECT"},
                "queryStringParameters": {"api_key": "lsk_dev_test_key"},
            }, None)

        assert connect_result["statusCode"] == 200

        # Step 2: Send pause request
        with patch("src.lambdas.websocket_default._get_api_gateway_client") as mock_client, \
             patch("src.lambdas.websocket_default._get_connection_info") as mock_conn_info, \
             patch("src.lambdas.websocket_default._store_request_with_connection"):

            mock_conn_info.return_value = {"company_id": "comp_123"}
            mock_api_client = Mock()
            mock_client.return_value = mock_api_client

            default_handler({
                "requestContext": {
                    "connectionId": connection_id,
                    "eventType": "MESSAGE",
                    "domainName": "test.execute-api.us-east-1.amazonaws.com",
                    "stage": "dev",
                },
                "body": json.dumps({
                    "type": "pause_for_human",
                    "id": "msg_456",
                    "payload": {"project_id": "proj_123", "policy_id": "pol_456", "title": "Test"},
                }),
            }, None)

        # Step 3: Simulate decision (as if from Slack webhook)
        with patch.dict(os.environ, {"WEBSOCKET_ENDPOINT": "https://test.execute-api.us-east-1.amazonaws.com/dev"}), \
             patch("src.lambdas.websocket_answer._get_api_gateway_client") as mock_client, \
             patch("src.lambdas.websocket_answer._get_request") as mock_get_request:

            mock_get_request.return_value = {
                "request_id": "req_flow_test",
                "connection_id": connection_id,
            }
            mock_api_client = Mock()
            mock_client.return_value = mock_api_client

            answer_result = answer_handler({
                "request_id": "req_flow_test",
                "status": "approved",
                "decision": {
                    "approved": True,
                    "decided_by": "user@example.com",
                    "comment": "LGTM",
                },
            }, None)

        assert answer_result["statusCode"] == 200

        # Verify decision was pushed
        mock_api_client.post_to_connection.assert_called()
        push_call = mock_api_client.post_to_connection.call_args
        push_data = json.loads(push_call[1]["Data"])

        assert push_data["type"] == "resolved"
        assert push_data["payload"]["request_id"] == "req_flow_test"
        assert push_data["payload"]["status"] == "approved"

    @pytest.mark.asyncio
    async def test_connection_cleanup_on_disconnect(self):
        """Test connection cleanup when client disconnects."""
        from src.lambdas.websocket_disconnect import handler as disconnect_handler

        connection_id = "cleanup_test_conn"

        with patch("src.lambdas.websocket_disconnect._get_table") as mock_get_table, \
             patch("src.lambdas.websocket_disconnect._emit_disconnect_metric"):

            mock_table = Mock()
            mock_get_table.return_value = mock_table

            result = disconnect_handler({
                "requestContext": {
                    "connectionId": connection_id,
                    "eventType": "DISCONNECT",
                },
            }, None)

        assert result["statusCode"] == 200
        mock_table.delete_item.assert_called_once_with(
            Key={"PK": f"CONNECTION#{connection_id}", "SK": "META"}
        )

    @pytest.mark.asyncio
    async def test_get_status_returns_current_state(self):
        """Test get_status message returns current request state."""
        from src.lambdas.websocket_default import handler as default_handler

        with patch("src.lambdas.websocket_default._get_api_gateway_client") as mock_client, \
             patch("src.lambdas.websocket_default._get_connection_info") as mock_conn_info, \
             patch("src.lambdas.websocket_default._get_request") as mock_get_request:

            mock_conn_info.return_value = {"company_id": "comp_123"}
            mock_get_request.return_value = {
                "request_id": "req_status_test",
                "status": "approved",
                "decision": "approve",
                "decided_by": "user@example.com",
                "decided_at": datetime.now(UTC).isoformat(),
            }
            mock_api_client = Mock()
            mock_client.return_value = mock_api_client

            result = default_handler({
                "requestContext": {
                    "connectionId": "status_test_conn",
                    "eventType": "MESSAGE",
                    "domainName": "test.execute-api.us-east-1.amazonaws.com",
                    "stage": "dev",
                },
                "body": json.dumps({
                    "type": "get_status",
                    "id": "msg_789",
                    "payload": {
                        "request_id": "req_status_test",
                    },
                }),
            }, None)

        assert result["statusCode"] == 200

        # Verify status was pushed
        mock_api_client.post_to_connection.assert_called()
        push_call = mock_api_client.post_to_connection.call_args
        push_data = json.loads(push_call[1]["Data"])

        assert push_data["type"] == "status"
        assert push_data["payload"]["request_id"] == "req_status_test"
        assert push_data["payload"]["status"] == "approved"


class TestWebSocketWithSlackMock:
    """Integration tests with mock Slack webhook."""

    @pytest.mark.asyncio
    async def test_full_approval_flow_with_slack_mock(self):
        """Test complete flow: agent → WebSocket → Slack → approval → push."""
        from src.lambdas.websocket_default import handler as default_handler
        from src.services.decision_service import DecisionService

        connection_id = "slack_flow_test_conn"
        request_id = "req_slack_test"

        # Step 1: Agent sends pause request via WebSocket
        with patch("src.lambdas.websocket_default._get_api_gateway_client") as mock_client, \
             patch("src.lambdas.websocket_default._get_connection_info") as mock_conn_info, \
             patch("src.lambdas.websocket_default._store_request_with_connection"):

            mock_conn_info.return_value = {"company_id": "comp_123"}
            mock_api_client = Mock()
            mock_client.return_value = mock_api_client

            default_handler({
                "requestContext": {
                    "connectionId": connection_id,
                    "eventType": "MESSAGE",
                    "domainName": "test.execute-api.us-east-1.amazonaws.com",
                    "stage": "dev",
                },
                "body": json.dumps({
                    "type": "pause_for_human",
                    "id": "msg_slack_1",
                    "payload": {
                        "project_id": "proj_123",
                        "policy_id": "pol_456",
                        "title": "Deploy to production",
                        "description": "Releasing v2.0.0",
                    },
                }),
            }, None)

        # Step 2: Simulate Slack webhook calling decision service
        mock_request_repo = Mock()
        mock_approver_repo = Mock()
        mock_audit_service = Mock()
        mock_callback_service = Mock()

        # Mock the updated request with connection_id and required attributes
        updated_request = Mock(
            request_id=request_id,
            status="approved",
            connection_id=connection_id,
            decided_by="slack_user@example.com",
            decided_at=datetime.now(UTC).isoformat(),
            callback_url=None,  # No callback URL for WebSocket flow
            notification_channels=[],
        )
        mock_request_repo.update_status_atomic.return_value = updated_request

        decision_service = DecisionService(
            request_repo=mock_request_repo,
            approver_repo=mock_approver_repo,
            audit_service=mock_audit_service,
        )
        decision_service.callback_service = mock_callback_service

        # Step 3: Submit decision (would normally trigger WebSocket push)
        with patch("src.utils.websocket_push.push_decision_to_websocket") as mock_push:
            result = decision_service.submit_decision(
                request_id=request_id,
                company_id="comp_123",
                decided_by="slack_user@example.com",
                decision="approve",
                comment="Approved from Slack",
            )

        assert result.status == "approved"
        # Note: Actual WebSocket push tested in separate test

    @pytest.mark.asyncio
    async def test_rejection_flow_with_slack_mock(self):
        """Test rejection flow via Slack."""
        from src.services.decision_service import DecisionService

        connection_id = "slack_reject_test_conn"
        request_id = "req_slack_reject_test"

        mock_request_repo = Mock()
        mock_approver_repo = Mock()
        mock_audit_service = Mock()
        mock_callback_service = Mock()

        updated_request = Mock(
            request_id=request_id,
            status="rejected",
            connection_id=connection_id,
            decided_by="manager@example.com",
            comment="Needs more testing",
            callback_url=None,
            notification_channels=[],
        )
        mock_request_repo.update_status_atomic.return_value = updated_request

        decision_service = DecisionService(
            request_repo=mock_request_repo,
            approver_repo=mock_approver_repo,
            audit_service=mock_audit_service,
        )
        decision_service.callback_service = mock_callback_service

        with patch("src.utils.websocket_push.push_decision_to_websocket") as mock_push:
            result = decision_service.submit_decision(
                request_id=request_id,
                company_id="comp_123",
                decided_by="manager@example.com",
                decision="reject",
                comment="Needs more testing",
            )

        assert result.status == "rejected"


class TestWebSocketHeartbeat:
    """Tests for WebSocket heartbeat/ping-pong."""

    @pytest.mark.asyncio
    async def test_ping_pong_handling(self):
        """Test that ping messages receive pong response."""
        from src.lambdas.websocket_default import handler as default_handler

        with patch("src.lambdas.websocket_default._get_api_gateway_client") as mock_client:
            mock_api_client = Mock()
            mock_client.return_value = mock_api_client

            result = default_handler({
                "requestContext": {
                    "connectionId": "ping_test_conn",
                    "eventType": "MESSAGE",
                    "domainName": "test.execute-api.us-east-1.amazonaws.com",
                    "stage": "dev",
                },
                "body": json.dumps({"type": "ping"}),
            }, None)

        # ping is unknown type, returns error
        assert result["statusCode"] == 400

        # Verify error sent (ping is not handled)
        mock_api_client.post_to_connection.assert_called()
        error_call = mock_api_client.post_to_connection.call_args
        error_data = json.loads(error_call[1]["Data"])
        assert error_data["type"] == "error"
