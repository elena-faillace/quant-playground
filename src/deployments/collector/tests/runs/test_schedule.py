"""Tests for the schedule: a local time of day on some weekdays, answered in UTC."""

from datetime import datetime, timedelta, timezone

import pytest
from collector_marketdata.runs.schedule import (
    describe,
    latest_run_before,
    next_check,
    next_run_after,
    parse_schedule,
    run_is_due,
)

WEEKDAYS_AT_2330 = parse_schedule('23:30', 'mon,tue,wed,thu,fri', 'Europe/London')


def utc(year, month, day, hour=0, minute=0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=timezone.utc)


# Reference days: Friday 2026-12-11, Saturday 12-12, Monday 12-14, Tuesday 12-15 (winter, London = UTC).

def test_the_next_run_is_later_today_if_it_has_not_happened_yet():
    assert next_run_after(WEEKDAYS_AT_2330, utc(2026, 12, 11, 10, 0)) == utc(2026, 12, 11, 23, 30)


def test_the_next_run_after_friday_night_is_monday():
    assert next_run_after(WEEKDAYS_AT_2330, utc(2026, 12, 11, 23, 30)) == utc(2026, 12, 14, 23, 30)


def test_in_summer_2330_london_is_2230_utc():
    assert next_run_after(WEEKDAYS_AT_2330, utc(2026, 7, 1, 12, 0)) == utc(2026, 7, 1, 22, 30)


def test_the_run_stays_at_2330_london_when_the_clocks_change():
    friday_before = next_run_after(WEEKDAYS_AT_2330, utc(2026, 10, 23, 12, 0))     # BST: UTC+1
    monday_after = next_run_after(WEEKDAYS_AT_2330, utc(2026, 10, 24, 12, 0))      # clocks went back on Oct 25: UTC+0

    assert friday_before == utc(2026, 10, 23, 22, 30)
    assert monday_after == utc(2026, 10, 26, 23, 30)


def test_answers_are_always_utc():
    assert next_run_after(WEEKDAYS_AT_2330, utc(2026, 7, 1, 12, 0)).utcoffset() == timedelta(0)


def test_the_latest_run_before_a_weekday_morning_is_the_night_before():
    assert latest_run_before(WEEKDAYS_AT_2330, utc(2026, 12, 15, 8, 0)) == utc(2026, 12, 14, 23, 30)


def test_the_latest_run_before_a_weekend_or_monday_morning_is_friday_night():
    friday_night = utc(2026, 12, 11, 23, 30)

    assert latest_run_before(WEEKDAYS_AT_2330, utc(2026, 12, 12, 10, 0)) == friday_night
    assert latest_run_before(WEEKDAYS_AT_2330, utc(2026, 12, 14, 9, 0)) == friday_night


def test_a_run_due_exactly_now_counts_as_the_latest():
    assert latest_run_before(WEEKDAYS_AT_2330, utc(2026, 12, 14, 23, 30)) == utc(2026, 12, 14, 23, 30)


def test_a_run_is_due_on_the_very_first_start():
    assert run_is_due(WEEKDAYS_AT_2330, None, utc(2026, 12, 15, 8, 0))


def test_no_run_is_due_when_friday_ran_and_it_is_now_saturday():
    assert not run_is_due(WEEKDAYS_AT_2330, utc(2026, 12, 11, 23, 30), utc(2026, 12, 12, 10, 0))


def test_a_run_is_due_when_monday_night_was_missed():
    ran_friday = utc(2026, 12, 11, 23, 30)

    assert run_is_due(WEEKDAYS_AT_2330, ran_friday, utc(2026, 12, 15, 8, 0))


def test_a_manual_run_after_the_scheduled_time_counts_as_done():
    assert not run_is_due(WEEKDAYS_AT_2330, utc(2026, 12, 15, 7, 0), utc(2026, 12, 15, 8, 0))


def test_the_log_line_shows_utc_and_the_local_time():
    assert describe(WEEKDAYS_AT_2330, utc(2026, 7, 1, 22, 30)) == '2026-07-01 22:30 UTC (23:30 Europe/London)'


@pytest.mark.parametrize('time_text, days_text, zone, complaint', [
    ('25:00', 'mon', 'Europe/London', 'SCHEDULE_TIME'),
    ('23:30', 'monday', 'Europe/London', 'SCHEDULE_DAYS'),
    ('23:30', '', 'Europe/London', 'SCHEDULE_DAYS'),
    ('23:30', 'mon', 'Mars/Olympus', 'SCHEDULE_TIMEZONE'),
])
def test_a_bad_setting_says_which_one_to_fix(time_text, days_text, zone, complaint):
    with pytest.raises(ValueError, match=complaint):
        parse_schedule(time_text, days_text, zone)


def test_a_run_that_is_not_done_is_tried_again_in_an_hour():
    assert next_check(WEEKDAYS_AT_2330, utc(2026, 12, 11, 10, 0), latest_run_is_due=True) == utc(2026, 12, 11, 11, 0)


def test_a_run_that_is_not_done_waits_for_the_scheduled_time_if_that_comes_first():
    assert next_check(WEEKDAYS_AT_2330, utc(2026, 12, 11, 23, 0), latest_run_is_due=True) == utc(2026, 12, 11, 23, 30)


def test_a_done_run_sleeps_until_the_next_scheduled_time():
    assert next_check(WEEKDAYS_AT_2330, utc(2026, 12, 11, 10, 0), latest_run_is_due=False) == utc(2026, 12, 11, 23, 30)


def test_a_done_run_on_friday_night_sleeps_through_the_weekend():
    assert next_check(WEEKDAYS_AT_2330, utc(2026, 12, 12, 0, 5), latest_run_is_due=False) == utc(2026, 12, 14, 23, 30)
