"""The shape of the bar tables stored on disk.

There are two tables, one per bar size. They share every column except the key
that says *when* a bar happened:

    '1d'    keyed by `date`, a calendar session date. A daily bar spans a trading
            session whose edges depend on the instrument, so it has no instant.
    '1min'  keyed by `ts`, a UTC instant.

Every row also records `what_to_show` (a MIDPOINT close and a TRADES close are
different quantities) and `fetched_at` (when we downloaded it; if the same bar is
downloaded twice, the newest download wins).
"""

from typing import Literal

import polars as pl

BarSize = Literal['1d', '1min']
BAR_SIZES: tuple[BarSize, ...] = ('1d', '1min')

KEY_COLUMN = {'1d': 'date', '1min': 'ts'}

UTC_TIMESTAMP = pl.Datetime('us', 'UTC')

PRICE_AND_VOLUME_COLUMNS = {
    'open': pl.Float64,
    'high': pl.Float64,
    'low': pl.Float64,
    'close': pl.Float64,
    'volume': pl.Float64,
    'wap': pl.Float64,
    'bar_count': pl.Int64,
}

BAR_SCHEMAS = {
    '1d': {
        'conId': pl.Int64,
        'date': pl.Date,
        **PRICE_AND_VOLUME_COLUMNS,
        'what_to_show': pl.String,
        'fetched_at': UTC_TIMESTAMP,
    },
    '1min': {
        'conId': pl.Int64,
        'ts': UTC_TIMESTAMP,
        **PRICE_AND_VOLUME_COLUMNS,
        'what_to_show': pl.String,
        'fetched_at': UTC_TIMESTAMP,
    },
}
