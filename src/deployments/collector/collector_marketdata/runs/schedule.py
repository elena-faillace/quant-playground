"""When the collector runs: a local time of day on some weekdays.

The schedule is written in a local time zone (23:30 in London) because that is how a person
thinks about it, but everything this module takes and returns is a UTC datetime. The local
time is only used inside, to find the matching UTC instant, so the clock change in
March and October moves the UTC time of a run and nothing else.
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from collector_marketdata.config import RETRY_FAILED_RUN_EVERY_SECONDS

WEEKDAY_NUMBERS = {'mon': 0, 'tue': 1, 'wed': 2, 'thu': 3, 'fri': 4, 'sat': 5, 'sun': 6}
DAYS_TO_SEARCH = 8     # a week always contains a run day, so this is enough in both directions


@dataclass(frozen=True)
class Schedule:
    time_of_day: time
    weekdays: frozenset[int]     # Monday is 0
    timezone: ZoneInfo


def parse_schedule(time_text: str, days_text: str, timezone_name: str) -> Schedule:
    """Build a schedule from the three compose settings, with errors that say what to fix."""
    try:
        time_of_day = datetime.strptime(time_text, '%H:%M').time()
    except ValueError:
        raise ValueError(f'SCHEDULE_TIME must look like 23:30, got {time_text!r}') from None

    day_names = [name.strip().lower() for name in days_text.split(',') if name.strip()]
    unknown = [name for name in day_names if name not in WEEKDAY_NUMBERS]
    if unknown or not day_names:
        raise ValueError(f'SCHEDULE_DAYS must be a list like mon,tue,wed; got {days_text!r}')

    try:
        zone = ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError:
        raise ValueError(f'SCHEDULE_TIMEZONE is not a known time zone: {timezone_name!r}') from None

    return Schedule(time_of_day, frozenset(WEEKDAY_NUMBERS[name] for name in day_names), zone)


def run_time_on(schedule: Schedule, day: date) -> datetime | None:
    """The UTC moment of the run on a local calendar day, or None if that weekday has no run."""
    if day.weekday() not in schedule.weekdays:
        return None
    return datetime.combine(day, schedule.time_of_day, tzinfo=schedule.timezone).astimezone(timezone.utc)


def next_run_after(schedule: Schedule, now: datetime) -> datetime:
    """The first scheduled run strictly after `now`."""
    today = now.astimezone(schedule.timezone).date()
    for offset in range(DAYS_TO_SEARCH):
        run_time = run_time_on(schedule, today + timedelta(days=offset))
        if run_time and run_time > now:
            return run_time
    raise ValueError('The schedule has no run days')    # parse_schedule makes this impossible


def latest_run_before(schedule: Schedule, now: datetime) -> datetime:
    """The most recent scheduled run at or before `now`."""
    today = now.astimezone(schedule.timezone).date()
    for offset in range(DAYS_TO_SEARCH):
        run_time = run_time_on(schedule, today - timedelta(days=offset))
        if run_time and run_time <= now:
            return run_time
    raise ValueError('The schedule has no run days')


def run_is_due(schedule: Schedule, newest_done_run_started_at: datetime | None, now: datetime) -> bool:
    """Is the latest scheduled run still to do? True if no finished run started since it was due."""
    return newest_done_run_started_at is None or newest_done_run_started_at < latest_run_before(schedule, now)


def next_check(schedule: Schedule, now: datetime, latest_run_is_due: bool) -> datetime:
    """When to look at the clock again. If the latest run is done: the next scheduled run.
    If it is still due (it failed): the retry interval, or the next scheduled run if that comes first."""
    next_run = next_run_after(schedule, now)
    if not latest_run_is_due:
        return next_run
    return min(next_run, now + timedelta(seconds=RETRY_FAILED_RUN_EVERY_SECONDS))


def describe(schedule: Schedule, moment: datetime) -> str:
    """A UTC moment for the log, with the local time the schedule was written in."""
    local = moment.astimezone(schedule.timezone)
    return f'{moment:%Y-%m-%d %H:%M} UTC ({local:%H:%M} {schedule.timezone.key})'
