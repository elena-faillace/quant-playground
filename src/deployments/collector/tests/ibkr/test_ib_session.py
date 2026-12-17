"""Tests for how IBKR's answers are classified and how a lost connection is handled. No TWS needed.

IBKR reuses error code 162 for very different situations, so the message text decides.
"""

import pytest
from collector_marketdata.config import MAX_SILENT_REQUESTS_IN_A_ROW
from collector_marketdata.ibkr import session as session_module
from collector_marketdata.ibkr.session import (
    NO_REPLY,
    ConnectionLost,
    GatewaySilent,
    HistoryResult,
    IBError,
    IBSession,
    describe_error,
    fetch_history,
    is_no_data_answer,
    is_pacing_violation,
    is_permission_refusal,
    is_worth_retrying,
)
from ibapi.contract import Contract

NO_PERMISSION = IBError(162, 'Historical Market Data Service error message:No market data permissions for IDEALPRO CASH')
QUERY_FAILED = IBError(162, 'Historical Market Data Service error message:Query failed')
NO_DATA = IBError(162, 'Historical Market Data Service error message:HMDS query returned no data: XPTUSD@SMART Midpoint')
PACING = IBError(162, 'Historical Market Data Service error message:Historical data request pacing violation')
SERVER_DISCONNECT = IBError(162, 'Historical Market Data Service query message:HMDS server disconnect occurred')
NOT_LISTED = IBError(200, 'No security definition has been found for the request')


def test_a_162_that_mentions_permissions_is_a_refusal():
    assert is_permission_refusal(NO_PERMISSION)


def test_a_162_without_the_word_permission_is_not_a_refusal():
    assert not is_permission_refusal(QUERY_FAILED)
    assert not is_permission_refusal(NO_DATA)


def test_no_data_is_recognised_by_its_message():
    assert is_no_data_answer(NO_DATA)
    assert not is_no_data_answer(NO_PERMISSION)


def test_pacing_violations_are_recognised():
    assert is_pacing_violation(PACING)
    assert not is_pacing_violation(QUERY_FAILED)


def test_silence_pacing_and_server_hiccups_are_worth_retrying():
    for error in (NO_REPLY, PACING, QUERY_FAILED, SERVER_DISCONNECT):
        assert is_worth_retrying(error)


def test_real_answers_are_not_retried():
    for error in (NO_PERMISSION, NO_DATA, NOT_LISTED):
        assert not is_worth_retrying(error)


def test_a_closed_connection_wakes_every_request_that_is_waiting():
    session = IBSession()
    request_id = session.start_request()
    assert not session.request_finished[request_id].is_set()

    session.connectionClosed()

    assert session.request_finished[request_id].is_set()
    assert session.connection_lost.is_set()


def test_asking_for_bars_after_the_connection_closed_fails_at_once_instead_of_timing_out():
    session = IBSession()
    session.connectionClosed()

    with pytest.raises(ConnectionLost):
        session.request_history(Contract(), 'TRADES', '1 M', '1d')


def test_the_end_time_reaches_ibkr():
    session = IBSession()
    sent = []

    def answer_at_once(request_id, contract, end, *rest):
        sent.append(end)
        session.request_finished[request_id].set()

    session.reqHistoricalData = answer_at_once

    session.request_history(Contract(), 'TRADES', '5 D', '1d', end='20261110-06:00:00')
    session.request_history(Contract(), 'TRADES', '1 M', '1d')

    assert sent == ['20261110-06:00:00', '']


# ---- a Gateway that is connected but silent ----

def a_session_answering(monkeypatch, answers):
    """A session whose requests are answered from `answers`, one HistoryResult per request, with no waiting."""
    session = IBSession()
    scripted = iter(answers)
    monkeypatch.setattr(session, 'request_history', lambda *args, **kwargs: next(scripted))
    monkeypatch.setattr(session_module.time, 'sleep', lambda seconds: None)
    return session


SILENCE = HistoryResult(bars=[], error=NO_REPLY)
REFUSAL = HistoryResult(bars=[], error=NO_PERMISSION)


def ask(session):
    instrument = type('Stand-in', (), {'symbol': 'GLD', 'series': 'TRADES', 'con_id': 1, 'sec_type': 'STK',
                                       'exchange': 'ARCA', 'currency': 'USD'})()
    return fetch_history(session, instrument, '1 M', '1d')


def test_requests_in_a_row_with_no_reply_stop_the_pass(monkeypatch):
    # each request is asked twice (the quick retry), so two silences per request
    session = a_session_answering(monkeypatch, [SILENCE] * 2 * MAX_SILENT_REQUESTS_IN_A_ROW)

    for _ in range(MAX_SILENT_REQUESTS_IN_A_ROW - 1):
        ask(session)
    with pytest.raises(GatewaySilent):
        ask(session)


def test_any_answer_starts_the_count_again(monkeypatch):
    almost_enough = MAX_SILENT_REQUESTS_IN_A_ROW - 1
    # silent requests are asked twice (the quick retry); the refusal is a single answer
    answers = [SILENCE] * 2 * almost_enough + [REFUSAL] + [SILENCE] * 2 * almost_enough
    session = a_session_answering(monkeypatch, answers)

    for _ in range(almost_enough + 1 + almost_enough):
        ask(session)    # raises if the refusal did not reset the count


def test_a_request_that_gets_an_answer_on_the_quick_retry_is_not_silent(monkeypatch):
    session = a_session_answering(monkeypatch, [SILENCE, HistoryResult(bars=[], error=None)])

    ask(session)

    assert session.silent_requests_in_a_row == 0


# ---- what IBKR says is logged ----

def test_a_broken_data_farm_is_always_logged_as_a_warning(caplog):
    session = IBSession()

    session.error(-1, 0, 2105, 'HMDS data farm connection is broken:ushmds')
    session.error(-1, 0, 2105, 'HMDS data farm connection is broken:ushmds')

    assert [record.levelname for record in caplog.records] == ['WARNING', 'WARNING']
    assert 'IBKR farm 2105' in caplog.records[0].getMessage()


def test_an_info_notice_is_logged_once_per_session(caplog):
    caplog.set_level('INFO')
    session = IBSession()

    session.error(-1, 0, 2104, 'Market data farm connection is OK:usfarm')
    session.error(-1, 0, 2104, 'Market data farm connection is OK:usfarm')
    session.error(-1, 0, 2106, 'HMDS data farm connection is OK:ushmds')

    assert [record.getMessage() for record in caplog.records] == [
        'IBKR notice 2104: Market data farm connection is OK:usfarm',
        'IBKR notice 2106: HMDS data farm connection is OK:ushmds',
    ]


def test_an_error_is_described_with_its_code_but_our_own_no_reply_has_none():
    assert describe_error(NOT_LISTED) == '200: No security definition has been found for the request'
    assert describe_error(NO_REPLY) == 'timeout - no reply from TWS'
