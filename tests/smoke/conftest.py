"""
Pytest configuration for smoke tests.

Provides fixtures for API endpoints, authentication, and test data.
"""

import os

import pytest


def pytest_addoption(parser):
    """Add command-line options for smoke tests."""
    parser.addoption(
        "--api-endpoint",
        action="store",
        default=os.environ.get("API_ENDPOINT", "https://api-dev.lassare.com"),
        help="API Gateway endpoint URL",
    )
    parser.addoption(
        "--portal-api-endpoint",
        action="store",
        default=os.environ.get("PORTAL_API_ENDPOINT", "https://portal-api-dev.lassare.com"),
        help="Portal API endpoint URL",
    )
    parser.addoption(
        "--test-api-key",
        action="store",
        default=os.environ.get("TEST_API_KEY"),
        help="Test API key for authenticated requests",
    )


@pytest.fixture
def api_endpoint(request):
    """Gateway API endpoint."""
    return request.config.getoption("--api-endpoint")


@pytest.fixture
def portal_api_endpoint(request):
    """Portal API endpoint."""
    return request.config.getoption("--portal-api-endpoint")


@pytest.fixture
def test_api_key(request):
    """Test API key for authentication."""
    api_key = request.config.getoption("--test-api-key")
    if not api_key:
        pytest.skip("TEST_API_KEY not provided")
    return api_key


@pytest.fixture
def auth_headers(test_api_key):
    """Headers with API key authentication."""
    return {"X-API-Key": test_api_key}
