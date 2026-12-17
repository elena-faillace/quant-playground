"""Tests for one collection run. No TWS: a stand-in function answers instead of IBKR."""

from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timedelta, timezone

from collector_marketdata import collect
from collector_marketdata.ibkr.session import ConnectionLost, GatewaySilent
from collector_marketdata.instruments.universe import Instrument
from collector_marketdata.runs.outcomes import CollectionOutcome
from collector_marketdata.runs.request import CollectionRequest
from collector_marketdata.runs.run_lock import run_lock
from collector_marketdata.runs.run_log import (
    FAILED,
    SUCCEEDED,
    FailedRequest,
    RunRecord,
    read_runs,
)
from collector_marketdata.settings import Settings


def instrument(symbol: str) -> Instrument:
    return Instrument(
        symbol=symbol, con_id=hash(symbol) % 100_000, sec_type='STK', exchange='ARCA', currency='USD',
        series='TRADES', bar_sizes=('1d',), role='signal', group='test',
    )


def outcome(symbol: str, status: str) -> CollectionOutcome:
    return CollectionOutcome(instrument(symbol), '1d', status, rows_fetched=0, detail='')


# ---- execute_run: one whole pass, with the IBKR part replaced by a stand-in ----

def settings_for(data_root) -> Settings:
    return Settings(host='gateway', port=4004, client_id=1, data_root=data_root)


def test_a_pass_that_breaks_is_recorded_as_failed_instead_of_stopping_the_service(tmp_path, monkeypatch):
    def gateway_is_down(settings, request):
        raise RuntimeError('No response from TWS/Gateway')
    monkeypatch.setattr(collect, 'collect', gateway_is_down)

    record = collect.execute_run(settings_for(tmp_path), trigger='scheduled')

    assert record.status == FAILED
    assert 'No response from TWS/Gateway' in record.error
    assert read_runs(tmp_path) == [record]


def test_a_good_pass_is_recorded_with_its_summary_and_trigger(tmp_path, monkeypatch):
    monkeypatch.setattr(collect, 'collect', lambda settings, request: [outcome('SPY', 'ok')])
    monkeypatch.setattr(collect, 'summarise_store', lambda data_root: None)
    monkeypatch.setattr(collect, 'format_summary', lambda *args: 'the summary')

    record = collect.execute_run(settings_for(tmp_path), trigger='scheduled')

    assert (record.status, record.trigger, record.summary) == (SUCCEEDED, 'scheduled', 'the summary')
    assert record.started_at.tzinfo == timezone.utc


def test_a_pass_is_skipped_and_nothing_is_recorded_while_another_is_running(tmp_path, monkeypatch):
    def must_not_run(settings, request):
        raise AssertionError('the pass should have been skipped')
    monkeypatch.setattr(collect, 'collect', must_not_run)

    with run_lock(tmp_path):
        record = collect.execute_run(settings_for(tmp_path), trigger='manual')

    assert record is None
    assert read_runs(tmp_path) == []


def test_a_connection_lost_mid_pass_is_recorded_as_a_failed_run(tmp_path, monkeypatch):
    def gateway_disappears(settings, request):
        raise ConnectionLost()
    monkeypatch.setattr(collect, 'collect', gateway_disappears)

    record = collect.execute_run(settings_for(tmp_path), trigger='scheduled')

    assert record.status == FAILED
    assert 'Lost connection to TWS/Gateway' in record.error


def test_a_gateway_that_stops_answering_is_recorded_as_a_failed_run_and_logged_as_one_line(tmp_path, monkeypatch, caplog):
    def gateway_goes_silent(settings, request):
        raise GatewaySilent()
    monkeypatch.setattr(collect, 'collect', gateway_goes_silent)

    record = collect.execute_run(settings_for(tmp_path), trigger='scheduled')

    assert record.status == FAILED
    assert 'stopped answering' in record.error
    errors = [line for line in caplog.records if line.levelname == 'ERROR']
    assert len(errors) == 1
    assert errors[0].exc_info is None


def a_run(status, failures=(), started=datetime(2026, 12, 11, 23, 30, tzinfo=timezone.utc), seconds=252):
    return RunRecord('scheduled', started, started + timedelta(seconds=seconds), status,
                     requests=135, successful=135 - len(failures),
                     failures=tuple(failures), summary='')


def test_the_finish_line_of_a_clean_run_says_how_long_and_how_many():
    assert collect.finish_line(a_run('succeeded')) == 'Run succeeded in 4m12s: 135 of 135 requests successful.'


def test_the_finish_line_says_when_a_leftover_error_means_another_try():
    run = a_run('partial', [FailedRequest('GLD', '1d', 'error', 6, 'boom')])

    assert 'will try again' in collect.finish_line(run)


def test_the_finish_line_does_not_promise_another_try_for_answers_that_will_not_change():
    run = a_run('partial', [FailedRequest('XPT', '1d', 'no_data', 1, '')])

    assert 'will try again' not in collect.finish_line(run)


def test_a_failed_run_says_it_will_be_tried_again():
    assert collect.finish_line(a_run('failed', seconds=5)) == (
        'Run failed after 5s. It counts as not done, so the next hourly check will try again.'
    )


def test_an_unreachable_gateway_is_logged_as_one_line_without_a_traceback(tmp_path, monkeypatch, caplog):
    def gateway_disappears(settings, request):
        raise ConnectionLost()
    monkeypatch.setattr(collect, 'collect', gateway_disappears)

    collect.execute_run(settings_for(tmp_path), trigger='scheduled')

    errors = [record for record in caplog.records if record.levelname == 'ERROR']
    assert len(errors) == 1
    assert errors[0].exc_info is None


def test_an_unexpected_error_is_logged_with_its_traceback(tmp_path, monkeypatch, caplog):
    def a_bug(settings, request):
        raise ValueError('a bug')
    monkeypatch.setattr(collect, 'collect', a_bug)

    collect.execute_run(settings_for(tmp_path), trigger='scheduled')

    errors = [record for record in caplog.records if record.levelname == 'ERROR']
    assert errors[0].exc_info is not None


# ---- a request: what is asked for reaches the run, its record and its log ----

SOME_OF_IT = CollectionRequest(full_collection=False, symbols=('SPY',), bar_sizes=('1d',))


def test_a_run_records_what_it_was_asked_for(tmp_path, monkeypatch):
    monkeypatch.setattr(collect, 'collect', lambda settings, request: [outcome('SPY', 'ok')])
    monkeypatch.setattr(collect, 'summarise_store', lambda data_root: None)
    monkeypatch.setattr(collect, 'format_summary', lambda *args: 'the summary')

    record = collect.execute_run(settings_for(tmp_path), trigger='request', request=SOME_OF_IT)

    assert record.request == SOME_OF_IT
    assert read_runs(tmp_path)[0].request == SOME_OF_IT


def test_the_start_line_says_when_it_is_a_full_collection(tmp_path, monkeypatch, caplog):
    caplog.set_level('INFO')
    monkeypatch.setattr(collect, 'collect', lambda settings, request: [outcome('SPY', 'ok')])
    monkeypatch.setattr(collect, 'summarise_store', lambda data_root: None)
    monkeypatch.setattr(collect, 'format_summary', lambda *args: 'the summary')

    collect.execute_run(settings_for(tmp_path), trigger='scheduled')

    assert 'Run started (trigger: scheduled; full collection)' in caplog.messages


def test_the_start_line_says_what_is_collected(tmp_path, monkeypatch, caplog):
    caplog.set_level('INFO')
    monkeypatch.setattr(collect, 'collect', lambda settings, request: [outcome('SPY', 'ok')])
    monkeypatch.setattr(collect, 'summarise_store', lambda data_root: None)
    monkeypatch.setattr(collect, 'format_summary', lambda *args: 'the summary')

    collect.execute_run(settings_for(tmp_path), trigger='request', request=SOME_OF_IT)

    assert 'Run started (trigger: request; SPY; 1d; recent window)' in caplog.messages


def test_a_run_for_some_instruments_does_not_promise_another_try():
    run = replace(a_run('failed', seconds=5), request=SOME_OF_IT)

    assert collect.finish_line(run) == 'Run failed after 5s.'


def test_collecting_asks_only_for_what_the_request_names(tmp_path, monkeypatch):
    asked = []

    @contextmanager
    def fake_session(settings):
        yield 'a session'

    def fake_collect_bars(session, instrument, bar_size, window, data_root):
        asked.append((instrument.symbol, bar_size, window))
        return CollectionOutcome(instrument, bar_size, 'ok', rows_fetched=1, detail='')

    monkeypatch.setattr(collect, 'load_universe', lambda path: [instrument('SPY'), instrument('QQQ')])
    monkeypatch.setattr(collect, 'ib_session', fake_session)
    monkeypatch.setattr(collect, 'collect_bars', fake_collect_bars)

    outcomes = collect.collect(settings_for(tmp_path), SOME_OF_IT)

    assert asked == [('SPY', '1d', ('1 M', ''))]
    assert [o.instrument.symbol for o in outcomes] == ['SPY']
