"""Client-side request pacing for services that publish a rate limit.

NCBI asks E-utilities clients to stay under three requests a second without an
API key and ten with one, and PubChem PUG REST under five. A PubMed search is
two requests back to back, so a caller looping over queries from Python can
exceed the limit without meaning to. Exceeding it gets HTTP 429s at best and,
for sustained use, the client's IP blocked -- which for a shared tool means
everyone behind that address.

The limiter spaces calls from this process. It does not coordinate across
processes; run several in parallel and you are responsible for their sum.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable


class MinIntervalLimiter:
    """Block until at least ``interval`` seconds have passed since the last call.

    ``interval`` may be a number or a zero-argument callable, so the spacing can
    depend on configuration read at call time (an API key set after import).
    ``clock`` and ``sleep`` are injectable so tests neither wait nor depend on
    wall time.
    """

    def __init__(
        self,
        interval: float | Callable[[], float],
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._interval = interval
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.Lock()
        self._last: float | None = None

    def interval(self) -> float:
        value = self._interval() if callable(self._interval) else self._interval
        return max(float(value), 0.0)

    def wait(self) -> float:
        """Wait for this caller's turn. Returns the seconds actually slept."""
        with self._lock:
            now = self._clock()
            slept = 0.0
            if self._last is not None:
                remaining = self.interval() - (now - self._last)
                if remaining > 0:
                    self._sleep(remaining)
                    slept = remaining
                    now = self._clock()
            # Record the later of the real clock and the planned slot, so an
            # injected sleep that does not advance the clock still spaces calls.
            planned = (self._last + self.interval()) if self._last is not None else now
            self._last = max(now, planned)
            return slept
