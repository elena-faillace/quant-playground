"""Turns on logging: every line starts with its UTC date and time.

Docker's log viewer shows only what the program writes, so without a time a line like
"SPY 1d ok" cannot be placed. There is no process name: each container runs one program,
and its name is the container's. The format and level are set in config.py.
"""

import logging
import sys
import time
from datetime import datetime, timezone
from typing import TextIO

from marketdata.config import IBAPI_LOG_LEVEL, LOG_DATE_FORMAT, LOG_FORMAT


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class UtcFormatter(logging.Formatter):
    converter = time.gmtime    # the standard formatter uses local time unless told otherwise


def configure_logging(level: str, stream: TextIO | None = None) -> None:
    """Call once, first thing in a command, with the level from the settings (e.g. 'INFO')."""
    handler = logging.StreamHandler(stream or sys.stdout)
    handler.setFormatter(UtcFormatter(LOG_FORMAT, LOG_DATE_FORMAT))
    logging.basicConfig(level=level, handlers=[handler], force=True)
    logging.getLogger('ibapi').setLevel(IBAPI_LOG_LEVEL)    # the library is far chattier than our own lines
