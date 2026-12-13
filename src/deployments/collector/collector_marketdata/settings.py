"""Settings, read from environment variables.

In a container the variables come from docker compose. On the laptop they come from the
.env file that the notebooks already use, if it exists. A variable that is already set
in the environment always wins over the file.
"""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

from collector_marketdata.config import (
    DEFAULT_CLIENT_ID,
    DEFAULT_COLLECTOR_PORT,
    DEFAULT_DATA_ROOT,
    DEFAULT_LOG_LEVEL,
    DEFAULT_SCHEDULE_DAYS,
    DEFAULT_SCHEDULE_TIME,
    DEFAULT_SCHEDULE_TIMEZONE,
    LOCAL_ENV_FILE,
)


@dataclass(frozen=True)
class Settings:
    host: str
    port: int
    client_id: int
    data_root: Path
    # When the service collects: a local time on some weekdays. Only the service reads these.
    schedule_time: str = DEFAULT_SCHEDULE_TIME
    schedule_days: str = DEFAULT_SCHEDULE_DAYS
    schedule_timezone: str = DEFAULT_SCHEDULE_TIMEZONE
    log_level: str = DEFAULT_LOG_LEVEL
    collector_port: int = int(DEFAULT_COLLECTOR_PORT)    # where the service takes requests to collect


def load_settings() -> Settings:
    """Read TWS connection details and the data folder from the environment."""
    load_dotenv(LOCAL_ENV_FILE, override=False)
    host = os.getenv('IBKR_HOST')
    port = os.getenv('IBKR_PAPER_PORT')
    if not (host and port):
        raise RuntimeError('Missing IBKR_HOST or IBKR_PAPER_PORT: set them in the environment or in .env')

    data_root = Path(os.getenv('DATA_ROOT', DEFAULT_DATA_ROOT)).expanduser().resolve()
    return Settings(
        host=host,
        port=int(port),
        client_id=int(os.getenv('IBKR_CLIENT_ID', DEFAULT_CLIENT_ID)),
        data_root=data_root,
        schedule_time=os.getenv('SCHEDULE_TIME', DEFAULT_SCHEDULE_TIME),
        schedule_days=os.getenv('SCHEDULE_DAYS', DEFAULT_SCHEDULE_DAYS),
        schedule_timezone=os.getenv('SCHEDULE_TIMEZONE', DEFAULT_SCHEDULE_TIMEZONE),
        log_level=os.getenv('LOG_LEVEL', DEFAULT_LOG_LEVEL).upper(),
        collector_port=int(os.getenv('COLLECTOR_PORT', DEFAULT_COLLECTOR_PORT)),
    )
