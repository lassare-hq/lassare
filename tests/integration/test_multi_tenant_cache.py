"""
Integration Test for Multi-Tenant Cache Isolation

Verify Lambda-global cache correctly isolates tenant data.

Test Scenarios:
1. Multiple companies in same Lambda container → verify no data leaks
2. Cache hit for Company A → doesn't return Company B data
3. TTL expiration → stale settings refreshed after 5 minutes
4. Cache isolation under concurrent access

Success Criteria:
- All tests pass
- Prove isolation guarantees between tenants
- Verify TTL expiration works correctly
"""

from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import pytest

from src.models.company_settings import CompanySettings
from src.repositories.settings_repo import CompanySettingsRepository
from src.services.config_service import _CACHE_TTL_SECONDS, _GLOBAL_SETTINGS_CACHE, ConfigService


class TestMultiTenantCacheIsolation:
    """Integration tests for multi-tenant cache isolation."""

    @pytest.fixture(autouse=True)
    def clear_cache(self):
        """Clear global cache before each test to ensure clean state."""
        _GLOBAL_SETTINGS_CACHE.clear()
        yield
        _GLOBAL_SETTINGS_CACHE.clear()

    @pytest.fixture
    def mock_company_repo(self):
        """Create mock CompanySettingsRepository."""
        return Mock(spec=CompanySettingsRepository)

    @pytest.fixture
    def mock_project_repo(self):
        """Create mock ProjectSettingsRepository."""
        from src.repositories.settings_repo import ProjectSettingsRepository

        return Mock(spec=ProjectSettingsRepository)

    @pytest.fixture
    def config_service(self, mock_company_repo, mock_project_repo):
        """Create ConfigService with mocked repositories."""
        return ConfigService(mock_company_repo, mock_project_repo)

    def test_multiple_companies_no_data_leak(self, config_service, mock_company_repo):
        """
        Test Scenario 1: Multiple companies in same Lambda container → no data leaks.

        Verifies that cache correctly isolates data between different companies.
        """
        # Arrange: Create settings for two different companies
        company_a_settings = CompanySettings(
            company_id="company-a",
            default_timezone="America/New_York",
            default_channels=["slack", "email"],
            created_at="2025-01-01T00:00:00Z",
            updated_at="2025-01-01T00:00:00Z",
        )

        company_b_settings = CompanySettings(
            company_id="company-b",
            default_timezone="Europe/London",
            default_channels=["email"],
            created_at="2025-01-01T00:00:00Z",
            updated_at="2025-01-01T00:00:00Z",
        )

        # Mock repository to return different settings for each company
        def get_side_effect(company_id):
            if company_id == "company-a":
                return company_a_settings
            elif company_id == "company-b":
                return company_b_settings
            else:
                from src.utils.exceptions import NotFoundError

                raise NotFoundError(f"Company {company_id} not found")

        mock_company_repo.get.side_effect = get_side_effect

        # Act: Fetch settings for both companies
        result_a = config_service.get_company_settings("company-a")
        result_b = config_service.get_company_settings("company-b")

        # Assert: Each company gets its own settings (no data leak)
        assert result_a.company_id == "company-a"
        assert result_a.default_timezone == "America/New_York"
        assert set(result_a.default_channels) == {"slack", "email"}

        assert result_b.company_id == "company-b"
        assert result_b.default_timezone == "Europe/London"
        assert set(result_b.default_channels) == {"email"}

        # Verify both are cached with correct keys
        assert "company:company-a" in _GLOBAL_SETTINGS_CACHE
        assert "company:company-b" in _GLOBAL_SETTINGS_CACHE

        # Verify cached data is isolated
        cached_a, _ = _GLOBAL_SETTINGS_CACHE["company:company-a"]
        cached_b, _ = _GLOBAL_SETTINGS_CACHE["company:company-b"]

        assert cached_a.company_id == "company-a"
        assert cached_b.company_id == "company-b"
        assert cached_a.company_id != cached_b.company_id

    def test_cache_hit_returns_correct_company_data(self, config_service, mock_company_repo):
        """
        Test Scenario 2: Cache hit for Company A → doesn't return Company B data.

        Verifies that cache hits return the correct company's data without cross-contamination.
        """
        # Arrange: Create settings for two companies
        company_a_settings = CompanySettings(
            company_id="company-a",
            default_timezone="America/Los_Angeles",
            default_channels=["slack"],
            created_at="2025-01-01T00:00:00Z",
            updated_at="2025-01-01T00:00:00Z",
        )

        company_b_settings = CompanySettings(
            company_id="company-b",
            default_timezone="Asia/Tokyo",
            default_channels=["email"],
            created_at="2025-01-01T00:00:00Z",
            updated_at="2025-01-01T00:00:00Z",
        )

        def get_side_effect(company_id):
            if company_id == "company-a":
                return company_a_settings
            elif company_id == "company-b":
                return company_b_settings
            else:
                from src.utils.exceptions import NotFoundError

                raise NotFoundError(f"Company {company_id} not found")

        mock_company_repo.get.side_effect = get_side_effect

        # Act: Fetch settings for both companies (populates cache)
        config_service.get_company_settings("company-a")
        config_service.get_company_settings("company-b")

        # Reset mock to verify cache is used (no repository calls)
        mock_company_repo.get.reset_mock()

        # Act: Fetch settings again (should hit cache)
        cached_a = config_service.get_company_settings("company-a")
        cached_b = config_service.get_company_settings("company-b")

        # Assert: Repository not called (cache hit)
        mock_company_repo.get.assert_not_called()

        # Assert: Correct data returned from cache
        assert cached_a.company_id == "company-a"
        assert cached_a.default_timezone == "America/Los_Angeles"

        assert cached_b.company_id == "company-b"
        assert cached_b.default_timezone == "Asia/Tokyo"

        # Assert: No cross-contamination
        assert cached_a.company_id != cached_b.company_id
        assert cached_a.default_timezone != cached_b.default_timezone

    def test_ttl_expiration_refreshes_stale_settings(self, config_service, mock_company_repo):
        """
        Test Scenario 3: TTL expiration → stale settings refreshed after 5 minutes.

        Verifies that cache respects TTL and fetches fresh data after expiration.
        """
        # Arrange: Create initial settings
        initial_settings = CompanySettings(
            company_id="company-test",
            default_timezone="UTC",
            default_channels=["email"],
            created_at="2025-01-01T00:00:00Z",
            updated_at="2025-01-01T00:00:00Z",
        )

        updated_settings = CompanySettings(
            company_id="company-test",
            default_timezone="America/Chicago",  # Changed
            default_channels=["slack", "email"],  # Changed
            created_at="2025-01-01T00:00:00Z",
            updated_at="2025-01-01T00:10:00Z",  # Updated timestamp
        )

        # Mock repository to return initial settings first, then updated settings
        mock_company_repo.get.return_value = initial_settings

        # Act: Fetch settings (populates cache)
        result1 = config_service.get_company_settings("company-test")

        # Assert: Initial settings returned and cached
        assert result1.default_timezone == "UTC"
        assert set(result1.default_channels) == {"email"}
        assert "company:company-test" in _GLOBAL_SETTINGS_CACHE

        # Verify cache hit (no repository call)
        mock_company_repo.get.reset_mock()
        result2 = config_service.get_company_settings("company-test")
        mock_company_repo.get.assert_not_called()
        assert result2.default_timezone == "UTC"  # Still cached

        # Simulate TTL expiration by manually updating cached_at timestamp
        cached_data, _ = _GLOBAL_SETTINGS_CACHE["company:company-test"]
        expired_time = datetime.now(UTC) - timedelta(seconds=_CACHE_TTL_SECONDS + 1)
        _GLOBAL_SETTINGS_CACHE["company:company-test"] = (cached_data, expired_time)

        # Update mock to return updated settings
        mock_company_repo.get.return_value = updated_settings

        # Act: Fetch settings again (cache expired, should fetch fresh)
        result3 = config_service.get_company_settings("company-test")

        # Assert: Repository called (cache expired)
        mock_company_repo.get.assert_called_once_with("company-test")

        # Assert: Updated settings returned
        assert result3.default_timezone == "America/Chicago"
        assert set(result3.default_channels) == {"slack", "email"}

        # Assert: Cache updated with fresh data
        cached_data_after, cached_at_after = _GLOBAL_SETTINGS_CACHE["company:company-test"]
        assert cached_data_after.default_timezone == "America/Chicago"
        assert (datetime.now(UTC) - cached_at_after).total_seconds() < 5  # Recently cached

    def test_cache_isolation_under_concurrent_access(self, config_service, mock_company_repo):
        """
        Test Scenario 4: Cache isolation under concurrent access patterns.

        Verifies that rapid access to different companies' data maintains isolation.
        """
        # Arrange: Create settings for multiple companies
        companies = {
            "company-1": CompanySettings(
                company_id="company-1",
                default_timezone="America/New_York",
                default_channels=["slack"],
                created_at="2025-01-01T00:00:00Z",
                updated_at="2025-01-01T00:00:00Z",
            ),
            "company-2": CompanySettings(
                company_id="company-2",
                default_timezone="Europe/Paris",
                default_channels=["email"],
                created_at="2025-01-01T00:00:00Z",
                updated_at="2025-01-01T00:00:00Z",
            ),
            "company-3": CompanySettings(
                company_id="company-3",
                default_timezone="Asia/Singapore",
                default_channels=["slack", "email"],
                created_at="2025-01-01T00:00:00Z",
                updated_at="2025-01-01T00:00:00Z",
            ),
        }

        mock_company_repo.get.side_effect = lambda cid: companies[cid]

        # Act: Simulate concurrent access pattern (interleaved requests)
        results = []
        access_pattern = ["company-1", "company-2", "company-3", "company-1", "company-2", "company-3"]

        for company_id in access_pattern:
            result = config_service.get_company_settings(company_id)
            results.append((company_id, result))

        # Assert: Each company got correct data every time
        for company_id, result in results:
            expected = companies[company_id]
            assert result.company_id == company_id
            assert result.default_timezone == expected.default_timezone
            assert set(result.default_channels) == set(expected.default_channels)

        # Assert: Cache contains all three companies
        assert "company:company-1" in _GLOBAL_SETTINGS_CACHE
        assert "company:company-2" in _GLOBAL_SETTINGS_CACHE
        assert "company:company-3" in _GLOBAL_SETTINGS_CACHE

        # Assert: Repository called only once per company (cache working)
        assert mock_company_repo.get.call_count == 3

    def test_cache_key_format_prevents_collisions(self, config_service, mock_company_repo):
        """
        Test that cache key format prevents potential collisions.

        Verifies that the "company:" prefix prevents accidental key collisions.
        """
        # Arrange
        company_settings = CompanySettings(
            company_id="test-company",
            default_timezone="UTC",
            default_channels=["email"],
            created_at="2025-01-01T00:00:00Z",
            updated_at="2025-01-01T00:00:00Z",
        )

        mock_company_repo.get.return_value = company_settings

        # Act: Fetch settings
        config_service.get_company_settings("test-company")

        # Assert: Cache key has correct format
        assert "company:test-company" in _GLOBAL_SETTINGS_CACHE
        assert "test-company" not in _GLOBAL_SETTINGS_CACHE  # Raw company_id not used as key

        # Assert: Can distinguish between similar IDs
        _GLOBAL_SETTINGS_CACHE["project:test-company"] = (Mock(), datetime.now(UTC))

        assert "company:test-company" in _GLOBAL_SETTINGS_CACHE
        assert "project:test-company" in _GLOBAL_SETTINGS_CACHE
        assert _GLOBAL_SETTINGS_CACHE["company:test-company"] != _GLOBAL_SETTINGS_CACHE["project:test-company"]
