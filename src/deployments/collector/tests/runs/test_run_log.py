"""Tests for the run records: what each collection run leaves behind."""

import json
from datetime import datetime, timezone

from collector_marketdata.instruments.universe import Instrument
from collector_marketdata.runs.outcomes import CollectionOutcome
from collector_marketdata.runs.request import CollectionRequest
from collector_marketdata.runs.run_log import (
    FAILED,
    PARTIAL,
    SUCCEEDED,
    RunRecord,
    is_done,
    newest_done_run_start,
    read_runs,
    record_from_json,
    record_from_outcomes,
    record_to_json,
    write_run,
)

STARTED = datetime(2026, 12, 11, 23, 30, 4, tzinfo=timezone.utc)
FINISHED = datetime(2026, 12, 11, 23, 34, 40, tzinfo=timezone.utc)


def outcome(symbol: str, status: str = 'ok', detail: str = '') -> CollectionOutcome:
    instrument = Instrument(
        symbol=symbol, con_id=1, sec_type='STK', exchange='ARCA', currency='USD',
        series='TRADES', bar_sizes=('1d',), role='signal', group='test',
    )
    return CollectionOutcome(instrument, '1d', status, rows_fetched=21, detail=detail, attempts=1)


def run_started_at(started_at, outcomes):
    return record_from_outcomes('scheduled', started_at, FINISHED, outcomes, summary='the summary')


def test_a_run_where_everything_worked_succeeded():
    record = run_started_at(STARTED, [outcome('SPY'), outcome('GLD')])

    assert (record.status, record.requests, record.successful, record.failures) == (SUCCEEDED, 2, 2, ())


def test_a_run_with_leftover_failures_is_partial_and_names_them_in_full():
    message = 'Historical Market Data Service query message:HMDS server disconnect occurred'

    record = run_started_at(STARTED, [outcome('SPY'), outcome('GLD', 'error', message)])

    assert record.status == PARTIAL
    assert (record.successful, record.requests) == (1, 2)
    assert (record.failures[0].symbol, record.failures[0].message) == ('GLD', message)


def test_a_record_survives_a_write_and_read_back(tmp_path):
    record = run_started_at(STARTED, [outcome('SPY'), outcome('GLD', 'error', 'boom')])

    write_run(record, tmp_path)

    assert read_runs(tmp_path) == [record]


def test_the_file_is_named_and_dated_in_utc(tmp_path):
    path = write_run(run_started_at(STARTED, [outcome('SPY')]), tmp_path)

    assert path.name == '20261211T233004Z.json'
    assert '"started_at": "2026-12-11T23:30:04Z"' in path.read_text()


def test_runs_come_back_newest_first(tmp_path):
    older = run_started_at(STARTED, [outcome('SPY')])
    newer = run_started_at(datetime(2026, 12, 14, 23, 30, tzinfo=timezone.utc), [outcome('SPY')])
    write_run(older, tmp_path)
    write_run(newer, tmp_path)

    assert read_runs(tmp_path) == [newer, older]


def test_no_temporary_files_are_left_behind(tmp_path):
    write_run(run_started_at(STARTED, [outcome('SPY')]), tmp_path)

    assert list(tmp_path.rglob('*.tmp')) == []


def test_a_failed_run_keeps_the_error_and_does_not_count_for_catch_up(tmp_path):
    write_run(RunRecord('scheduled', STARTED, FINISHED, FAILED, error='RuntimeError: No response from TWS/Gateway'), tmp_path)

    assert read_runs(tmp_path)[0].status == FAILED
    assert newest_done_run_start(tmp_path) is None


def test_the_newest_usable_run_is_the_latest_one_that_collected(tmp_path):
    good = run_started_at(STARTED, [outcome('SPY')])
    later_failure = RunRecord('scheduled', datetime(2026, 12, 14, 23, 30, tzinfo=timezone.utc), FINISHED, FAILED, error='boom')
    write_run(good, tmp_path)
    write_run(later_failure, tmp_path)

    assert newest_done_run_start(tmp_path) == STARTED


def test_with_no_runs_stored_there_is_no_newest_run(tmp_path):
    assert read_runs(tmp_path) == []
    assert newest_done_run_start(tmp_path) is None


def test_a_run_is_done_unless_it_failed_or_left_an_error():
    clean = run_started_at(STARTED, [outcome('SPY')])
    answered = run_started_at(STARTED, [outcome('SPY'), outcome('XPT', 'no_data'), outcome('PAL', 'refused')])
    left_an_error = run_started_at(STARTED, [outcome('SPY'), outcome('GLD', 'error', 'boom')])
    could_not_run = RunRecord('scheduled', STARTED, FINISHED, FAILED, error='boom')

    assert [is_done(run) for run in (clean, answered, left_an_error, could_not_run)] == [True, True, False, False]


def test_the_newest_done_run_skips_runs_that_left_an_error(tmp_path):
    done = run_started_at(STARTED, [outcome('SPY')])
    later_with_error = run_started_at(datetime(2026, 12, 14, 23, 30, tzinfo=timezone.utc), [outcome('GLD', 'error')])
    write_run(done, tmp_path)
    write_run(later_with_error, tmp_path)

    assert newest_done_run_start(tmp_path) == STARTED


# ---- the request a run was asked to do ----

SOME_OF_IT = CollectionRequest(
    full_collection=False,
    symbols=('SPY', 'QQQ'), bar_sizes=('1d',),
    start=datetime(2026, 11, 1, tzinfo=timezone.utc), end=datetime(2026, 12, 1, tzinfo=timezone.utc),
)


def test_the_request_survives_being_written_and_read_back(tmp_path):
    record = RunRecord('request', STARTED, FINISHED, SUCCEEDED, request=SOME_OF_IT)
    write_run(record, tmp_path)

    assert read_runs(tmp_path) == [record]


def test_a_record_written_before_requests_existed_reads_as_everything():
    old_text = record_to_json(RunRecord('scheduled', STARTED, FINISHED, SUCCEEDED))
    without_request = json.dumps({key: value for key, value in json.loads(old_text).items() if key != 'request'})

    assert record_from_json(without_request).request == CollectionRequest()


def test_a_record_written_when_runs_had_retry_rounds_still_reads():
    text = record_to_json(RunRecord('scheduled', STARTED, FINISHED, SUCCEEDED))
    with_retry_rounds = json.dumps({**json.loads(text), 'retry_rounds': 2})

    assert record_from_json(with_retry_rounds) == record_from_json(text)


def test_a_run_that_is_not_a_full_collection_is_not_done_however_well_it_went():
    assert not is_done(RunRecord('request', STARTED, FINISHED, SUCCEEDED, request=SOME_OF_IT))
    assert is_done(RunRecord('request', STARTED, FINISHED, SUCCEEDED))


def test_a_run_for_some_instruments_does_not_count_as_the_newest_done_run(tmp_path):
    write_run(RunRecord('request', STARTED, FINISHED, SUCCEEDED, request=SOME_OF_IT), tmp_path)

    assert newest_done_run_start(tmp_path) is None
