from typing import Any


class CrmError(Exception):
    status_code = 400
    code = "bad_request"

    def __init__(self, message: str, details: Any = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "details": self.details}


class ValidationFailed(CrmError):
    status_code = 422
    code = "validation_failed"


class UnknownReference(CrmError):
    status_code = 422
    code = "unknown_reference"


class NotFound(CrmError):
    status_code = 404
    code = "not_found"


class IdempotencyConflict(CrmError):
    status_code = 409
    code = "idempotency_conflict"


class StaleData(CrmError):
    """The record changed after the user loaded it (optimistic-locking failure)."""

    status_code = 409
    code = "stale_data"


class InvalidOperation(CrmError):
    status_code = 409
    code = "invalid_operation"
