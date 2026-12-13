"""One collection pass: fetch bars and store them, for everything or for what a request names.

Run it with `uv run collect-bars` while TWS (paper) is running.

The pass has four parts:
    1. take the run lock, so two passes never overlap,
    2. ask IBKR for every instrument's recent bars and store what arrives,
    3. ask again, in up to five rounds, for whatever did not succeed,
    4. print a summary of what succeeded and what did not, and save it as a run record.

`collector-service` (service.py) calls `execute_run` on a schedule and when a request arrives
(trigger.py); `collect-bars` calls it once, for everything.

Unless a request names a time range, each IBKR request asks for a short recent window and merges
it into what is already stored.
Because the merge is idempotent, running the pass twice is harmless, and the overlap
between consecutive passes is how late corrections get picked up.

Limit of this version: the window is fixed, so a night that is skipped leaves a gap.
Resuming "since the last stored bar" and filling years of history is the backfill job.
"""

import logging
import time
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from collector_marketdata.config import (
    FAILED_STATUSES,
    MAX_RETRY_ROUNDS,
    UNIVERSE_PATH,
    WAIT_BETWEEN_ROUNDS_SECONDS,
)
from collector_marketdata.ibkr.bars import bars_to_frame
from collector_marketdata.ibkr.session import (
    GatewayUnavailable,
    HistoryResult,
    IBSession,
    fetch_history,
    ib_session,
    is_no_data_answer,
    is_permission_refusal,
)
from collector_marketdata.instruments.universe import (
    Instrument,
    load_universe,
    write_contracts,
)
from collector_marketdata.logging_setup import configure_logging
from collector_marketdata.runs.outcomes import CollectionOutcome, is_successful
from collector_marketdata.runs.report import format_progress_line, format_summary
from collector_marketdata.runs.request import (
    CollectionRequest,
    Window,
    asks_for_everything,
    describe_request,
    plan_collection,
)
from collector_marketdata.runs.run_lock import RunAlreadyInProgress, run_lock
from collector_marketdata.runs.run_log import (
    FAILED,
    RunRecord,
    is_done,
    record_from_outcomes,
    write_run,
)
from collector_marketdata.settings import Settings, load_settings
from collector_marketdata.storage.bar_store import summarise_store, write_bars
from collector_marketdata.storage.schemas import BarSize

logger = logging.getLogger(__name__)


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
    window: Window,
    data_root: Path,
    attempts: int = 1,
) -> CollectionOutcome:
    """Fetch one instrument's bars of one size over the window, store them if any arrived, and say what happened."""
    duration, end = window
    result = fetch_history(session, instrument, duration, bar_size, end)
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
    logger.info(format_progress_line(outcome))
    return outcome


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
        logger.info(f'Retry round {rounds_used} of {rounds}: {waiting_for} unsuccessful, waiting {wait_seconds:g}s first')
        time.sleep(wait_seconds)
        outcomes = [outcome if is_successful(outcome) else try_again(outcome) for outcome in outcomes]
    return outcomes, rounds_used


def collect(settings: Settings, request: CollectionRequest) -> tuple[list[CollectionOutcome], int]:
    """Connect to IBKR and collect what the request asks for. Returns the outcomes and the retry rounds used."""
    instruments = load_universe(UNIVERSE_PATH)
    plan = plan_collection(instruments, request, datetime.now(timezone.utc))
    write_contracts(instruments, settings.data_root)

    with ib_session(settings) as session:
        outcomes = [
            collect_bars(session, instrument, bar_size, plan.windows[bar_size], settings.data_root)
            for instrument, bar_size in plan.pairs
        ]
        # Asking again repeats the same request, counting the extra attempt.
        return retry_unsuccessful(
            outcomes,
            lambda outcome: collect_bars(
                session,
                outcome.instrument,
                outcome.bar_size,
                plan.windows[outcome.bar_size],
                settings.data_root,
                attempts=outcome.attempts + 1,
            ),
        )


def utc_now_to_the_second() -> datetime:
    """Run records keep whole seconds, so what is written is exactly what is read back."""
    return datetime.now(timezone.utc).replace(microsecond=0)


def finish_line(record: RunRecord) -> str:
    """One line saying how the run ended, and what that means for the next hourly check."""
    minutes, seconds = divmod(int((record.finished_at - record.started_at).total_seconds()), 60)
    took = f'{minutes}m{seconds:02d}s' if minutes else f'{seconds}s'
    if record.status == FAILED:
        line = f'Run failed after {took}.'
    else:
        line = f'Run {record.status} in {took}: {record.successful} of {record.requests} requests successful.'
    if asks_for_everything(record.request) and not is_done(record):
        line += ' It counts as not done, so the next hourly check will try again.'
    return line


def execute_run(settings: Settings, trigger: str, request: CollectionRequest = CollectionRequest()) -> RunRecord | None:
    """Do one collection pass and save its record. Returns None if another pass was already running.

    This is the one place that catches any error: a service that runs every night must
    survive a bad night (say, the Gateway being down), so the error becomes a `failed` record.
    """
    started_at = utc_now_to_the_second()
    try:
        with run_lock(settings.data_root):
            logger.info(f'Run started (trigger: {trigger}; {describe_request(request)})')
            try:
                outcomes, retry_rounds = collect(settings, request)
            except Exception as error:
                if isinstance(error, GatewayUnavailable):
                    logger.error(f'Run failed: {error}')            # expected now and then: one line is enough
                else:
                    logger.exception('Run failed unexpectedly')     # a bug: keep the traceback
                record = RunRecord(
                    trigger, started_at, utc_now_to_the_second(), FAILED, error=f'{type(error).__name__}: {error}', request=request
                )
            else:
                finished_at = utc_now_to_the_second()
                summary = format_summary(outcomes, summarise_store(settings.data_root), finished_at, retry_rounds)
                logger.info(summary)
                record = record_from_outcomes(
                    trigger, started_at, finished_at, outcomes, retry_rounds, summary, request
                )
            write_run(record, settings.data_root)
            logger.info(finish_line(record))
    except RunAlreadyInProgress as other_run:
        logger.warning(f'Skipped: {other_run}')
        return None

    logger.info(f'Data folder: {settings.data_root}')
    return record


def main() -> int:
    """`collect-bars`: one pass now. Exit code 1 if it was skipped, failed, or requests are still failing."""
    settings = load_settings()
    configure_logging(settings.log_level)
    record = execute_run(settings, trigger='manual')
    if record is None or record.status == FAILED:
        return 1
    return 1 if any(failure.status in FAILED_STATUSES for failure in record.failures) else 0
