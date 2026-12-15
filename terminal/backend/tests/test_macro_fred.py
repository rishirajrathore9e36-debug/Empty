"""The FRED reader, tested with replies written by hand to follow the documented format
(https://fred.stlouisfed.org/docs/api/fred/series_observations.html, read 2026-12-12).

They are NOT recordings of the live service: the sandbox this was built in cannot reach it. The first run against
the real service, with a real key, is the true test of the live wiring (terminal/docs/macro.md says how).
"""
import http.server
import json
import socket
import threading
import urllib.error

import pytest

from goldterm.macro.catalog import BY_ID, SERIES
from goldterm.macro.providers.fred import (API_URL, FRED_NOTICE, KEY_RE, FredProvider, check_key, urllib_fetch)
from goldterm.macro.types import OK, STALE, UNAVAILABLE, MacroError

from macro_helpers import NOW

KEY = "abcdef0123456789abcdef0123456789"
assert KEY_RE.match(KEY)


def reply(*rows, **extra):
    body = {"realtime_start": "2026-12-10", "realtime_end": "2026-12-10", "observation_start": "1776-07-04",
            "observation_end": "9999-12-31", "units": "lin", "output_type": 1, "file_type": "json",
            "order_by": "observation_date", "sort_order": "desc", "count": len(rows), "offset": 0, "limit": 60,
            "observations": [{"realtime_start": "2026-12-10", "realtime_end": "2026-12-10", "date": d, "value": v}
                             for d, v in rows]}
    body.update(extra)
    return 200, json.dumps(body).encode()


class Fake:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.urls = []

    def __call__(self, url, timeout):
        self.urls.append((url, timeout))
        item = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(item, Exception):
            raise item
        return item


def fetch(fake, series="real10y", timeout=8.0):
    return FredProvider(KEY, fake, timeout).fetch_one(BY_ID[series], NOW)


GOOD = reply(("2026-12-09", "1.85"), ("2026-12-08", "1.90"), ("2026-12-07", "."), ("2026-12-04", "1.95"))


def test_the_request_asks_for_the_documented_fields_and_nothing_else():
    fake = Fake(GOOD)
    fetch(fake, "real10y")
    url, timeout = fake.urls[0]
    assert url.startswith(API_URL + "?") and timeout == 8.0
    query = dict(p.split("=") for p in url.split("?")[1].split("&"))
    assert query == {"series_id": "DFII10", "api_key": KEY, "file_type": "json", "sort_order": "desc", "limit": "60"}


def test_a_good_reply_becomes_oldest_first_numbers_and_dots_are_counted_not_used():
    data = fetch(Fake(GOOD))
    assert data.state == OK and data.skipped == 1
    assert [(o.period, o.value) for o in data.observations] == [("2026-12-04", 1.95), ("2026-12-08", 1.9),
                                                                ("2026-12-09", 1.85)]
    assert data.source.startswith("FRED") and data.source_url == "https://fred.stlouisfed.org/series/DFII10"
    assert KEY not in repr(data) and data.fetched_at == NOW


def test_an_old_newest_value_makes_the_series_stale_using_its_own_limit():
    old = fetch(Fake(reply(("2026-11-20", "1.9"))), "real10y")                 # 20 days, limit 7
    assert old.state == STALE and "20 days old" in old.reason
    monthly = fetch(Fake(reply(("2026-10-01", "320.1"))), "cpi")               # 70 days, limit 90
    assert monthly.state == OK


def test_monthly_and_quarterly_limits_cover_the_gap_between_releases_and_no_more():
    # A monthly value is dated the first of its month and the next one arrives about 75 days later, so 90 is the
    # limit; a quarterly one is dated the first day of its quarter and the next arrives about 210 days later.
    assert fetch(Fake(reply(("2026-09-11", "320.1"))), "cpi").state == OK       # 90 days old
    stale = fetch(Fake(reply(("2026-09-10", "320.1"))), "cpi")                  # 91 days old
    assert stale.state == STALE and "91 days old" in stale.reason
    assert fetch(Fake(reply(("2026-05-04", "24000"))), "gdp").state == OK       # 220 days old
    assert fetch(Fake(reply(("2026-05-03", "24000"))), "gdp").state == STALE    # 221 days old


@pytest.mark.parametrize("value", [".", "", "n/a", "nan", "inf", "-inf", "NaN"])
def test_values_that_are_not_finite_numbers_are_dropped(value):
    data = fetch(Fake(reply(("2026-12-09", "1.85"), ("2026-12-08", value))))
    assert [o.value for o in data.observations] == [1.85] and data.skipped == 1


def test_a_reply_with_only_dots_is_unavailable_not_an_empty_success():
    data = fetch(Fake(reply(("2026-12-09", "."), ("2026-12-08", "."))))
    assert data.state == UNAVAILABLE and "no numeric values" in data.reason and not data.observations


@pytest.mark.parametrize("status,body,text", [
    (400, {"error_code": 400, "error_message": "Bad Request.  The value for variable api_key is not registered."},
     "api_key is not registered"),
    (404, {"error_code": 404, "error_message": "Not Found"}, "404"),
    (429, {"error_code": 429, "error_message": "Too Many Requests"}, "rate limiting"),
    (500, {"error_code": 500, "error_message": "Internal Server Error"}, "error (500)"),
    (423, {"error_code": 423, "error_message": "Locked"}, "refused the request (423)"),
])
def test_http_errors_become_unavailable_with_a_plain_reason(status, body, text):
    data = fetch(Fake((status, json.dumps(body).encode())))
    assert data.state == UNAVAILABLE and text in data.reason


def test_the_key_is_removed_from_an_error_message_that_repeats_it():
    body = {"error_code": 400, "error_message": "Bad Request. api_key %s is not valid." % KEY}
    data = fetch(Fake((400, json.dumps(body).encode())))
    assert KEY not in data.reason and "***" in data.reason


def test_the_key_never_appears_in_any_failure_text():
    failures = [OSError("could not connect to https://api.stlouisfed.org/?api_key=" + KEY),
                socket.timeout("timed out " + KEY),
                RuntimeError("boom " + KEY)]
    for exc in failures:
        data = fetch(Fake(exc))
        assert data.state == UNAVAILABLE and KEY not in data.reason and KEY not in repr(data)
    for status in (400, 401, 403, 404, 429, 500, 503):
        data = fetch(Fake((status, ("junk " + KEY).encode())))
        assert KEY not in data.reason


def test_the_key_is_not_in_the_provider_repr_or_the_public_link():
    provider = FredProvider(KEY, Fake(GOOD))
    assert KEY not in repr(provider) and KEY not in str(provider.__dict__.get("name"))
    assert KEY not in fetch(Fake(GOOD)).source_url


@pytest.mark.parametrize("exc,text", [(socket.timeout("t"), "did not answer in time"),
                                      (urllib.error.URLError(TimeoutError("t")), "did not answer in time"),
                                      (urllib.error.URLError(ConnectionRefusedError("x")), "could not be reached (ConnectionRefusedError)"),
                                      (ConnectionResetError("x"), "could not be reached (ConnectionResetError)"),
                                      (OSError("x"), "could not be reached (OSError)"),
                                      (ValueError("x"), "request failed (ValueError)")])
def test_transport_failures_are_unavailable(exc, text):
    data = fetch(Fake(exc))
    assert data.state == UNAVAILABLE and text in data.reason


@pytest.mark.parametrize("body,text", [
    (b"not json", "not valid JSON"),
    (b"\xff\xfe", "not valid JSON"),
    (b"[]", "unexpected shape"),
    (b'{"observations": "nope"}', "without observations"),
    (b'{"count": 0}', "without observations"),
    (b'{"error_code": 400, "error_message": "bad"}', "reported an error"),
    (b'{"observations": [1]}', "unexpected shape"),
    (b'{"observations": [{"value": "1.0"}]}', "unexpected shape"),
    (b'{"observations": [{"date": "yesterday", "value": "1.0"}]}', "date that cannot be read"),
    (b'{"observations": []}', "no numeric values"),
])
def test_malformed_replies_are_unavailable(body, text):
    data = fetch(Fake((200, body)))
    assert data.state == UNAVAILABLE and text in data.reason


def test_a_future_dated_observation_makes_the_whole_series_unavailable():
    data = fetch(Fake(reply(("2026-12-20", "1.9"), ("2026-12-09", "1.85"))))
    assert data.state == UNAVAILABLE and "future" in data.reason
    tomorrow = fetch(Fake(reply(("2026-12-11", "1.9"), ("2026-12-09", "1.85"))))
    assert tomorrow.state == OK


def test_two_values_for_one_day_are_refused():
    data = fetch(Fake(reply(("2026-12-09", "1.9"), ("2026-12-09", "1.85"))))
    assert data.state == UNAVAILABLE and "same day" in data.reason


def test_an_oversized_reply_is_refused():
    data = fetch(Fake((200, b"x" * 2_000_001)))
    assert data.state == UNAVAILABLE and "too large" in data.reason


def test_after_one_network_failure_the_rest_are_not_attempted():
    fake = Fake(OSError("down"))
    out = FredProvider(KEY, fake).fetch_all(SERIES, NOW)
    assert len(fake.urls) == 1 and set(out) == {s.id for s in SERIES}
    assert all(d.state == UNAVAILABLE for d in out.values())
    assert sum("not attempted" in d.reason for d in out.values()) == len(SERIES) - 1


def test_an_http_error_on_one_series_does_not_stop_the_others():
    fake = Fake((404, b"{}"), GOOD)
    out = FredProvider(KEY, fake).fetch_all(SERIES[:3], NOW)
    assert len(fake.urls) == 3
    assert out[SERIES[0].id].state == UNAVAILABLE and out[SERIES[1].id].state == OK


def test_every_series_asks_for_its_own_id_and_history_length():
    fake = Fake(GOOD)
    FredProvider(KEY, fake).fetch_all(SERIES, NOW)
    asked = [dict(p.split("=") for p in u.split("?")[1].split("&")) for u, _ in fake.urls]
    assert [(q["series_id"], int(q["limit"])) for q in asked] == [(s.provider_id, s.history) for s in SERIES]


@pytest.mark.parametrize("key", [None, "", "short", KEY.upper(), KEY + "0", KEY[:-1] + "!", " " + KEY])
def test_a_malformed_key_is_refused_and_not_echoed(key):
    with pytest.raises(MacroError) as err:
        FredProvider(key)
    assert KEY not in str(err.value) and "32" in str(err.value)
    with pytest.raises(MacroError):
        check_key(key)


def test_the_notice_carries_the_required_wording():
    assert FRED_NOTICE == ("This product uses the FRED® API but is not endorsed or certified by the "
                           "Federal Reserve Bank of St. Louis.")
    assert FredProvider(KEY, Fake(GOOD)).notice == FRED_NOTICE


# ----------------------------------------------------------------- the real transport, against a local server
class _Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        code = 400 if "bad" in self.path else 200
        body = json.dumps({"error_code": 400, "error_message": "nope"} if code == 400 else {"ok": True}).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture
def local_server(monkeypatch):
    for name in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "all_proxy", "ALL_PROXY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    server = http.server.HTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield "http://127.0.0.1:%d" % server.server_address[1]
    server.shutdown()
    server.server_close()


def test_the_real_transport_returns_status_and_body_for_ok_and_for_errors(local_server):
    assert urllib_fetch(local_server + "/fine", 5.0) == (200, b'{"ok": true}')
    status, body = urllib_fetch(local_server + "/bad", 5.0)
    assert status == 400 and json.loads(body)["error_message"] == "nope"


def test_the_real_transport_raises_oserror_when_nothing_listens():
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    with pytest.raises(OSError):
        urllib_fetch("http://127.0.0.1:%d/x" % port, 2.0)


def test_the_age_limit_is_inclusive():
    # the limit for DFII10 is 7 days and NOW is 2026-12-10: a value from the 3rd is exactly 7 days old
    assert fetch(Fake(reply(("2026-12-03", "1.9")))).state == OK
    assert fetch(Fake(reply(("2026-12-02", "1.9")))).state == STALE
