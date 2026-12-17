"""The record of each collection run: one small JSON file per run, all times in UTC.

The files are meant to be read by a person (open one in the Files app) and, later, by the API.
They live in `DATA_ROOT/meta/collector_runs/` and are named after the UTC start time, so
sorting the names sorts the runs.
"""

import json
import os
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

from collector_marketdata.config import RUN_LOG_FOLDER
from collector_marketdata.runs.outcomes import CollectionOutcome, is_successful
from collector_marketdata.runs.request import CollectionRequest

FILE_NAME_FORMAT = '%Y%m%dT%H%M%SZ'
TIME_FORMAT = '%Y-%m-%dT%H:%M:%SZ'

SUCCEEDED, PARTIAL, FAILED = 'succeeded', 'partial', 'failed'


@dataclass(frozen=True)
class FailedRequest:
    symbol: str
    bar_size: str
    status: str
    attempts: int
    message: str


@dataclass(frozen=True)
class RunRecord:
    trigger: str                  # scheduled (the service), manual (collect-bars) or request (HTTP)
    started_at: datetime          # UTC
    finished_at: datetime         # UTC
    status: str                   # succeeded, partial (some requests still unsuccessful) or failed (could not run)
    # The rest stays empty for a run that could not happen at all.
    requests: int = 0
    successful: int = 0
    failures: tuple[FailedRequest, ...] = ()
    summary: str = ''             # the same text the run printed
    error: str = ''               # why the whole run failed, if it did
    request: CollectionRequest = CollectionRequest()    # what the run was asked to collect


def record_from_outcomes(
    trigger: str,
    started_at: datetime,
    finished_at: datetime,
    outcomes: list[CollectionOutcome],
    summary: str,
    request: CollectionRequest = CollectionRequest(),
) -> RunRecord:
    failures = tuple(
        FailedRequest(outcome.instrument.symbol, outcome.bar_size, outcome.status, outcome.attempts, outcome.detail)
        for outcome in outcomes
        if not is_successful(outcome)
    )
    return RunRecord(
        trigger=trigger,
        started_at=started_at,
        finished_at=finished_at,
        status=PARTIAL if failures else SUCCEEDED,
        requests=len(outcomes),
        successful=len(outcomes) - len(failures),
        failures=failures,
        summary=summary,
        request=request,
    )


def time_to_text(moment: datetime | None) -> str | None:
    return moment.astimezone(timezone.utc).strftime(TIME_FORMAT) if moment else None


def time_from_text(text: str | None) -> datetime | None:
    return datetime.strptime(text, TIME_FORMAT).replace(tzinfo=timezone.utc) if text else None


def record_to_json(record: RunRecord) -> str:
    fields = asdict(record)
    for name in ('started_at', 'finished_at'):
        fields[name] = time_to_text(fields[name])
    for name in ('start', 'end'):
        fields['request'][name] = time_to_text(fields['request'][name])
    return json.dumps(fields, indent=2)


def record_from_json(text: str) -> RunRecord:
    fields = json.loads(text)
    for name in ('started_at', 'finished_at'):
        fields[name] = time_from_text(fields[name])
    fields.pop('retry_rounds', None)    # older records: the hourly check is now the only retry
    fields['failures'] = tuple(FailedRequest(**failure) for failure in fields['failures'])
    # Records written before requests existed have none: they collected everything.
    request = fields.pop('request', {})
    fields['request'] = CollectionRequest(
        full_collection=request.get('full_collection', True),
        symbols=tuple(request.get('symbols', ())),
        bar_sizes=tuple(request.get('bar_sizes', ())),
        start=time_from_text(request.get('start')),
        end=time_from_text(request.get('end')),
    )
    return RunRecord(**fields)


def write_run(record: RunRecord, data_root: Path) -> Path:
    """Save the record under its start time. Written to a temporary file first, then renamed."""
    path = data_root / RUN_LOG_FOLDER / f'{record.started_at.astimezone(timezone.utc):{FILE_NAME_FORMAT}}.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = path.with_name(path.name + '.tmp')
    temporary_path.write_text(record_to_json(record))
    os.replace(temporary_path, path)
    return path


def read_runs(data_root: Path) -> list[RunRecord]:
    """Every stored run, newest first."""
    paths = sorted((data_root / RUN_LOG_FOLDER).glob('*.json'), reverse=True)
    return [record_from_json(path.read_text()) for path in paths]


def is_done(run: RunRecord) -> bool:
    """A run is done if it was a full collection, ran, and nothing ended in `error`. A run for some
    instruments or a time range never counts, so it cannot hide a missing nightly run. Leftover `refused`
    and `no_data` answers are IBKR's final word, so asking again would not change them; `error` might pass."""
    return (
        run.status != FAILED
        and run.request.full_collection
        and not any(failure.status == 'error' for failure in run.failures)
    )


def newest_done_run_start(data_root: Path) -> datetime | None:
    """When the newest done run started, or None if there is none."""
    return max((run.started_at for run in read_runs(data_root) if is_done(run)), default=None)
