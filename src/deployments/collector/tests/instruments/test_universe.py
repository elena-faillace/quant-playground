"""Tests for loading and checking universe.yaml."""

import polars as pl
import pytest
import yaml
from collector_marketdata.instruments.universe import (
    UNIVERSE_PATH,
    load_universe,
    write_contracts,
)

SPY = {
    'symbol': 'SPY', 'conId': 756733, 'secType': 'STK', 'exchange': 'ARCA', 'currency': 'USD',
    'series': 'TRADES', 'bar_sizes': ['1d', '1min'], 'role': 'signal', 'group': 'Risk appetite',
}
GOLD = {
    'symbol': 'XAUUSD', 'conId': 69067924, 'secType': 'CMDTY', 'exchange': 'SMART', 'currency': 'USD',
    'series': 'MIDPOINT', 'bar_sizes': ['1d'], 'role': 'tradable', 'group': 'Spot metal',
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


def test_contracts_are_saved_as_one_row_per_instrument(tmp_path):
    instruments = load_universe(write_universe(tmp_path, SPY, GOLD))

    path = write_contracts(instruments, tmp_path)

    contracts = pl.read_parquet(path)
    assert contracts['symbol'].to_list() == ['SPY', 'XAUUSD']
    assert contracts['bar_sizes'].to_list() == [['1d', '1min'], ['1d']]


def test_the_universe_file_in_the_repository_loads():
    instruments = load_universe(UNIVERSE_PATH)

    assert len(instruments) > 0
