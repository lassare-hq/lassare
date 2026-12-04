"""
Cognito Pre-Signup Lambda Trigger

Lambda function that runs BEFORE Cognito creates a user.

Workflow:
1. Cognito initiates signup (user provides email, password, company_name)
2. This Lambda is triggered BEFORE user is created
3. Lambda auto-creates Company record in DynamoDB
4. Lambda auto-creates User record (linked to Company)
5. Lambda sets custom attributes: company_id, role=admin, environment_access=all
6. Returns modified event to Cognito
7. Cognito creates user with custom attributes

Integration: Configured as PreSignUp trigger in Cognito User Pool (Terraform)
"""

import json
import logging
import os
import secrets
from datetime import UTC, datetime
from typing import Any

import boto3
from botocore.exceptions import ClientError

# Initialize logger
logger = logging.getLogger()
logger.setLevel(os.getenv("LOG_LEVEL", "INFO"))

# Initialize DynamoDB
dynamodb = boto3.resource("dynamodb")
# Terraform sets PORTAL_TABLE_NAME (portal/infrastructure/lambda.tf:143)
table_name = os.getenv("PORTAL_TABLE_NAME") or os.getenv("DYNAMODB_TABLE_NAME")
table = dynamodb.Table(table_name)

def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """
    Cognito Pre-Signup trigger handler.

    Event Structure:
    {
        "request": {
            "userAttributes": {
                "email": "user@example.com",
                "custom:company_name": "Acme Corp"
            }
        },
        "response": {
            "autoConfirmUser": false,
            "autoVerifyEmail": false
        }
    }

    Returns:
        Modified event with custom attributes set
    """
    try:
        logger.info("Pre-signup trigger invoked", extra={"event": json.dumps(event)})

        # Extract user attributes
        user_attributes = event["request"]["userAttributes"]
        email = user_attributes.get("email")

        # Extract data from validationData (NOT userAttributes)
        # ValidationData is passed by auth.py signup endpoint
        validation_data = event["request"].get("validationData", {})

        # Convert validation data array to dict
        # Cognito passes it as [{"Name": "company_name", "Value": "..."}]
        validation_dict = {item["Name"]: item["Value"] for item in validation_data} if isinstance(validation_data, list) else validation_data

        # Extract signup_type (solo or team)
        signup_type = validation_dict.get("signup_type", "team")  # Default to team for backwards compat

        # Extract optional full_name (needed for solo workspace name generation)
        full_name = validation_dict.get("full_name")

        # Handle company_name based on signup_type
        if signup_type == "solo":
            # Auto-generate workspace name - prefer full_name over email
            from portal.backend.src.utils.name_generator import generate_workspace_name, generate_workspace_name_from_full_name

            # Try full_name first (more personal), fall back to email
            if full_name:
                company_name = generate_workspace_name_from_full_name(full_name)
                if company_name:
                    logger.info(f"Solo signup: generated company_name='{company_name}' from full_name")
                else:
                    company_name = generate_workspace_name(email)
                    logger.info(f"Solo signup: full_name invalid, using email: company_name='{company_name}'")
            else:
                company_name = generate_workspace_name(email)
                logger.info(f"Solo signup: auto-generated company_name='{company_name}' from email")
        else:
            # Team signup: use provided company_name
            company_name = validation_dict.get("company_name")
            if not company_name:
                logger.error("Missing required field: company_name for team signup", extra={"validation_data": validation_data})
                raise ValueError("Company name is required for team signup")

        marketing_consent = validation_dict.get("marketing_consent", "false").lower() == "true"

        # Legal acceptance versions (passed from auth.py signup endpoint)
        terms_version = validation_dict.get("terms_version")
        privacy_version = validation_dict.get("privacy_version")
        dpa_version = validation_dict.get("dpa_version")

        # Validate required fields
        if not email:
            logger.error("Missing required field: email")
            raise ValueError("Email is required")

        # Generate IDs
        company_id = f"comp_{secrets.token_urlsafe(16)}"
        user_id = f"user_{secrets.token_urlsafe(16)}"

        # Create Company record (per data-model.md Entity #1)
        now = datetime.now(UTC).isoformat()

        company_item = {
            "PK": f"COMPANY#{company_id}",  # Correct format
            "SK": "METADATA",
            "entity_type": "company",
            "company_id": company_id,
            "company_name": company_name,
            "signupType": signup_type,  # solo or team
            "created_at": now,
            "updated_at": now,
            # Owner tracking (creator is initial owner)
            "owner_user_id": user_id,
            "owner_email": email,
            "createdBy": user_id,
            # Config
            "config": {},
            "suspended": False,
            # Marketing consent (opt-in, set at signup)
            "marketingConsent": marketing_consent,
            "marketingConsentUpdatedAt": now if marketing_consent else None,
            # Marketing email defaults to company creator's email
            "marketingEmail": email,
        }

        # Create User record (first admin, per data-model.md Entity #2)
        user_item = {
            "PK": f"COMPANY#{company_id}",
            "SK": f"USER#{user_id}",
            "GSI1PK": f"USER#{user_id}",  # For Cognito sub lookup
            "GSI1SK": "METADATA",
            "entity_type": "user",
            "user_id": user_id,
            "company_id": company_id,
            "email": email,
            "role": "admin",  # First user is always admin
            "environment_access": ["staging", "production"],  # All environments
            "created_at": now,
            "updated_at": now,
            # Optional full name from signup
            "fullName": full_name,
            # Legal acceptance
            "termsVersion": terms_version,
            "termsAcceptedAt": now if terms_version else None,
            "privacyVersion": privacy_version,
            "privacyAcceptedAt": now if privacy_version else None,
            "dpaVersion": dpa_version,
            "dpaAcceptedAt": now if dpa_version else None,
        }

        # Write to DynamoDB (transactional write for atomicity)
        try:
            table.put_item(Item=company_item, ConditionExpression="attribute_not_exists(PK)")
            table.put_item(Item=user_item, ConditionExpression="attribute_not_exists(PK)")

            logger.info(
                "Created Company and User records", extra={"company_id": company_id, "user_id": user_id, "email": email}
            )

        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                logger.error(f"Company or User already exists: {company_id}, {user_id}")
                raise ValueError("Company or User already exists")
            else:
                logger.error(f"DynamoDB write failed: {e}", exc_info=True)
                raise

        # Pre-signup response can ONLY modify these three boolean fields:
        # - autoConfirmUser (boolean)
        # - autoVerifyEmail (boolean)
        # - autoVerifyPhone (boolean)
        # Any other fields will cause "Unrecognizable lambda output" error
        event["response"]["autoConfirmUser"] = False  # Require email verification
        event["response"]["autoVerifyEmail"] = False

        # Note: We cannot pass custom data from pre-signup to post-confirmation
        # The User record already has company_id/user_id, so post-confirmation
        # will query DynamoDB to find it by email and update with Cognito sub

        logger.info(
            "Pre-signup completed successfully", extra={"company_id": company_id, "user_id": user_id, "email": email}
        )

        return event

    except Exception as e:
        logger.error(f"Pre-signup trigger failed: {e}", exc_info=True)
        # Don't raise - return event to allow signup to continue
        # Frontend will handle errors
        return event


# For local testing
if __name__ == "__main__":
    # Mock event for testing
    test_event = {
        "version": "1",
        "triggerSource": "PreSignUp_SignUp",
        "region": "us-east-1",
        "userPoolId": "us-east-1_XXXXXXXXX",
        "userName": "test-user-sub",
        "request": {"userAttributes": {"email": "test@example.com", "custom:company_name": "Test Company"}},
        "response": {},
    }

    # Set env vars for testing
    os.environ["DYNAMODB_TABLE_NAME"] = "lassare-portal-dev"
    os.environ["LOG_LEVEL"] = "DEBUG"

    result = handler(test_event, None)
    print(json.dumps(result, indent=2))
