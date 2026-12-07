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
