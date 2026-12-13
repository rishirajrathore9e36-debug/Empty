"""The calendar file reader: strict about what it accepts, and open about what it refused."""
import os
import time
from datetime import timedelta

import pytest

from goldterm.macro.providers.calendar_file import CalendarFileProvider, parse_calendar_text, parse_time
from goldterm.macro.types import OK, STALE, UNAVAILABLE, MacroError

from macro_helpers import NOW, at

HEADER = "release_time_utc,name,impact,category,actual,forecast,previous,unit,country\n"


def write(tmp_path, text, name="calendar.csv", age_days=0):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    stamp = (NOW - timedelta(days=age_days)).timestamp()
    os.utime(path, (stamp, stamp))
    return path


def test_a_good_file_is_read_in_full(tmp_path):
    path = write(tmp_path, HEADER +
                 "2026-12-10T13:30:00Z,CPI m/m,high,cpi,0.4,0.3,0.2,% m/m,US\n"
                 "2026-12-11T08:30:00-05:00,PPI m/m,medium,ppi,,0.2,0.1,% m/m,US\n")
    data = CalendarFileProvider(str(path)).load(NOW)
    assert data.state == OK and data.rejected == () and data.reason is None
    assert [e.name for e in data.events] == ["CPI m/m", "PPI m/m"]
    cpi, ppi = data.events
    assert (cpi.actual, cpi.forecast, cpi.previous, cpi.unit, cpi.country) == (0.4, 0.3, 0.2, "% m/m", "US")
    assert cpi.release_time == at("2026-12-10 13:30")                             # Z is UTC
    assert ppi.actual is None and ppi.release_time == at("2026-12-11 13:30")      # 08:30 at UTC-5
    assert data.source == "calendar file calendar.csv"
    assert data.covers_until == at("2026-12-11 13:30")


def test_columns_may_come_in_any_order_and_extra_columns_are_ignored(tmp_path):
    path = write(tmp_path, "impact,name,notes,release_time_utc\nhigh,Fed decision,why not,2026-12-16T19:00:00Z\n")
    data = CalendarFileProvider(str(path)).load(NOW)
    assert data.state == OK and data.events[0].category == "other"


def test_a_time_without_a_zone_is_refused_with_its_line_number(tmp_path):
    path = write(tmp_path, HEADER + "2026-12-10 13:30,CPI m/m,high,cpi,,,,,\n2026-12-10T14:30:00Z,PPI,high,ppi,,,,,\n")
    data = CalendarFileProvider(str(path)).load(NOW)
    assert [e.name for e in data.events] == ["PPI"]
    assert data.rejected[0][0] == 2 and "no time zone" in data.rejected[0][1]


@pytest.mark.parametrize("row,why", [
    ("not a time,CPI,high,cpi,,,,,", "not an ISO 8601"),
    ("2026-12-10T13:30:00Z,,high,cpi,,,,,", "name is empty"),
    ("2026-12-10T13:30:00Z,CPI,huge,cpi,,,,,", "impact"),
    ("2026-12-10T13:30:00Z,CPI,,cpi,,,,,", "impact"),
    ("2026-12-10T13:30:00Z,CPI,high,inflation,,,,,", "must be one of: fed_rate"),
    ("2026-12-10T13:30:00Z,CPI,high,cpi,0.4%,,,,", "plain number"),
    ("2026-12-10T13:30:00Z,CPI,high,cpi,nan,,,,", "actual 'nan' is not a finite number"),
    ("2026-12-10T13:30:00Z,CPI,high,cpi,,inf,,,", "forecast 'inf' is not a finite number"),
    ("2026-12-10T13:30:00Z,CPI,high,cpi,,,,,,extra,values", "more values"),
])
def test_each_kind_of_bad_row_is_rejected_with_a_reason(tmp_path, row, why):
    path = write(tmp_path, HEADER + row + "\n2026-12-10T15:00:00Z,Good,low,other,,,,,\n")
    data = CalendarFileProvider(str(path)).load(NOW)
    assert [e.name for e in data.events] == ["Good"]
    assert len(data.rejected) == 1 and data.rejected[0][0] == 2 and why in data.rejected[0][1]


def test_unknown_is_not_a_valid_impact_in_a_file():
    events, rejected = parse_calendar_text(HEADER + "2026-12-10T13:30:00Z,CPI,unknown,cpi,,,,,\n")
    assert events == [] and "impact" in rejected[0][1]


def test_a_file_at_exactly_the_age_limit_is_still_current(tmp_path):
    path = write(tmp_path, HEADER + "2026-12-10T13:30:00Z,CPI,high,cpi,,,,,\n", age_days=7)
    assert CalendarFileProvider(str(path), max_age_days=7).load(NOW).state == OK
    older = write(tmp_path, HEADER + "2026-12-10T13:30:00Z,CPI,high,cpi,,,,,\n", name="older.csv", age_days=8)
    assert CalendarFileProvider(str(older), max_age_days=7).load(NOW).state == STALE


def test_a_file_larger_than_two_megabytes_is_not_read(tmp_path):
    path = write(tmp_path, HEADER + "2026-12-10T13:30:00Z,CPI,high,cpi,,,,,\n" + "#" * 2_000_000)
    data = CalendarFileProvider(str(path)).load(NOW)
    assert data.state == UNAVAILABLE and "larger than 2 MB" in data.reason


def test_a_repeated_release_is_rejected(tmp_path):
    path = write(tmp_path, HEADER + "2026-12-10T13:30:00Z,CPI,high,cpi,,,,,\n2026-12-10T13:30:00Z,cpi,high,cpi,,,,,\n")
    data = CalendarFileProvider(str(path)).load(NOW)
    assert len(data.events) == 1 and "twice" in data.rejected[0][1]


def test_blank_lines_and_a_byte_order_mark_are_fine(tmp_path):
    path = tmp_path / "c.csv"
    path.write_bytes(("﻿" + HEADER + "\n2026-12-10T13:30:00Z,CPI,high,cpi,,,,,\n\n").encode("utf-8"))
    data = CalendarFileProvider(str(path)).load(NOW)
    assert data.state == OK and len(data.events) == 1 and data.rejected == ()


def test_a_missing_header_column_makes_the_whole_calendar_unavailable(tmp_path):
    path = write(tmp_path, "release_time_utc,name\n2026-12-10T13:30:00Z,CPI\n")
    data = CalendarFileProvider(str(path)).load(NOW)
    assert data.state == UNAVAILABLE and "header row must contain" in data.reason and "missing: impact" in data.reason
    assert not data.events


def test_a_file_with_no_readable_rows_is_unavailable_and_says_what_was_wrong(tmp_path):
    path = write(tmp_path, HEADER + "bad,CPI,high,cpi,,,,,\n")
    data = CalendarFileProvider(str(path)).load(NOW)
    assert data.state == UNAVAILABLE and "1 rejected" in data.reason and "line 2" in data.reason


def test_a_missing_file_is_unavailable_and_the_reason_names_only_the_file(tmp_path):
    data = CalendarFileProvider(str(tmp_path / "secret-folder" / "calendar.csv")).load(NOW)
    assert data.state == UNAVAILABLE and "calendar.csv" in data.reason and "secret-folder" not in data.reason


def test_an_empty_file_and_a_binary_file_are_unavailable(tmp_path):
    assert CalendarFileProvider(str(write(tmp_path, ""))).load(NOW).state == UNAVAILABLE
    binary = tmp_path / "b.csv"
    binary.write_bytes(b"\xff\xfe\x00\x81" * 50)
    assert CalendarFileProvider(str(binary)).load(NOW).state == UNAVAILABLE


def test_an_old_file_is_stale_but_still_shown(tmp_path):
    path = write(tmp_path, HEADER + "2026-12-10T13:30:00Z,CPI,high,cpi,,,,,\n", age_days=9)
    data = CalendarFileProvider(str(path), max_age_days=7).load(NOW)
    assert data.state == STALE and "9 days ago" in data.reason and len(data.events) == 1
    assert CalendarFileProvider(str(path), max_age_days=10).load(NOW).state == OK


def test_the_file_is_read_again_only_when_it_changes(tmp_path, monkeypatch):
    path = write(tmp_path, HEADER + "2026-12-10T13:30:00Z,CPI,high,cpi,,,,,\n")
    provider = CalendarFileProvider(str(path))
    calls = []
    real = parse_calendar_text
    monkeypatch.setattr("goldterm.macro.providers.calendar_file.parse_calendar_text",
                        lambda text: calls.append(1) or real(text))
    provider.load(NOW)
    provider.load(NOW)
    assert len(calls) == 1
    path.write_text(HEADER + "2026-12-10T13:30:00Z,CPI,high,cpi,,,,,\n2026-12-11T13:30:00Z,PPI,high,ppi,,,,,\n")
    assert len(provider.load(NOW).events) == 2 and len(calls) == 2


def test_a_file_that_becomes_unreadable_stops_being_served(tmp_path):
    path = write(tmp_path, HEADER + "2026-12-10T13:30:00Z,CPI,high,cpi,,,,,\n")
    provider = CalendarFileProvider(str(path))
    assert provider.load(NOW).state == OK
    path.unlink()
    assert provider.load(NOW).state == UNAVAILABLE


def test_the_reader_never_writes_to_the_file(tmp_path):
    path = write(tmp_path, HEADER + "2026-12-10T13:30:00Z,CPI,high,cpi,,,,,\n")
    before = (path.read_bytes(), path.stat().st_mtime_ns)
    CalendarFileProvider(str(path)).load(NOW)
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before


@pytest.mark.parametrize("text", ["2026-12-10T13:30:00Z", "2026-12-10T13:30:00z", "2026-12-10T13:30:00+00:00",
                                  "2026-12-10T19:00:00+05:30"])
def test_time_formats_that_carry_a_zone_are_accepted(text):
    assert parse_time(text).tzinfo is not None


@pytest.mark.parametrize("text,expected", [("2026-12-10T13:30:00Z", "2026-12-10 13:30"),
                                           ("2026-12-10T13:30:00z", "2026-12-10 13:30"),
                                           ("2026-12-10T19:00:00+05:30", "2026-12-10 13:30"),
                                           ("2026-12-10T08:30:00-05:00", "2026-12-10 13:30")])
def test_times_are_converted_to_utc_exactly(text, expected):
    assert parse_time(text) == at(expected)


@pytest.mark.parametrize("text", ["", "2026-12-10", "2026-12-10T13:30:00", "13:30", "tomorrow"])
def test_time_formats_without_a_zone_or_a_time_are_refused(text):
    with pytest.raises(MacroError):
        parse_time(text)


def test_a_header_only_file_with_the_required_columns_has_no_events(tmp_path):
    data = CalendarFileProvider(str(write(tmp_path, HEADER))).load(NOW)
    assert data.state == UNAVAILABLE
