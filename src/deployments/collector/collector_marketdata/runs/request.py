"""What a collection is asked to do: which instruments and bar sizes, and over which time range.

The nightly run asks for everything over the recent window. A manual request can name instruments
and bar sizes, and a time range. Everything is checked before anything is sent to IBKR, so a
mistake is an error message straight away and not a failed run an hour later.

A range is limited to what one IBKR request returns (`MAX_REQUEST_DAYS`). Cutting a longer range into
several requests is the backfill job; it will build on this module.
"""

import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from collector_marketdata.config import MAX_REQUEST_DAYS, RECENT_WINDOW
from collector_marketdata.instruments.universe import Instrument
from collector_marketdata.storage.schemas import BAR_SIZES, BarSize

IB_END_FORMAT = '%Y%m%d-%H:%M:%S'    # the UTC form of IBKR's end time

# What one IBKR request is told: how far back to go ('2 D') and when to stop ('' means now).
Window = tuple[str, str]


@dataclass(frozen=True)
class CollectionRequest:
    """What to collect. The default is the nightly run: a full collection, which takes nothing else."""

    full_collection: bool = True            # True: every instrument and bar size, recent window. The rest stay empty
    symbols: tuple[str, ...] = ()           # empty: every instrument
    bar_sizes: tuple[str, ...] = ()         # empty: every bar size the instrument collects
    start: datetime | None = None           # UTC; None: the recent window instead of a range
    end: datetime | None = None             # UTC; None: until now


@dataclass(frozen=True)
class CollectionPlan:
    """What a request comes to: the instrument and bar size pairs to ask for, and the window of each bar size."""

    pairs: tuple[tuple[Instrument, BarSize], ...]
    windows: dict[BarSize, Window]


def as_utc(moment: datetime | None) -> datetime | None:
    """A time without a zone means UTC; one with a zone is converted."""
    if moment is None:
        return None
    return moment.replace(tzinfo=timezone.utc) if moment.tzinfo is None else moment.astimezone(timezone.utc)


def describe_request(request: CollectionRequest) -> str:
    """For the log: 'full collection', or 'SPY, QQQ; 1d; 2026-11-01 00:00 to 2026-12-01 00:00 UTC'."""
    if request.full_collection:
        return 'full collection'
    if request.start is None:
        window = 'recent window'
    else:
        end = f'{request.end:%Y-%m-%d %H:%M}' if request.end else 'now'
        window = f'{request.start:%Y-%m-%d %H:%M} to {end} UTC'
    return f"{', '.join(request.symbols) or 'all instruments'}; {', '.join(request.bar_sizes) or 'all bar sizes'}; {window}"


def plan_collection(instruments: list[Instrument], request: CollectionRequest, now: datetime) -> CollectionPlan:
    """Work out what to ask IBKR for, or raise ValueError saying what is wrong with the request."""
    named_something = request.symbols or request.bar_sizes or request.start or request.end
    if request.full_collection and named_something:
        raise ValueError('A full collection takes nothing else: leave symbols, bar_sizes, start and end out')
    if not request.full_collection and not named_something:
        raise ValueError('Name what to collect (symbols, bar sizes or a range), or set full_collection to true')

    unknown_symbols = sorted(set(request.symbols) - {instrument.symbol for instrument in instruments})
    if unknown_symbols:
        raise ValueError(f'Unknown symbols {unknown_symbols}: they are not in the universe')
    unknown_bar_sizes = sorted(set(request.bar_sizes) - set(BAR_SIZES))
    if unknown_bar_sizes:
        raise ValueError(f'Unknown bar sizes {unknown_bar_sizes}: use {list(BAR_SIZES)}')
    if request.end and not request.start:
        raise ValueError('An end needs a start')

    pairs = tuple(
        (instrument, bar_size)
        for instrument in instruments
        if not request.symbols or instrument.symbol in request.symbols
        for bar_size in instrument.bar_sizes
        if not request.bar_sizes or bar_size in request.bar_sizes
    )
    if not pairs:
        raise ValueError('None of the chosen instruments collects the chosen bar sizes')

    # A continuous future is a stitched series that IBKR only serves up to now.
    if request.start:
        continuous_futures = sorted(instrument.symbol for instrument, _ in pairs if instrument.sec_type == 'CONTFUT')
        if continuous_futures:
            raise ValueError(f'A time range cannot be asked for continuous futures: {continuous_futures}')

    windows = {}
    for bar_size in {bar_size for _, bar_size in pairs}:
        if request.start is None:
            windows[bar_size] = RECENT_WINDOW[bar_size], ''
            continue
        end = request.end or now
        if end <= request.start:
            raise ValueError(f'The start ({request.start:%Y-%m-%d %H:%M}) must be before the end ({end:%Y-%m-%d %H:%M} UTC)')
        days = math.ceil((end - request.start) / timedelta(days=1))
        if days > MAX_REQUEST_DAYS[bar_size]:
            raise ValueError(
                f'{bar_size} bars: {days} days is more than one request returns ({MAX_REQUEST_DAYS[bar_size]}). '
                'Longer ranges are for the backfill job'
            )
        windows[bar_size] = f'{days} D', end.strftime(IB_END_FORMAT) if request.end else ''
    return CollectionPlan(pairs, windows)
