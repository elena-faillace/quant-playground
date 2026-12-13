"""Store bars as Parquet files that are safe to write again and again.

Layout on disk, one small file per instrument per year:

    <data_root>/bars/<bar size>/conId=<id>/<year>.parquet

Three properties make a nightly job safe to run, re-run and interrupt:

    atomic        a file is written to a temporary name and then renamed, so a
                  crash leaves the old complete file or the new complete file,
                  never half of one.
    idempotent    writing the same bars twice changes nothing.
    overlap-safe  when a bar is already stored, the row with the newest
                  `fetched_at` replaces it; there is never a duplicate.
"""

import os
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

import polars as pl

from collector_marketdata.storage.schemas import BAR_SCHEMAS, KEY_COLUMN, BarSize

# How a bar's date or time is written in summaries (minute bars are shown in UTC).
BAR_LABEL_FORMAT = {'1d': '%Y-%m-%d', '1min': '%Y-%m-%d %H:%M'}


@dataclass(frozen=True)
class FileWrite:
    """What one call to `write_bars` did to one file."""

    path: Path
    rows_before: int
    rows_after: int


def bars_directory(data_root: Path, bar_size: BarSize) -> Path:
    return data_root / 'bars' / bar_size


def bar_file_path(data_root: Path, bar_size: BarSize, con_id: int, year: int) -> Path:
    return bars_directory(data_root, bar_size) / f'conId={con_id}' / f'{year}.parquet'


def write_parquet_atomically(frame: pl.DataFrame, path: Path) -> None:
    """Write to a temporary file, then rename it over the real one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = path.with_name(path.name + '.tmp')
    frame.write_parquet(temporary_path)
    os.replace(temporary_path, path)


def validate_bars(frame: pl.DataFrame, bar_size: BarSize) -> None:
    """Refuse frames that do not match the schema or contain impossible bars."""
    if dict(frame.schema) != BAR_SCHEMAS[bar_size]:
        raise ValueError(
            f'{bar_size} bars have the wrong schema.\n'
            f'  expected: {BAR_SCHEMAS[bar_size]}\n'
            f'  got:      {dict(frame.schema)}'
        )

    key = KEY_COLUMN[bar_size]
    impossible = frame.filter(
        pl.col(key).is_null() | pl.col('close').is_null() | (pl.col('high') < pl.col('low'))
    )
    if impossible.height:
        raise ValueError(
            f'{impossible.height} impossible {bar_size} bars '
            f'(missing key or close, or high below low):\n{impossible.head()}'
        )


def merge_into_file(new_bars: pl.DataFrame, path: Path, key: str) -> FileWrite:
    """Add new bars to one file, keeping the newest download of each bar."""
    stored_bars = pl.read_parquet(path, hive_partitioning=False) if path.exists() else new_bars.clear()

    merged = (
        pl.concat([stored_bars, new_bars])
        .sort(key, 'fetched_at')
        .unique(subset=['conId', key], keep='last', maintain_order=True)
        .sort(key)
    )
    write_parquet_atomically(merged, path)
    return FileWrite(path=path, rows_before=stored_bars.height, rows_after=merged.height)


def write_bars(frame: pl.DataFrame, bar_size: BarSize, data_root: Path) -> list[FileWrite]:
    """Store bars, one file per instrument and year."""
    validate_bars(frame, bar_size)
    key = KEY_COLUMN[bar_size]

    bars_by_file = frame.with_columns(pl.col(key).dt.year().alias('year')).partition_by(
        ['conId', 'year'], as_dict=True
    )
    return [
        merge_into_file(bars.drop('year'), bar_file_path(data_root, bar_size, con_id, year), key)
        for (con_id, year), bars in bars_by_file.items()
    ]


def read_bars(
    data_root: Path,
    bar_size: BarSize,
    con_ids: list[int] | None = None,
    since: date | datetime | None = None,
    until: date | datetime | None = None,
) -> pl.LazyFrame:
    """Lazily read stored bars; filters are pushed down so unneeded files are skipped.

    `since` and `until` are both inclusive. Each is a `date` for daily bars and a
    timezone-aware `datetime` for minute bars.
    """
    all_files = bars_directory(data_root, bar_size) / '**' / '*.parquet'
    bars = pl.scan_parquet(str(all_files), hive_partitioning=True)
    key = pl.col(KEY_COLUMN[bar_size])
    if con_ids is not None:
        bars = bars.filter(pl.col('conId').is_in(con_ids))
    if since is not None:
        bars = bars.filter(key >= since)
    if until is not None:
        bars = bars.filter(key <= until)
    return bars


def summarise_store(data_root: Path) -> pl.DataFrame:
    """One row per bar size and instrument: how many bars, from when to when."""
    summaries = [
        summarise_bar_size(data_root, bar_size)
        for bar_size in BAR_SCHEMAS
        if bars_directory(data_root, bar_size).exists()
    ]
    if not summaries:
        return pl.DataFrame(
            schema={'bar_size': pl.String, 'conId': pl.Int64, 'rows': pl.UInt32,
                    'first_bar': pl.String, 'last_bar': pl.String}
        )
    return pl.concat(summaries).sort('bar_size', 'conId')


def summarise_bar_size(data_root: Path, bar_size: BarSize) -> pl.DataFrame:
    key = pl.col(KEY_COLUMN[bar_size])
    label_format = BAR_LABEL_FORMAT[bar_size]
    return (
        read_bars(data_root, bar_size)
        .group_by('conId')
        .agg(
            pl.len().alias('rows'),
            key.min().dt.strftime(label_format).alias('first_bar'),
            key.max().dt.strftime(label_format).alias('last_bar'),
        )
        .with_columns(pl.lit(bar_size).alias('bar_size'))
        .select('bar_size', 'conId', 'rows', 'first_bar', 'last_bar')
        .collect()
    )
