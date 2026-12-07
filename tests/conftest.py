"""Shared fixtures.

The suite is offline by design: every external service is replaced with an
``httpx.MockTransport``, so a red run means this code broke, not that NCBI was
slow.
"""

import pytest

from pharmtrace.clients import http as http_client


@pytest.fixture
def no_backoff(monkeypatch):
    """Remove retry sleeps so retry behaviour can be asserted without waiting."""
    monkeypatch.setattr(http_client.time, "sleep", lambda _seconds: None)


@pytest.fixture(autouse=True)
def _clean_environment(monkeypatch):
    """Keep ambient configuration out of the tests.

    Without this, a developer with NCBI_API_KEY exported gets different request
    parameters than CI does, and the PubMed parameter assertions pass or fail
    depending on whose shell ran them.
    """
    for name in ("NCBI_EMAIL", "NCBI_API_KEY", "PHARMTRACE_USER_AGENT", "VINA_EXE"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def _no_rate_limit_waits(monkeypatch):
    """Give each test fresh limiters that never sleep, and reset the once-only
    NCBI_EMAIL notice, so pacing neither slows the suite nor leaks between tests.
    Tests of the pacing itself build their own limiter with a fake clock.
    """
    from pharmtrace.clients.ratelimit import MinIntervalLimiter
    from pharmtrace.tools import pubchem, pubmed

    monkeypatch.setattr(
        pubmed, "NCBI_LIMITER", MinIntervalLimiter(pubmed._ncbi_interval, sleep=lambda _s: None)
    )
    monkeypatch.setattr(
        pubchem,
        "PUBCHEM_LIMITER",
        MinIntervalLimiter(pubchem.PUBCHEM_INTERVAL_S, sleep=lambda _s: None),
    )
    monkeypatch.setattr(pubmed, "_email_notice_given", False)
