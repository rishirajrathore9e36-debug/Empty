"""Reads series from the FRED web API (Federal Reserve Bank of St. Louis), standard library only.

Terms of use that shape this file (https://fred.stlouisfed.org/docs/api/terms_of_use.html, read 2026-12-12):
  * each person uses their own free API key (GT_FRED_API_KEY, in the local settings, never in the repository)
  * FRED content may not be stored, cached or archived: this module keeps nothing, and the service holds the
    result in memory only for the refresh interval; nothing from FRED is written to the database or to a file
  * the notice in FRED_NOTICE has to be shown wherever the data is shown
  * FRED content may not be used to train or develop AI or machine-learning systems: it is never given to
    the agent (tests/test_layering.py keeps the agent package from importing this package)

The sandbox this was written in cannot reach the live service, so the parsing is tested against hand-written
replies that follow the documented format. They are labelled as such. See terminal/docs/macro.md.
"""
from __future__ import annotations

import json
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
from datetime import timedelta
from typing import Callable, Dict, Optional, Sequence, Tuple

from ..catalog import SeriesSpec
from ..types import MacroError, Observation, SeriesData, is_finite, unavailable
from .base import classify, redact

API_URL = "https://api.stlouisfed.org/fred/series/observations"
SERIES_PAGE = "https://fred.stlouisfed.org/series/"
SOURCE = "FRED, Federal Reserve Bank of St. Louis"
FRED_NOTICE = ("This product uses the FRED® API but is not endorsed or certified by the "
               "Federal Reserve Bank of St. Louis.")
TERMS_URL = "https://fred.stlouisfed.org/docs/api/terms_of_use.html"
KEY_RE = re.compile(r"^[a-z0-9]{32}$")
MAX_BODY = 2_000_000

# (status, body). A transport failure raises OSError; an HTTP error status is returned, not raised.
Fetcher = Callable[[str, float], Tuple[int, bytes]]


def check_key(key: Optional[str]) -> str:
    if not key or not KEY_RE.match(key):
        raise MacroError("the FRED API key must be 32 lowercase letters and digits")
    return key


def urllib_fetch(url: str, timeout: float) -> Tuple[int, bytes]:
    request = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "goldterm-macro/1"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as reply:  # nosec: the URL is the fixed FRED endpoint
            return reply.status, reply.read(MAX_BODY + 1)
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, exc.read(MAX_BODY + 1)
        finally:
            exc.close()


class FredProvider:
    name = "fred"
    source = SOURCE
    notice = FRED_NOTICE

    def __init__(self, api_key: str, fetcher: Optional[Fetcher] = None, timeout: float = 8.0) -> None:
        self._key = check_key(api_key)
        self._fetch = fetcher or urllib_fetch
        self._timeout = timeout

    # ---- one request
    def _url(self, spec: SeriesSpec) -> str:
        query = urllib.parse.urlencode({"series_id": spec.provider_id, "api_key": self._key, "file_type": "json",
                                        "sort_order": "desc", "limit": spec.history})
        return "%s?%s" % (API_URL, query)

    def _clean(self, text: str) -> str:
        return redact(text, self._key)

    def _error_text(self, status: int, body: bytes) -> str:
        if status == 429:
            return "FRED is rate limiting this key (429); it will be tried again later"
        if status == 404:
            return "FRED does not know this series (404)"
        if status >= 500:
            return "the FRED service reported an error (%d)" % status
        message = ""
        try:
            parsed = json.loads(body.decode("utf-8"))
            if isinstance(parsed, dict) and isinstance(parsed.get("error_message"), str):
                message = parsed["error_message"]
        except (ValueError, UnicodeDecodeError):
            pass
        text = "FRED refused the request (%d)" % status
        if message:
            text += ": " + message.strip()[:160]
        return self._clean(text)

    def fetch_one(self, spec: SeriesSpec, now) -> SeriesData:
        """One series. Never raises: a failure comes back as an unavailable series with a reason."""
        return self._attempt(spec, now)[0]

    def _attempt(self, spec: SeriesSpec, now) -> Tuple[SeriesData, bool]:
        """(data, transport_failed). transport_failed is True when the network itself failed."""
        url_for_people = SERIES_PAGE + spec.provider_id
        try:
            status, body = self._fetch(self._url(spec), self._timeout)
        except (OSError, socket.timeout) as exc:
            inner = getattr(exc, "reason", exc)            # URLError wraps the real cause
            if isinstance(exc, TimeoutError) or isinstance(inner, TimeoutError):
                reason = "FRED did not answer in time"
            else:
                reason = "FRED could not be reached (%s)" % type(inner if isinstance(inner, OSError) else exc).__name__
            return unavailable(spec.id, self._clean(reason), SOURCE, now), True
        except Exception as exc:  # a fetcher that fails in a way nobody planned for still must not break the page
            return unavailable(spec.id, self._clean("the FRED request failed (%s)" % type(exc).__name__),
                               SOURCE, now), True
        if status != 200:
            return unavailable(spec.id, self._error_text(status, body or b""), SOURCE, now), False
        if len(body) > MAX_BODY:
            return unavailable(spec.id, "FRED sent a reply that is too large to read", SOURCE, now), False
        try:
            parsed = json.loads(body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return unavailable(spec.id, "FRED sent a reply that is not valid JSON", SOURCE, now), False
        return self._parse(spec, parsed, now, url_for_people), False

    # ---- the reply
    def _parse(self, spec: SeriesSpec, parsed, now, url_for_people: str) -> SeriesData:
        if not isinstance(parsed, dict):
            return unavailable(spec.id, "FRED sent a reply in an unexpected shape", SOURCE, now)
        if "error_code" in parsed:
            text = parsed.get("error_message") if isinstance(parsed.get("error_message"), str) else "error"
            return unavailable(spec.id, self._clean("FRED reported an error: " + text.strip()[:160]), SOURCE, now)
        rows = parsed.get("observations")
        if not isinstance(rows, list):
            return unavailable(spec.id, "FRED sent a reply without observations", SOURCE, now)
        seen: Dict[str, float] = {}
        skipped = 0
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get("date"), str):
                return unavailable(spec.id, "FRED sent an observation in an unexpected shape", SOURCE, now)
            raw = row.get("value")
            try:
                value = float(raw) if isinstance(raw, str) else None
            except ValueError:
                value = None
            if value is None or not is_finite(value):
                skipped += 1            # FRED writes "." for a day with no value
                continue
            try:
                obs = Observation(row["date"], value)
            except MacroError:
                return unavailable(spec.id, "FRED sent an observation with a date that cannot be read", SOURCE, now)
            if obs.day > now.date() + timedelta(days=1):
                return unavailable(spec.id, "FRED sent an observation dated in the future", SOURCE, now)
            if obs.period in seen:
                return unavailable(spec.id, "FRED sent two observations for the same day", SOURCE, now)
            seen[obs.period] = value
        observations = tuple(Observation(p, v) for p, v in sorted(seen.items()))
        if not observations:
            return unavailable(spec.id, "FRED returned no numeric values for this series", SOURCE, now)
        return classify(spec.id, spec, observations, now, SOURCE, url_for_people, skipped)

    # ---- all series
    def fetch_all(self, specs: Sequence[SeriesSpec], now) -> Dict[str, SeriesData]:
        """Every series in turn. After one transport failure the rest are not attempted: a dead network
        would otherwise cost one timeout per series."""
        out: Dict[str, SeriesData] = {}
        unreachable: Optional[str] = None
        for spec in specs:
            if unreachable is not None:
                out[spec.id] = unavailable(spec.id, "not attempted: " + unreachable, SOURCE, now)
                continue
            data, transport_failed = self._attempt(spec, now)
            out[spec.id] = data
            if transport_failed:
                unreachable = data.reason
        return out
