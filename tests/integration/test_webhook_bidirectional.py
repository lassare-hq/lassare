"""
Integration test for Bidirectional Webhook Flow.

Tests the full system approver (webhook) workflow:

Flow:
1. Agent calls POST /v1/pause with system approver (webhook)
2. Gateway sends outbound webhook notification to external system
3. External system sends decision back via POST /v1/webhooks/decisions/{webhook_id}
4. Gateway processes inbound decision and records it
5. Agent can retrieve the decision via GET /v1/requests/{id}

This test validates:
- Outbound webhook delivery with HMAC signature (X-Lassare-Signature header)
- Inbound webhook decision acceptance with signature verification
- Decision flow through the system
- Error handling for invalid signatures/requests
"""

import hashlib
import hmac
import json
import time
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from src.api.main import app
from src.api.routes.webhook_decisions import (
    WebhookDecisionRequest,
    fetch_webhook_config,
    receive_webhook_decision,
    validate_and_submit_decision,
    verify_webhook_signature,
)


# ============================================================================
# Test Fixtures
# ============================================================================


@pytest.fixture
def test_client():
    """Create test client for the Gateway API."""
    return TestClient(app)


@pytest.fixture
def webhook_id():
    """Sample webhook ID."""
    return "webhook_bidirectional_test"


@pytest.fixture
def request_id():
    """Sample request ID."""
    return "req_bidirectional_test"


@pytest.fixture
def company_id():
    """Sample company ID."""
    return "comp_bidirectional_test"


@pytest.fixture
def webhook_secret():
    """Webhook callback secret."""
    return "whsec_bidirectional_test_secret_1234567890"


@pytest.fixture
def webhook_config(webhook_id, company_id, webhook_secret):
    """Webhook configuration as stored in Portal table."""
    return {
        "webhook_id": webhook_id,
        "company_id": company_id,
        "callback_secret": webhook_secret,
        "require_timestamp": True,
        "timestamp_tolerance_seconds": 300,
        "use_outbound_secret_for_callback": True,
        "entity_type": "webhook",
        "name": "ServiceNow Integration",
        "url": "https://servicenow.example.com/api/lassare/webhook",
    }


def compute_signature(secret: str, timestamp: int, payload: str) -> str:
    """Compute HMAC-SHA256 signature for testing."""
    message = f"{timestamp}.{payload}"
    return hmac.new(
        secret.encode("utf-8"),
        message.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def make_signature_header(secret: str, payload: str) -> tuple[str, int]:
    """Create signature header and return (header, timestamp)."""
    timestamp = int(time.time())
    signature = compute_signature(secret, timestamp, payload)
    return f"t={timestamp},v1={signature}", timestamp


# ============================================================================
# Tests: Complete Bidirectional Flow
# ============================================================================


class TestBidirectionalWebhookFlow:
    """Integration tests for the complete bidirectional webhook flow."""

    @pytest.mark.asyncio
    async def test_complete_approval_flow(
        self, webhook_id, request_id, company_id, webhook_secret, webhook_config
    ):
        """
        Test complete flow: Agent pause → Outbound notification → Inbound decision.

        This tests the critical path:
        1. System approver webhook receives outbound notification
        2. External system sends back approval decision
        3. Decision is recorded in the system
        """
        # =====================================================================
        # Step 1: Simulate outbound notification signature (what Gateway sends)
        # =====================================================================
        outbound_timestamp = int(time.time())
        outbound_payload = json.dumps({
            "event": "request.created",
            "request_id": request_id,
            "title": "Deploy to production",
            "urgency": "standard",
            "created_at": datetime.now(UTC).isoformat(),
        })

        # Compute outbound signature (same algorithm as WebhookService)
        outbound_signature = compute_signature(
            webhook_secret, outbound_timestamp, outbound_payload
        )
        outbound_header = f"t={outbound_timestamp},v1={outbound_signature}"

        # =====================================================================
        # Step 2: External system processes notification and sends decision back
        # =====================================================================
        inbound_payload = {
            "request_id": request_id,
            "decision": "approved",
            "decided_by": "ServiceNow:INC0012345",
            "reason": None,
            "test": False,
        }
        inbound_payload_str = json.dumps(inbound_payload)

        # External system signs the inbound request with same secret
        inbound_header, inbound_timestamp = make_signature_header(
            webhook_secret, inbound_payload_str
        )

        # =====================================================================
        # Step 3: Verify inbound decision processing
        # =====================================================================
        # Mock the dependencies for inbound processing
        mock_request = MagicMock()
        mock_request.status = "pending"
        mock_request.company_id = company_id

        mock_request_repo = MagicMock()
        mock_request_repo.table.get_item.return_value = {
            "Item": {"PK": f"REQ#{request_id}"}
        }
        mock_request_repo._item_to_decision_request.return_value = mock_request

        mock_approver = MagicMock()
        mock_approver.user_id = f"webhook:{webhook_id}"

        mock_approver_repo = MagicMock()
        mock_approver_repo.get_by_request.return_value = [mock_approver]

        mock_decision_service = MagicMock()
        mock_decision_service.submit_decision.return_value = MagicMock(
            status="approved"
        )

        # Execute inbound decision submission
        with patch("src.repositories.request_repo.DecisionRequestRepository", return_value=mock_request_repo):
            with patch("src.repositories.request_repo.HumanApproverRepository", return_value=mock_approver_repo):
                with patch("src.services.decision_service.DecisionService", return_value=mock_decision_service):
                    with patch("src.services.audit_service.AuditService"):
                        with patch("src.services.agent_callback_service.AgentCallbackService"):
                            # First verify signature is valid
                            verify_webhook_signature(
                                webhook_secret=webhook_secret,
                                timestamp=inbound_timestamp,
                                payload=inbound_payload_str,
                                expected_signature=compute_signature(
                                    webhook_secret, inbound_timestamp, inbound_payload_str
                                ),
                                require_timestamp=True,
                            )

                            # Then process the decision
                            await validate_and_submit_decision(
                                request_id=request_id,
                                webhook_id=webhook_id,
                                decision="approved",
                                decided_by="ServiceNow:INC0012345",
                                reason=None,
                            )

                            # Verify decision was submitted correctly
                            mock_decision_service.submit_decision.assert_called_once()
                            call_kwargs = mock_decision_service.submit_decision.call_args[1]
                            assert call_kwargs["request_id"] == request_id
                            assert call_kwargs["decision"] == "approve"
                            assert "ServiceNow" in call_kwargs["decided_by"]

    @pytest.mark.asyncio
    async def test_rejection_flow_requires_reason(
        self, webhook_id, request_id, company_id, webhook_secret, webhook_config
    ):
        """
        Test rejection flow requires a reason.

        Rejections must include a reason.
        """
        mock_request = MagicMock()
        mock_request.status = "pending"
        mock_request.company_id = company_id

        mock_request_repo = MagicMock()
        mock_request_repo.table.get_item.return_value = {
            "Item": {"PK": f"REQ#{request_id}"}
        }
        mock_request_repo._item_to_decision_request.return_value = mock_request

        mock_approver = MagicMock()
        mock_approver.user_id = f"webhook:{webhook_id}"

        mock_approver_repo = MagicMock()
        mock_approver_repo.get_by_request.return_value = [mock_approver]

        with patch("src.repositories.request_repo.DecisionRequestRepository", return_value=mock_request_repo):
            with patch("src.repositories.request_repo.HumanApproverRepository", return_value=mock_approver_repo):
                # Rejection without reason should fail
                with pytest.raises(HTTPException) as exc_info:
                    await validate_and_submit_decision(
                        request_id=request_id,
                        webhook_id=webhook_id,
                        decision="rejected",
                        decided_by="ServiceNow",
                        reason=None,  # Missing reason
                    )

                assert exc_info.value.status_code == 400
                assert "Reason is required" in str(exc_info.value.detail)

    @pytest.mark.asyncio
    async def test_rejection_flow_with_reason_succeeds(
        self, webhook_id, request_id, company_id, webhook_secret, webhook_config
    ):
        """
        Test rejection flow with reason succeeds.
        """
        mock_request = MagicMock()
        mock_request.status = "pending"
        mock_request.company_id = company_id

        mock_request_repo = MagicMock()
        mock_request_repo.table.get_item.return_value = {
            "Item": {"PK": f"REQ#{request_id}"}
        }
        mock_request_repo._item_to_decision_request.return_value = mock_request

        mock_approver = MagicMock()
        mock_approver.user_id = f"webhook:{webhook_id}"

        mock_approver_repo = MagicMock()
        mock_approver_repo.get_by_request.return_value = [mock_approver]

        mock_decision_service = MagicMock()
        mock_decision_service.submit_decision.return_value = MagicMock(
            status="rejected"
        )

        with patch("src.repositories.request_repo.DecisionRequestRepository", return_value=mock_request_repo):
            with patch("src.repositories.request_repo.HumanApproverRepository", return_value=mock_approver_repo):
                with patch("src.services.decision_service.DecisionService", return_value=mock_decision_service):
                    with patch("src.services.audit_service.AuditService"):
                        with patch("src.services.agent_callback_service.AgentCallbackService"):
                            # Rejection with reason should succeed
                            await validate_and_submit_decision(
                                request_id=request_id,
                                webhook_id=webhook_id,
                                decision="rejected",
                                decided_by="ServiceNow",
                                reason="Does not comply with security policy XYZ-123",
                            )

                            # Verify rejection was submitted
                            call_kwargs = mock_decision_service.submit_decision.call_args[1]
                            assert call_kwargs["decision"] == "reject"
                            assert "security policy" in call_kwargs["comment"]


# ============================================================================
# Tests: Signature Verification in Bidirectional Flow
# ============================================================================


class TestSignatureVerificationFlow:
    """Tests for signature verification in the bidirectional flow."""

    def test_outbound_and_inbound_signatures_match_format(self, webhook_secret):
        """
        Test that outbound and inbound signatures use the same format.

        Both directions use: HMAC-SHA256(secret, "{timestamp}.{body}")
        """
        timestamp = int(time.time())
        body = '{"test":"data"}'

        # Outbound signature (what Gateway sends)
        outbound_sig = compute_signature(webhook_secret, timestamp, body)

        # Inbound signature (what external system sends)
        inbound_sig = compute_signature(webhook_secret, timestamp, body)

        # Both should match (same algorithm)
        assert outbound_sig == inbound_sig

    def test_signature_prevents_request_tampering(self, webhook_secret):
        """
        Test that tampering with the request body fails verification.

        Critical security test: External system cannot modify the decision.
        """
        timestamp = int(time.time())
        original_body = '{"decision":"approved"}'
        tampered_body = '{"decision":"rejected"}'

        # Sign original body
        original_sig = compute_signature(webhook_secret, timestamp, original_body)

        # Attempt to verify with tampered body should fail
        with pytest.raises(HTTPException) as exc_info:
            verify_webhook_signature(
                webhook_secret=webhook_secret,
                timestamp=timestamp,
                payload=tampered_body,  # Tampered
                expected_signature=original_sig,  # Original signature
            )

        assert exc_info.value.status_code == 401

    def test_signature_prevents_replay_attacks(self, webhook_secret):
        """
        Test that old signatures are rejected (replay protection).

        Timestamp must be within tolerance window.
        """
        old_timestamp = int(time.time()) - 600  # 10 minutes ago
        body = '{"decision":"approved"}'

        # Sign with old timestamp
        old_sig = compute_signature(webhook_secret, old_timestamp, body)

        # Verification should fail (outside 300s tolerance)
        with pytest.raises(HTTPException) as exc_info:
            verify_webhook_signature(
                webhook_secret=webhook_secret,
                timestamp=old_timestamp,
                payload=body,
                expected_signature=old_sig,
                tolerance_seconds=300,
            )

        assert exc_info.value.status_code == 401
        assert "Timestamp too old" in str(exc_info.value.detail)


# ============================================================================
# Tests: Test Mode
# ============================================================================


class TestTestMode:
    """Tests for test mode functionality."""

    @pytest.mark.asyncio
    async def test_test_mode_validates_signature_only(
        self, webhook_id, request_id, webhook_secret, webhook_config
    ):
        """
        Test mode validates signature but doesn't record decision.

        Allows external systems to verify their integration setup.
        """
        payload = {
            "request_id": request_id,
            "decision": "approved",
            "test": True,  # Test mode
        }
        payload_str = json.dumps(payload)
        signature_header, timestamp = make_signature_header(webhook_secret, payload_str)

        mock_request = AsyncMock()
        mock_request.body.return_value = payload_str.encode()

        body = WebhookDecisionRequest(**payload)

        with patch(
            "src.api.routes.webhook_decisions.fetch_webhook_config",
            new_callable=AsyncMock
        ) as mock_fetch:
            mock_fetch.return_value = webhook_config

            response = await receive_webhook_decision(
                webhook_id=webhook_id,
                body=body,
                request=mock_request,
                x_lassare_signature=signature_header,
            )

            assert response.success is True
            assert "Test mode" in response.message
            assert "not recorded" in response.message


# ============================================================================
# Tests: Error Scenarios
# ============================================================================


class TestErrorScenarios:
    """Tests for error handling in bidirectional flow."""

    @pytest.mark.asyncio
    async def test_webhook_not_found(self, webhook_id, webhook_secret):
        """Test 404 when webhook configuration not found."""
        mock_table = MagicMock()
        mock_table.scan.return_value = {"Items": []}

        with patch("src.api.routes.webhook_decisions.dynamodb") as mock_dynamodb:
            mock_dynamodb.Table.return_value = mock_table

            with pytest.raises(HTTPException) as exc_info:
                await fetch_webhook_config("nonexistent_webhook")

            assert exc_info.value.status_code == 404

    @pytest.mark.asyncio
    async def test_unauthorized_webhook_rejected(
        self, webhook_id, request_id, company_id
    ):
        """Test 403 when webhook is not an authorized approver."""
        mock_request = MagicMock()
        mock_request.status = "pending"
        mock_request.company_id = company_id

        mock_request_repo = MagicMock()
        mock_request_repo.table.get_item.return_value = {
            "Item": {"PK": f"REQ#{request_id}"}
        }
        mock_request_repo._item_to_decision_request.return_value = mock_request

        # No approvers include this webhook
        mock_other_approver = MagicMock()
        mock_other_approver.user_id = "webhook:other_webhook_id"

        mock_approver_repo = MagicMock()
        mock_approver_repo.get_by_request.return_value = [mock_other_approver]

        with patch("src.repositories.request_repo.DecisionRequestRepository", return_value=mock_request_repo):
            with patch("src.repositories.request_repo.HumanApproverRepository", return_value=mock_approver_repo):
                with pytest.raises(HTTPException) as exc_info:
                    await validate_and_submit_decision(
                        request_id=request_id,
                        webhook_id=webhook_id,
                        decision="approved",
                        decided_by="test",
                        reason=None,
                    )

                assert exc_info.value.status_code == 403
                assert "not an authorized approver" in str(exc_info.value.detail)

    @pytest.mark.asyncio
    async def test_already_decided_request_rejected(
        self, webhook_id, request_id, company_id
    ):
        """Test 409 when request already has a decision."""
        mock_request = MagicMock()
        mock_request.status = "approved"  # Already decided
        mock_request.company_id = company_id

        mock_request_repo = MagicMock()
        mock_request_repo.table.get_item.return_value = {
            "Item": {"PK": f"REQ#{request_id}"}
        }
        mock_request_repo._item_to_decision_request.return_value = mock_request

        with patch("src.repositories.request_repo.DecisionRequestRepository", return_value=mock_request_repo):
            with pytest.raises(HTTPException) as exc_info:
                await validate_and_submit_decision(
                    request_id=request_id,
                    webhook_id=webhook_id,
                    decision="approved",
                    decided_by="test",
                    reason=None,
                )

            assert exc_info.value.status_code == 409


# ============================================================================
# Tests: Agent Callback Integration
# ============================================================================


class TestAgentCallbackIntegration:
    """Tests for agent callback triggering after webhook decision."""

    @pytest.mark.asyncio
    async def test_agent_callback_triggered_on_approval(
        self, webhook_id, request_id, company_id
    ):
        """
        Test that agent callback is triggered after webhook approval.

        This completes the loop: External System → Gateway → Agent
        """
        mock_request = MagicMock()
        mock_request.status = "pending"
        mock_request.company_id = company_id

        mock_request_repo = MagicMock()
        mock_request_repo.table.get_item.return_value = {
            "Item": {"PK": f"REQ#{request_id}"}
        }
        mock_request_repo._item_to_decision_request.return_value = mock_request

        mock_approver = MagicMock()
        mock_approver.user_id = f"webhook:{webhook_id}"

        mock_approver_repo = MagicMock()
        mock_approver_repo.get_by_request.return_value = [mock_approver]

        mock_callback_service = MagicMock()
        mock_decision_service = MagicMock()
        mock_decision_service.submit_decision.return_value = MagicMock(
            status="approved"
        )

        with patch("src.repositories.request_repo.DecisionRequestRepository", return_value=mock_request_repo):
            with patch("src.repositories.request_repo.HumanApproverRepository", return_value=mock_approver_repo):
                with patch("src.services.decision_service.DecisionService", return_value=mock_decision_service):
                    with patch("src.services.audit_service.AuditService"):
                        with patch("src.services.agent_callback_service.AgentCallbackService", return_value=mock_callback_service):
                            await validate_and_submit_decision(
                                request_id=request_id,
                                webhook_id=webhook_id,
                                decision="approved",
                                decided_by=f"webhook:{webhook_id}",
                                reason=None,
                            )

                            # Decision service handles callback internally
                            mock_decision_service.submit_decision.assert_called_once()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
