from datetime import UTC, datetime


def utc_now() -> datetime:
    """Return an aware UTC timestamp for provenance records."""
    return datetime.now(UTC)
