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

app = FastAPI(title='Market data API')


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
    if moment.tzinfo is None:
        return moment.replace(tzinfo=timezone.utc)      # a bound without a zone means UTC
    return moment.astimezone(timezone.utc)


@app.get('/health')
def health() -> dict[str, str]:
    return {'status': 'ok'}


@app.get('/instruments')
def instruments() -> list[dict]:
    """The universe the collector last used, as it wrote it at the start of its latest run."""
    path = data_root() / CONTRACTS_FILE
    if not path.exists():
        raise HTTPException(404, 'No instruments yet: the collector has not run')
    return pl.read_parquet(path).to_dicts()


@app.get('/bars/{bar_size}')
def bars(
    bar_size: BarSize,
    symbol: Annotated[list[str] | None, Query(description='Symbol; repeat for several. Leave out for all')] = None,
    start: Annotated[datetime | None, Query(description='First bar to include, UTC (a date is enough for 1d)')] = None,
    end: Annotated[datetime | None, Query(description='Last bar to include, UTC. For 1min a date means midnight')] = None,
) -> FileResponse:
    """Stored bars as a Parquet file, with the same columns as on disk."""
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


@app.get('/runs')
def runs(limit: Annotated[int | None, Query(ge=1, description='Only the newest N runs')] = None) -> list[RunRecord]:
    """Run records as the collector stored them, newest first."""
    return read_runs(data_root())[:limit]


@app.get('/runs/latest')
def latest_run() -> RunRecord:
    stored_runs = read_runs(data_root())
    if not stored_runs:
        raise HTTPException(404, 'No runs yet')
    return stored_runs[0]


@app.get('/runs/status')
def run_status() -> RunStatus:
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
