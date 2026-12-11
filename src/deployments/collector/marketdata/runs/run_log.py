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

from marketdata.config import RUN_LOG_FOLDER
from marketdata.runs.outcomes import CollectionOutcome, is_successful

FILE_NAME_FORMAT = '%Y%m%dT%H%M%SZ'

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
    trigger: str                  # scheduled (the service) or manual (collect-bars)
    started_at: datetime          # UTC
    finished_at: datetime         # UTC
    status: str                   # succeeded, partial (some requests still unsuccessful) or failed (could not run)
    requests: int
    successful: int
    retry_rounds: int
    failures: tuple[FailedRequest, ...]
    summary: str                  # the same text the run printed
    error: str = ''               # why the whole run failed, if it did


def record_from_outcomes(
    trigger: str,
    started_at: datetime,
    finished_at: datetime,
    outcomes: list[CollectionOutcome],
    retry_rounds: int,
    summary: str,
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
        retry_rounds=retry_rounds,
        failures=failures,
        summary=summary,
    )


def failed_record(trigger: str, started_at: datetime, finished_at: datetime, error: str) -> RunRecord:
    return RunRecord(trigger, started_at, finished_at, FAILED, 0, 0, 0, (), summary='', error=error)


def record_to_json(record: RunRecord) -> str:
    fields = asdict(record)
    for name in ('started_at', 'finished_at'):
        fields[name] = fields[name].astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    return json.dumps(fields, indent=2)


def record_from_json(text: str) -> RunRecord:
    fields = json.loads(text)
    for name in ('started_at', 'finished_at'):
        fields[name] = datetime.strptime(fields[name], '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=timezone.utc)
    fields['failures'] = tuple(FailedRequest(**failure) for failure in fields['failures'])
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
    """A run is done if it ran and nothing ended in `error`. Leftover `refused` and `no_data`
    answers are IBKR's final word, so asking again would not change them; `error` might pass."""
    return run.status != FAILED and not any(failure.status == 'error' for failure in run.failures)


def newest_done_run_start(data_root: Path) -> datetime | None:
    """When the newest done run started, or None if there is none."""
    return max((run.started_at for run in read_runs(data_root) if is_done(run)), default=None)
