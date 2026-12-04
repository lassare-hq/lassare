"""
Slack OAuth Service — Self-Service Install Flow

Handles the Slack OAuth v2 flow for customer self-service app installation:
1. Generate HMAC-signed state for OAuth redirect
2. Verify state on callback
3. Exchange authorization code for bot token
4. Store bot token + signing secret in Secrets Manager
5. Create/update SlackWorkspaceAuth in DynamoDB
"""

import base64
import hashlib
import hmac
import json
import logging
import time

import boto3
import httpx
from botocore.exceptions import ClientError

from src.models.slack_auth import AuthStatus, SlackWorkspaceAuth
from src.repositories.slack_repo import SlackWorkspaceAuthRepository
from src.utils.config import get_settings

logger = logging.getLogger(__name__)

# State expiry: 10 minutes
STATE_EXPIRY_SECONDS = 600


class SlackOAuthService:
    """Service for Slack OAuth v2 self-service install flow."""

    def __init__(self):
        settings = get_settings()
        self.settings = settings
        self.secrets_client = boto3.client("secretsmanager", region_name=settings.aws_region)
        self.slack_repo = SlackWorkspaceAuthRepository()

    def _get_hmac_key(self) -> bytes:
        """Get HMAC signing key from Slack client secret in Secrets Manager."""
        secret_name = self.settings.slack_client_secret_name
        if not secret_name:
            raise ValueError("SLACK_CLIENT_SECRET_NAME not configured")
        response = self.secrets_client.get_secret_value(SecretId=secret_name)
        return response["SecretString"].encode()

    def _get_client_secret(self) -> str:
        """Get Slack client secret value from Secrets Manager."""
        secret_name = self.settings.slack_client_secret_name
        if not secret_name:
            raise ValueError("SLACK_CLIENT_SECRET_NAME not configured")
        response = self.secrets_client.get_secret_value(SecretId=secret_name)
        return response["SecretString"]

    def generate_state(self, company_id: str, portal_url: str) -> str:
        """
        Generate HMAC-signed base64 state for OAuth redirect.

        State payload: {"company_id": "...", "portal_url": "...", "ts": 1234567890}
        Signature: HMAC-SHA256 of payload using client secret as key.

        Returns:
            Base64-encoded JSON: {"payload": "...", "sig": "..."}
        """
        payload = json.dumps(
            {"company_id": company_id, "portal_url": portal_url, "ts": int(time.time())},
            separators=(",", ":"),
        )
        key = self._get_hmac_key()
        sig = hmac.new(key, payload.encode(), hashlib.sha256).hexdigest()
        state = base64.urlsafe_b64encode(
            json.dumps({"payload": payload, "sig": sig}, separators=(",", ":")).encode()
        ).decode()
        return state

    def verify_state(self, state: str) -> dict:
        """
        Verify HMAC-signed state and return decoded payload.

        Args:
            state: Base64-encoded state string from OAuth callback

        Returns:
            Decoded payload dict with company_id, portal_url, ts

        Raises:
            ValueError: If state is invalid, expired, or signature doesn't match
        """
        try:
            decoded = json.loads(base64.urlsafe_b64decode(state))
        except Exception as e:
            raise ValueError(f"Invalid state encoding: {e}") from e

        payload_str = decoded.get("payload")
        sig = decoded.get("sig")
        if not payload_str or not sig:
            raise ValueError("Malformed state: missing payload or sig")

        key = self._get_hmac_key()
        expected_sig = hmac.new(key, payload_str.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected_sig):
            raise ValueError("Invalid state signature")

        payload = json.loads(payload_str)
        ts = payload.get("ts", 0)
        if time.time() - ts > STATE_EXPIRY_SECONDS:
            raise ValueError("State expired")

        return payload

    def exchange_code(self, code: str, redirect_uri: str) -> dict:
        """
        Exchange authorization code for bot token via Slack oauth.v2.access.

        Args:
            code: Authorization code from Slack callback
            redirect_uri: The redirect URI used in the original authorize request

        Returns:
            Dict with team_id, team_name, bot_token, app_id, bot_user_id
        """
        client_id = self.settings.slack_client_id
        client_secret = self._get_client_secret()

        if not client_id:
            raise ValueError("SLACK_CLIENT_ID not configured")

        with httpx.Client(timeout=10.0) as client:
            resp = client.post(
                "https://slack.com/api/oauth.v2.access",
                data={
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "code": code,
                    "redirect_uri": redirect_uri,
                },
            )
            resp.raise_for_status()
            data = resp.json()

        if not data.get("ok"):
            error = data.get("error", "unknown_error")
            logger.error(f"Slack oauth.v2.access failed: {error}")
            raise ValueError(f"Slack OAuth error: {error}")

        return {
            "team_id": data["team"]["id"],
            "team_name": data["team"].get("name", ""),
            "bot_token": data["access_token"],
            "app_id": data.get("app_id", ""),
            "bot_user_id": data.get("bot_user_id", ""),
        }

    def store_bot_token(self, workspace_id: str, bot_token: str) -> str:
        """
        Create or update bot token in Secrets Manager.

        Secret path: {slack_bot_token_secret_prefix}/{workspace_id}
        Secret value: {"bot_token": "xoxb-..."}

        Returns:
            Secret ARN
        """
        secret_name = f"{self.settings.slack_bot_token_secret_prefix}/{workspace_id}"
        secret_value = json.dumps({"bot_token": bot_token})

        try:
            # Try to update existing secret
            response = self.secrets_client.put_secret_value(
                SecretId=secret_name,
                SecretString=secret_value,
            )
            arn = response["ARN"]
            logger.info(f"Updated bot token secret for {workspace_id}")
        except ClientError as e:
            if e.response["Error"]["Code"] == "ResourceNotFoundException":
                # Create new secret
                response = self.secrets_client.create_secret(
                    Name=secret_name,
                    SecretString=secret_value,
                    Description=f"Slack bot token for workspace {workspace_id}",
                )
                arn = response["ARN"]
                logger.info(f"Created bot token secret for {workspace_id}")
            else:
                raise

        return arn

    def store_signing_secret_copy(self, workspace_id: str) -> str:
        """
        Copy the app-level signing secret to a per-workspace secret path.

        This keeps the per-workspace pattern consistent for the notification worker.
        Secret path: {slack_signing_secret_prefix}/{workspace_id}

        Returns:
            Secret ARN
        """
        # Read the app-level signing secret
        signing_secret_name = self.settings.slack_signing_secret_name
        if not signing_secret_name:
            raise ValueError("SLACK_SIGNING_SECRET_NAME not configured")

        response = self.secrets_client.get_secret_value(SecretId=signing_secret_name)
        signing_secret_value = response["SecretString"]

        # Store per-workspace copy
        secret_name = f"{self.settings.slack_signing_secret_prefix}/{workspace_id}"
        secret_value = json.dumps({"signing_secret": signing_secret_value})

        try:
            response = self.secrets_client.put_secret_value(
                SecretId=secret_name,
                SecretString=secret_value,
            )
            arn = response["ARN"]
        except ClientError as e:
            if e.response["Error"]["Code"] == "ResourceNotFoundException":
                response = self.secrets_client.create_secret(
                    Name=secret_name,
                    SecretString=secret_value,
                    Description=f"Slack signing secret for workspace {workspace_id}",
                )
                arn = response["ARN"]
            else:
                raise

        logger.info(f"Stored signing secret for {workspace_id}")
        return arn

    def create_or_update_workspace_auth(
        self,
        workspace_id: str,
        company_id: str,
        app_id: str,
        team_name: str,
        bot_token_arn: str,
        signing_secret_arn: str,
    ) -> SlackWorkspaceAuth:
        """
        Create or update SlackWorkspaceAuth record in DynamoDB.

        If the workspace already exists (reinstall), reauthorize it.
        """
        from datetime import datetime

        try:
            existing = self.slack_repo.get(workspace_id)
        except (KeyError, Exception) as e:
            # Stale record with missing fields — treat as new
            logger.warning(f"Could not parse existing workspace auth for {workspace_id}: {e}")
            existing = None

        if existing:
            # Reauthorize: update fields
            existing.company_id = company_id
            existing.app_id = app_id
            existing.team_name = team_name
            existing.bot_token_arn = bot_token_arn
            existing.signing_secret_arn = signing_secret_arn
            existing.mark_reauthorized()
            self.slack_repo.create(existing)  # put_item overwrites
            logger.info(f"Reauthorized workspace {workspace_id} for company {company_id}")
            return existing

        workspace_auth = SlackWorkspaceAuth(
            workspace_id=workspace_id,
            company_id=company_id,
            auth_status=AuthStatus.ACTIVE,
            app_id=app_id,
            team_name=team_name,
            bot_token_arn=bot_token_arn,
            signing_secret_arn=signing_secret_arn,
            created_at=datetime.utcnow(),
        )
        self.slack_repo.create(workspace_auth)
        logger.info(f"Created workspace auth for {workspace_id} / company {company_id}")
        return workspace_auth
