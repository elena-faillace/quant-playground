"""`collector-service`: runs a collection pass at the scheduled time, day after day.

On start it makes up for a missed run (the NAS was off at 23:30, or the project was being
updated), then it waits for each scheduled time in turn. A pass that fails is recorded by
`execute_run`; the loop here only waits and starts the next pass.
"""

import logging
import signal
import sys
import time
from collections.abc import Callable
from datetime import datetime

from collector.collect import execute_run
from collector.config import LONGEST_SLEEP_SECONDS
from collector.logging_setup import configure_logging, utc_now
from collector.runs.run_log import newest_usable_run_start
from collector.runs.schedule import catch_up_is_due, describe, next_run_after, parse_schedule
from collector.settings import load_settings

logger = logging.getLogger(__name__)


def wait_until(moment: datetime, now: Callable[[], datetime] = utc_now, sleep: Callable[[float], None] = time.sleep) -> None:
    while (remaining := (moment - now()).total_seconds()) > 0:
        sleep(min(remaining, LONGEST_SLEEP_SECONDS))


def main() -> int:
    # As the container's main process, Python ignores SIGTERM unless told otherwise,
    # so `docker stop` would wait ten seconds and then kill it.
    signal.signal(signal.SIGTERM, lambda signal_number, frame: sys.exit(0))

    settings = load_settings()
    configure_logging(settings.log_level)
    schedule = parse_schedule(settings.schedule_time, settings.schedule_days, settings.schedule_timezone)

    if catch_up_is_due(schedule, newest_usable_run_start(settings.data_root), utc_now()):
        logger.info('The latest scheduled run is missing: collecting now to catch up.')
        execute_run(settings, trigger='catch_up')

    while True:
        run_at = next_run_after(schedule, utc_now())
        logger.info(f'Next run: {describe(schedule, run_at)}')
        wait_until(run_at)
        execute_run(settings, trigger='scheduled')
