"""Typed exception hierarchy and error-mapping helpers for BIDAR relay clients."""
from __future__ import annotations

from typing import Optional


class RelayError(Exception):
    """Base error raised when a relay operation fails in strict mode."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "",
        status: int = 0,
        payload: Optional[dict] = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status = status
        self.payload = payload if payload is not None else {}


class RelayNetworkError(RelayError):
    """Raised on DNS, TCP, TLS, timeout, or proxy transport failure."""


class RelayAuthError(RelayError):
    """Raised when credentials, pass codes, challenges, or signatures fail (401)."""


class RelayForbiddenError(RelayError):
    """Raised when the operation is forbidden or the account is banned/locked (403)."""


class RelayNotFoundError(RelayError):
    """Raised when a resource, snapshot, or pairing code is unknown/expired (404)."""


class RelayRateLimitError(RelayError):
    """Raised when a relay endpoint or security shield throttles requests (429)."""


class RelayServerError(RelayError):
    """Raised on 5xx upstream relay failures."""


_STATUS_ERROR_MAP = {
    401: RelayAuthError,
    403: RelayForbiddenError,
    404: RelayNotFoundError,
    429: RelayRateLimitError,
}

_CODE_ERROR_MAP = {
    "banned": RelayForbiddenError,
    "locked_while_armed": RelayForbiddenError,
    "origin_cannot_clear": RelayForbiddenError,
    "unauthorized": RelayAuthError,
    "invalid_pass": RelayAuthError,
    "current_pass_required": RelayAuthError,
    "invalid_sig": RelayAuthError,
    "key_sig_required": RelayAuthError,
    "challenge_required": RelayAuthError,
    "not_found": RelayNotFoundError,
    "unknown_snapshot": RelayNotFoundError,
    "invalid_or_expired": RelayNotFoundError,
    "rate_limited": RelayRateLimitError,
}


def error_from_response(payload: Optional[dict], status: int = 0) -> RelayError:
    """Construct the most specific RelayError subclass from a relay payload/status."""
    data = payload if isinstance(payload, dict) else {}
    code = str(data.get("error") or data.get("message") or (f"http_{status}" if status else "unknown_error"))

    exc_cls = _STATUS_ERROR_MAP.get(status)
    if exc_cls is None:
        if status >= 500:
            exc_cls = RelayServerError
        elif code.startswith(("connection_failed:", "socks_unavailable:")):
            exc_cls = RelayNetworkError
        else:
            exc_cls = _CODE_ERROR_MAP.get(code, RelayError)

    return exc_cls(code, code=code, status=status, payload=data)


def raise_for_relay_error(payload: Optional[dict], status: int = 0) -> dict:
    """Return payload if ok is truthy; otherwise raise a typed RelayError."""
    data = payload if isinstance(payload, dict) else {}
    if not data.get("ok"):
        raise error_from_response(data, status=status)
    return data
