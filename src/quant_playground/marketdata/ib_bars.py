"""Turn the bars IBKR sends into the typed frames we store.

This is the boundary between IBKR's quirks and our files. Three quirks are handled
here, once, so nothing downstream has to know about them:

    dates       daily bars arrive as 'YYYYMMDD' text, minute bars as epoch seconds.
    Decimal     volume and wap arrive as `Decimal`, which refuses to mix with floats.
    -1          means "not available" (MIDPOINT bars have no volume), never a number.

The functions only read attributes from the bars, so they work on any object that
looks like an ibapi `BarData`, and this module needs no ibapi import.
"""

from datetime import date, datetime, timezone

import polars as pl

from quant_playground.marketdata.bar_schemas import BAR_SCHEMAS, KEY_COLUMN, BarSize


def null_if_not_available(value: float) -> float | None:
    """IBKR's -1 means 'no value'. Store it as a real null."""
    return None if value < 0 else value


def parse_bar_time(raw_time: str, bar_size: BarSize) -> date | datetime:
    if bar_size == '1d':
        return datetime.strptime(raw_time, '%Y%m%d').date()
    return datetime.fromtimestamp(int(raw_time), tz=timezone.utc)


def bar_to_row(bar, con_id: int, what_to_show: str, bar_size: BarSize, fetched_at: datetime) -> dict:
    return {
        'conId': con_id,
        KEY_COLUMN[bar_size]: parse_bar_time(bar.date, bar_size),
        'open': bar.open,
        'high': bar.high,
        'low': bar.low,
        'close': bar.close,
        'volume': null_if_not_available(float(bar.volume)),
        'wap': null_if_not_available(float(bar.wap)),
        'bar_count': null_if_not_available(bar.barCount),
        'what_to_show': what_to_show,
        'fetched_at': fetched_at,
    }


def bars_to_frame(
    ib_bars: list,
    con_id: int,
    what_to_show: str,
    bar_size: BarSize,
    fetched_at: datetime | None = None,
) -> pl.DataFrame:
    """Convert one download of bars into a frame that `write_bars` accepts."""
    fetched_at = fetched_at or datetime.now(timezone.utc)
    rows = [bar_to_row(bar, con_id, what_to_show, bar_size, fetched_at) for bar in ib_bars]
    return pl.DataFrame(rows, schema=BAR_SCHEMAS[bar_size])
