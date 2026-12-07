"""Client-side pacing for NCBI and PubChem, and the NCBI_EMAIL notice.

NCBI blocks addresses that exceed its published limit, and a PubMed search is
two requests back to back, so a loop over queries would trip it without pacing.
"""

import logging

import httpx

from pharmtrace.clients.ratelimit import MinIntervalLimiter
from pharmtrace.tools import pubchem, pubmed


class FakeClock:
    def __init__(self) -> None:
        self.now = 100.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def client_for(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_first_call_does_not_wait():
    clock = FakeClock()
    limiter = MinIntervalLimiter(0.34, clock=clock, sleep=clock.sleep)
    assert limiter.wait() == 0.0
    assert clock.sleeps == []


def test_back_to_back_calls_are_spaced_by_the_interval():
    clock = FakeClock()
    limiter = MinIntervalLimiter(0.34, clock=clock, sleep=clock.sleep)
    for _ in range(4):
        limiter.wait()
    assert clock.sleeps == [0.34, 0.34, 0.34]


def test_elapsed_time_counts_toward_the_interval():
    clock = FakeClock()
    limiter = MinIntervalLimiter(0.34, clock=clock, sleep=clock.sleep)
    limiter.wait()
    clock.now += 0.30
    limiter.wait()
    assert len(clock.sleeps) == 1
    assert abs(clock.sleeps[0] - 0.04) < 1e-9


def test_no_wait_after_a_long_gap():
    clock = FakeClock()
    limiter = MinIntervalLimiter(0.34, clock=clock, sleep=clock.sleep)
    limiter.wait()
    clock.now += 5.0
    assert limiter.wait() == 0.0


def test_a_sleep_that_does_not_advance_the_clock_still_spaces_calls():
    # The conftest limiters use a no-op sleep; the slot bookkeeping must not
    # collapse to "no spacing" just because the clock did not move.
    clock = FakeClock()
    limiter = MinIntervalLimiter(0.5, clock=clock, sleep=lambda _s: None)
    assert limiter.wait() == 0.0
    assert limiter.wait() == 0.5
    assert limiter.wait() == 1.0  # third call is two slots after the first


def test_ncbi_interval_respects_the_published_limits(monkeypatch):
    assert pubmed._ncbi_interval() >= 1 / 3  # 3 requests/second without a key
    monkeypatch.setenv("NCBI_API_KEY", "k")
    assert 1 / 10 <= pubmed._ncbi_interval() < 1 / 3  # 10/second with one


def test_pubchem_interval_respects_the_published_limit():
    assert pubchem.PUBCHEM_INTERVAL_S >= 1 / 5


def test_every_pubmed_request_goes_through_the_limiter(monkeypatch):
    calls = []

    class Counting:
        def wait(self) -> float:
            calls.append(1)
            return 0.0

    monkeypatch.setattr(pubmed, "NCBI_LIMITER", Counting())

    def handler(request):
        if "esearch.fcgi" in request.url.path:
            return httpx.Response(200, json={"esearchresult": {"idlist": ["1", "2"]}})
        return httpx.Response(200, json={"result": {"1": {}, "2": {}}})

    pubmed.search("x", client=client_for(handler))
    assert len(calls) == 2  # esearch and esummary


def test_missing_ncbi_email_is_logged_once(caplog):
    def handler(request):
        return httpx.Response(200, json={"esearchresult": {"idlist": []}})

    with caplog.at_level(logging.WARNING, logger="pharmtrace.tools.pubmed"):
        pubmed.search("x", client=client_for(handler))
        pubmed.search("y", client=client_for(handler))
    notices = [r for r in caplog.records if "NCBI_EMAIL is not set" in r.getMessage()]
    assert len(notices) == 1


def test_no_notice_when_ncbi_email_is_set(caplog, monkeypatch):
    monkeypatch.setenv("NCBI_EMAIL", "lab@example.org")

    def handler(request):
        return httpx.Response(200, json={"esearchresult": {"idlist": []}})

    with caplog.at_level(logging.WARNING, logger="pharmtrace.tools.pubmed"):
        result = pubmed.search("x", client=client_for(handler))
    assert not [r for r in caplog.records if "NCBI_EMAIL" in r.getMessage()]
    # And it never becomes a result warning, which is reserved for data limits.
    assert not any("NCBI_EMAIL" in w for w in result.warnings)
