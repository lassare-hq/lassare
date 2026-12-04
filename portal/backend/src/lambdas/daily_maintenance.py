"""
Daily Maintenance Lambda

Consolidated maintenance job that runs hourly to support timezone-aware operations.

Tasks:
1. Expire team invitations - update status from 'pending' to 'expired'
2. Expire approver verifications - update status from 'pending_verify' to 'expired'
3. Process pending account closures
4. Process pending ask message deletions (Slack DM cleanup)

Account Closure Processing:
- Finds companies with pending_closure status
- Checks if closure_effective_at has passed
- Executes deletion cascade (users, projects, etc.)
- Marks company as deleted

Architecture:
- EventBridge scheduled rule triggers Lambda hourly
- Each task runs independently and logs results
- Failures in one task don't block other tasks
- DynamoDB TTL handles eventual deletion of expired records
"""

import logging
import os
from datetime import UTC, datetime, timedelta
from typing import Any

import boto3
from boto3.dynamodb.conditions import Attr

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

# DynamoDB client
dynamodb = boto3.resource("dynamodb")
table_name = (
    os.environ.get("PORTAL_TABLE_NAME")
    or os.environ.get("TABLE_NAME")
    or os.environ.get("DYNAMODB_TABLE_NAME", "lassare-portal-dev")
)
table = dynamodb.Table(table_name)


def expire_team_invitations(now_iso: str) -> dict[str, Any]:
    """
    Update expired team invitations from 'pending' to 'expired'.

    Invitations expire 7 days after creation (expires_at field).
    DynamoDB TTL will eventually delete them (expires_at + 30 days).

    Args:
        now_iso: Current timestamp in ISO format

    Returns:
        Dict with task results
    """
    logger.info("Starting: expire_team_invitations")

    updated_count = 0
    scanned_count = 0
    errors = []

    try:
        # Scan for pending invitations that have expired
        response = table.scan(
            FilterExpression=(
                Attr("entity_type").eq("team_invitation")
                & Attr("status").eq("pending")
                & Attr("expires_at").lt(now_iso)
            ),
            ProjectionExpression="PK, SK, email, expires_at, company_id",
        )

        items = response.get("Items", [])
        scanned_count = len(items)

        logger.info(f"Found {scanned_count} expired invitations to update")

        # Update each expired invitation
        for item in items:
            try:
                pk = item["PK"]
                sk = item["SK"]
                email = item.get("email", "unknown")
                company_id = item.get("company_id", "unknown")

                # Update status to expired
                table.update_item(
                    Key={"PK": pk, "SK": sk},
                    UpdateExpression="SET #status = :expired, updated_at = :now",
                    ExpressionAttributeNames={"#status": "status"},
                    ExpressionAttributeValues={
                        ":expired": "expired",
                        ":now": now_iso,
                    },
                    ConditionExpression="attribute_exists(PK)",
                )

                updated_count += 1
                logger.info(f"Expired invitation for {email} in company {company_id}")

            except Exception as e:
                error_msg = f"Failed to expire invitation {item.get('SK')}: {e}"
                logger.error(error_msg)
                errors.append(error_msg)

        # Handle pagination
        while "LastEvaluatedKey" in response:
            response = table.scan(
                FilterExpression=(
                    Attr("entity_type").eq("team_invitation")
                    & Attr("status").eq("pending")
                    & Attr("expires_at").lt(now_iso)
                ),
                ProjectionExpression="PK, SK, email, expires_at, company_id",
                ExclusiveStartKey=response["LastEvaluatedKey"],
            )

            for item in response.get("Items", []):
                scanned_count += 1
                try:
                    pk = item["PK"]
                    sk = item["SK"]

                    table.update_item(
                        Key={"PK": pk, "SK": sk},
                        UpdateExpression="SET #status = :expired, updated_at = :now",
                        ExpressionAttributeNames={"#status": "status"},
                        ExpressionAttributeValues={
                            ":expired": "expired",
                            ":now": now_iso,
                        },
                        ConditionExpression="attribute_exists(PK)",
                    )
                    updated_count += 1

                except Exception as e:
                    errors.append(f"Failed to expire invitation: {e}")

        return {
            "task": "expire_team_invitations",
            "success": len(errors) == 0,
            "scanned": scanned_count,
            "updated": updated_count,
            "errors": len(errors),
        }

    except Exception as e:
        logger.error(f"expire_team_invitations failed: {e}", exc_info=True)
        return {
            "task": "expire_team_invitations",
            "success": False,
            "error": str(e),
            "scanned": scanned_count,
            "updated": updated_count,
        }


def expire_approver_verifications(now_iso: str) -> dict[str, Any]:
    """
    Update expired approver verifications from 'pending_verify' to 'expired'.

    Verification expires 7 days after being sent (verification_expires_at field).

    Args:
        now_iso: Current timestamp in ISO format

    Returns:
        Dict with task results
    """
    logger.info("Starting: expire_approver_verifications")

    updated_count = 0
    scanned_count = 0
    errors = []

    try:
        # Scan for pending_verify approvers with expired verification
        response = table.scan(
            FilterExpression=(
                Attr("entity_type").eq("approver")
                & Attr("status").eq("pending_verify")
                & Attr("verification_expires_at").lt(now_iso)
            ),
            ProjectionExpression="PK, SK, approver_id, display_name, company_id, verification_expires_at",
        )

        items = response.get("Items", [])
        scanned_count = len(items)

        logger.info(f"Found {scanned_count} expired approver verifications to update")

        # Update each expired approver
        for item in items:
            try:
                pk = item["PK"]
                sk = item["SK"]
                approver_id = item.get("approver_id", "unknown")
                display_name = item.get("display_name", "unknown")
                company_id = item.get("company_id", "unknown")

                # Update status to expired
                table.update_item(
                    Key={"PK": pk, "SK": sk},
                    UpdateExpression="SET #status = :expired, updated_at = :now",
                    ExpressionAttributeNames={"#status": "status"},
                    ExpressionAttributeValues={
                        ":expired": "expired",
                        ":now": now_iso,
                    },
                    ConditionExpression="attribute_exists(PK)",
                )

                updated_count += 1
                logger.info(f"Expired verification for approver {display_name} ({approver_id}) in company {company_id}")

            except Exception as e:
                error_msg = f"Failed to expire approver {item.get('approver_id')}: {e}"
                logger.error(error_msg)
                errors.append(error_msg)

        # Handle pagination
        while "LastEvaluatedKey" in response:
            response = table.scan(
                FilterExpression=(
                    Attr("entity_type").eq("approver")
                    & Attr("status").eq("pending_verify")
                    & Attr("verification_expires_at").lt(now_iso)
                ),
                ProjectionExpression="PK, SK, approver_id, display_name, company_id",
                ExclusiveStartKey=response["LastEvaluatedKey"],
            )

            for item in response.get("Items", []):
                scanned_count += 1
                try:
                    pk = item["PK"]
                    sk = item["SK"]

                    table.update_item(
                        Key={"PK": pk, "SK": sk},
                        UpdateExpression="SET #status = :expired, updated_at = :now",
                        ExpressionAttributeNames={"#status": "status"},
                        ExpressionAttributeValues={
                            ":expired": "expired",
                            ":now": now_iso,
                        },
                        ConditionExpression="attribute_exists(PK)",
                    )
                    updated_count += 1

                except Exception as e:
                    errors.append(f"Failed to expire approver: {e}")

        return {
            "task": "expire_approver_verifications",
            "success": len(errors) == 0,
            "scanned": scanned_count,
            "updated": updated_count,
            "errors": len(errors),
        }

    except Exception as e:
        logger.error(f"expire_approver_verifications failed: {e}", exc_info=True)
        return {
            "task": "expire_approver_verifications",
            "success": False,
            "error": str(e),
            "scanned": scanned_count,
            "updated": updated_count,
        }


def process_pending_closures(now_iso: str) -> dict[str, Any]:
    """
    Process pending account closures.

    Finds companies with:
    - status = 'pending_closure'
    - closure_effective_at <= now (grace period expired)

    Executes deletion cascade for each company.

    Args:
        now_iso: Current timestamp in ISO format

    Returns:
        Dict with task results
    """
    logger.info("Starting: process_pending_closures")

    deleted_count = 0
    scanned_count = 0
    errors = []

    try:
        # Scan for companies pending closure with expired grace period
        response = table.scan(
            FilterExpression=(
                Attr("entity_type").eq("company")
                & Attr("status").eq("pending_closure")
                & Attr("closureEffectiveAt").lte(now_iso)
            ),
            ProjectionExpression="PK, SK, company_id, company_name, closureEffectiveAt",
        )

        items = response.get("Items", [])
        scanned_count = len(items)

        logger.info(f"Found {scanned_count} companies with expired closure grace period")

        for item in items:
            company_id = item.get("company_id", "unknown")
            company_name = item.get("company_name", "unknown")

            try:
                logger.info(f"Processing deletion for company {company_name} ({company_id})")

                # Execute deletion cascade using ClosureService
                from portal.backend.src.services.closure_service import closure_service

                closure_service._execute_deletion_cascade(company_id=company_id)
                deleted_count += 1
                logger.info(f"Successfully deleted company {company_name} ({company_id})")

            except Exception as e:
                error_msg = f"Failed to delete company {company_id}: {e}"
                logger.error(error_msg, exc_info=True)
                errors.append(error_msg)

        # Handle pagination
        while "LastEvaluatedKey" in response:
            response = table.scan(
                FilterExpression=(
                    Attr("entity_type").eq("company")
                    & Attr("status").eq("pending_closure")
                    & Attr("closureEffectiveAt").lte(now_iso)
                ),
                ProjectionExpression="PK, SK, company_id, company_name, closureEffectiveAt",
                ExclusiveStartKey=response["LastEvaluatedKey"],
            )

            for item in response.get("Items", []):
                scanned_count += 1
                company_id = item.get("company_id", "unknown")

                try:
                    from portal.backend.src.services.closure_service import closure_service

                    closure_service._execute_deletion_cascade(company_id=company_id)
                    deleted_count += 1

                except Exception as e:
                    errors.append(f"Failed to delete company {company_id}: {e}")

        return {
            "task": "process_pending_closures",
            "success": len(errors) == 0,
            "scanned": scanned_count,
            "deleted": deleted_count,
            "errors": len(errors),
        }

    except Exception as e:
        logger.error(f"process_pending_closures failed: {e}", exc_info=True)
        return {
            "task": "process_pending_closures",
            "success": False,
            "error": str(e),
            "scanned": scanned_count,
            "deleted": deleted_count,
        }


def process_ask_message_deletions(now_iso: str) -> dict[str, Any]:
    """
    Process Slack message deletions for ask tool.

    Scans Gateway table for DecisionRequests where:
    - askCleanupAfter <= now (cleanup time has passed)
    - askSlackChannel and askSlackTs exist (has a Slack message)

    The askCleanupAfter is set at request creation based on user preference:
    - never: no askCleanupAfter (skipped)
    - immediate/hourly: created_at + 1h
    - daily: created_at + 24h

    After deletion, clears askCleanupAfter to prevent retries.

    Also processes legacy pending_deletion records for backwards compatibility.

    Args:
        now_iso: Current timestamp in ISO format

    Returns:
        Dict with task results
    """
    logger.info("Starting: process_ask_message_deletions")

    deleted_count = 0
    scanned_count = 0
    errors = []

    # Get Gateway table for DecisionRequest records
    gateway_table_name = os.environ.get("GATEWAY_TABLE_NAME", "lassare-main-dev")
    gateway_table = dynamodb.Table(gateway_table_name)

    try:
        # Scan Gateway table for ask requests ready for cleanup
        # Filter: askCleanupAfter <= now AND askSlackChannel exists
        response = gateway_table.scan(
            FilterExpression=(
                Attr("askCleanupAfter").lte(now_iso)
                & Attr("askSlackChannel").exists()
                & Attr("askSlackTs").exists()
            ),
            ProjectionExpression="PK, SK, request_id, company_id, askSlackChannel, askSlackTs, askCleanupAfter",
        )

        items = response.get("Items", [])
        scanned_count = len(items)

        logger.info(f"Found {scanned_count} ask messages ready for cleanup")

        for item in items:
            request_id = item.get("request_id", "unknown")
            company_id = item.get("company_id")
            channel_id = item.get("askSlackChannel")
            message_ts = item.get("askSlackTs")
            pk = item["PK"]
            sk = item["SK"]

            try:
                if company_id and channel_id and message_ts:
                    # Delete the Slack message
                    result = _delete_slack_message(company_id, channel_id, message_ts)

                    if result.get("ok"):
                        logger.info(f"Deleted Slack message for request {request_id}")
                        deleted_count += 1
                    else:
                        error = result.get("error", "unknown")
                        if error != "message_not_found":
                            logger.warning(f"Failed to delete Slack message for {request_id}: {error}")

                # Clear cleanup attributes and set TTL for record expiry
                ttl_value = int((datetime.now(UTC) + timedelta(days=7)).timestamp())
                gateway_table.update_item(
                    Key={"PK": pk, "SK": sk},
                    UpdateExpression="REMOVE askCleanupAfter, askSlackChannel, askSlackTs SET #ttl = :ttl_value",
                    ExpressionAttributeNames={"#ttl": "ttl"},
                    ExpressionAttributeValues={":ttl_value": ttl_value},
                )

            except Exception as e:
                error_msg = f"Failed to process deletion for {request_id}: {e}"
                logger.error(error_msg)
                errors.append(error_msg)

        # Handle pagination
        while "LastEvaluatedKey" in response:
            response = gateway_table.scan(
                FilterExpression=(
                    Attr("askCleanupAfter").lte(now_iso)
                    & Attr("askSlackChannel").exists()
                    & Attr("askSlackTs").exists()
                ),
                ProjectionExpression="PK, SK, request_id, company_id, askSlackChannel, askSlackTs, askCleanupAfter",
                ExclusiveStartKey=response["LastEvaluatedKey"],
            )

            for item in response.get("Items", []):
                scanned_count += 1
                request_id = item.get("request_id", "unknown")
                company_id = item.get("company_id")
                channel_id = item.get("askSlackChannel")
                message_ts = item.get("askSlackTs")
                pk = item["PK"]
                sk = item["SK"]

                try:
                    if company_id and channel_id and message_ts:
                        result = _delete_slack_message(company_id, channel_id, message_ts)
                        if result.get("ok"):
                            deleted_count += 1

                    # Clear cleanup attributes and set TTL for record expiry
                    ttl_value = int((datetime.now(UTC) + timedelta(days=7)).timestamp())
                    gateway_table.update_item(
                        Key={"PK": pk, "SK": sk},
                        UpdateExpression="REMOVE askCleanupAfter, askSlackChannel, askSlackTs SET #ttl = :ttl_value",
                        ExpressionAttributeNames={"#ttl": "ttl"},
                        ExpressionAttributeValues={":ttl_value": ttl_value},
                    )

                except Exception as e:
                    errors.append(f"Failed to process deletion for {request_id}: {e}")

        # Also clean up expired/resolved approve tool messages (no askCleanupAfter set on these)
        # Approve messages are normally deleted on button click, but if the agent disconnects
        # or times out without the user clicking, they stay in Slack forever.
        # Safety net: scan for approve messages on resolved requests (status != pending).
        try:
            approve_response = gateway_table.scan(
                FilterExpression=(
                    Attr("approveSlackChannel").exists()
                    & Attr("approveSlackTs").exists()
                    & Attr("status").ne("pending")
                ),
                ProjectionExpression="PK, SK, request_id, company_id, approveSlackChannel, approveSlackTs, #s",
                ExpressionAttributeNames={"#s": "status"},
            )

            approve_items = approve_response.get("Items", [])
            if approve_items:
                logger.info(f"Found {len(approve_items)} resolved approve messages to clean up")

            for item in approve_items:
                scanned_count += 1
                request_id = item.get("request_id", "unknown")
                company_id = item.get("company_id")
                channel_id = item.get("approveSlackChannel")
                message_ts = item.get("approveSlackTs")
                pk = item["PK"]
                sk = item["SK"]

                try:
                    if company_id and channel_id and message_ts:
                        result = _delete_slack_message(company_id, channel_id, message_ts)
                        if result.get("ok"):
                            logger.info(f"Deleted approve Slack message for {request_id}")
                            deleted_count += 1
                        else:
                            error = result.get("error", "unknown")
                            if error != "message_not_found":
                                logger.warning(f"Failed to delete approve message for {request_id}: {error}")

                    # Clear approve Slack attributes to prevent retries
                    gateway_table.update_item(
                        Key={"PK": pk, "SK": sk},
                        UpdateExpression="REMOVE approveSlackChannel, approveSlackTs, approveSlackUserId",
                    )

                except Exception as e:
                    error_msg = f"Failed to process approve deletion for {request_id}: {e}"
                    logger.error(error_msg)
                    errors.append(error_msg)
        except Exception as e:
            logger.warning(f"Failed to scan for approve messages: {e}")

        # Also process legacy pending_deletion records (backwards compatibility)
        # These can be removed once all old records are processed
        legacy_response = table.scan(
            FilterExpression=Attr("entity_type").eq("pending_deletion"),
            ProjectionExpression="PK, SK, request_id, company_id, channel_id, message_ts",
        )

        legacy_items = legacy_response.get("Items", [])
        if legacy_items:
            logger.info(f"Processing {len(legacy_items)} legacy pending_deletion records")

        for item in legacy_items:
            scanned_count += 1
            request_id = item.get("request_id", "unknown")
            company_id = item.get("company_id")
            channel_id = item.get("channel_id")
            message_ts = item.get("message_ts")
            pk = item["PK"]
            sk = item["SK"]

            try:
                if company_id and channel_id and message_ts:
                    result = _delete_slack_message(company_id, channel_id, message_ts)
                    if result.get("ok"):
                        deleted_count += 1

                # Remove the legacy record
                table.delete_item(Key={"PK": pk, "SK": sk})

            except Exception as e:
                errors.append(f"Failed to process legacy deletion for {request_id}: {e}")
                try:
                    table.delete_item(Key={"PK": pk, "SK": sk})
                except Exception:
                    pass

        logger.info(f"Ask message deletions complete: {deleted_count}/{scanned_count} processed")

        return {
            "task": "process_ask_message_deletions",
            "success": len(errors) == 0,
            "scanned": scanned_count,
            "deleted": deleted_count,
            "errors": len(errors),
        }

    except Exception as e:
        logger.error(f"process_ask_message_deletions failed: {e}", exc_info=True)
        return {
            "task": "process_ask_message_deletions",
            "success": False,
            "error": str(e),
            "scanned": scanned_count,
            "deleted": deleted_count,
        }


def _delete_slack_message(company_id: str, channel_id: str, message_ts: str) -> dict:
    """Delete a Slack message using the company's bot token.

    Args:
        company_id: Company ID to look up workspace bot token
        channel_id: Slack channel ID
        message_ts: Slack message timestamp

    Returns:
        dict with ok=True on success; ok=False, error on failure
    """
    import json

    from slack_sdk import WebClient
    from slack_sdk.errors import SlackApiError

    try:
        # Query Gateway table for Slack workspace auth by company_id
        # Slack workspace auth is stored in Gateway table with GSI1
        gateway_table_name = os.environ.get("GATEWAY_TABLE_NAME", "lassare-gateway-dev")
        gateway_table = dynamodb.Table(gateway_table_name)

        # Query GSI1 for company's Slack workspace
        response = gateway_table.query(
            IndexName="GSI1",
            KeyConditionExpression="GSI1PK = :pk AND begins_with(GSI1SK, :sk_prefix)",
            FilterExpression=Attr("auth_status").eq("active"),
            ExpressionAttributeValues={
                ":pk": f"COMPANY#{company_id}",
                ":sk_prefix": "SLACK_AUTH#",
            },
            Limit=1,
        )

        items = response.get("Items", [])
        if not items:
            return {"ok": False, "error": "workspace_not_found"}

        workspace_auth = items[0]
        bot_token_arn = workspace_auth.get("bot_token_arn")
        if not bot_token_arn:
            return {"ok": False, "error": "bot_token_arn_not_found"}

        # Get bot token from Secrets Manager
        secrets_client = boto3.client("secretsmanager")
        secret_response = secrets_client.get_secret_value(SecretId=bot_token_arn)
        secret_data = json.loads(secret_response["SecretString"])
        bot_token = secret_data.get("bot_token")

        if not bot_token:
            return {"ok": False, "error": "bot_token_not_found"}

        # Delete the message
        client = WebClient(token=bot_token)
        client.chat_delete(channel=channel_id, ts=message_ts)

        return {"ok": True}

    except SlackApiError as e:
        error_code = e.response.get("error", "unknown")
        # message_not_found is OK - message was already deleted
        if error_code == "message_not_found":
            return {"ok": True}
        return {"ok": False, "error": error_code}

    except Exception as e:
        return {"ok": False, "error": str(e)}


def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """
    Lambda handler for maintenance tasks.

    Triggered by EventBridge hourly to support timezone-aware operations.
    Runs all maintenance tasks and aggregates results.

    Args:
        event: EventBridge event (cron trigger)
        context: Lambda context

    Returns:
        Response with all task results
    """
    logger.info("Starting hourly maintenance job")

    now = datetime.now(UTC)
    now_iso = now.isoformat()

    results = {
        "timestamp": now_iso,
        "tasks": [],
        "overall_success": True,
    }

    # Task 1: Expire team invitations
    try:
        task_result = expire_team_invitations(now_iso)
        results["tasks"].append(task_result)
        if not task_result.get("success", False):
            results["overall_success"] = False
    except Exception as e:
        logger.error(f"Task expire_team_invitations crashed: {e}", exc_info=True)
        results["tasks"].append({
            "task": "expire_team_invitations",
            "success": False,
            "error": str(e),
        })
        results["overall_success"] = False

    # Task 2: Expire approver verifications
    try:
        task_result = expire_approver_verifications(now_iso)
        results["tasks"].append(task_result)
        if not task_result.get("success", False):
            results["overall_success"] = False
    except Exception as e:
        logger.error(f"Task expire_approver_verifications crashed: {e}", exc_info=True)
        results["tasks"].append({
            "task": "expire_approver_verifications",
            "success": False,
            "error": str(e),
        })
        results["overall_success"] = False

    # Task 3: Process pending account closures
    try:
        task_result = process_pending_closures(now_iso)
        results["tasks"].append(task_result)
        if not task_result.get("success", False):
            results["overall_success"] = False
    except Exception as e:
        logger.error(f"Task process_pending_closures crashed: {e}", exc_info=True)
        results["tasks"].append({
            "task": "process_pending_closures",
            "success": False,
            "error": str(e),
        })
        results["overall_success"] = False

    # Task 4: Process pending ask message deletions
    try:
        task_result = process_ask_message_deletions(now_iso)
        results["tasks"].append(task_result)
        if not task_result.get("success", False):
            results["overall_success"] = False
    except Exception as e:
        logger.error(f"Task process_ask_message_deletions crashed: {e}", exc_info=True)
        results["tasks"].append({
            "task": "process_ask_message_deletions",
            "success": False,
            "error": str(e),
        })
        results["overall_success"] = False

    logger.info(f"Hourly maintenance completed: {results}")

    return {
        "statusCode": 200 if results["overall_success"] else 500,
        "body": results,
    }


# Local testing helper
if __name__ == "__main__":
    test_event = {
        "detail-type": "Scheduled Event",
        "source": "aws.events",
        "time": datetime.now(UTC).isoformat(),
    }

    class MockContext:
        function_name = "daily-maintenance"
        function_version = "$LATEST"
        invoked_function_arn = "arn:aws:lambda:us-east-1:123456789012:function:daily-maintenance"
        memory_limit_in_mb = "256"
        aws_request_id = "test-request-id"
        log_group_name = "/aws/lambda/daily-maintenance"
        log_stream_name = "test-stream"

        @staticmethod
        def get_remaining_time_in_millis():
            return 300000  # 5 minutes

    result = handler(test_event, MockContext())
    print(f"Daily maintenance result: {result}")
