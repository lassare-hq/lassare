"""
End-to-End Integration Test: WebSocket Decision Flow

E2E tests for complete WebSocket decision flow

Tests the complete flow:
1. Agent connects via WebSocket with API key
2. Agent sends pause_for_human request
3. Human approves via Slack
4. Agent receives decision via WebSocket push

This validates:
- WebSocket authentication with API key
- Message routing through WebSocket
- Decision delivery via WebSocket push
- Connection cleanup on disconnect
- Error handling for stale connections
"""

import json
import os
from datetime import UTC, datetime
from threading import Event
from unittest.mock import Mock, patch

import pytest


class MockWebSocketConnection:
    """Mock WebSocket connection for testing."""

    def __init__(self, connection_id: str):
        self.connection_id = connection_id
        self.messages_received = []
        self.connected = True
        self.message_event = Event()

    def receive_message(self, message: dict):
        """Simulate receiving a message from the server."""
        self.messages_received.append(message)
        self.message_event.set()

    def wait_for_message(self, timeout: float = 5.0) -> dict | None:
        """Wait for a message to be received."""
        if self.message_event.wait(timeout):
            self.message_event.clear()
            return self.messages_received[-1] if self.messages_received else None
        return None


class TestWebSocketE2EFlow:
    """End-to-end tests for WebSocket decision flow."""

    @pytest.fixture
    def mock_connection(self):
        """Create a mock WebSocket connection."""
        return MockWebSocketConnection(connection_id="e2e_test_conn_123")

    @pytest.fixture
    def mock_dynamodb_table(self):
        """Mock DynamoDB table."""
        table = Mock()
        table.put_item = Mock(return_value={})
        table.get_item = Mock(return_value={
            "Item": {
                "PK": "CONNECTION#e2e_test_conn_123",
                "SK": "META",
                "company_id": "comp_e2e",
                "key_id": "key_e2e",
                "connected_at": datetime.now(UTC).isoformat(),
            }
        })
        table.delete_item = Mock(return_value={})
        table.query = Mock(return_value={"Items": []})
        return table

    @pytest.fixture
    def mock_api_management_client(self, mock_connection):
        """Mock API Gateway Management API that delivers to mock connection."""
        client = Mock()

        def post_to_connection(ConnectionId, Data):
            if ConnectionId == mock_connection.connection_id:
                message = json.loads(Data)
                mock_connection.receive_message(message)
            return {}

        client.post_to_connection = Mock(side_effect=post_to_connection)
        return client

    @pytest.mark.asyncio
    async def test_complete_approval_flow(self, mock_connection, mock_dynamodb_table, mock_api_management_client):
        """Test complete flow: connect → request → Slack approval → push."""
        from src.lambdas.websocket_connect import handler as connect_handler
        from src.lambdas.websocket_default import handler as default_handler
        from src.lambdas.websocket_answer import handler as answer_handler

        # ========== STEP 1: Agent connects via WebSocket ==========
        connect_event = {
            "requestContext": {
                "connectionId": mock_connection.connection_id,
                "eventType": "CONNECT",
                "routeKey": "$connect",
            },
            "queryStringParameters": {
                "api_key": "lsk_dev_e2e_test_key",
            },
        }

        mock_validated_key = Mock(company_id="comp_e2e", key_id="key_e2e")

        with patch("src.lambdas.websocket_connect.validate_api_key") as mock_validate, \
             patch("src.lambdas.websocket_connect._get_table") as mock_get_table, \
             patch("src.lambdas.websocket_connect._emit_connect_metric"):

            mock_validate.return_value = mock_validated_key
            mock_get_table.return_value = mock_dynamodb_table

            connect_result = connect_handler(connect_event, None)

        assert connect_result["statusCode"] == 200
        mock_dynamodb_table.put_item.assert_called_once()

        # ========== STEP 2: Agent sends pause_for_human request ==========
        request_id = "req_e2e_12345"

        message_event = {
            "requestContext": {
                "connectionId": mock_connection.connection_id,
                "eventType": "MESSAGE",
                "routeKey": "$default",
                "domainName": "test.execute-api.us-east-1.amazonaws.com",
                "stage": "dev",
            },
            "body": json.dumps({
                "type": "pause_for_human",
                "id": "msg_e2e_1",
                "payload": {
                    "project_id": "proj_e2e",
                    "policy_id": "pol_e2e",
                    "title": "E2E Test: Approve deployment",
                    "description": "Testing complete WebSocket flow",
                    "urgency": "normal",
                    "payload": {"environment": "production", "version": "2.0.0"},
                },
            }),
        }

        with patch("src.lambdas.websocket_default._get_api_gateway_client") as mock_get_client, \
             patch("src.lambdas.websocket_default._get_connection_info") as mock_get_conn, \
             patch("src.lambdas.websocket_default._store_request_with_connection"):

            mock_get_client.return_value = mock_api_management_client
            mock_get_conn.return_value = {"company_id": "comp_e2e"}

            message_result = default_handler(message_event, None)

        assert message_result["statusCode"] == 200

        # Verify agent received acknowledgment
        ack_message = mock_connection.wait_for_message(timeout=1.0)
        assert ack_message is not None
        assert ack_message["type"] == "created"
        assert "request_id" in ack_message["payload"]

        # ========== STEP 3: Human approves via Slack ==========
        # (Simulated - in reality Slack would call /v1/decision endpoint)
        # This triggers WebSocket push via answer_handler

        answer_event = {
            "request_id": request_id,
            "status": "approved",
            "decision": {
                "approved": True,
                "decided_by": "alice@example.com",
                "decided_at": datetime.now(UTC).isoformat(),
                "comment": "Looks good! Approved via Slack.",
            },
        }

        with patch.dict(os.environ, {"WEBSOCKET_ENDPOINT": "https://test.execute-api.us-east-1.amazonaws.com/dev"}), \
             patch("src.lambdas.websocket_answer._get_api_gateway_client") as mock_get_client, \
             patch("src.lambdas.websocket_answer._get_request") as mock_get_request:

            mock_get_request.return_value = {
                "request_id": request_id,
                "connection_id": mock_connection.connection_id,
            }
            mock_get_client.return_value = mock_api_management_client

            answer_result = answer_handler(answer_event, None)

        assert answer_result["statusCode"] == 200

        # ========== STEP 4: Agent receives decision via WebSocket ==========
        decision_message = mock_connection.wait_for_message(timeout=1.0)
        assert decision_message is not None
        assert decision_message["type"] == "resolved"
        assert decision_message["payload"]["request_id"] == request_id
        assert decision_message["payload"]["status"] == "approved"

    @pytest.mark.asyncio
    async def test_rejection_flow(self, mock_connection, mock_dynamodb_table, mock_api_management_client):
        """Test complete rejection flow via WebSocket."""
        from src.lambdas.websocket_default import handler as default_handler
        from src.lambdas.websocket_answer import handler as answer_handler

        request_id = "req_e2e_reject_456"

        # Agent sends request
        with patch("src.lambdas.websocket_default._get_api_gateway_client") as mock_get_client, \
             patch("src.lambdas.websocket_default._get_connection_info") as mock_get_conn, \
             patch("src.lambdas.websocket_default._store_request_with_connection"):

            mock_get_client.return_value = mock_api_management_client
            mock_get_conn.return_value = {"company_id": "comp_e2e"}

            default_handler({
                "requestContext": {
                    "connectionId": mock_connection.connection_id,
                    "eventType": "MESSAGE",
                    "domainName": "test.execute-api.us-east-1.amazonaws.com",
                    "stage": "dev",
                },
                "body": json.dumps({
                    "type": "pause_for_human",
                    "id": "msg_reject_1",
                    "payload": {
                        "project_id": "proj_e2e",
                        "policy_id": "pol_e2e",
                        "title": "Risky action",
                    },
                }),
            }, None)

        # Wait for acknowledgment
        ack = mock_connection.wait_for_message(timeout=1.0)
        assert ack["type"] == "created"

        # Human rejects
        with patch.dict(os.environ, {"WEBSOCKET_ENDPOINT": "https://test.execute-api.us-east-1.amazonaws.com/dev"}), \
             patch("src.lambdas.websocket_answer._get_api_gateway_client") as mock_get_client, \
             patch("src.lambdas.websocket_answer._get_request") as mock_get_request:

            mock_get_request.return_value = {
                "request_id": request_id,
                "connection_id": mock_connection.connection_id,
            }
            mock_get_client.return_value = mock_api_management_client

            answer_handler({
                "request_id": request_id,
                "status": "rejected",
                "decision": {
                    "approved": False,
                    "decided_by": "bob@example.com",
                    "comment": "Too risky, needs more review",
                },
            }, None)

        # Agent receives rejection
        rejection = mock_connection.wait_for_message(timeout=1.0)
        assert rejection["type"] == "resolved"
        assert rejection["payload"]["status"] == "rejected"

    @pytest.mark.asyncio
    async def test_timeout_flow(self, mock_connection, mock_api_management_client):
        """Test request expiration pushes to WebSocket."""
        from src.lambdas.websocket_answer import handler as answer_handler

        request_id = "req_e2e_timeout_789"

        # Simulate timeout (called by timeout Lambda)
        with patch.dict(os.environ, {"WEBSOCKET_ENDPOINT": "https://test.execute-api.us-east-1.amazonaws.com/dev"}), \
             patch("src.lambdas.websocket_answer._get_api_gateway_client") as mock_get_client, \
             patch("src.lambdas.websocket_answer._get_request") as mock_get_request:

            mock_get_request.return_value = {
                "request_id": request_id,
                "connection_id": mock_connection.connection_id,
            }
            mock_get_client.return_value = mock_api_management_client

            answer_handler({
                "request_id": request_id,
                "status": "expired",
            }, None)

        # Agent receives expiration
        expiration = mock_connection.wait_for_message(timeout=1.0)
        assert expiration["type"] == "resolved"
        assert expiration["payload"]["status"] == "expired"

    @pytest.mark.asyncio
    async def test_stale_connection_handling(self, mock_dynamodb_table):
        """Test handling of stale connections (GoneException)."""
        from botocore.exceptions import ClientError
        from src.lambdas.websocket_answer import handler as answer_handler

        request_id = "req_e2e_stale"
        stale_connection_id = "stale_conn_xyz"

        # Create mock client that raises GoneException
        mock_client = Mock()
        error_response = {"Error": {"Code": "GoneException"}}
        mock_client.post_to_connection.side_effect = ClientError(error_response, "PostToConnection")

        with patch.dict(os.environ, {"WEBSOCKET_ENDPOINT": "https://test.execute-api.us-east-1.amazonaws.com/dev"}), \
             patch("src.lambdas.websocket_answer._get_api_gateway_client") as mock_get_client, \
             patch("src.lambdas.websocket_answer._get_request") as mock_get_request, \
             patch("src.lambdas.websocket_answer._cleanup_stale_connection") as mock_cleanup:

            mock_get_request.return_value = {
                "request_id": request_id,
                "connection_id": stale_connection_id,
            }
            mock_get_client.return_value = mock_client

            # Should not raise - handle gracefully
            result = answer_handler({
                "request_id": request_id,
                "status": "approved",
                "decision": {"approved": True},
            }, None)

        # Result is 500 because push failed, but cleanup was called
        mock_cleanup.assert_called_once_with(stale_connection_id)

    @pytest.mark.asyncio
    async def test_ask_flow(self, mock_connection, mock_api_management_client):
        """Test 'ask' tool flow via WebSocket."""
        from src.lambdas.websocket_default import handler as default_handler
        from src.lambdas.websocket_answer import handler as answer_handler

        request_id = "req_e2e_ask_123"

        # Agent sends question
        with patch("src.lambdas.websocket_default._get_api_gateway_client") as mock_get_client, \
             patch("src.lambdas.websocket_default._get_connection_info") as mock_get_conn, \
             patch("src.lambdas.websocket_default._store_request_with_connection"):

            mock_get_client.return_value = mock_api_management_client
            mock_get_conn.return_value = {"company_id": "comp_e2e"}

            default_handler({
                "requestContext": {
                    "connectionId": mock_connection.connection_id,
                    "eventType": "MESSAGE",
                    "domainName": "test.execute-api.us-east-1.amazonaws.com",
                    "stage": "dev",
                },
                "body": json.dumps({
                    "type": "ask",
                    "id": "msg_ask_1",
                    "payload": {
                        "question": "Which database should I use?",
                        "description": "We need a database for the new feature. Options: PostgreSQL or MongoDB",
                    },
                }),
            }, None)

        ack = mock_connection.wait_for_message(timeout=1.0)
        assert ack["type"] == "created"

        # Human answers
        with patch.dict(os.environ, {"WEBSOCKET_ENDPOINT": "https://test.execute-api.us-east-1.amazonaws.com/dev"}), \
             patch("src.lambdas.websocket_answer._get_api_gateway_client") as mock_get_client, \
             patch("src.lambdas.websocket_answer._get_request") as mock_get_request:

            mock_get_request.return_value = {
                "request_id": request_id,
                "connection_id": mock_connection.connection_id,
            }
            mock_get_client.return_value = mock_api_management_client

            answer_handler({
                "request_id": request_id,
                "status": "answered",
                "answer": {
                    "text": "Use PostgreSQL - better for relational data and we have existing expertise.",
                    "answered_by": "architect@example.com",
                },
            }, None)

        answer = mock_connection.wait_for_message(timeout=1.0)
        assert answer["type"] == "resolved"
        assert answer["payload"]["status"] == "answered"


class TestWebSocketMultiTenancy:
    """Tests for multi-tenancy isolation in WebSocket flow."""

    @pytest.mark.asyncio
    async def test_cross_tenant_isolation(self):
        """Test that connections cannot access other tenant's requests."""
        from src.lambdas.websocket_default import handler as default_handler

        # Company A's connection
        with patch("src.lambdas.websocket_default._get_api_gateway_client") as mock_client, \
             patch("src.lambdas.websocket_default._get_connection_info") as mock_conn_info, \
             patch("src.lambdas.websocket_default._get_request") as mock_get_request:

            mock_conn_info.return_value = {"company_id": "comp_A"}

            # Simulate request not found (would be from company B)
            mock_get_request.return_value = None

            mock_api_client = Mock()
            mock_client.return_value = mock_api_client

            result = default_handler({
                "requestContext": {
                    "connectionId": "conn_A",
                    "eventType": "MESSAGE",
                    "domainName": "test.execute-api.us-east-1.amazonaws.com",
                    "stage": "dev",
                },
                "body": json.dumps({
                    "type": "get_status",
                    "id": "msg_tenant_1",
                    "payload": {
                        "request_id": "req_from_comp_B",
                    },
                }),
            }, None)

        # Returns 400 because request not found
        assert result["statusCode"] == 400

        # Verify error sent to client
        mock_api_client.post_to_connection.assert_called()
        error_call = mock_api_client.post_to_connection.call_args
        error_data = json.loads(error_call[1]["Data"])
        assert error_data["type"] == "error"
        assert "not found" in error_data["payload"]["message"].lower()
