"""Tests for how IBKR's error answers are classified. No TWS needed.

IBKR reuses error code 162 for very different situations, so the message text decides.
"""

from quant_playground.marketdata.ib_session import (
    NO_REPLY,
    IBError,
    is_no_data_answer,
    is_pacing_violation,
    is_permission_refusal,
    is_worth_retrying,
)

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
