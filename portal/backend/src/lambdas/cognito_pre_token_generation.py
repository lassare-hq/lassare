"""
Cognito Pre-Token Generation Lambda Trigger

Lambda function that runs BEFORE Cognito generates JWT tokens.

Workflow:
1. User signs in (or refreshes token)
2. Cognito validates credentials
3. This Lambda is triggered BEFORE JWT is generated
4. Lambda queries DynamoDB for latest user data (role, environment_access)
5. Lambda adds custom claims to JWT token
6. Returns modified event to Cognito
7. Cognito generates JWT with custom claims

Custom Claims Added:
- company_id: Company ID
- user_id: User ID (internal)
- role: admin | developer
- environment_access: List of environments (e.g., ["dev", "staging"] or ["all"])

Integration: Configured as PreTokenGeneration trigger in Cognito User Pool (Terraform)
"""

import json
import logging
import os
from typing import Any

import boto3
from botocore.exceptions import ClientError

# Initialize logger
logger = logging.getLogger()
logger.setLevel(os.getenv("LOG_LEVEL", "INFO"))

# Initialize DynamoDB
dynamodb = boto3.resource("dynamodb")
# Terraform sets PORTAL_TABLE_NAME (portal/infrastructure/lambda.tf)
table_name = os.getenv("PORTAL_TABLE_NAME") or os.getenv("DYNAMODB_TABLE_NAME")
table = dynamodb.Table(table_name)


def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """
    Cognito Pre-Token Generation trigger handler.

    Event Structure:
    {
        "userName": "cognito-user-sub",
        "request": {
            "userAttributes": {
                "sub": "cognito-user-sub",
                "email": "user@example.com",
                "custom:company_id": "comp_xxx",
                "custom:user_id": "user_xxx"
            },
            "groupConfiguration": {...}
        },
        "response": {
            "claimsOverrideDetails": {
                "claimsToAddOrOverride": {},
                "claimsToSuppress": []
            }
        }
    }

    Returns:
        Modified event with custom claims
    """
    try:
        logger.info("Pre-token generation trigger invoked")

        # Extract user attributes
        user_attributes = event["request"]["userAttributes"]
        email = user_attributes.get("email")

        # Validate required fields
        if not email:
            logger.error("Missing email attribute")
            # Return unmodified event - use default claims
            return event

        # Query DynamoDB for user data by email (NOT by custom attributes)
        # The pre-signup Lambda created the DynamoDB record with email
        user_data = get_user_data_by_email(email)

        if not user_data:
            logger.error(f"User not found in DynamoDB: {email}")
            # Return unmodified event - use default claims
            return event

        # Extract company_id and user_id from DynamoDB (handle both snake_case and camelCase)
        company_id = user_data.get("company_id") or user_data.get("companyId")
        user_id = user_data.get("user_id") or user_data.get("userId")

        if not company_id or not user_id:
            logger.error(f"Missing company_id or user_id in DynamoDB record for {email}")
            return event

        # Check if user is active (default to True if not set)
        if not user_data.get("active", True):
            logger.warning(f"User is inactive: {user_id}")
            # TODO: Consider throwing error to prevent signin
            # For now, just log and continue with default claims
            return event

        # Extract user role and environment access (handle both formats)
        role = user_data.get("role", "developer")
        environment_access = user_data.get("environment_access") or user_data.get("environmentAccess", [])

        # Handle DynamoDB LIST format: [{"S": "staging"}] -> ["staging"]
        if environment_access and isinstance(environment_access, list):
            if environment_access and isinstance(environment_access[0], dict):
                environment_access = [item.get("S", item) for item in environment_access]

        # Convert environment_access list to comma-separated string for JWT
        # JWT claims are strings, so we need to serialize the list
        environment_access_str = ",".join(environment_access) if environment_access else ""

        # Set custom claims in response
        if "response" not in event or event["response"] is None:
            event["response"] = {}

        if "claimsOverrideDetails" not in event["response"] or event["response"]["claimsOverrideDetails"] is None:
            event["response"]["claimsOverrideDetails"] = {}

        # Add custom claims to JWT token
        event["response"]["claimsOverrideDetails"]["claimsToAddOrOverride"] = {
            "company_id": company_id,
            "user_id": user_id,
            "role": role,
            "environment_access": environment_access_str,  # Comma-separated string
        }

        # Optional: Suppress default Cognito claims if needed
        # event['response']['claimsOverrideDetails']['claimsToSuppress'] = []

        logger.info(
            "Pre-token generation completed successfully",
            extra={
                "company_id": company_id,
                "user_id": user_id,
                "role": role,
                "environment_access": environment_access_str,
                "claims_to_add": event["response"]["claimsOverrideDetails"]["claimsToAddOrOverride"],
            },
        )

        logger.info(f"Returning event response: {json.dumps(event['response'])}")

        return event

    except Exception as e:
        logger.error(f"Pre-token generation trigger failed: {e}", exc_info=True)
        # Return unmodified event - Cognito will use default claims
        return event


def get_user_data_by_email(email: str) -> dict[str, Any] | None:
    """
    Query DynamoDB for user data by email.

    Since email is not indexed, we need to scan the table.
    This is acceptable because:
    1. Pre-token generation happens on signin (infrequent)
    2. Scan with filter is fast for small tables
    3. Alternative would be to add GSI on email

    Args:
        email: User email address

    Returns:
        User data dict or None if not found
    """
    try:
        from boto3.dynamodb.conditions import Attr

        # Scan table for user with matching email
        response = table.scan(
            FilterExpression=Attr('email').eq(email) & Attr('entity_type').eq('user'),
        )

        items = response.get("Items", [])
        if not items:
            logger.warning(f"User not found for email: {email}")
            return None

        if len(items) > 1:
            logger.warning(f"Multiple users found for email {email}, using first")

        return items[0]

    except ClientError as e:
        logger.error(f"Failed to get user data for {email}: {e}", exc_info=True)
        return None


# For local testing
if __name__ == "__main__":
    # Mock event for testing
    test_event = {
        "version": "1",
        "triggerSource": "TokenGeneration_Authentication",
        "region": "us-east-1",
        "userPoolId": "us-east-1_XXXXXXXXX",
        "userName": "test-cognito-sub",
        "request": {
            "userAttributes": {
                "sub": "test-cognito-sub",
                "email": "test@example.com",
                "email_verified": "true",
                "custom:company_id": "comp_test123",
                "custom:user_id": "user_test123",
            },
            "groupConfiguration": {},
        },
        "response": {},
    }

    # Set env vars for testing
    os.environ["DYNAMODB_TABLE_NAME"] = "lassare-portal-dev"
    os.environ["LOG_LEVEL"] = "DEBUG"

    result = handler(test_event, None)
    print(json.dumps(result, indent=2))
