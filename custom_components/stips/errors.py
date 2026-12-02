"""Errors raised by the STIPS client. Pure Python, so the runtime that
handles them (hub.py) can be tested without aiohttp or Home Assistant."""

from __future__ import annotations


class StipsError(Exception):
    """Any failure talking to the hub."""


class StipsConnectionError(StipsError):
    """The hub could not be reached, or the TLS identity did not match."""


class StipsAuthError(StipsError):
    """401: the token is missing, wrong, revoked or expired."""


class StipsIdentityChanged(StipsAuthError):
    """The hub presented a different certificate from the one pinned at pairing
    (it was replaced, or its identity was reset). Retrying cannot fix that, and
    trusting the new certificate silently would defeat the pin, so it is handled
    like a rejected token: Home Assistant asks the owner to pair again."""


class StipsRateLimited(StipsError):
    def __init__(self, code: str, retry_after: float) -> None:
        super().__init__(f"{code}, retry after {retry_after}s")
        self.code = code
        self.retry_after = retry_after


class StipsApiError(StipsError):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(f"{status} {code}: {message}")
        self.status = status
        self.code = code
