"""Tests for the log format: every line starts with the UTC date and time."""

import io
import logging
from datetime import datetime, timezone

from collector.config import LOG_DATE_FORMAT, LOG_FORMAT
from collector.logging_setup import UtcFormatter, configure_logging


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
        logging.getLogger('collector.test').info('hidden')
        logging.getLogger('collector.test').warning('shown')
    finally:
        root.handlers[:], root.level = saved_handlers, saved_level

    assert stream.getvalue().endswith(' | shown\n')
    assert 'hidden' not in stream.getvalue()
