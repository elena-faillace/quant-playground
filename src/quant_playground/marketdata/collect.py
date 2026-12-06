"""One collection pass: fetch recent bars for every instrument and store them.

Run it with `uv run collect-bars` while TWS (paper) is running.

The pass has three parts:
    1. ask IBKR for every instrument's recent bars and store what arrives,
    2. ask again, in up to five rounds, for whatever did not succeed,
    3. print a summary of what succeeded and what did not.

Each request asks for a short recent window and merges it into what is already stored.
Because the merge is idempotent, running the pass twice is harmless, and the overlap
between consecutive passes is how late corrections get picked up.

Limit of this version: the window is fixed, so a night that is skipped leaves a gap.
Resuming "since the last stored bar" and filling years of history is the backfill job.
"""

import time
from collections.abc import Callable
from datetime import datetime, timezone
from functools import partial
from pathlib import Path

from quant_playground.marketdata.bar_schemas import BarSize
from quant_playground.marketdata.bar_store import summarise_store, write_bars
from quant_playground.marketdata.ib_bars import bars_to_frame
from quant_playground.marketdata.ib_session import (
    HistoryResult,
    IBSession,
    fetch_history,
    ib_session,
    is_no_data_answer,
    is_permission_refusal,
)
from quant_playground.marketdata.outcomes import CollectionOutcome, is_successful
from quant_playground.marketdata.report import format_progress_line, format_summary
from quant_playground.marketdata.settings import load_settings
from quant_playground.marketdata.universe import UNIVERSE_PATH, Instrument, load_universe, write_contracts

RECENT_WINDOW = {'1d': '1 M', '1min': '2 D'}
MAX_RETRY_ROUNDS = 5
WAIT_BETWEEN_ROUNDS_SECONDS = 30
FAILED_STATUSES = ('refused', 'error')    # a run that ends with these is a failed run


def outcome_status(result: HistoryResult) -> str:
    if result.error is None:
        return 'ok' if result.bars else 'no_data'
    if is_permission_refusal(result.error):
        return 'refused'
    if is_no_data_answer(result.error):
        return 'no_data'
    return 'error'


def collect_bars(
    session: IBSession,
    instrument: Instrument,
    bar_size: BarSize,
    data_root: Path,
    attempts: int = 1,
) -> CollectionOutcome:
    """Fetch one instrument's recent bars of one size, store them if any arrived, and say what happened."""
    result = fetch_history(session, instrument, RECENT_WINDOW[bar_size], bar_size)
    status = outcome_status(result)

    if status == 'ok':
        frame = bars_to_frame(result.bars, instrument.con_id, instrument.series, bar_size)
        write_bars(frame, bar_size, data_root)

    outcome = CollectionOutcome(
        instrument=instrument,
        bar_size=bar_size,
        status=status,
        rows_fetched=len(result.bars),
        detail=result.error.message if result.error else '',
        attempts=attempts,
    )
    print(format_progress_line(outcome))
    return outcome


def collect_all(session: IBSession, instruments: list[Instrument], data_root: Path) -> list[CollectionOutcome]:
    return [
        collect_bars(session, instrument, bar_size, data_root)
        for instrument in instruments
        for bar_size in instrument.bar_sizes
    ]


def collect_again(outcome: CollectionOutcome, session: IBSession, data_root: Path) -> CollectionOutcome:
    """Repeat an unsuccessful request, counting the extra attempt."""
    return collect_bars(session, outcome.instrument, outcome.bar_size, data_root, attempts=outcome.attempts + 1)


def retry_unsuccessful(
    outcomes: list[CollectionOutcome],
    try_again: Callable[[CollectionOutcome], CollectionOutcome],
    rounds: int = MAX_RETRY_ROUNDS,
    wait_seconds: float = WAIT_BETWEEN_ROUNDS_SECONDS,
) -> tuple[list[CollectionOutcome], int]:
    """Re-request whatever is unsuccessful, up to `rounds` times. Returns the outcomes and the rounds used."""
    rounds_used = 0
    while rounds_used < rounds and not all(is_successful(outcome) for outcome in outcomes):
        rounds_used += 1
        waiting_for = sum(not is_successful(outcome) for outcome in outcomes)
        print(f'\nRetry round {rounds_used} of {rounds}: {waiting_for} unsuccessful, waiting {wait_seconds:g}s first')
        time.sleep(wait_seconds)
        outcomes = [outcome if is_successful(outcome) else try_again(outcome) for outcome in outcomes]
    return outcomes, rounds_used


def run_collection(
    session: IBSession, instruments: list[Instrument], data_root: Path
) -> tuple[list[CollectionOutcome], int]:
    """Collect every instrument, then retry the unsuccessful ones. Returns the outcomes and the rounds used."""
    outcomes = collect_all(session, instruments, data_root)
    return retry_unsuccessful(outcomes, partial(collect_again, session=session, data_root=data_root))


def main() -> int:
    settings = load_settings()
    instruments = load_universe(UNIVERSE_PATH)
    write_contracts(instruments, settings.data_root)

    with ib_session(settings) as session:
        outcomes, retry_rounds = run_collection(session, instruments, settings.data_root)

    store_summary = summarise_store(settings.data_root)
    print('\n' + format_summary(outcomes, store_summary, datetime.now(timezone.utc), retry_rounds))
    print(f'\nData folder: {settings.data_root}')
    return 1 if any(outcome.status in FAILED_STATUSES for outcome in outcomes) else 0
