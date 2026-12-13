"""Every assumption the collector makes, in one place.

Read this file to see what the collector takes for granted: where it keeps things, what it asks
IBKR for, how patient it is, and when it runs. Change a value here and every module follows.
(Things that must be set per deployment, such as the Gateway address and the schedule, come
from the compose file instead; the defaults for those are at the end of this file.)

This module imports nothing from the collector, so any module may import it.
"""

from pathlib import Path

# ---- Where things are kept ---------------------------------------------------------------

# Everything is stored under DATA_ROOT, which the compose file sets (`/data` in the container).
DEFAULT_DATA_ROOT = './data'
META_FOLDER = Path('meta')
CONTRACTS_FILE = META_FOLDER / 'contracts.parquet'                     # the universe as IBKR contracts
RUN_LOG_FOLDER = META_FOLDER / 'collector_runs'                        # one JSON file per run
LOCK_FILE = META_FOLDER / 'locks' / 'collector-lock.lock'              # kept apart from the run files

UNIVERSE_PATH = Path(__file__).resolve().parent / 'instruments' / 'universe.yaml'      # which instruments to collect
# Laptop only: the .env the notebooks use. In a container this path does not exist and is skipped.
LOCAL_ENV_FILE = Path(__file__).resolve().parents[3] / 'quant_playground' / '.env'

# ---- What a collection pass asks for ------------------------------------------------------

# How far back each pass looks. Passes overlap on purpose: that is how a missed night is filled
# and late corrections are picked up. Longer gaps are for the backfill job.
RECENT_WINDOW = {'1d': '1 M', '1min': '2 D'}
# The most one IBKR request returns, in days. A manual collection over a longer range is refused:
# cutting a long range into requests like these is the backfill job.
MAX_REQUEST_DAYS = {'1d': 365, '1min': 2}
INCLUDE_OUTSIDE_REGULAR_HOURS = 0     # 0 = all trading hours, not just regular hours

# Requests that do not succeed are asked again, in rounds, after a pause.
MAX_RETRY_ROUNDS = 5
WAIT_BETWEEN_ROUNDS_SECONDS = 30
FAILED_STATUSES = ('refused', 'error')    # a pass that ends with these still failing exits with an error

# ---- How patient we are with IBKR ---------------------------------------------------------

CONNECT_TIMEOUT_SECONDS = 5
REQUEST_TIMEOUT_SECONDS = 60
MIN_SECONDS_BETWEEN_REQUESTS = 1.1          # keeps clear of IBKR's pacing limits
WAIT_BEFORE_RETRY_SECONDS = 5               # one quick retry inside a request, for noise
WAIT_AFTER_PACING_VIOLATION_SECONDS = 60

# ---- When the service runs ----------------------------------------------------------------

# The schedule is a local time on some weekdays. 23:30 London is after the US close (21:00)
# and the Friday FX close (22:00), so each run collects a finished day.
# These are only defaults: the compose file sets SCHEDULE_TIME, SCHEDULE_DAYS and SCHEDULE_TIMEZONE.
DEFAULT_SCHEDULE_TIME = '23:30'
DEFAULT_SCHEDULE_DAYS = 'mon,tue,wed,thu,fri'
DEFAULT_SCHEDULE_TIMEZONE = 'Europe/London'

# The service wakes at the next scheduled time or after this long, whichever comes first, and asks
# "is the latest scheduled run done?". So this is also how soon a failed run is tried again.
CHECK_EVERY_SECONDS = 3600

# The collector service also listens here, so a collection can be started with an HTTP request.
# Our services use 42xx: the API is 4200, the dashboard will be 4210, the collector is 4220.
DEFAULT_COLLECTOR_PORT = '4220'

# ---- Connection and logging defaults --------------------------------------------------------

DEFAULT_CLIENT_ID = '1'
DEFAULT_LOG_LEVEL = 'INFO'                 # LOG_LEVEL in the compose file; WARNING hides IBKR's notices
LOG_FORMAT = '%(asctime)s | %(message)s'   # every line starts with its time, always UTC
LOG_DATE_FORMAT = '%Y-%m-%d %H:%M:%S'
# The IBKR library logs every message it sends and receives at INFO (pages of them). Only its
# warnings are shown; set this to 'INFO' to see the raw conversation when debugging.
IBAPI_LOG_LEVEL = 'WARNING'
