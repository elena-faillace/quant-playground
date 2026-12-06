"""Turn the results of a collection pass into text a person can read.

Pure formatting: nothing here prints or reads files, so every function can be tested
by comparing strings. Nothing is ever truncated; a long IBKR message stays whole.
"""

from datetime import datetime

import polars as pl

from quant_playground.marketdata.outcomes import CollectionOutcome, is_successful

COLUMN_GAP = '  '
NO_MESSAGE = '(no message from IBKR)'


def format_table(headers: list[str], rows: list[list]) -> str:
    """Align columns to their widest cell. Columns that hold only integers are right-aligned."""
    columns = list(zip(*rows)) if rows else [()] * len(headers)
    widths = [
        max([len(header)] + [len(str(cell)) for cell in column])
        for header, column in zip(headers, columns)
    ]
    right_aligned = [bool(column) and all(isinstance(cell, int) for cell in column) for column in columns]

    def format_row(cells: list) -> str:
        aligned = [
            str(cell).rjust(width) if right else str(cell).ljust(width)
            for cell, width, right in zip(cells, widths, right_aligned)
        ]
        return COLUMN_GAP.join(aligned).rstrip()

    return '\n'.join([format_row(headers)] + [format_row(row) for row in rows])


def format_progress_line(outcome: CollectionOutcome) -> str:
    """One line per request, printed while the job is running."""
    attempt_note = f' (attempt {outcome.attempts})' if outcome.attempts > 1 else ''
    return (
        f'{outcome.instrument.symbol:8s} {outcome.bar_size:5s} {outcome.status:8s} '
        f'{outcome.rows_fetched:5d} bars{attempt_note}  {outcome.detail}'
    ).rstrip()


def stored_ranges(store_summary: pl.DataFrame) -> dict[tuple[str, int], dict]:
    """Look up what is on disk for an instrument: (bar size, conId) -> rows, first bar, last bar."""
    return {(row['bar_size'], row['conId']): row for row in store_summary.iter_rows(named=True)}


def successful_table(successful: list[CollectionOutcome], store_summary: pl.DataFrame) -> str:
    stored = stored_ranges(store_summary)
    rows = []
    for outcome in successful:
        on_disk = stored[(outcome.bar_size, outcome.instrument.con_id)]
        rows.append([
            outcome.instrument.symbol,
            outcome.bar_size,
            outcome.rows_fetched,
            on_disk['rows'],
            on_disk['first_bar'],
            on_disk['last_bar'],
        ])
    headers = ['symbol', 'bar size', 'bars fetched', 'bars stored', 'first bar (UTC)', 'last bar (UTC)']
    return format_table(headers, rows)


def unsuccessful_table(unsuccessful: list[CollectionOutcome]) -> str:
    if not unsuccessful:
        return 'none'
    rows = [
        [outcome.instrument.symbol, outcome.bar_size, outcome.status, outcome.attempts, outcome.detail or NO_MESSAGE]
        for outcome in unsuccessful
    ]
    return format_table(['symbol', 'bar size', 'status', 'attempts', 'message'], rows)


def format_summary(
    outcomes: list[CollectionOutcome],
    store_summary: pl.DataFrame,
    finished_at: datetime,
    retry_rounds: int,
) -> str:
    """The end-of-run report: a headline, then what succeeded, then what did not."""
    successful = [outcome for outcome in outcomes if is_successful(outcome)]
    unsuccessful = [outcome for outcome in outcomes if not is_successful(outcome)]
    return '\n'.join([
        f'Collection finished {finished_at:%Y-%m-%d %H:%M} UTC',
        f'  {len(outcomes)} requests: {len(successful)} successful, {len(unsuccessful)} unsuccessful '
        f'(retry rounds used: {retry_rounds})',
        '',
        f'Successful ({len(successful)})',
        successful_table(successful, store_summary),
        '',
        f'Unsuccessful ({len(unsuccessful)})',
        unsuccessful_table(unsuccessful),
    ])
