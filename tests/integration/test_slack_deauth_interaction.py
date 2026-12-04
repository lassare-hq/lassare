"""
Integration Test for Slack Deauthorization Interaction

- Integration test for button click after deauth

Test Scenario:
1. Create decision request with Slack approver
2. Send Slack notification
3. Simulate workspace deauthorization event
4. User clicks button in Slack (after deauth)
5. Verify ephemeral warning message shown
6. Verify fallback email sent
7. Verify CloudWatch metric published
"""

import json
from unittest.mock import Mock, patch

import pytest

from src.lambdas.slack_deauth import lambda_handler as slack_deauth_handler
from src.lambdas.slack_events import lambda_handler as slack_events_handler


@pytest.fixture
def workspace_id():
    """Test workspace ID."""
    return "T_TEST_WORKSPACE"


@pytest.fixture
def request_id():
    """Test request ID."""
    return "req_test_deauth_123"


@pytest.fixture
def slack_user():
    """Test Slack user info."""
    return {"id": "U_TEST_USER", "username": "testuser", "email": "testuser@example.com"}


@pytest.fixture
def workspace_auth(workspace_id):
    """Mock workspace auth entity."""
    return {
        "workspace_id": workspace_id,
        "company_id": "test-company",
        "auth_status": "active",
        "bot_token_arn": "arn:aws:secretsmanager:us-east-1:123456789:secret:test-bot-token",
        "signing_secret_arn": "arn:aws:secretsmanager:us-east-1:123456789:secret:test-signing",
    }


@pytest.fixture
def deauth_event(workspace_id):
    """Slack app_uninstalled event."""
    return {
        "body": json.dumps(
            {
                "type": "event_callback",
                "team_id": workspace_id,
                "event": {"type": "app_uninstalled", "team_id": workspace_id},
            }
        )
    }


@pytest.fixture
def button_click_event(workspace_id, request_id, slack_user):
    """Slack button click event (approve)."""
    payload = json.dumps(
        {
            "type": "block_actions",
            "user": slack_user,
            "team": {"id": workspace_id},
            "channel": {"id": "C_TEST_CHANNEL"},
            "message": {"ts": "1234567890.123456"},
            "actions": [{"action_id": f"approve_{request_id}", "value": request_id}],
            "trigger_id": "test_trigger_123",
        }
    )
    return {
        "body": f"payload={payload}",
        "headers": {"x-slack-request-timestamp": "1234567890", "x-slack-signature": "v0=test_signature"},
    }


class TestSlackDeauthInteraction:
    """Test user interaction after workspace deauthorization."""

    def test_deauth_flow_end_to_end(
        self, workspace_id, request_id, slack_user, workspace_auth, deauth_event, button_click_event
    ):
        """
        Test complete deauth interaction flow.

        Steps:
        1. Workspace starts active
        2. Workspace deauthorization event received
        3. User clicks button after deauth
        4. Verify ephemeral warning shown
        5. Verify fallback email sent
        6. Verify metric published
        """
        with patch("src.repositories.slack_repo.SlackWorkspaceAuthRepository") as mock_repo_class:
            mock_repo = Mock()
            mock_repo_class.return_value = mock_repo

            # Step 1: Workspace is active initially
            mock_repo.get_by_workspace_id.return_value = workspace_auth

            # Step 2: Process deauth event
            mock_repo.mark_deauthorized.return_value = Mock(
                workspace_id=workspace_id, company_id="test-company", auth_status="deauthorized"
            )

            with patch("src.lambdas.slack_deauth.metrics") as mock_metrics:
                deauth_response = slack_deauth_handler(deauth_event, None)

                assert deauth_response["statusCode"] == 200
                body = json.loads(deauth_response["body"])
                assert body["status"] == "deauthorized"

                # Verify deauth metric published
                mock_metrics.put_metric.assert_called_with("slack.workspace.deauthorized", 1)

            # Step 3: Update workspace_auth to deauthorized status
            workspace_auth["auth_status"] = "deauthorized"
            mock_repo.get_by_workspace_id.return_value = workspace_auth

            # Step 4: User clicks button after deauth
            with patch("src.lambdas.slack_events.send_ephemeral_message") as mock_ephemeral:
                with patch("src.lambdas.slack_events.send_fallback_email_after_deauth") as mock_fallback:
                    with patch("src.lambdas.slack_events.publish_deauth_interaction_metric") as mock_metric:
                        mock_ephemeral.return_value = {"statusCode": 200, "body": json.dumps({"ok": True})}

                        slack_events_handler(button_click_event, None)

                        # Verify ephemeral warning shown
                        assert mock_ephemeral.called
                        call_args = mock_ephemeral.call_args[0]
                        assert "disconnected" in call_args[2].lower()
                        assert "email" in call_args[2].lower()

                        # Verify fallback email attempted
                        assert mock_fallback.called
                        fallback_args = mock_fallback.call_args[1]
                        assert fallback_args["request_id"] == request_id
                        assert fallback_args["slack_user_id"] == slack_user["id"]

                        # Verify CloudWatch metric published
                        assert mock_metric.called
                        metric_args = mock_metric.call_args[0]
                        assert metric_args[0] == workspace_id
                        assert metric_args[1] == request_id

    def test_ephemeral_message_content(self, workspace_id, request_id, slack_user, workspace_auth, button_click_event):
        """Test ephemeral message contains correct guidance."""
        workspace_auth["auth_status"] = "deauthorized"

        with patch("src.repositories.slack_repo.SlackWorkspaceAuthRepository") as mock_repo_class:
            mock_repo = Mock()
            mock_repo_class.return_value = mock_repo
            mock_repo.get_by_workspace_id.return_value = workspace_auth

            with patch("src.lambdas.slack_events.send_ephemeral_message") as mock_ephemeral:
                with patch("src.lambdas.slack_events.send_fallback_email_after_deauth"):
                    with patch("src.lambdas.slack_events.publish_deauth_interaction_metric"):
                        mock_ephemeral.return_value = {"statusCode": 200, "body": json.dumps({"ok": True})}

                        slack_events_handler(button_click_event, None)

                        # Verify message content
                        assert mock_ephemeral.called
                        message = mock_ephemeral.call_args[0][2]

                        # Required message elements
                        assert "⚠️" in message or "warning" in message.lower()
                        assert "disconnected" in message.lower()
                        assert "email" in message.lower()
                        assert "admin" in message.lower() or "contact" in message.lower()

    def test_fallback_email_lookup(self, workspace_id, request_id, slack_user):
        """Test that fallback email looks up correct user email."""
        from src.lambdas.slack_events import send_fallback_email_after_deauth

        mock_request = {
            "request_id": request_id,
            "approvers": [
                {"email": "testuser@example.com", "slack_user_id": slack_user["id"]},
                {"email": "other@example.com", "slack_user_id": "U_OTHER"},
            ],
        }

        with patch("src.lambdas.slack_events.decision_service") as mock_decision:
            mock_decision.get_request.return_value = mock_request

            with patch("src.services.notification_service.NotificationService") as mock_notif_class:
                mock_notif = Mock()
                mock_notif_class.return_value = mock_notif

                send_fallback_email_after_deauth(
                    request_id=request_id,
                    slack_user_id=slack_user["id"],
                    slack_user_name=slack_user["username"],
                    workspace_id=workspace_id,
                )

                # Verify correct email extracted
                assert mock_notif.send_email_notification.called
                call_args = mock_notif.send_email_notification.call_args[1]
                assert call_args["recipient_email"] == "testuser@example.com"
                assert "disconnected" in call_args["note"].lower()

    def test_cloudwatch_metric_published(self, workspace_id, request_id):
        """Test CloudWatch metric for deauth interactions."""
        from src.lambdas.slack_events import publish_deauth_interaction_metric

        with patch("boto3.client") as mock_boto:
            mock_cloudwatch = Mock()
            mock_boto.return_value = mock_cloudwatch

            publish_deauth_interaction_metric(workspace_id, request_id)

            # Verify metric published
            assert mock_cloudwatch.put_metric_data.called
            call_args = mock_cloudwatch.put_metric_data.call_args[1]

            assert call_args["Namespace"] == "Lassare/Slack"
            metric = call_args["MetricData"][0]
            assert metric["MetricName"] == "InteractionAfterDeauth"
            assert metric["Value"] == 1
            assert metric["Unit"] == "Count"

            dimensions = {d["Name"]: d["Value"] for d in metric["Dimensions"]}
            assert dimensions["WorkspaceId"] == workspace_id

    def test_multiple_deauth_interactions_tracked(self, workspace_id):
        """Test that multiple interactions after deauth are tracked separately."""
        from src.lambdas.slack_events import publish_deauth_interaction_metric

        request_ids = ["req_1", "req_2", "req_3"]

        with patch("boto3.client") as mock_boto:
            mock_cloudwatch = Mock()
            mock_boto.return_value = mock_cloudwatch

            for req_id in request_ids:
                publish_deauth_interaction_metric(workspace_id, req_id)

            # Verify 3 separate metrics published
            assert mock_cloudwatch.put_metric_data.call_count == 3


class TestEdgeCases:
    """Test edge cases in deauth interaction handling."""

    def test_fallback_email_no_email_found(self, workspace_id, request_id, slack_user):
        """Test graceful handling when user email not found."""
        from src.lambdas.slack_events import send_fallback_email_after_deauth

        mock_request = {
            "request_id": request_id,
            "approvers": [
                # No matching slack_user_id
                {"email": "other@example.com", "slack_user_id": "U_OTHER"}
            ],
        }

        with patch("src.lambdas.slack_events.decision_service") as mock_decision:
            mock_decision.get_request.return_value = mock_request

            with patch("src.services.notification_service.NotificationService") as mock_notif_class:
                mock_notif = Mock()
                mock_notif_class.return_value = mock_notif

                # Should not raise exception
                send_fallback_email_after_deauth(
                    request_id=request_id,
                    slack_user_id=slack_user["id"],
                    slack_user_name=slack_user["username"],
                    workspace_id=workspace_id,
                )

                # Verify email NOT sent (no matching user)
                assert not mock_notif.send_email_notification.called

    def test_metric_publish_failure_doesnt_break_flow(self, workspace_id, request_id):
        """Test that metric publish failure doesn't break interaction handling."""
        from src.lambdas.slack_events import publish_deauth_interaction_metric

        with patch("boto3.client") as mock_boto:
            mock_cloudwatch = Mock()
            mock_cloudwatch.put_metric_data.side_effect = Exception("CloudWatch unavailable")
            mock_boto.return_value = mock_cloudwatch

            # Should not raise exception
            publish_deauth_interaction_metric(workspace_id, request_id)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
