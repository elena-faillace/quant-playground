"""The API: routes over the files in DATA_ROOT, and `api-service`, the command that serves them."""

import logging
import os
import tempfile
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Annotated

import polars as pl
import uvicorn
from collector_marketdata.config import (
    CONTRACTS_FILE,
    DEFAULT_DATA_ROOT,
    DEFAULT_LOG_LEVEL,
    DEFAULT_SCHEDULE_DAYS,
    DEFAULT_SCHEDULE_TIME,
    DEFAULT_SCHEDULE_TIMEZONE,
)
from collector_marketdata.logging_setup import configure_logging
from collector_marketdata.runs.request import as_utc
from collector_marketdata.runs.run_log import (
    RunRecord,
    newest_done_run_start,
    read_runs,
)
from collector_marketdata.runs.schedule import (
    latest_run_before,
    next_run_after,
    parse_schedule,
    run_is_due,
)
from collector_marketdata.storage.bar_store import bars_directory, read_bars
from collector_marketdata.storage.schemas import KEY_COLUMN, BarSize
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

DEFAULT_PORT = '4200'

app = FastAPI(
    title='Data API',
    description='What the collector stored: instruments, bars and run records. Read-only. '
    'There is no login, so reach it over Tailscale only. All times are UTC.',
)


@dataclass(frozen=True)
class RunStatus:
    """Whether the collector is up to date, by the same rule its service loop uses."""

    latest_scheduled_run: datetime          # UTC: the most recent run that was due
    latest_scheduled_run_is_done: bool
    newest_done_run: datetime | None        # UTC start of the newest done run, if any
    next_scheduled_run: datetime            # UTC


def data_root() -> Path:
    return Path(os.getenv('DATA_ROOT', DEFAULT_DATA_ROOT)).expanduser().resolve()


def bar_bound(bar_size: BarSize, moment: datetime | None) -> date | datetime | None:
    """A query bound in the form the bars are keyed by: a calendar date for daily bars, a UTC instant for minute bars."""
    if moment is None:
        return None
    if bar_size == '1d':
        return moment.date()
    return as_utc(moment)


@app.get('/health', summary='Is the API up')
def health() -> dict[str, str]:
    return {'status': 'ok'}


@app.get(
    '/instruments',
    summary='The instruments being collected',
    responses={404: {'description': 'The collector has not run yet'}},
)
def instruments() -> list[dict]:
    """The universe as the collector wrote it at the start of its latest run: the symbols that `/bars` accepts."""
    path = data_root() / CONTRACTS_FILE
    if not path.exists():
        raise HTTPException(404, 'No instruments yet: the collector has not run')
    return pl.read_parquet(path).to_dicts()


@app.get(
    '/bars/{bar_size}',
    summary='Stored bars, as a Parquet file',
    responses={404: {'description': 'No bars of this size stored yet, or an unknown symbol'}},
)
def bars(
    bar_size: BarSize,
    symbol: Annotated[list[str] | None, Query(description='Repeat for several. Leave out for every instrument')] = None,
    start: Annotated[datetime | None, Query(description='First bar, inclusive, UTC. A plain date means midnight')] = None,
    end: Annotated[datetime | None, Query(description='Last bar, inclusive, UTC. A plain date means midnight')] = None,
) -> FileResponse:
    """Every matching bar, complete and never truncated, sorted by instrument and then time.

    The columns are the ones stored on disk. Read the answer straight into Polars or pandas, for example
    `pl.read_parquet('http://<nas>:4200/bars/1d?symbol=SPY')`. Without `symbol` and dates the answer is
    everything stored for that bar size, which for `1min` is large: name what you need.

    For `1d` bars only the date of `start` and `end` counts. For `1min` bars a plain date means midnight, so
    to include the whole last day give the next day or a time.
    """
    if not bars_directory(data_root(), bar_size).exists():
        raise HTTPException(404, f'No {bar_size} bars stored yet')

    con_ids = None
    if symbol:
        contracts = instruments()
        con_id_of = {contract['symbol']: contract['conId'] for contract in contracts}
        unknown = [name for name in symbol if name not in con_id_of]
        if unknown:
            raise HTTPException(404, f'Unknown symbols {unknown}; GET /instruments lists them')
        con_ids = [con_id_of[name] for name in symbol]

    # Write the answer to a file as it is computed, so a large request never has to fit in memory.
    selection = read_bars(
        data_root(),
        bar_size,
        con_ids=con_ids,
        since=bar_bound(bar_size, start),
        until=bar_bound(bar_size, end),
    ).sort('conId', KEY_COLUMN[bar_size])
    file_descriptor, answer_path = tempfile.mkstemp(suffix='.parquet')
    os.close(file_descriptor)
    try:
        selection.sink_parquet(answer_path)
    except Exception:
        os.remove(answer_path)      # the response that would have deleted it is never sent
        raise
    return FileResponse(
        answer_path,
        media_type='application/vnd.apache.parquet',
        filename=f'{bar_size}.parquet',
        background=BackgroundTask(os.remove, answer_path),
    )


@app.get('/runs', summary='Run records, newest first')
def runs(
    limit: Annotated[int | None, Query(ge=1, description='Only the newest N runs. `limit=1` is the latest run')] = None,
    trigger: Annotated[str | None, Query(description='Only runs started this way: scheduled, request or manual')] = None,
) -> list[RunRecord]:
    """What each run did, as the collector wrote it. An empty list means no run has happened yet.

    `status` is `succeeded` (every request worked), `partial` (some requests are still unsuccessful, listed
    in `failures`) or `failed` (the run could not happen at all, see `error`). `trigger` is `scheduled` (the
    nightly service), `request` (started over HTTP) or `manual` (`collect-bars`). `request` is what the run
    was asked to collect; `full_collection` is true for the nightly pass.
    """
    return [run for run in read_runs(data_root()) if trigger in (None, run.trigger)][:limit]


@app.get('/runs/status', summary='Is the collector up to date')
def run_status() -> RunStatus:
    """Is the latest scheduled run done? This is the same check the collector makes every hour.

    Not done means the run is missing, failed, or left requests in `error`: the collector tries again within
    the hour. Only a full collection counts: a run for some instruments or a time range cannot hide a missing
    nightly run.
    """
    schedule = parse_schedule(
        os.getenv('SCHEDULE_TIME', DEFAULT_SCHEDULE_TIME),
        os.getenv('SCHEDULE_DAYS', DEFAULT_SCHEDULE_DAYS),
        os.getenv('SCHEDULE_TIMEZONE', DEFAULT_SCHEDULE_TIMEZONE),
    )
    now = datetime.now(timezone.utc)
    newest_done = newest_done_run_start(data_root())
    return RunStatus(
        latest_scheduled_run=latest_run_before(schedule, now),
        latest_scheduled_run_is_done=not run_is_due(schedule, newest_done, now),
        newest_done_run=newest_done,
        next_scheduled_run=next_run_after(schedule, now),
    )


def main() -> None:
    configure_logging(os.getenv('LOG_LEVEL', DEFAULT_LOG_LEVEL).upper())
    port = int(os.getenv('API_PORT', DEFAULT_PORT))
    logging.getLogger(__name__).info(f'Serving {data_root()} on port {port}')
    # log_config=None lets uvicorn's lines use our UTC time format instead of its own.
    uvicorn.run(app, host='0.0.0.0', port=port, log_config=None)
