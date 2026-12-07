"""Exception types for PharmTrace.

A retrieval tool has three distinct failure modes and a caller needs to tell
them apart: the request was malformed (the caller's fault, retrying is
pointless), the upstream service failed (not the caller's fault, retrying may
help), or the upstream answered but the answer was not usable (the data's
fault). Raising bare ``Exception`` or letting ``httpx`` errors escape collapses
all three, which is why ``api.py`` used to need a blanket ``except Exception``.
"""

from __future__ import annotations


class PharmTraceError(Exception):
    """Base class for every error PharmTrace raises deliberately."""


class InputError(PharmTraceError, ValueError):
    """The request was rejected before any network call.

    Subclasses :class:`ValueError` so existing callers that catch ``ValueError``
    keep working.
    """


class UpstreamError(PharmTraceError):
    """An external service failed, was unreachable, or answered unusably.

    :attr:`status_code` is the HTTP status when there was one. :attr:`detail` is
    the upstream's own message, truncated; it is kept separate from the message
    so a web adapter can choose not to echo it to an unauthenticated caller.
    """

    def __init__(
        self,
        message: str,
        *,
        source: str | None = None,
        status_code: int | None = None,
        detail: str | None = None,
    ) -> None:
        super().__init__(message)
        self.source = source
        self.status_code = status_code
        self.detail = detail


class NotFoundError(UpstreamError):
    """The upstream service answered, and the record does not exist.

    Distinct from :class:`UpstreamError` because "no such compound" is a valid
    scientific answer, not a malfunction, and must not be reported as one.
    """


class ResponseTooLargeError(UpstreamError):
    """A response exceeded the configured byte ceiling and was not read."""


class DockingDependencyError(PharmTraceError, ImportError):
    """An optional docking dependency is not installed."""
