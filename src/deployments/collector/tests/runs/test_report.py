"""Tests for the text report: what a person reads at the end of a collection run."""

from datetime import datetime, timezone

import polars as pl
from collector_marketdata.instruments.universe import Instrument
from collector_marketdata.runs.outcomes import CollectionOutcome
from collector_marketdata.runs.report import (
    format_progress_line,
    format_summary,
    format_table,
)

FINISHED_AT = datetime(2026, 12, 6, 22, 41, tzinfo=timezone.utc)
ONE_SENTENCE = 'Historical Market Data Service query message:HMDS server disconnect occurred while the market was busy'
LONG_MESSAGE = f'{ONE_SENTENCE} {ONE_SENTENCE}'    # well over 100 characters


def instrument(symbol: str, con_id: int) -> Instrument:
    return Instrument(
        symbol=symbol, con_id=con_id, sec_type='STK', exchange='ARCA', currency='USD',
        series='TRADES', bar_sizes=('1d', '1min'), role='signal', group='test',
    )


def outcome(symbol: str, con_id: int, bar_size: str = '1d', status: str = 'ok', **fields) -> CollectionOutcome:
    defaults = dict(rows_fetched=21, detail='', attempts=1)
    return CollectionOutcome(instrument(symbol, con_id), bar_size, status, **{**defaults, **fields})


def store_summary(*rows: tuple) -> pl.DataFrame:
    """Rows are (bar_size, conId, rows, first_bar, last_bar), like `summarise_store` returns."""
    return pl.DataFrame(
        list(rows),
        schema={'bar_size': pl.String, 'conId': pl.Int64, 'rows': pl.UInt32,
                'first_bar': pl.String, 'last_bar': pl.String},
        orient='row',
    )


def test_a_table_pads_columns_to_the_widest_cell():
    table = format_table(['symbol', 'rows'], [['SPY', 5], ['XAUUSD', 123]])

    assert table.split('\n') == [
        'symbol  rows',
        'SPY        5',
        'XAUUSD   123',
    ]


def test_a_table_never_shortens_a_long_cell():
    table = format_table(['message'], [[LONG_MESSAGE]])

    assert LONG_MESSAGE in table


def test_a_progress_line_names_the_instrument_and_shows_the_whole_message():
    failed = outcome('GLD', 51529211, status='error', rows_fetched=0, detail=LONG_MESSAGE, attempts=3)

    line = format_progress_line(failed)

    assert line.startswith('GLD')
    assert 'attempt 3' in line
    assert LONG_MESSAGE in line


def test_the_summary_lists_successes_by_symbol_with_what_is_stored():
    summary = format_summary(
        [outcome('SPY', 756733)],
        store_summary(('1d', 756733, 21, '2026-11-05', '2026-12-04')),
        FINISHED_AT,
        retry_rounds=0,
    )

    assert 'Collection finished 2026-12-06 22:41 UTC' in summary
    assert '1 requests: 1 successful, 0 unsuccessful' in summary
    assert 'Successful (1)' in summary
    success_row = next(line for line in summary.split('\n') if line.startswith('SPY'))
    assert success_row.split() == ['SPY', '1d', '21', '21', '2026-11-05', '2026-12-04']


def test_the_summary_lists_failures_with_attempts_and_the_full_message():
    failed = outcome('GLD', 51529211, status='error', rows_fetched=0, detail=LONG_MESSAGE, attempts=6)

    summary = format_summary([failed], store_summary(), FINISHED_AT, retry_rounds=5)

    assert 'Unsuccessful (1)' in summary
    assert 'retry rounds used: 5' in summary
    failure_row = next(line for line in summary.split('\n') if line.startswith('GLD'))
    assert failure_row.split()[:4] == ['GLD', '1d', 'error', '6']
    assert LONG_MESSAGE in failure_row


def test_the_unsuccessful_table_says_none_when_everything_worked():
    summary = format_summary(
        [outcome('SPY', 756733)],
        store_summary(('1d', 756733, 21, '2026-11-05', '2026-12-04')),
        FINISHED_AT,
        retry_rounds=0,
    )

    assert summary.endswith('Unsuccessful (0)\nnone')


def test_a_failure_with_no_message_is_still_explained():
    silent_failure = outcome('GLD', 51529211, status='no_data', rows_fetched=0, detail='')

    summary = format_summary([silent_failure], store_summary(), FINISHED_AT, retry_rounds=0)

    assert '(no message from IBKR)' in summary
