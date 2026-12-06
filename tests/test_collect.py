"""Tests for the retry loop of a collection run. No TWS: a stand-in function answers instead of IBKR."""

from dataclasses import replace

from quant_playground.marketdata.collect import retry_unsuccessful
from quant_playground.marketdata.outcomes import CollectionOutcome, is_successful
from quant_playground.marketdata.universe import Instrument


def instrument(symbol: str) -> Instrument:
    return Instrument(
        symbol=symbol, con_id=hash(symbol) % 100_000, sec_type='STK', exchange='ARCA', currency='USD',
        series='TRADES', bar_sizes=('1d',), role='signal', group='test',
    )


def outcome(symbol: str, status: str) -> CollectionOutcome:
    return CollectionOutcome(instrument(symbol), '1d', status, rows_fetched=0, detail='')


class StandIn:
    """Answers each retry from a script, and remembers who was asked and when."""

    def __init__(self, succeed_on_attempt: dict[str, int]):
        self.succeed_on_attempt = succeed_on_attempt     # symbol -> the attempt number that finally works
        self.asked: list[str] = []

    def __call__(self, previous: CollectionOutcome) -> CollectionOutcome:
        symbol = previous.instrument.symbol
        self.asked.append(symbol)
        attempts = previous.attempts + 1
        works = attempts >= self.succeed_on_attempt.get(symbol, 999)
        return replace(previous, status='ok' if works else 'error', attempts=attempts)


def retry(outcomes, stand_in, rounds=5):
    return retry_unsuccessful(outcomes, stand_in, rounds=rounds, wait_seconds=0)


def test_nothing_is_asked_again_when_everything_succeeded():
    stand_in = StandIn({})

    outcomes, rounds_used = retry([outcome('SPY', 'ok')], stand_in)

    assert stand_in.asked == []
    assert rounds_used == 0
    assert outcomes[0].attempts == 1


def test_retrying_stops_as_soon_as_the_request_succeeds():
    stand_in = StandIn({'GLD': 3})

    outcomes, rounds_used = retry([outcome('GLD', 'error')], stand_in)

    assert is_successful(outcomes[0])
    assert outcomes[0].attempts == 3
    assert rounds_used == 2


def test_a_request_that_never_succeeds_gets_five_retries_and_six_attempts():
    stand_in = StandIn({})

    outcomes, rounds_used = retry([outcome('GLD', 'error')], stand_in)

    assert not is_successful(outcomes[0])
    assert stand_in.asked == ['GLD'] * 5
    assert outcomes[0].attempts == 6
    assert rounds_used == 5


def test_only_the_unsuccessful_requests_are_asked_again():
    stand_in = StandIn({'GLD': 2})
    outcomes = [outcome('SPY', 'ok'), outcome('GLD', 'error'), outcome('USO', 'refused')]

    retried, _ = retry(outcomes, stand_in)

    assert 'SPY' not in stand_in.asked
    assert [o.instrument.symbol for o in retried] == ['SPY', 'GLD', 'USO']    # order is kept
    assert [is_successful(o) for o in retried] == [True, True, False]


def test_a_no_data_answer_is_retried_too():
    stand_in = StandIn({'CPER': 2})

    outcomes, _ = retry([outcome('CPER', 'no_data')], stand_in)

    assert is_successful(outcomes[0])
