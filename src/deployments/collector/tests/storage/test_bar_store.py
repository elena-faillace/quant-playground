"""Tests for the bar store: the file layer that makes nightly runs safe to repeat."""

from datetime import date, datetime, timedelta, timezone

import polars as pl
import pytest
from collector_marketdata.storage.bar_store import (
    bar_file_path,
    read_bars,
    summarise_store,
    validate_bars,
    write_bars,
)
from collector_marketdata.storage.schemas import BAR_SCHEMAS

CON_ID = 756733
NIGHT_ONE = datetime(2026, 11, 27, 22, 30, tzinfo=timezone.utc)
NIGHT_TWO = NIGHT_ONE + timedelta(days=3)


def daily_bars(first_day: date, days: int, fetched_at: datetime, con_id: int = CON_ID) -> pl.DataFrame:
    """Build `days` consecutive daily bars starting on `first_day`."""
    dates = [first_day + timedelta(days=offset) for offset in range(days)]
    return pl.DataFrame(
        {
            'conId': [con_id] * days,
            'date': dates,
            'open': [100.0] * days,
            'high': [101.0] * days,
            'low': [99.0] * days,
            'close': [100.5] * days,
            'volume': [1000.0] * days,
            'wap': [100.2] * days,
            'bar_count': [10] * days,
            'what_to_show': ['TRADES'] * days,
            'fetched_at': [fetched_at] * days,
        },
        schema=BAR_SCHEMAS['1d'],
    )


def minute_bars(first_minute: datetime, minutes: int, fetched_at: datetime, con_id: int = CON_ID) -> pl.DataFrame:
    """Build `minutes` consecutive one-minute bars starting at `first_minute`."""
    times = [first_minute + timedelta(minutes=offset) for offset in range(minutes)]
    return pl.DataFrame(
        {
            'conId': [con_id] * minutes,
            'ts': times,
            'open': [100.0] * minutes,
            'high': [101.0] * minutes,
            'low': [99.0] * minutes,
            'close': [100.5] * minutes,
            'volume': [10.0] * minutes,
            'wap': [100.2] * minutes,
            'bar_count': [3] * minutes,
            'what_to_show': ['TRADES'] * minutes,
            'fetched_at': [fetched_at] * minutes,
        },
        schema=BAR_SCHEMAS['1min'],
    )


def stored_daily_bars(data_root) -> pl.DataFrame:
    return read_bars(data_root, '1d', con_ids=[CON_ID]).collect().sort('date')


def test_bars_survive_a_write_and_read(tmp_path):
    bars = daily_bars(date(2026, 11, 23), 5, NIGHT_ONE)

    write_bars(bars, '1d', tmp_path)

    assert stored_daily_bars(tmp_path).drop('conId').equals(bars.drop('conId'))


def test_writing_the_same_bars_twice_changes_nothing(tmp_path):
    bars = daily_bars(date(2026, 11, 23), 5, NIGHT_ONE)

    write_bars(bars, '1d', tmp_path)
    second_write = write_bars(bars, '1d', tmp_path)

    assert second_write[0].rows_before == second_write[0].rows_after == 5
    assert stored_daily_bars(tmp_path).height == 5


def test_a_second_night_adds_new_days_and_refreshes_only_the_overlap(tmp_path):
    first_night = daily_bars(date(2026, 11, 23), 5, NIGHT_ONE)    # Nov 23 - 27
    second_night = daily_bars(date(2026, 11, 26), 5, NIGHT_TWO)   # Nov 26 - Nov 30

    write_bars(first_night, '1d', tmp_path)
    write_bars(second_night, '1d', tmp_path)

    stored = stored_daily_bars(tmp_path)
    assert stored['date'].to_list() == [date(2026, 11, 23) + timedelta(days=n) for n in range(8)]
    fetched_on_night_two = stored.filter(pl.col('fetched_at') == NIGHT_TWO)['date'].to_list()
    assert fetched_on_night_two == [date(2026, 11, d) for d in (26, 27, 28, 29, 30)]
    assert stored.filter(pl.col('fetched_at') == NIGHT_ONE).height == 3   # Nov 23, 24, 25 untouched


def test_bars_spanning_two_years_are_split_into_two_files(tmp_path):
    bars = daily_bars(date(2026, 12, 30), 4, NIGHT_ONE)    # Dec 30, Dec 31, Jan 1, Jan 2

    writes = write_bars(bars, '1d', tmp_path)

    assert {write.path for write in writes} == {
        bar_file_path(tmp_path, '1d', CON_ID, 2026),
        bar_file_path(tmp_path, '1d', CON_ID, 2027),
    }
    assert stored_daily_bars(tmp_path).height == 4


def test_different_instruments_get_different_files(tmp_path):
    write_bars(daily_bars(date(2026, 11, 23), 2, NIGHT_ONE, con_id=1), '1d', tmp_path)
    write_bars(daily_bars(date(2026, 11, 23), 2, NIGHT_ONE, con_id=2), '1d', tmp_path)

    summary = summarise_store(tmp_path)

    assert summary['conId'].to_list() == [1, 2]
    assert summary['rows'].to_list() == [2, 2]


def test_the_summary_shows_daily_ranges_as_dates_and_minute_ranges_to_the_minute(tmp_path):
    write_bars(daily_bars(date(2026, 11, 23), 5, NIGHT_ONE), '1d', tmp_path)
    write_bars(minute_bars(datetime(2026, 11, 27, 14, 30, tzinfo=timezone.utc), 90, NIGHT_ONE), '1min', tmp_path)

    summary = summarise_store(tmp_path).sort('bar_size')

    daily, minute = summary.iter_rows(named=True)
    assert (daily['first_bar'], daily['last_bar']) == ('2026-11-23', '2026-11-27')
    assert (minute['first_bar'], minute['last_bar']) == ('2026-11-27 14:30', '2026-11-27 15:59')


def test_no_temporary_files_are_left_behind(tmp_path):
    write_bars(daily_bars(date(2026, 11, 23), 5, NIGHT_ONE), '1d', tmp_path)

    assert list(tmp_path.rglob('*.tmp')) == []


def test_bars_with_the_wrong_schema_are_rejected(tmp_path):
    wrong_schema = daily_bars(date(2026, 11, 23), 2, NIGHT_ONE).with_columns(pl.col('close').cast(pl.Float32))

    with pytest.raises(ValueError, match='wrong schema'):
        write_bars(wrong_schema, '1d', tmp_path)

    assert list(tmp_path.rglob('*.parquet')) == []


def test_a_bar_whose_high_is_below_its_low_is_rejected():
    impossible = daily_bars(date(2026, 11, 23), 2, NIGHT_ONE).with_columns(high=pl.lit(98.0))

    with pytest.raises(ValueError, match='impossible'):
        validate_bars(impossible, '1d')


def test_reading_since_a_date_skips_older_bars(tmp_path):
    write_bars(daily_bars(date(2026, 11, 23), 5, NIGHT_ONE), '1d', tmp_path)

    recent = read_bars(tmp_path, '1d', since=date(2026, 11, 26)).collect()

    assert recent['date'].to_list() == [date(2026, 11, 26), date(2026, 11, 27)]


def test_reading_until_a_date_skips_newer_bars(tmp_path):
    write_bars(daily_bars(date(2026, 11, 23), 5, NIGHT_ONE), '1d', tmp_path)

    older = read_bars(tmp_path, '1d', until=date(2026, 11, 24)).collect()

    assert older['date'].to_list() == [date(2026, 11, 23), date(2026, 11, 24)]


def test_reading_several_instruments_at_once(tmp_path):
    for con_id in (1, 2, 3):
        write_bars(daily_bars(date(2026, 11, 23), 1, NIGHT_ONE, con_id=con_id), '1d', tmp_path)

    chosen = read_bars(tmp_path, '1d', con_ids=[1, 3]).collect()

    assert sorted(chosen['conId'].to_list()) == [1, 3]
