"""Tests for the log format: every line starts with the UTC date and time."""

import io
import logging
from datetime import datetime, timezone

from collector_marketdata.config import LOG_DATE_FORMAT, LOG_FORMAT
from collector_marketdata.logging_setup import UtcFormatter, configure_logging


def test_a_log_line_starts_with_the_utc_date_and_time():
    moment = datetime(2026, 12, 11, 23, 30, 4, tzinfo=timezone.utc)
    record = logging.LogRecord('collector', logging.INFO, __file__, 1, 'SPY 1d ok', None, None)
    record.created = moment.timestamp()

    line = UtcFormatter(LOG_FORMAT, LOG_DATE_FORMAT).format(record)

    assert line == '2026-12-11 23:30:04 | SPY 1d ok'


def test_configured_logging_writes_to_the_stream_and_respects_the_level():
    stream = io.StringIO()
    root = logging.getLogger()
    saved_handlers, saved_level = root.handlers[:], root.level
    try:
        configure_logging('WARNING', stream)
        logging.getLogger('collector_marketdata.test').info('hidden')
        logging.getLogger('collector_marketdata.test').warning('shown')
    finally:
        root.handlers[:], root.level = saved_handlers, saved_level

    assert stream.getvalue().endswith(' | shown\n')
    assert 'hidden' not in stream.getvalue()


def test_the_ibkr_librarys_chatter_is_hidden_but_our_own_lines_are_shown():
    stream = io.StringIO()
    root = logging.getLogger()
    saved_handlers, saved_level = root.handlers[:], root.level
    try:
        configure_logging('INFO', stream)
        logging.getLogger('ibapi.client').info('SENDING reqHistoricalData ...')
        logging.getLogger('collector_marketdata.collect').info('SPY 1d ok')
    finally:
        root.handlers[:], root.level = saved_handlers, saved_level
        logging.getLogger('ibapi').setLevel(logging.NOTSET)

    assert 'SENDING' not in stream.getvalue()
    assert 'SPY 1d ok' in stream.getvalue()
