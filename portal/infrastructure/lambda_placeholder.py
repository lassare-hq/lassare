"""
Placeholder Lambda function for initial infrastructure deployment.

This is a minimal Lambda function that will be replaced with actual
implementation code via CI/CD or SAM deployment.
"""

import json


def handler(event, context):
    """
    Placeholder Lambda handler.

    Args:
        event: Lambda event (API Gateway, Cognito trigger, etc.)
        context: Lambda context object

    Returns:
        Response appropriate for the trigger type
    """
    print(f"Event: {json.dumps(event)}")

    # For Cognito triggers, return the event unmodified
    if "triggerSource" in event:
        print("Cognito trigger - returning event unmodified")
        return event

    # For API Gateway, return success response
    return {
        "statusCode": 200,
        "headers": {"Content-Type": "application/json", "Access-Control-Allow-Origin": "*"},
        "body": json.dumps(
            {
                "message": "Portal API placeholder - infrastructure deployed successfully",
                "status": "pending_implementation",
            }
        ),
    }
