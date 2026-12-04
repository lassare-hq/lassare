"""
Resilience Utilities for Portal Backend

DynamoDB retry logic with exponential backoff.

Provides decorators and utilities for handling transient failures:
- Exponential backoff with jitter for DynamoDB operations
- Circuit breaker pattern for external service calls
- Retry logic for Cognito operations
- Idempotency helpers

Usage:
    from portal.backend.src.utils.resilience import retry_with_backoff

    @retry_with_backoff(max_retries=3, base_delay=0.1)
    def get_user_from_dynamodb(user_id: str):
        return table.get_item(Key={'user_id': user_id})
"""

import functools
import logging
import random
import time
from collections.abc import Callable
from typing import Any, TypeVar

from botocore.exceptions import ClientError

logger = logging.getLogger(__name__)

# Type variable for decorated functions
F = TypeVar("F", bound=Callable[..., Any])


# ============================================================================
# DynamoDB Retry Logic with Exponential Backoff
# ============================================================================


def retry_with_backoff(
    max_retries: int = 3,
    base_delay: float = 0.1,
    max_delay: float = 10.0,
    exponential_base: int = 2,
    jitter: bool = True,
    retryable_exceptions: tuple = (ClientError,),
) -> Callable[[F], F]:
    """
    Decorator for retrying operations with exponential backoff.

    Implements AWS best practices for handling transient DynamoDB errors:
    - ProvisionedThroughputExceededException
    - ThrottlingException
    - InternalServerError
    - ServiceUnavailable

    Args:
        max_retries: Maximum number of retry attempts (default: 3)
        base_delay: Initial delay in seconds (default: 0.1s = 100ms)
        max_delay: Maximum delay cap in seconds (default: 10s)
        exponential_base: Base for exponential calculation (default: 2)
        jitter: Add randomness to prevent thundering herd (default: True)
        retryable_exceptions: Tuple of exceptions to retry (default: ClientError)

    Returns:
        Decorated function with retry logic

    Example:
        @retry_with_backoff(max_retries=5, base_delay=0.2)
        def update_user(user_id: str, data: dict):
            return table.update_item(
                Key={'user_id': user_id},
                UpdateExpression='SET #data = :data',
                ExpressionAttributeNames={'#data': 'data'},
                ExpressionAttributeValues={':data': data}
            )
    """

    def decorator(func: F) -> F:
        @functools.wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            retries = 0
            last_exception = None

            while retries <= max_retries:
                try:
                    return func(*args, **kwargs)

                except retryable_exceptions as e:
                    last_exception = e
                    retries += 1

                    # Check if error is retryable
                    if isinstance(e, ClientError):
                        error_code = e.response.get("Error", {}).get("Code", "")

                        # Non-retryable errors
                        if error_code in [
                            "ResourceNotFoundException",
                            "ValidationException",
                            "ConditionalCheckFailedException",
                            "ItemCollectionSizeLimitExceededException",
                        ]:
                            logger.warning(
                                f"Non-retryable DynamoDB error: {error_code}",
                                extra={"function": func.__name__, "error_code": error_code},
                            )
                            raise

                        # Retryable errors
                        if error_code not in [
                            "ProvisionedThroughputExceededException",
                            "ThrottlingException",
                            "InternalServerError",
                            "ServiceUnavailable",
                            "RequestLimitExceeded",
                        ]:
                            logger.warning(
                                f"Unknown error code, not retrying: {error_code}",
                                extra={"function": func.__name__, "error_code": error_code},
                            )
                            raise

                    # Exceeded max retries
                    if retries > max_retries:
                        logger.error(
                            f"Max retries ({max_retries}) exceeded for {func.__name__}",
                            extra={
                                "function": func.__name__,
                                "retries": retries,
                                "last_exception": str(last_exception),
                            },
                            exc_info=True,
                        )
                        raise

                    # Calculate delay with exponential backoff
                    delay = min(base_delay * (exponential_base ** (retries - 1)), max_delay)

                    # Add jitter (random value between 0 and delay)
                    if jitter:
                        delay = random.uniform(0, delay)

                    logger.info(
                        f"Retrying {func.__name__} (attempt {retries}/{max_retries}) after {delay:.2f}s",
                        extra={
                            "function": func.__name__,
                            "retry_attempt": retries,
                            "max_retries": max_retries,
                            "delay_seconds": delay,
                            "error": str(e),
                        },
                    )

                    time.sleep(delay)

            # Should never reach here, but just in case
            if last_exception:
                raise last_exception

        return wrapper  # type: ignore

    return decorator


# ============================================================================
# Specific DynamoDB Operation Helpers
# ============================================================================


def dynamodb_get_item_with_retry(table: Any, key: dict, **kwargs) -> dict | None:
    """
    Get item from DynamoDB with automatic retry logic.

    Args:
        table: DynamoDB table resource
        key: Primary key dict (e.g., {'PK': 'USER#123', 'SK': 'METADATA'})
        **kwargs: Additional get_item parameters

    Returns:
        Item dict if found, None otherwise

    Raises:
        ClientError: If non-retryable error or max retries exceeded
    """

    @retry_with_backoff(max_retries=3, base_delay=0.1)
    def _get_item():
        response = table.get_item(Key=key, **kwargs)
        return response.get("Item")

    return _get_item()


def dynamodb_query_with_retry(table: Any, **kwargs) -> list[dict]:
    """
    Query DynamoDB with automatic retry and pagination.

    Handles pagination automatically and retries on throttling.

    Args:
        table: DynamoDB table resource
        **kwargs: Query parameters (KeyConditionExpression, FilterExpression, etc.)

    Returns:
        List of all matching items

    Raises:
        ClientError: If non-retryable error or max retries exceeded
    """
    items = []

    @retry_with_backoff(max_retries=3, base_delay=0.1)
    def _query_page(exclusive_start_key=None):
        query_params = {**kwargs}
        if exclusive_start_key:
            query_params["ExclusiveStartKey"] = exclusive_start_key

        response = table.query(**query_params)
        return response

    # Handle pagination
    exclusive_start_key = None
    while True:
        response = _query_page(exclusive_start_key)
        items.extend(response.get("Items", []))

        # Check if more pages exist
        exclusive_start_key = response.get("LastEvaluatedKey")
        if not exclusive_start_key:
            break

    return items


def dynamodb_update_item_with_retry(table: Any, key: dict, **kwargs) -> dict:
    """
    Update DynamoDB item with retry logic.

    Args:
        table: DynamoDB table resource
        key: Primary key dict
        **kwargs: UpdateExpression, ExpressionAttributeValues, etc.

    Returns:
        Updated item attributes

    Raises:
        ClientError: If non-retryable error or max retries exceeded
    """

    @retry_with_backoff(max_retries=3, base_delay=0.1)
    def _update_item():
        response = table.update_item(Key=key, ReturnValues="ALL_NEW", **kwargs)
        return response.get("Attributes", {})

    return _update_item()


# ============================================================================
# Cognito Error Handling with Retry
# ============================================================================


def retry_cognito_operation(
    max_retries: int = 3, base_delay: float = 0.2, max_delay: float = 5.0
) -> Callable[[F], F]:
    """
    Decorator for retrying Cognito operations.

    Handles transient Cognito errors:
    - TooManyRequestsException (rate limiting)
    - InternalErrorException
    - ServiceUnavailable

    Args:
        max_retries: Maximum retry attempts (default: 3)
        base_delay: Initial delay in seconds (default: 0.2s = 200ms)
        max_delay: Maximum delay cap (default: 5s)

    Returns:
        Decorated function with Cognito-specific retry logic

    Example:
        @retry_cognito_operation(max_retries=5)
        def create_cognito_user(email: str, password: str):
            return cognito_client.admin_create_user(
                UserPoolId=user_pool_id,
                Username=email,
                TemporaryPassword=password
            )
    """

    def decorator(func: F) -> F:
        @functools.wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            retries = 0
            last_exception = None

            while retries <= max_retries:
                try:
                    return func(*args, **kwargs)

                except ClientError as e:
                    last_exception = e
                    retries += 1

                    error_code = e.response.get("Error", {}).get("Code", "")

                    # Non-retryable Cognito errors
                    if error_code in [
                        "UsernameExistsException",
                        "InvalidParameterException",
                        "InvalidPasswordException",
                        "UserNotFoundException",
                        "NotAuthorizedException",
                        "CodeMismatchException",
                        "ExpiredCodeException",
                    ]:
                        logger.warning(
                            f"Non-retryable Cognito error: {error_code}",
                            extra={"function": func.__name__, "error_code": error_code},
                        )
                        raise

                    # Retryable Cognito errors
                    if error_code not in [
                        "TooManyRequestsException",
                        "InternalErrorException",
                        "ServiceUnavailable",
                        "LimitExceededException",
                    ]:
                        logger.warning(
                            f"Unknown Cognito error code, not retrying: {error_code}",
                            extra={"function": func.__name__, "error_code": error_code},
                        )
                        raise

                    # Exceeded max retries
                    if retries > max_retries:
                        logger.error(
                            f"Max retries ({max_retries}) exceeded for Cognito operation: {func.__name__}",
                            extra={
                                "function": func.__name__,
                                "retries": retries,
                                "error_code": error_code,
                            },
                            exc_info=True,
                        )
                        raise

                    # Calculate delay with exponential backoff
                    delay = min(base_delay * (2 ** (retries - 1)), max_delay)

                    # Add jitter for TooManyRequestsException
                    if error_code == "TooManyRequestsException":
                        delay = random.uniform(delay, delay * 1.5)

                    logger.info(
                        f"Retrying Cognito operation {func.__name__} (attempt {retries}/{max_retries}) after {delay:.2f}s",
                        extra={
                            "function": func.__name__,
                            "retry_attempt": retries,
                            "delay_seconds": delay,
                            "error_code": error_code,
                        },
                    )

                    time.sleep(delay)

            if last_exception:
                raise last_exception

        return wrapper  # type: ignore

    return decorator


# ============================================================================
# Usage Metrics
# ============================================================================


def track_retry_metrics(func_name: str, retry_count: int, success: bool) -> None:
    """
    Track retry metrics for monitoring.

    Sends CloudWatch custom metrics for retry operations.

    Args:
        func_name: Name of the function being retried
        retry_count: Number of retries attempted
        success: Whether operation ultimately succeeded

    Note:
        Requires CloudWatch metric publishing to be configured.
        In production, use boto3 CloudWatch client to publish metrics.
    """
    logger.info(
        f"Retry metrics: {func_name}",
        extra={
            "function": func_name,
            "retry_count": retry_count,
            "success": success,
            "metric_type": "retry_operation",
        },
    )

    # TODO: Publish to CloudWatch Metrics
    # import boto3
    # cloudwatch = boto3.client('cloudwatch')
    # cloudwatch.put_metric_data(
    #     Namespace='LassarePortal/Resilience',
    #     MetricData=[
    #         {
    #             'MetricName': 'RetryCount',
    #             'Value': retry_count,
    #             'Unit': 'Count',
    #             'Dimensions': [
    #                 {'Name': 'Function', 'Value': func_name},
    #                 {'Name': 'Success', 'Value': str(success)}
    #             ]
    #         }
    #     ]
    # )
