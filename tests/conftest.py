"""
Pytest configuration and shared fixtures for all tests.

Sets up:
- AWS environment variables for boto3 clients
- Common mocks for AWS services
- Shared test fixtures
- FastAPI dependency overrides for testing
"""

import os
from unittest.mock import Mock

import pytest


# Set up AWS environment variables before any imports
@pytest.fixture(scope="session", autouse=True)
def aws_credentials():
    """Mock AWS credentials for boto3 clients."""
    os.environ["AWS_ACCESS_KEY_ID"] = "testing"
    os.environ["AWS_SECRET_ACCESS_KEY"] = "testing"
    os.environ["AWS_SECURITY_TOKEN"] = "testing"
    os.environ["AWS_SESSION_TOKEN"] = "testing"
    os.environ["AWS_DEFAULT_REGION"] = "us-east-1"
    os.environ["AWS_REGION"] = "us-east-1"

    # Set application environment variables
    os.environ["ENVIRONMENT"] = "dev"
    os.environ["JWT_SECRET_NAME"] = "test-jwt-secret"
    os.environ["LOG_LEVEL"] = "INFO"

    yield

    # Cleanup after all tests
    for key in [
        "AWS_ACCESS_KEY_ID",
        "AWS_SECRET_ACCESS_KEY",
        "AWS_SECURITY_TOKEN",
        "AWS_SESSION_TOKEN",
        "AWS_DEFAULT_REGION",
        "AWS_REGION",
    ]:
        os.environ.pop(key, None)


@pytest.fixture
def mock_repositories():
    """Mock repository instances for dependency injection."""
    return {
        "audit_repo": Mock(),
        "request_repo": Mock(),
        "approver_repo": Mock(),
        "company_settings_repo": Mock(),
        "project_settings_repo": Mock(),
    }
