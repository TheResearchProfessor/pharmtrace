"""HTTP client used by every retrieval tool.

Three properties matter here and none of them are httpx defaults.

**A response is read with a byte ceiling.** ``response.json()`` buffers the
whole body in memory first. PharmTrace talks to services it does not control,
over a connection it does not control, so an endpoint that is compromised,
misconfigured, or simply returning a 400 MB result set must fail loudly rather
than exhaust the process. Bodies are streamed and abandoned at
:data:`MAX_RESPONSE_BYTES`.

**Redirects are bounded and reported.** ``follow_redirects=True`` with httpx's
default of 20 hops will walk a redirect chain to an arbitrary host. The limit
is lowered and the final URL is available to callers that care.

**Transient failures are retried, permanent ones are not.** NCBI, UniProt and
RCSB all rate-limit, and a 429 or a 503 during a literature search should not
end the search. 4xx other than 429 is the caller's fault and is never retried.
``Retry-After`` is honoured when present.
"""

from __future__ import annotations

import os
import random
import time
from collections.abc import Iterable, Mapping
from typing import Any

import httpx

from pharmtrace.errors import NotFoundError, ResponseTooLargeError, UpstreamError

#: Connect/read/write/pool timeouts. A read timeout matters most: NCBI can
#: accept a connection promptly and then take a long time to answer.
DEFAULT_TIMEOUT = httpx.Timeout(20.0, connect=10.0)

#: Hard ceiling on a single response body. The largest legitimate response
#: PharmTrace asks for is a UniProt page with full sequences or a PDB entry
#: file; both are comfortably under this.
MAX_RESPONSE_BYTES = 32 * 1024 * 1024

#: Redirect hops allowed. Public data APIs use at most one or two.
MAX_REDIRECTS = 3

#: Statuses worth trying again. 429 is rate limiting; 5xx is the service.
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})


def default_user_agent() -> str:
    """Return the User-Agent to send.

    ``PHARMTRACE_USER_AGENT`` is honoured because every service PharmTrace talks
    to asks clients to identify themselves, and some throttle by User-Agent. The
    variable was documented in ``.env.example`` from the first release but was
    never actually read; it is now.

    Non-printable characters are stripped, since a newline in a header value is
    a header-injection primitive.
    """
    from pharmtrace import __version__

    fallback = (
        f"PharmTrace/{__version__} (research software; "
        "+https://github.com/TheResearchProfessor/pharmtrace)"
    )
    override = os.getenv("PHARMTRACE_USER_AGENT", "").strip()
    if not override:
        return fallback
    cleaned = "".join(c for c in override if c.isprintable())[:200].strip()
    return cleaned or fallback


DEFAULT_RETRIES = 3
BACKOFF_BASE_S = 0.5
BACKOFF_CAP_S = 8.0

#: Upper bound on a server-supplied ``Retry-After``. A hostile or broken
#: service must not be able to park the process for an hour.
MAX_RETRY_AFTER_S = 30.0


def make_client(user_agent: str | None = None) -> httpx.Client:
    """Return a configured client. The caller owns closing it."""
    return httpx.Client(
        timeout=DEFAULT_TIMEOUT,
        headers={
            "User-Agent": user_agent or default_user_agent(),
            "Accept": "application/json",
        },
        follow_redirects=True,
        max_redirects=MAX_REDIRECTS,
    )


def _retry_after_seconds(response: httpx.Response) -> float | None:
    raw = response.headers.get("Retry-After")
    if not raw:
        return None
    try:
        return min(max(float(raw.strip()), 0.0), MAX_RETRY_AFTER_S)
    except ValueError:
        # The header may also be an HTTP date; a fixed pause is good enough and
        # avoids trusting an upstream-supplied date to compute a sleep.
        return min(5.0, MAX_RETRY_AFTER_S)


def _sleep_for_attempt(attempt: int, response: httpx.Response | None) -> None:
    hinted = _retry_after_seconds(response) if response is not None else None
    if hinted is not None:
        time.sleep(hinted)
        return
    # Exponential backoff with full jitter, so concurrent callers do not
    # resynchronise onto the same retry instant and re-trigger the rate limit.
    window = min(BACKOFF_BASE_S * (2**attempt), BACKOFF_CAP_S)
    # Jitter only decorrelates retry timing between concurrent callers. It is
    # not a secret and does not need a CSPRNG.
    time.sleep(random.uniform(0.0, window))  # noqa: S311


def _read_bounded(response: httpx.Response, max_bytes: int, source: str) -> bytes:
    """Read a streamed response, refusing to buffer more than ``max_bytes``."""
    declared = response.headers.get("Content-Length")
    if declared is not None:
        try:
            if int(declared) > max_bytes:
                raise ResponseTooLargeError(
                    f"{source} declared a {int(declared)} byte response, over the "
                    f"{max_bytes} byte limit; it was not read.",
                    source=source,
                    status_code=response.status_code,
                )
        except ValueError:
            pass  # Unparseable Content-Length; the streaming check below still applies.

    chunks: list[bytes] = []
    total = 0
    for chunk in response.iter_bytes():
        total += len(chunk)
        if total > max_bytes:
            response.close()
            raise ResponseTooLargeError(
                f"{source} response exceeded the {max_bytes} byte limit and was abandoned.",
                source=source,
                status_code=response.status_code,
            )
        chunks.append(chunk)
    return b"".join(chunks)


def request_bytes(
    client: httpx.Client,
    method: str,
    url: str,
    *,
    source: str,
    params: Mapping[str, Any] | None = None,
    json_body: Any = None,
    data: Mapping[str, Any] | None = None,
    headers: Mapping[str, str] | None = None,
    retries: int = DEFAULT_RETRIES,
    max_bytes: int = MAX_RESPONSE_BYTES,
    not_found_statuses: Iterable[int] = (404,),
) -> bytes:
    """Perform a request and return the body, retrying transient failures.

    Raises :class:`NotFoundError` for the statuses in ``not_found_statuses`` and
    :class:`UpstreamError` for anything else that is not a success, so no
    ``httpx`` exception type escapes into calling code.
    """
    not_found = set(not_found_statuses)
    last_error: Exception | None = None

    for attempt in range(retries + 1):
        response: httpx.Response | None = None
        try:
            request = client.build_request(
                method, url, params=params, json=json_body, data=data, headers=headers
            )
            response = client.send(request, stream=True)

            if response.status_code in not_found:
                response.close()
                raise NotFoundError(
                    f"{source} has no record for this request.",
                    source=source,
                    status_code=response.status_code,
                )

            if response.status_code in RETRY_STATUSES and attempt < retries:
                response.close()
                _sleep_for_attempt(attempt, response)
                continue

            if response.status_code >= 400:
                detail = _safe_detail(response)
                response.close()
                raise UpstreamError(
                    f"{source} returned HTTP {response.status_code}.",
                    source=source,
                    status_code=response.status_code,
                    detail=detail,
                )

            return _read_bounded(response, max_bytes, source)

        except (httpx.TimeoutException, httpx.TransportError) as exc:
            # Includes connection errors, DNS failures and read timeouts.
            last_error = exc
            if response is not None:
                response.close()
            if attempt < retries:
                _sleep_for_attempt(attempt, None)
                continue
            raise UpstreamError(
                f"{source} was unreachable after {retries + 1} attempts: {type(exc).__name__}.",
                source=source,
                detail=str(exc)[:300],
            ) from exc
        except httpx.TooManyRedirects as exc:
            if response is not None:
                response.close()
            raise UpstreamError(
                f"{source} redirected more than {MAX_REDIRECTS} times; the request was abandoned.",
                source=source,
                detail=str(exc)[:300],
            ) from exc
        finally:
            if response is not None and not response.is_closed:
                response.close()

    # Exhausted retries on a retryable status.
    raise UpstreamError(
        f"{source} kept returning a retryable error after {retries + 1} attempts.",
        source=source,
        detail=str(last_error)[:300] if last_error else None,
    )


def _safe_detail(response: httpx.Response) -> str | None:
    """Read a small slice of an error body, for diagnostics only."""
    try:
        body = _read_bounded(response, 4096, "error body")
    except Exception:
        return None
    text = body.decode("utf-8", errors="replace").strip()
    return text[:300] or None


def request_json(
    client: httpx.Client,
    method: str,
    url: str,
    *,
    source: str,
    **kwargs: Any,
) -> Any:
    """Perform a request and parse the body as JSON.

    A service that answers 200 with HTML -- a captive portal, a proxy error
    page, a maintenance notice -- is an upstream failure, not a parse bug in
    the caller, so the :class:`ValueError` from the decoder is translated.
    """
    import json

    body = request_bytes(client, method, url, source=source, **kwargs)
    try:
        return json.loads(body)
    except ValueError as exc:
        preview = body[:200].decode("utf-8", errors="replace")
        raise UpstreamError(
            f"{source} returned a body that is not valid JSON.",
            source=source,
            detail=preview,
        ) from exc
