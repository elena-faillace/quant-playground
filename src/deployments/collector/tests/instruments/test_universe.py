"""Tests for loading and checking universe.yaml."""

import pytest
import yaml
from collector_marketdata.instruments.universe import (
    UNIVERSE_PATH,
    as_record,
    load_universe,
)

SPY = {
    'symbol': 'SPY', 'conId': 756733, 'secType': 'STK', 'exchange': 'ARCA', 'currency': 'USD',
    'series': 'TRADES', 'bar_sizes': ['1d', '1min'], 'role': 'signal', 'group': 'Risk appetite',
    'long_name': 'SS SPDR S&P 500 ETF TRUST-US', 'local_symbol': 'SPY', 'time_zone': 'US/Eastern', 'min_tick': 0.01,
    'primary_exchange': 'ARCA', 'trading_class': 'SPY', 'stock_type': 'ETF',
}
GOLD = {
    'symbol': 'XAUUSD', 'conId': 69067924, 'secType': 'CMDTY', 'exchange': 'SMART', 'currency': 'USD',
    'series': 'MIDPOINT', 'bar_sizes': ['1d'], 'role': 'tradable', 'group': 'Spot metal',
    'long_name': 'London Gold', 'local_symbol': 'XAUUSD', 'time_zone': 'US/Eastern', 'min_tick': 0.01,
}


def write_universe(tmp_path, *entries):
    path = tmp_path / 'universe.yaml'
    path.write_text(yaml.safe_dump({'instruments': list(entries)}))
    return path


def test_a_valid_universe_loads(tmp_path):
    instruments = load_universe(write_universe(tmp_path, SPY, GOLD))

    assert [instrument.symbol for instrument in instruments] == ['SPY', 'XAUUSD']
    assert instruments[0].con_id == 756733
    assert instruments[0].bar_sizes == ('1d', '1min')


def test_a_missing_key_is_reported_with_the_instrument_name(tmp_path):
    incomplete = {key: value for key, value in SPY.items() if key != 'series'}

    with pytest.raises(ValueError, match=r"SPY: missing \['series'\]"):
        load_universe(write_universe(tmp_path, incomplete))


def test_an_unknown_bar_size_is_rejected(tmp_path):
    with pytest.raises(ValueError, match='bar_sizes'):
        load_universe(write_universe(tmp_path, {**SPY, 'bar_sizes': ['1d', '5min']}))


def test_an_unknown_series_is_rejected(tmp_path):
    with pytest.raises(ValueError, match='series'):
        load_universe(write_universe(tmp_path, {**SPY, 'series': 'LAST'}))


def test_a_duplicate_conid_is_rejected(tmp_path):
    with pytest.raises(ValueError, match='Duplicate con_id'):
        load_universe(write_universe(tmp_path, SPY, {**GOLD, 'conId': SPY['conId']}))


def test_a_duplicate_symbol_is_rejected(tmp_path):
    with pytest.raises(ValueError, match='Duplicate symbol'):
        load_universe(write_universe(tmp_path, SPY, {**GOLD, 'symbol': 'SPY'}))


def test_details_that_do_not_apply_to_an_instrument_may_be_left_out(tmp_path):
    gold = load_universe(write_universe(tmp_path, GOLD))[0]

    assert gold.long_name == 'London Gold'
    assert gold.primary_exchange is None and gold.multiplier is None


@pytest.mark.parametrize('key', ['long_name', 'local_symbol', 'time_zone', 'min_tick'])
def test_the_contract_details_every_instrument_has_are_required(tmp_path, key):
    without = {name: value for name, value in SPY.items() if name != key}

    with pytest.raises(ValueError, match=key):
        load_universe(write_universe(tmp_path, without))


def test_an_unknown_time_zone_is_refused(tmp_path):
    with pytest.raises(Exception, match='Mars/Olympus'):
        load_universe(write_universe(tmp_path, {**SPY, 'time_zone': 'Mars/Olympus'}))


@pytest.mark.parametrize('min_tick', [0, -0.01])
def test_a_tick_size_must_be_above_zero(tmp_path, min_tick):
    with pytest.raises(ValueError, match='min_tick'):
        load_universe(write_universe(tmp_path, {**SPY, 'min_tick': min_tick}))


def test_an_instrument_is_served_with_its_con_id_and_its_details(tmp_path):
    record = as_record(load_universe(write_universe(tmp_path, SPY))[0])

    assert record['conId'] == 756733 and 'con_id' not in record
    assert record['bar_sizes'] == ['1d', '1min']
    assert record['long_name'] == 'SS SPDR S&P 500 ETF TRUST-US'


def test_the_universe_file_in_the_repository_loads():
    instruments = load_universe(UNIVERSE_PATH)

    assert len(instruments) > 0
