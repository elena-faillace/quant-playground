"""`collector-service`: collects at the scheduled time, day after day, and tries again if a run failed.
It also listens for requests to collect now (trigger.py).

The loop is one rule: ask "is the latest scheduled run done?". If not, run now. That single check
covers the scheduled run, the run made up after the container was down, and the retry after a
failed run (a failed run is not done). Then sleep: until the next scheduled time if the run is
done, or an hour if it is not, so a failed run is tried again an hour later.
"""

import logging
import signal
import sys
import threading
import time
from datetime import datetime, timezone

import uvicorn

from collector_marketdata import trigger
from collector_marketdata.collect import execute_run
from collector_marketdata.config import RETRY_FAILED_RUN_EVERY_SECONDS
from collector_marketdata.logging_setup import configure_logging
from collector_marketdata.runs.run_log import newest_done_run_start
from collector_marketdata.runs.schedule import (
    describe,
    latest_run_before,
    next_check,
    parse_schedule,
    run_is_due,
)
from collector_marketdata.settings import load_settings

logger = logging.getLogger(__name__)


def main() -> int:
    # As the container's main process, Python ignores SIGTERM unless told otherwise,
    # so `docker stop` would wait ten seconds and then kill it.
    signal.signal(signal.SIGTERM, lambda signal_number, frame: sys.exit(0))

    settings = load_settings()
    configure_logging(settings.log_level)
    schedule = parse_schedule(settings.schedule_time, settings.schedule_days, settings.schedule_timezone)

    logger.info(
        f'Service started. Schedule: {settings.schedule_days} at {settings.schedule_time} {settings.schedule_timezone}; '
        f'a run that is not done is retried every {RETRY_FAILED_RUN_EVERY_SECONDS // 60} min; data folder {settings.data_root}'
    )

    # The requests are answered on their own thread; the run lock keeps them and the loop from overlapping.
    # log_config=None lets uvicorn's lines use our UTC time format.
    threading.Thread(
        target=uvicorn.run,
        args=(trigger.app,),
        kwargs={'host': '0.0.0.0', 'port': settings.collector_port, 'log_config': None},
        daemon=True,
    ).start()

    while True:
        now = datetime.now(timezone.utc)
        newest_done = newest_done_run_start(settings.data_root)
        latest_due = describe(schedule, latest_run_before(schedule, now))
        if run_is_due(schedule, newest_done, now):
            last_done = f'{newest_done:%Y-%m-%d %H:%M} UTC' if newest_done else 'none yet'
            logger.info(f'Latest scheduled run ({latest_due}) is not done (last done run: {last_done}): collecting now')
            execute_run(settings, trigger='scheduled')
        else:
            logger.info(f'Latest scheduled run ({latest_due}) is done: nothing to collect')

        now = datetime.now(timezone.utc)    # the run above may have taken minutes
        still_due = run_is_due(schedule, newest_done_run_start(settings.data_root), now)
        wake_at = next_check(schedule, now, still_due)
        logger.info(f'Next check: {describe(schedule, wake_at)}')
        time.sleep(max(0.0, (wake_at - now).total_seconds()))
