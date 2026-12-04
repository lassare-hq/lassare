"""
Unit Tests for Daily Maintenance Lambda

Tests for portal/backend/src/lambdas/daily_maintenance.py

Tasks covered:
1. expire_team_invitations - expire pending invitations past their expiry date
2. expire_approver_verifications - expire pending approver verifications
"""

import os
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, patch

import pytest

# Set env vars before importing Lambda
os.environ["PORTAL_TABLE_NAME"] = "test-portal-table"
os.environ["LOG_LEVEL"] = "DEBUG"

# Add portal directory to sys.path for imports
import sys
from pathlib import Path

portal_root = Path(__file__).parent.parent.parent.parent
sys.path.insert(0, str(portal_root))

from portal.backend.src.lambdas.daily_maintenance import (
    expire_approver_verifications,
    expire_team_invitations,
    handler,
)


class TestExpireTeamInvitations:
    """Tests for expire_team_invitations function"""

    @patch("portal.backend.src.lambdas.daily_maintenance.table")
    def test_expires_pending_invitations(self, mock_table):
        """Test that pending invitations past expiry are updated to expired"""
        now_iso = datetime.now(UTC).isoformat()

        # Mock scan response with expired invitation
        mock_table.scan.return_value = {
            "Items": [
                {
                    "PK": "COMPANY#comp_123",
                    "SK": "INVITATION#inv_456",
                    "email": "test@example.com",
                    "company_id": "comp_123",
                    "expires_at": (datetime.now(UTC) - timedelta(days=1)).isoformat(),
                }
            ]
        }
        mock_table.update_item.return_value = {}

        result = expire_team_invitations(now_iso)

        assert result["success"] is True
        assert result["scanned"] == 1
        assert result["updated"] == 1
        assert mock_table.update_item.call_count == 1

    @patch("portal.backend.src.lambdas.daily_maintenance.table")
    def test_no_expired_invitations(self, mock_table):
        """Test when there are no expired invitations"""
        now_iso = datetime.now(UTC).isoformat()

        mock_table.scan.return_value = {"Items": []}

        result = expire_team_invitations(now_iso)

        assert result["success"] is True
        assert result["scanned"] == 0
        assert result["updated"] == 0
        assert mock_table.update_item.call_count == 0


class TestExpireApproverVerifications:
    """Tests for expire_approver_verifications function"""

    @patch("portal.backend.src.lambdas.daily_maintenance.table")
    def test_expires_pending_verifications(self, mock_table):
        """Test that pending verifications past expiry are updated to expired"""
        now_iso = datetime.now(UTC).isoformat()

        mock_table.scan.return_value = {
            "Items": [
                {
                    "PK": "COMPANY#comp_123",
                    "SK": "APPROVER#apr_456",
                    "approver_id": "apr_456",
                    "display_name": "John Doe",
                    "company_id": "comp_123",
                    "verification_expires_at": (datetime.now(UTC) - timedelta(days=1)).isoformat(),
                }
            ]
        }
        mock_table.update_item.return_value = {}

        result = expire_approver_verifications(now_iso)

        assert result["success"] is True
        assert result["scanned"] == 1
        assert result["updated"] == 1


class TestHandler:
    """Tests for the main handler function"""

    @patch("portal.backend.src.lambdas.daily_maintenance.process_ask_message_deletions")
    @patch("portal.backend.src.lambdas.daily_maintenance.process_pending_closures")
    @patch("portal.backend.src.lambdas.daily_maintenance.expire_approver_verifications")
    @patch("portal.backend.src.lambdas.daily_maintenance.expire_team_invitations")
    def test_handler_runs_all_tasks(self, mock_invitations, mock_approvers, mock_closures, mock_deletions):
        """Test that handler runs all maintenance tasks"""
        mock_invitations.return_value = {"task": "expire_team_invitations", "success": True, "updated": 0}
        mock_approvers.return_value = {"task": "expire_approver_verifications", "success": True, "updated": 0}
        mock_closures.return_value = {"task": "process_pending_closures", "success": True, "deleted": 0}
        mock_deletions.return_value = {"task": "process_ask_message_deletions", "success": True, "deleted": 0}

        event = {"detail-type": "Scheduled Event", "source": "aws.events"}
        result = handler(event, None)

        assert result["statusCode"] == 200
        assert len(result["body"]["tasks"]) == 4
        assert result["body"]["overall_success"] is True

        # Verify all tasks were called
        mock_invitations.assert_called_once()
        mock_approvers.assert_called_once()
        mock_closures.assert_called_once()
        mock_deletions.assert_called_once()

    @patch("portal.backend.src.lambdas.daily_maintenance.process_ask_message_deletions")
    @patch("portal.backend.src.lambdas.daily_maintenance.process_pending_closures")
    @patch("portal.backend.src.lambdas.daily_maintenance.expire_approver_verifications")
    @patch("portal.backend.src.lambdas.daily_maintenance.expire_team_invitations")
    def test_handler_continues_on_task_failure(self, mock_invitations, mock_approvers, mock_closures, mock_deletions):
        """Test that handler continues running other tasks if one fails"""
        mock_invitations.return_value = {"task": "expire_team_invitations", "success": False, "error": "test error"}
        mock_approvers.return_value = {"task": "expire_approver_verifications", "success": True, "updated": 0}
        mock_closures.return_value = {"task": "process_pending_closures", "success": True, "deleted": 0}
        mock_deletions.return_value = {"task": "process_ask_message_deletions", "success": True, "deleted": 0}

        event = {"detail-type": "Scheduled Event", "source": "aws.events"}
        result = handler(event, None)

        # Should still return but with overall_success = False
        assert result["statusCode"] == 500
        assert result["body"]["overall_success"] is False
        assert len(result["body"]["tasks"]) == 4

        # All tasks should still be called
        mock_invitations.assert_called_once()
        mock_approvers.assert_called_once()
        mock_closures.assert_called_once()
        mock_deletions.assert_called_once()
