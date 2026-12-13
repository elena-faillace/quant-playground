"""Tests for how IBKR's answers are classified and how a lost connection is handled. No TWS needed.

IBKR reuses error code 162 for very different situations, so the message text decides.
"""

import pytest
from collector_marketdata.ibkr.session import (
    NO_REPLY,
    ConnectionLost,
    IBError,
    IBSession,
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
