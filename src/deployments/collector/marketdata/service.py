"""`collector-service`: collects at the scheduled time, day after day, and tries again if a run failed.

The loop is one rule: wake up at the next scheduled time or in an hour, whichever comes first,
and ask "is the latest scheduled run done?". If not, run now. That single check covers
the scheduled run, the run made up after the container was down, and the retry after a
failed run (a failed run is not done, so the next hourly check tries again).
"""

import logging
import signal
import sys
import time

from marketdata.collect import execute_run
from marketdata.logging_setup import configure_logging, utc_now
from marketdata.runs.run_log import newest_done_run_start
from marketdata.runs.schedule import describe, next_check, parse_schedule, run_is_due
from marketdata.settings import load_settings

logger = logging.getLogger(__name__)


def main() -> int:
    # As the container's main process, Python ignores SIGTERM unless told otherwise,
    # so `docker stop` would wait ten seconds and then kill it.
    signal.signal(signal.SIGTERM, lambda signal_number, frame: sys.exit(0))

    settings = load_settings()
    configure_logging(settings.log_level)
    schedule = parse_schedule(settings.schedule_time, settings.schedule_days, settings.schedule_timezone)

    while True:
        if run_is_due(schedule, newest_done_run_start(settings.data_root), utc_now()):
            execute_run(settings, trigger='scheduled')

        wake_at = next_check(schedule, utc_now())
        logger.info(f'Next check: {describe(schedule, wake_at)}')
        time.sleep(max(0.0, (wake_at - utc_now()).total_seconds()))
