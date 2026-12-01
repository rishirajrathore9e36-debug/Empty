"""Shared test helpers."""
import re
from datetime import datetime, timedelta, timezone

ADMIN = "unit-test-admin-token-0123456789"
HEADERS = {"X-Admin-Token": ADMIN}


class FakeClock:
    """A clock the test moves by hand, so expiry is tested without sleeping."""

    def __init__(self):
        self.now = datetime(2026, 11, 30, 12, 0, 0, tzinfo=timezone.utc)

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += timedelta(seconds=seconds)


def arm_code_from(caplog):
    """The one-time arm code exists only in the server log. This is how an operator would read it."""
    for record in reversed(caplog.records):
        found = re.search(r"LIVE ARM CODE: ([0-9a-f]{8})", record.getMessage())
        if found:
            return found.group(1)
    raise AssertionError("no arm code was logged")


def all_keys(obj):
    """Every dict key at any depth."""
    found = set()
    if isinstance(obj, dict):
        for key, value in obj.items():
            found.add(key)
            found |= all_keys(value)
    elif isinstance(obj, list):
        for item in obj:
            found |= all_keys(item)
    return found
