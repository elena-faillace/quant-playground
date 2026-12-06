"""Tests for the conversion from IBKR's bars to our typed frames."""

from datetime import date, datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

from quant_playground.marketdata.bar_schemas import BAR_SCHEMAS
from quant_playground.marketdata.ib_bars import bars_to_frame

FETCHED_AT = datetime(2026, 12, 1, 22, 30, tzinfo=timezone.utc)


def ib_bar(date_text: str, volume: str = '1500', wap: str = '10.2', bar_count: int = 12) -> SimpleNamespace:
    """Something that looks like an ibapi BarData."""
    return SimpleNamespace(
        date=date_text, open=10.0, high=11.0, low=9.5, close=10.5,
        volume=Decimal(volume), wap=Decimal(wap), barCount=bar_count,
    )


def test_a_daily_bar_is_keyed_by_its_session_date():
    frame = bars_to_frame([ib_bar('20261113')], 756733, 'TRADES', '1d', FETCHED_AT)

    assert frame['date'].to_list() == [date(2026, 11, 13)]


def test_a_minute_bar_is_keyed_by_a_utc_instant():
    frame = bars_to_frame([ib_bar('1794607140')], 756733, 'TRADES', '1min', FETCHED_AT)

    assert frame['ts'].to_list() == [datetime.fromtimestamp(1794607140, tz=timezone.utc)]


def test_decimal_volume_becomes_a_float():
    frame = bars_to_frame([ib_bar('20261113', volume='30221822')], 756733, 'TRADES', '1d', FETCHED_AT)

    assert frame['volume'].to_list() == [30221822.0]


def test_minus_one_means_not_available_and_becomes_null():
    midpoint_bar = ib_bar('20261113', volume='-1', wap='-1', bar_count=-1)

    frame = bars_to_frame([midpoint_bar], 69067924, 'MIDPOINT', '1d', FETCHED_AT)

    assert frame['volume'].to_list() == [None]
    assert frame['wap'].to_list() == [None]
    assert frame['bar_count'].to_list() == [None]


def test_no_bars_gives_an_empty_frame_with_the_right_schema():
    frame = bars_to_frame([], 756733, 'TRADES', '1d', FETCHED_AT)

    assert frame.height == 0
    assert dict(frame.schema) == BAR_SCHEMAS['1d']
