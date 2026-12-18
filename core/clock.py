"""Single source of 'now'. SQLite stores naive datetimes, so we use naive UTC everywhere."""
from datetime import datetime, timezone


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)
