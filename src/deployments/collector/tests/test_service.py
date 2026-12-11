"""Tests for the service's waiting: it sleeps in short steps until the moment arrives."""

from datetime import datetime, timedelta, timezone

from collector.config import LONGEST_SLEEP_SECONDS
from collector.service import wait_until


class FakeClock:
    def __init__(self, start: datetime):
        self.current = start
        self.sleeps: list[float] = []

    def now(self) -> datetime:
        return self.current

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.current += timedelta(seconds=seconds)


def test_it_waits_in_steps_no_longer_than_the_limit_and_ends_on_time():
    clock = FakeClock(datetime(2026, 12, 11, 23, 0, tzinfo=timezone.utc))

    target = clock.current + timedelta(seconds=2 * LONGEST_SLEEP_SECONDS + 30)

    wait_until(target, clock.now, clock.sleep)

    assert clock.sleeps == [LONGEST_SLEEP_SECONDS, LONGEST_SLEEP_SECONDS, 30]
    assert clock.current == target


def test_it_does_not_wait_for_a_moment_that_has_passed():
    clock = FakeClock(datetime(2026, 12, 11, 23, 0, tzinfo=timezone.utc))

    wait_until(datetime(2026, 12, 11, 22, 0, tzinfo=timezone.utc), clock.now, clock.sleep)

    assert clock.sleeps == []
