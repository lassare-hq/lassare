"""
PII Redaction Utilities

Provides comprehensive PII detection and redaction for logs, audit trails, and API responses.
Implements explicit regex patterns for common PII types with high precision (>95% target).

Supports two redaction modes:
- redact_for_logs(): Complete masking with type labels (e.g., "[REDACTED:EMAIL]")
- redact_for_audit(): Partial masking preserving last 4 chars (e.g., "****6789")

 Reference: data-model.md (PII Fields)
"""

import logging
import re
from enum import Enum
from typing import Any

logger = logging.getLogger(__name__)


class PIIType(str, Enum):
    """PII data types detected by the redactor."""

    EMAIL = "EMAIL"
    SSN = "SSN"
    CREDIT_CARD = "CREDIT_CARD"
    PHONE = "PHONE"
    AWS_KEY = "AWS_KEY"
    GITHUB_KEY = "GITHUB_KEY"
    STRIPE_KEY = "STRIPE_KEY"


class PIIPattern:
    """
    Regex patterns for PII detection.

    Each pattern is carefully crafted to minimize false positives while
    maintaining high recall for actual PII.
    """

    # Email: Standard RFC 5322 simplified pattern
    EMAIL = re.compile(
        r"\b[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}\b",
        re.IGNORECASE,
    )

    # US SSN: Both formatted (123-45-6789) and unformatted (123456789)
    # Requires word boundaries to avoid matching arbitrary 9-digit numbers
    SSN_FORMATTED = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
    SSN_UNFORMATTED = re.compile(r"\b\d{9}\b")

    # Credit Card: 13-19 digit numbers with optional spaces/dashes
    # Validated using Luhn algorithm in separate method
    CREDIT_CARD = re.compile(r"\b\d{4}[\s-]?\d{4}[\s-]?\d{4}[\s-]?\d{4,7}\b")

    # Phone: International and US formats
    # Supports: +1-555-123-4567, (555) 123-4567, 555-123-4567, 5551234567
    PHONE = re.compile(r"\b(\+?\d{1,3}[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}\b")

    # AWS Access Key: AKIA followed by 16 alphanumeric characters
    AWS_KEY = re.compile(r"\bAKIA[0-9A-Z]{16}\b")

    # GitHub Personal Access Token: ghp_ followed by 36 alphanumeric characters
    GITHUB_KEY = re.compile(r"\bghp_[a-zA-Z0-9]{36}\b")

    # Stripe Secret Key: sk_live_ followed by 24 alphanumeric characters
    STRIPE_KEY = re.compile(r"\bsk_live_[a-zA-Z0-9]{24}\b")


class PIIRedactor:
    """
    PII detection and redaction engine.

    Features:
    - Explicit pii_fields marking (Priority 1)
    - Automatic pattern detection (Priority 2)
    - Recursive scanning up to 5 levels deep
    - Two redaction modes (logs vs audit)
    - Luhn validation for credit cards (reduce false positives)
    """

    MAX_RECURSION_DEPTH = 5

    def __init__(self) -> None:
        """Initialize PII redactor with patterns."""
        self.patterns = {
            PIIType.EMAIL: PIIPattern.EMAIL,
            PIIType.SSN: [PIIPattern.SSN_FORMATTED, PIIPattern.SSN_UNFORMATTED],
            PIIType.CREDIT_CARD: PIIPattern.CREDIT_CARD,
            PIIType.PHONE: PIIPattern.PHONE,
            PIIType.AWS_KEY: PIIPattern.AWS_KEY,
            PIIType.GITHUB_KEY: PIIPattern.GITHUB_KEY,
            PIIType.STRIPE_KEY: PIIPattern.STRIPE_KEY,
        }

    # ========================================================================
    # Public API
    # ========================================================================

    def redact_for_logs(
        self,
        payload: dict[str, Any] | list[Any] | str,
        pii_fields: list[str] | None = None,
    ) -> dict[str, Any] | list[Any] | str:
        """
        Redact PII for CloudWatch logging (complete masking).

        Uses format: "[REDACTED:TYPE]" for complete masking.

        Args:
            payload: Data to redact (dict, list, or string)
            pii_fields: Explicit list of field names containing PII (Priority 1)
                       If provided, ONLY these fields are redacted (no auto-detection)
                       If None, automatic pattern detection is used (Priority 2)

        Returns:
            Redacted payload with PII replaced by "[REDACTED:TYPE]"

        Example:
            redactor = PIIRedactor()
            payload = {"email": "user@example.com", "name": "John"}

            # Explicit marking (Priority 1)
            redacted = redactor.redact_for_logs(payload, pii_fields=["email"])
            # {"email": "[REDACTED:EMAIL]", "name": "John"}

            # Auto-detection (Priority 2)
            redacted = redactor.redact_for_logs(payload)
            # {"email": "[REDACTED:EMAIL]", "name": "John"}
        """
        return self._redact_recursive(
            payload,
            pii_fields=pii_fields,
            redaction_mode="logs",
            depth=0,
        )

    def redact_for_audit(
        self,
        payload: dict[str, Any] | list[Any] | str,
        pii_fields: list[str] | None = None,
    ) -> dict[str, Any] | list[Any] | str:
        """
        Redact PII for audit trail (partial masking).

        Preserves last 4 characters for audit purposes.
        Format: "****6789" (for SSN 123-45-6789)

        Args:
            payload: Data to redact (dict, list, or string)
            pii_fields: Explicit list of field names containing PII (Priority 1)

        Returns:
            Redacted payload with PII partially masked

        Example:
            redactor = PIIRedactor()
            payload = {"ssn": "123-45-6789"}

            redacted = redactor.redact_for_audit(payload, pii_fields=["ssn"])
            # {"ssn": "****6789"}
        """
        return self._redact_recursive(
            payload,
            pii_fields=pii_fields,
            redaction_mode="audit",
            depth=0,
        )

    def detect_pii_types(self, text: str) -> list[PIIType]:
        """
        Detect PII types present in text.

        Useful for logging and monitoring PII detection rates.

        Args:
            text: Text to scan for PII

        Returns:
            List of detected PII types

        Example:
            types = redactor.detect_pii_types("Contact: user@example.com or 555-1234")
            # [PIIType.EMAIL, PIIType.PHONE]
        """
        detected = []

        for pii_type, pattern in self.patterns.items():
            if isinstance(pattern, list):
                # Handle multiple patterns (e.g., SSN)
                if any(p.search(text) for p in pattern):
                    detected.append(pii_type)
            else:
                match = pattern.search(text)
                if match:
                    # Additional validation for credit cards (Luhn check)
                    if pii_type == PIIType.CREDIT_CARD:
                        if self._is_valid_credit_card(match.group()):
                            detected.append(pii_type)
                    else:
                        detected.append(pii_type)

        return detected

    # ========================================================================
    # Private Methods
    # ========================================================================

    def _redact_recursive(
        self,
        data: Any,
        pii_fields: list[str] | None,
        redaction_mode: str,
        depth: int,
        current_path: str = "",
    ) -> Any:
        """
        Recursively redact PII in nested structures.

        Args:
            data: Data to redact
            pii_fields: Explicit PII fields (Priority 1)
            redaction_mode: "logs" or "audit"
            depth: Current recursion depth
            current_path: Current field path (for explicit marking)

        Returns:
            Redacted data
        """
        # Stop at max depth to prevent infinite recursion
        if depth > self.MAX_RECURSION_DEPTH:
            logger.warning(f"Max recursion depth reached at path: {current_path}")
            return data

        # Handle dictionaries
        if isinstance(data, dict):
            redacted = {}
            for key, value in data.items():
                field_path = f"{current_path}.{key}" if current_path else key

                # Priority 1: Explicit marking
                if pii_fields and key in pii_fields:
                    redacted[key] = self._redact_value(value, redaction_mode)
                else:
                    # Recurse into nested structures
                    redacted[key] = self._redact_recursive(
                        value,
                        pii_fields,
                        redaction_mode,
                        depth + 1,
                        field_path,
                    )

            return redacted

        # Handle lists
        elif isinstance(data, list):
            return [
                self._redact_recursive(
                    item,
                    pii_fields,
                    redaction_mode,
                    depth + 1,
                    f"{current_path}[{i}]",
                )
                for i, item in enumerate(data)
            ]

        # Handle strings
        elif isinstance(data, str):
            # Priority 2: Automatic pattern detection (only if no pii_fields specified)
            if not pii_fields:
                return self._redact_string(data, redaction_mode)
            return data

        # Handle other types (int, bool, None, etc.)
        else:
            return data

    def _redact_value(self, value: Any, redaction_mode: str) -> Any:
        """
        Redact a single value (explicitly marked as PII).

        Args:
            value: Value to redact
            redaction_mode: "logs" or "audit"

        Returns:
            Redacted value
        """
        if isinstance(value, str):
            return self._redact_string(value, redaction_mode)
        elif isinstance(value, dict):
            # Redact entire dict
            return "[REDACTED:OBJECT]" if redaction_mode == "logs" else "****"
        elif isinstance(value, list):
            # Redact entire list
            return "[REDACTED:ARRAY]" if redaction_mode == "logs" else "****"
        else:
            # Redact other types
            return "[REDACTED]" if redaction_mode == "logs" else "****"

    def _redact_string(self, text: str, redaction_mode: str) -> str:
        """
        Redact PII patterns in a string.

        Args:
            text: Text to redact
            redaction_mode: "logs" or "audit"

        Returns:
            Redacted text with PII replaced
        """
        result = text

        # Apply each pattern
        for pii_type, pattern in self.patterns.items():
            if isinstance(pattern, list):
                # Handle multiple patterns (e.g., SSN)
                for p in pattern:
                    result = self._apply_pattern(result, p, pii_type, redaction_mode)
            else:
                result = self._apply_pattern(result, pattern, pii_type, redaction_mode)

        return result

    def _apply_pattern(
        self,
        text: str,
        pattern: re.Pattern,
        pii_type: PIIType,
        redaction_mode: str,
    ) -> str:
        """
        Apply single pattern to text.

        Args:
            text: Text to process
            pattern: Regex pattern
            pii_type: PII type for labeling
            redaction_mode: "logs" or "audit"

        Returns:
            Text with matches replaced
        """
        matches = pattern.finditer(text)

        for match in matches:
            original = match.group()

            # Additional validation for credit cards (Luhn check)
            if pii_type == PIIType.CREDIT_CARD:
                if not self._is_valid_credit_card(original):
                    continue  # Skip false positive

            # Generate replacement
            if redaction_mode == "logs":
                replacement = f"[REDACTED:{pii_type.value}]"
            else:  # audit mode
                replacement = self._partial_mask(original)

            text = text.replace(original, replacement)

        return text

    def _partial_mask(self, text: str) -> str:
        """
        Partially mask text, preserving last 4 characters.

        Args:
            text: Text to mask

        Returns:
            Partially masked text (e.g., "****6789")
        """
        # Remove common separators for consistent masking
        cleaned = re.sub(r"[-\s()]", "", text)

        if len(cleaned) <= 4:
            return "****"

        # Preserve last 4 characters
        return "*" * (len(cleaned) - 4) + cleaned[-4:]

    def _is_valid_credit_card(self, number: str) -> bool:
        """
        Validate credit card number using Luhn algorithm.

        Reduces false positives by only flagging valid card numbers.

        Args:
            number: Credit card number (may contain spaces/dashes)

        Returns:
            True if valid credit card number, False otherwise
        """
        # Remove separators
        digits = re.sub(r"[-\s]", "", number)

        # Must be 13-19 digits
        if not digits.isdigit() or not (13 <= len(digits) <= 19):
            return False

        # Luhn algorithm
        total = 0
        reverse_digits = digits[::-1]

        for i, digit in enumerate(reverse_digits):
            n = int(digit)

            # Double every second digit
            if i % 2 == 1:
                n = n * 2
                # If result is two digits, sum them
                if n > 9:
                    n = n - 9

            total += n

        # Valid if divisible by 10
        return total % 10 == 0


# ========================================================================
# Global instance for convenience
# ========================================================================

# Singleton instance for application-wide use
pii_redactor = PIIRedactor()
