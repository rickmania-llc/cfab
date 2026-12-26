"""Validation and precondition errors."""

from __future__ import annotations

from typing import Any


class ValidationError(Exception):
    """Raised when an artifact fails schema validation.

    Attributes
    ----------
    code:
        Machine-readable error code (maps to ``envelope.EC_*``).
    message:
        Human-readable description.
    details:
        Optional structured extras (field name, value, etc.).
    """

    def __init__(
        self,
        message: str,
        details: dict[str, Any] | None = None,
        code: str = "VALIDATION_ERROR",
    ) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}
        self.code = code


class PreconditionError(ValidationError):
    """Raised when a verb's precondition is not met.

    Treated identically to ``ValidationError`` on the output surface but
    distinguished in code so callers can handle them separately.
    """

    def __init__(
        self,
        message: str,
        details: dict[str, Any] | None = None,
        code: str = "PRECONDITION_ERROR",
    ) -> None:
        super().__init__(message, details=details, code=code)


class IntegrityError(ValidationError):
    """Raised when a referential-integrity check fails."""

    def __init__(
        self,
        message: str,
        details: dict[str, Any] | None = None,
        code: str = "INTEGRITY_ERROR",
    ) -> None:
        super().__init__(message, details=details, code=code)
