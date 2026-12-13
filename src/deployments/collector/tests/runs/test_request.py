"""Tests for what a collection is asked to do: choosing the requests, and the time window of each."""

from datetime import datetime, timedelta, timezone

import pytest
from collector_marketdata.instruments.universe import Instrument
from collector_marketdata.runs.request import (
    CollectionRequest,
    as_utc,
    asks_for_everything,
    describe_request,
    plan_collection,
)

NOW = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)


def instrument(symbol: str, sec_type: str = 'STK', bar_sizes=('1d', '1min')) -> Instrument:
    return Instrument(symbol, hash(symbol) % 100_000, sec_type, 'ARCA', 'USD', 'TRADES', bar_sizes, 'signal', 'test')


UNIVERSE = [instrument('SPY'), instrument('QQQ'), instrument('GLD', bar_sizes=('1d',)), instrument('ES', 'CONTFUT')]


def planned(request: CollectionRequest) -> list[tuple[str, str]]:
    return [(chosen.symbol, bar_size) for chosen, bar_size in plan_collection(UNIVERSE, request, NOW).pairs]


def test_an_empty_request_is_everything_over_the_recent_window():
    plan = plan_collection(UNIVERSE, CollectionRequest(), NOW)

    assert asks_for_everything(CollectionRequest())
    assert len(plan.pairs) == 7
    assert plan.windows == {'1d': ('1 M', ''), '1min': ('2 D', '')}


def test_naming_symbols_and_bar_sizes_narrows_the_requests():
    assert planned(CollectionRequest(symbols=('SPY', 'GLD'), bar_sizes=('1d',))) == [('SPY', '1d'), ('GLD', '1d')]
    assert not asks_for_everything(CollectionRequest(symbols=('SPY',)))


def test_a_symbol_outside_the_universe_is_named_in_the_error():
    with pytest.raises(ValueError, match='NOPE'):
        planned(CollectionRequest(symbols=('SPY', 'NOPE')))


def test_a_bar_size_that_does_not_exist_is_refused():
    with pytest.raises(ValueError, match='5min'):
        planned(CollectionRequest(bar_sizes=('5min',)))


def test_a_bar_size_none_of_the_chosen_instruments_collect_is_refused():
    with pytest.raises(ValueError, match='None of the chosen'):
        planned(CollectionRequest(symbols=('GLD',), bar_sizes=('1min',)))


def test_a_range_becomes_a_duration_rounded_up_and_an_end_in_utc():
    request = CollectionRequest(
        symbols=('SPY',), bar_sizes=('1d',),
        start=datetime(2026, 11, 1, tzinfo=timezone.utc), end=datetime(2026, 11, 10, 6, 0, tzinfo=timezone.utc),
    )

    assert plan_collection(UNIVERSE, request, NOW).windows == {'1d': ('10 D', '20261110-06:00:00')}


def test_a_range_without_an_end_runs_until_now():
    request = CollectionRequest(symbols=('SPY',), bar_sizes=('1min',), start=datetime(2026, 12, 12, 0, 0, tzinfo=timezone.utc))

    assert plan_collection(UNIVERSE, request, NOW).windows == {'1min': ('2 D', '')}    # 36 hours, rounded up


def test_a_range_longer_than_one_request_returns_is_refused_as_backfill_work():
    request = CollectionRequest(symbols=('SPY',), bar_sizes=('1min',), start=datetime(2026, 12, 1, tzinfo=timezone.utc))

    with pytest.raises(ValueError, match='backfill'):
        plan_collection(UNIVERSE, request, NOW)


def test_the_limit_is_per_bar_size():
    request = CollectionRequest(symbols=('SPY',), bar_sizes=('1d',), start=datetime(2026, 6, 1, tzinfo=timezone.utc))

    assert plan_collection(UNIVERSE, request, NOW).windows == {'1d': ('196 D', '')}


def test_an_end_without_a_start_is_refused():
    with pytest.raises(ValueError, match='needs a start'):
        planned(CollectionRequest(end=NOW))


def test_a_start_after_the_end_is_refused():
    request = CollectionRequest(symbols=('SPY',), start=datetime(2026, 12, 14, tzinfo=timezone.utc))

    with pytest.raises(ValueError, match='must be before'):
        plan_collection(UNIVERSE, request, NOW)


def test_a_range_cannot_be_asked_for_a_continuous_future():
    request = CollectionRequest(symbols=('ES',), bar_sizes=('1d',), start=datetime(2026, 12, 1, tzinfo=timezone.utc))

    with pytest.raises(ValueError, match='continuous futures'):
        plan_collection(UNIVERSE, request, NOW)


def test_the_description_names_what_is_collected():
    request = CollectionRequest(
        symbols=('SPY', 'QQQ'), bar_sizes=('1d',),
        start=datetime(2026, 11, 1, tzinfo=timezone.utc), end=datetime(2026, 12, 1, tzinfo=timezone.utc),
    )

    assert describe_request(request) == 'SPY, QQQ; 1d; 2026-11-01 00:00 to 2026-12-01 00:00 UTC'
    assert describe_request(CollectionRequest()) == 'all instruments; all bar sizes; recent window'


def test_a_time_without_a_zone_means_utc():
    assert as_utc(datetime(2026, 12, 1, 12, 0)) == datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
    one_hour_ahead = timezone(timedelta(hours=1))
    assert as_utc(datetime(2026, 12, 1, 13, 0, tzinfo=one_hour_ahead)) == datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
    assert as_utc(None) is None
