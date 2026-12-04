"""
Workspace Name Generator

Generates user-friendly workspace names for solo signups.

Example:
    john.doe@gmail.com → "John's Workspace"
    jane@company.com → "Jane's Workspace"
    123@test.com → "My Workspace" (fallback)
"""

import re


def generate_workspace_name(email: str) -> str:
    """
    Generate a workspace name from an email address.

    Extracts the first part of the email (before @), takes the first
    segment (before any dots/underscores/hyphens), title-cases it,
    and formats as "{Name}'s Workspace".

    Args:
        email: User's email address

    Returns:
        Generated workspace name (e.g., "John's Workspace")

    Examples:
        >>> generate_workspace_name("john.doe@gmail.com")
        "John's Workspace"
        >>> generate_workspace_name("jane_smith@company.com")
        "Jane's Workspace"
        >>> generate_workspace_name("bob-jones@test.org")
        "Bob's Workspace"
        >>> generate_workspace_name("123@test.com")
        "My Workspace"
        >>> generate_workspace_name("a@b.com")
        "A's Workspace"
    """
    if not email or "@" not in email:
        return "My Workspace"

    # Extract local part (before @)
    local_part = email.split("@")[0]

    if not local_part:
        return "My Workspace"

    # Split by common separators (., _, -)
    # Take the first segment as the "name"
    name_parts = re.split(r"[._\-+]", local_part)
    first_part = name_parts[0] if name_parts else local_part

    # Remove any non-alphanumeric characters
    cleaned = re.sub(r"[^a-zA-Z]", "", first_part)

    # If nothing left or too short, use fallback
    if not cleaned:
        return "My Workspace"

    # Title case the name
    name = cleaned.title()

    # Handle single character names
    if len(name) == 1:
        return f"{name}'s Workspace"

    return f"{name}'s Workspace"


def generate_workspace_name_from_full_name(full_name: str) -> str | None:
    """
    Generate a workspace name from a user's full name.

    Extracts the first name and formats as "{Name}'s Workspace".
    Returns None if the name is invalid or empty, allowing caller to fall back.

    Args:
        full_name: User's full name (e.g., "Jane Smith")

    Returns:
        Generated workspace name or None if extraction fails

    Examples:
        >>> generate_workspace_name_from_full_name("Jane Smith")
        "Jane's Workspace"
        >>> generate_workspace_name_from_full_name("Bob")
        "Bob's Workspace"
        >>> generate_workspace_name_from_full_name("")
        None
        >>> generate_workspace_name_from_full_name("  ")
        None
    """
    if not full_name:
        return None

    # Strip and split by whitespace
    stripped = full_name.strip()
    if not stripped:
        return None

    # Get first part (first name)
    parts = stripped.split()
    first_name = parts[0] if parts else None

    if not first_name:
        return None

    # Remove any non-alphanumeric characters (keep Unicode letters)
    # This handles names like "José" or "François" correctly
    cleaned = "".join(c for c in first_name if c.isalpha())

    if not cleaned:
        return None

    # Title case (handles "JANE" → "Jane", "jane" → "Jane")
    name = cleaned.title()

    return f"{name}'s Workspace"


def is_valid_workspace_name(name: str) -> bool:
    """
    Check if a workspace name is valid.

    Valid names:
    - 1-100 characters
    - Not empty after stripping whitespace

    Args:
        name: Workspace name to validate

    Returns:
        True if valid, False otherwise
    """
    if not name:
        return False

    stripped = name.strip()
    return 1 <= len(stripped) <= 100
