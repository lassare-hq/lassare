"""
Unit Tests for Workspace Name Generator

Tests for portal/backend/src/utils/name_generator.py
"""

import pytest

from portal.backend.src.utils.name_generator import (
    generate_workspace_name,
    generate_workspace_name_from_full_name,
    is_valid_workspace_name,
)


class TestGenerateWorkspaceName:
    """Tests for generate_workspace_name function."""

    def test_simple_email(self):
        """Standard email with first.last format."""
        assert generate_workspace_name("john.doe@gmail.com") == "John's Workspace"

    def test_single_name_email(self):
        """Email with just a name before @."""
        assert generate_workspace_name("jane@company.com") == "Jane's Workspace"

    def test_underscore_separator(self):
        """Email with underscore separator."""
        assert generate_workspace_name("john_doe@test.com") == "John's Workspace"

    def test_hyphen_separator(self):
        """Email with hyphen separator."""
        assert generate_workspace_name("bob-jones@test.org") == "Bob's Workspace"

    def test_plus_separator(self):
        """Email with plus sign (common for aliases)."""
        assert generate_workspace_name("user+alias@test.com") == "User's Workspace"

    def test_numeric_email_fallback(self):
        """Email starting with numbers should use fallback."""
        assert generate_workspace_name("123@test.com") == "My Workspace"

    def test_all_numeric_local_part(self):
        """All-numeric local part should use fallback."""
        assert generate_workspace_name("12345@domain.com") == "My Workspace"

    def test_single_character(self):
        """Single character name should work."""
        assert generate_workspace_name("a@b.com") == "A's Workspace"

    def test_mixed_case_normalized(self):
        """Mixed case should be title-cased."""
        assert generate_workspace_name("JOHN@test.com") == "John's Workspace"
        assert generate_workspace_name("jOhN@test.com") == "John's Workspace"

    def test_empty_email(self):
        """Empty email should use fallback."""
        assert generate_workspace_name("") == "My Workspace"

    def test_none_email(self):
        """None email should use fallback."""
        assert generate_workspace_name(None) == "My Workspace"

    def test_invalid_email_no_at(self):
        """Email without @ should use fallback."""
        assert generate_workspace_name("notanemail") == "My Workspace"

    def test_email_with_special_chars(self):
        """Email with special characters in local part."""
        # Only alphabetic chars are kept
        assert generate_workspace_name("john123@test.com") == "John's Workspace"

    def test_empty_local_part(self):
        """Email with empty local part (invalid but handle gracefully)."""
        assert generate_workspace_name("@test.com") == "My Workspace"

    def test_unicode_email(self):
        """Email with unicode characters (stripped, fallback if empty)."""
        # Non-ASCII chars are stripped
        assert generate_workspace_name("日本語@test.com") == "My Workspace"

    def test_multiple_dots(self):
        """Email with multiple dots - only first segment used."""
        assert generate_workspace_name("first.middle.last@test.com") == "First's Workspace"


class TestGenerateWorkspaceNameFromFullName:
    """Tests for generate_workspace_name_from_full_name function."""

    def test_full_name_two_parts(self):
        """Standard first last name."""
        assert generate_workspace_name_from_full_name("Jane Smith") == "Jane's Workspace"

    def test_full_name_single_name(self):
        """Single name (like Madonna)."""
        assert generate_workspace_name_from_full_name("Bob") == "Bob's Workspace"

    def test_full_name_multiple_parts(self):
        """Name with multiple parts - uses first."""
        assert generate_workspace_name_from_full_name("John Paul Jones") == "John's Workspace"

    def test_full_name_mixed_case(self):
        """Mixed case should be title-cased."""
        assert generate_workspace_name_from_full_name("JANE SMITH") == "Jane's Workspace"
        assert generate_workspace_name_from_full_name("jane smith") == "Jane's Workspace"

    def test_full_name_with_accents(self):
        """Names with accented characters should work."""
        assert generate_workspace_name_from_full_name("José García") == "José's Workspace"
        assert generate_workspace_name_from_full_name("François Müller") == "François's Workspace"

    def test_full_name_empty_returns_none(self):
        """Empty string should return None."""
        assert generate_workspace_name_from_full_name("") is None

    def test_full_name_none_returns_none(self):
        """None should return None."""
        assert generate_workspace_name_from_full_name(None) is None

    def test_full_name_whitespace_only_returns_none(self):
        """Whitespace only should return None."""
        assert generate_workspace_name_from_full_name("   ") is None

    def test_full_name_with_padding(self):
        """Name with leading/trailing whitespace."""
        assert generate_workspace_name_from_full_name("  Alice  ") == "Alice's Workspace"

    def test_full_name_numeric_only_returns_none(self):
        """Numeric-only name should return None."""
        assert generate_workspace_name_from_full_name("12345") is None

    def test_full_name_special_chars_stripped(self):
        """Special characters are stripped, letters kept."""
        assert generate_workspace_name_from_full_name("John-Paul Smith") == "Johnpaul's Workspace"


class TestIsValidWorkspaceName:
    """Tests for is_valid_workspace_name function."""

    def test_valid_name(self):
        """Normal workspace name is valid."""
        assert is_valid_workspace_name("John's Workspace") is True

    def test_single_char(self):
        """Single character is valid."""
        assert is_valid_workspace_name("A") is True

    def test_max_length(self):
        """100 characters is valid."""
        assert is_valid_workspace_name("A" * 100) is True

    def test_too_long(self):
        """101 characters is invalid."""
        assert is_valid_workspace_name("A" * 101) is False

    def test_empty_string(self):
        """Empty string is invalid."""
        assert is_valid_workspace_name("") is False

    def test_none(self):
        """None is invalid."""
        assert is_valid_workspace_name(None) is False

    def test_whitespace_only(self):
        """Whitespace-only is invalid."""
        assert is_valid_workspace_name("   ") is False

    def test_whitespace_padded(self):
        """Name with whitespace padding is valid (stripped)."""
        assert is_valid_workspace_name("  Valid Name  ") is True
