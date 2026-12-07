import httpx

DEFAULT_TIMEOUT = httpx.Timeout(20.0, connect=10.0)


def make_client(user_agent: str = "PharmTrace/0.1.0 (research software)") -> httpx.Client:
    return httpx.Client(
        timeout=DEFAULT_TIMEOUT,
        headers={"User-Agent": user_agent, "Accept": "application/json"},
        follow_redirects=True,
    )
