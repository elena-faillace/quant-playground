"""A lock so that only one collection pass runs at a time.

Two passes at once would use the same IBKR client id (IBKR refuses one of them), and could both
rewrite the same Parquet file, so the later write would silently drop the other's new rows.

The lock is an operating-system lock on a small file. The system lets go of it when the process
ends for any reason, including a crash or `docker stop`, so it can never be left stuck.
"""

import fcntl
from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from collector_marketdata.config import LOCK_FILE


class RunAlreadyInProgress(Exception):
    """Another pass holds the lock. `since` is the UTC time it wrote when it started."""

    def __init__(self, since: str):
        super().__init__(f'another collection run has been running since {since}')
        self.since = since


@contextmanager
def run_lock(data_root: Path) -> Generator[None]:
    """Hold the lock for the `with` block, or raise RunAlreadyInProgress straight away."""
    path = data_root / LOCK_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'a+') as lock_file:
        try:
            fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            lock_file.seek(0)
            raise RunAlreadyInProgress(lock_file.read().strip() or 'an unknown time') from None
        lock_file.truncate(0)
        lock_file.write(f'{datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC')
        lock_file.flush()
        try:
            yield
        finally:
            lock_file.truncate(0)
