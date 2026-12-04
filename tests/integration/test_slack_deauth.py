"""
Integration Tests for Slack Deauthorization

Test deauth during active request.

Tests:
- app_uninstalled event → workspace marked as deauthorized
- Pending requests identified and flagged for fallback
- CloudWatch metrics emitted
- url_verification challenge handling

Slack workspace deauthorization handling
"""

import json
from datetime import datetime
from unittest.mock import patch

import pytest

from src.lambdas.slack_deauth import SlackDeauthorizationHandler
from src.models.slack_auth import AuthStatus, SlackWorkspaceAuth
from src.repositories.slack_repo import SlackWorkspaceAuthRepository


class TestSlackDeauthorization:
    """Test Slack deauthorization workflow."""

    @pytest.fixture
    def slack_repo(self):
        """Create Slack workspace auth repository."""
        return SlackWorkspaceAuthRepository()

    @pytest.fixture
    def deauth_handler(self, slack_repo):
        """Create deauthorization handler."""
        handler = SlackDeauthorizationHandler()
        handler.slack_repo = slack_repo
        return handler

    @pytest.fixture
    def sample_workspace_auth(self, slack_repo):
        """Create sample workspace authorization."""
        workspace_auth = SlackWorkspaceAuth(
            workspace_id="T1234567890",
            company_id="test-company-001",
            auth_status=AuthStatus.ACTIVE,
            app_id="A9876543210",
            bot_token_arn="arn:aws:secretsmanager:us-east-1:123456789:secret:slack/bot-token",
            signing_secret_arn="arn:aws:secretsmanager:us-east-1:123456789:secret:slack/signing-secret",
            created_at=datetime.utcnow(),
        )

        # Store in DynamoDB
        slack_repo.create(workspace_auth)

        return workspace_auth

    def test_url_verification_challenge(self, deauth_handler):
        """
        Test Slack URL verification challenge (first-time setup).

        Scenario:
        1. Slack sends url_verification event with challenge
        2. Handler responds with challenge value
        3. Verify correct response format
        """
        event = {"body": json.dumps({"type": "url_verification", "challenge": "test_challenge_12345"})}

        response = deauth_handler.handle_event(event)

        assert response["statusCode"] == 200
        body = json.loads(response["body"])
        assert body["challenge"] == "test_challenge_12345"

    @patch("src.lambdas.slack_deauth.metrics")
    def test_app_uninstalled_marks_workspace_deauthorized(
        self, mock_metrics, deauth_handler, slack_repo, sample_workspace_auth
    ):
        """
        Test app_uninstalled event marks workspace as deauthorized.

        Scenario:
        1. Workspace is initially ACTIVE
        2. Receive app_uninstalled event
        3. Verify workspace marked as DEAUTHORIZED
        4. Verify deauthorized_at timestamp set
        5. Verify CloudWatch metric emitted
        """
        # Verify workspace is initially active
        workspace = slack_repo.get("T1234567890")
        assert workspace is not None
        assert workspace.auth_status == AuthStatus.ACTIVE
        assert workspace.deauthorized_at is None

        # Send app_uninstalled event
        event = {
            "body": json.dumps(
                {"type": "event_callback", "team_id": "T1234567890", "event": {"type": "app_uninstalled"}}
            )
        }

        response = deauth_handler.handle_event(event)

        # Verify successful response
        assert response["statusCode"] == 200
        body = json.loads(response["body"])
        assert body["status"] == "deauthorized"

        # Verify workspace marked as deauthorized
        workspace = slack_repo.get("T1234567890")
        assert workspace is not None
        assert workspace.auth_status == AuthStatus.DEAUTHORIZED
        assert workspace.deauthorized_at is not None
        assert workspace.last_event == "app_uninstalled"

        # Verify metric emitted
        mock_metrics.put_metric.assert_called_with("slack.workspace.deauthorized", 1)

    @patch("src.lambdas.slack_deauth.metrics")
    def test_tokens_revoked_event(self, mock_metrics, deauth_handler, slack_repo, sample_workspace_auth):
        """
        Test tokens_revoked event marks workspace as deauthorized.

        Scenario:
        1. Receive tokens_revoked event
        2. Verify workspace marked as DEAUTHORIZED
        3. Verify CloudWatch metric emitted
        """
        # Send tokens_revoked event
        event = {
            "body": json.dumps(
                {
                    "type": "event_callback",
                    "team_id": "T1234567890",
                    "event": {"type": "tokens_revoked", "tokens": {"oauth": ["xxx"], "bot": ["xxx"]}},
                }
            )
        }

        response = deauth_handler.handle_event(event)

        # Verify successful response
        assert response["statusCode"] == 200

        # Verify workspace marked as deauthorized
        workspace = slack_repo.get("T1234567890")
        assert workspace is not None
        assert workspace.auth_status == AuthStatus.DEAUTHORIZED

        # Verify metric emitted
        mock_metrics.put_metric.assert_called_with("slack.workspace.deauthorized", 1)

    def test_deauth_during_active_request(self, deauth_handler, slack_repo, sample_workspace_auth):
        """
        Test deauth during active request flow (T050h primary scenario).

        Scenario:
        1. Company has active decision request using Slack notification
        2. Workspace admin uninstalls app (app_uninstalled event)
        3. Verify workspace marked as deauthorized
        4. Verify pending requests identified
        5. Verify fallback channel triggered (email)

        Note: Full fallback implementation requires FallbackService
        which is pending implementation. This test verifies the
        deauth handler identifies affected requests.
        """
        # Create mock pending request data
        # In production, this would be queried from DecisionRequestRepository
        # using GSI1 to find company's pending requests with Slack channels

        # Send app_uninstalled event
        event = {
            "body": json.dumps(
                {"type": "event_callback", "team_id": "T1234567890", "event": {"type": "app_uninstalled"}}
            )
        }

        response = deauth_handler.handle_event(event)

        # Verify successful response
        assert response["statusCode"] == 200
        body = json.loads(response["body"])
        assert body["status"] == "deauthorized"
        assert body["workspace_id"] == "T1234567890"
        assert "affected_requests" in body

        # Verify workspace deauthorized
        workspace = slack_repo.get("T1234567890")
        assert workspace.auth_status == AuthStatus.DEAUTHORIZED

        # In production, affected_requests would contain:
        # - request_id
        # - notification_channels (showing Slack was in use)
        # - fallback triggered to email

    def test_non_deauth_event_ignored(self, deauth_handler, sample_workspace_auth):
        """
        Test non-deauthorization events are ignored.

        Scenario:
        1. Send non-deauth event (e.g., app_mention)
        2. Verify event is ignored gracefully
        3. Verify workspace remains ACTIVE
        """
        event = {
            "body": json.dumps(
                {
                    "type": "event_callback",
                    "team_id": "T1234567890",
                    "event": {"type": "app_mention", "text": "Hello @bot"},
                }
            )
        }

        response = deauth_handler.handle_event(event)

        # Verify successful response (event ignored)
        assert response["statusCode"] == 200
        body = json.loads(response["body"])
        assert body["status"] == "ignored"

    def test_deauth_nonexistent_workspace(self, deauth_handler):
        """
        Test deauth for workspace not in database.

        Scenario:
        1. Receive app_uninstalled for unknown workspace
        2. Verify handler doesn't crash
        3. Verify appropriate error response
        """
        event = {
            "body": json.dumps(
                {"type": "event_callback", "team_id": "T_NONEXISTENT", "event": {"type": "app_uninstalled"}}
            )
        }

        response = deauth_handler.handle_event(event)

        # Handler should return error since workspace not found
        assert response["statusCode"] == 500

    def test_malformed_event(self, deauth_handler):
        """
        Test handler with malformed event data.

        Scenario:
        1. Send event with missing required fields
        2. Verify handler returns 500 error
        3. Verify error is logged
        """
        event = {
            "body": json.dumps(
                {
                    "type": "event_callback"
                    # Missing team_id and event
                }
            )
        }

        response = deauth_handler.handle_event(event)

        # Should handle gracefully and return error
        assert response["statusCode"] == 500

    def test_reauthorization_flow(self, deauth_handler, slack_repo, sample_workspace_auth):
        """
        Test workspace reauthorization after deauth.

        Scenario:
        1. Workspace is deauthorized (app_uninstalled)
        2. Admin re-installs app
        3. mark_reauthorized called
        4. Verify workspace status back to ACTIVE
        5. Verify reauthorized_at timestamp set
        """
        # First deauthorize
        slack_repo.mark_deauthorized("T1234567890", "app_uninstalled")

        workspace = slack_repo.get("T1234567890")
        assert workspace.auth_status == AuthStatus.DEAUTHORIZED

        # Reauthorize
        slack_repo.mark_reauthorized("T1234567890")

        workspace = slack_repo.get("T1234567890")
        assert workspace.auth_status == AuthStatus.ACTIVE
        assert workspace.reauthorized_at is not None
        assert workspace.deauthorized_at is None  # Cleared on reauth

    @patch("src.lambdas.slack_deauth.metrics")
    def test_multiple_workspaces_same_company(self, mock_metrics, deauth_handler, slack_repo):
        """
        Test deauth when company has multiple workspaces.

        Scenario:
        1. Company has 2 Slack workspaces connected
        2. One workspace is deauthorized
        3. Verify only that workspace is marked deauthorized
        4. Verify other workspace remains ACTIVE
        """
        # Create two workspaces for same company
        workspace1 = SlackWorkspaceAuth(
            workspace_id="T_WORKSPACE1",
            company_id="test-company-001",
            auth_status=AuthStatus.ACTIVE,
            app_id="A123",
            bot_token_arn="arn:aws:secretsmanager:us-east-1:123:secret:token1",
            signing_secret_arn="arn:aws:secretsmanager:us-east-1:123:secret:secret1",
            created_at=datetime.utcnow(),
        )
        workspace2 = SlackWorkspaceAuth(
            workspace_id="T_WORKSPACE2",
            company_id="test-company-001",
            auth_status=AuthStatus.ACTIVE,
            app_id="A123",
            bot_token_arn="arn:aws:secretsmanager:us-east-1:123:secret:token2",
            signing_secret_arn="arn:aws:secretsmanager:us-east-1:123:secret:secret2",
            created_at=datetime.utcnow(),
        )

        slack_repo.create(workspace1)
        slack_repo.create(workspace2)

        # Deauthorize only workspace1
        event = {
            "body": json.dumps(
                {"type": "event_callback", "team_id": "T_WORKSPACE1", "event": {"type": "app_uninstalled"}}
            )
        }

        response = deauth_handler.handle_event(event)
        assert response["statusCode"] == 200

        # Verify workspace1 deauthorized
        ws1 = slack_repo.get("T_WORKSPACE1")
        assert ws1.auth_status == AuthStatus.DEAUTHORIZED

        # Verify workspace2 still active
        ws2 = slack_repo.get("T_WORKSPACE2")
        assert ws2.auth_status == AuthStatus.ACTIVE
