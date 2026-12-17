"""Tests for the API, on a data folder filled by the collector's own writers."""

import io
import tempfile
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone

import polars as pl
import pytest
import yaml
from api_data import app as api_app
from api_data.app import app
from collector_marketdata.runs.run_log import (
    FAILED,
    SUCCEEDED,
    FailedRequest,
    RunRecord,
    write_run,
)
from collector_marketdata.storage.bar_store import write_bars
from collector_marketdata.storage.schemas import BAR_SCHEMAS
from fastapi.testclient import TestClient

SPY, QQQ = 756733, 320227571
FETCHED_AT = datetime(2026, 11, 27, 22, 30, tzinfo=timezone.utc)


def universe_entry(symbol: str, con_id: int) -> dict:
    return {
        'symbol': symbol, 'conId': con_id, 'secType': 'STK', 'exchange': 'ARCA', 'currency': 'USD',
        'series': 'TRADES', 'bar_sizes': ['1d'], 'role': 'signal', 'group': 'ETF',
        'long_name': f'{symbol} FUND', 'local_symbol': symbol, 'time_zone': 'US/Eastern', 'min_tick': 0.01,
    }


def daily_bars(con_id: int, first_day: date, days: int) -> pl.DataFrame:
    return pl.DataFrame(
        {
            'conId': [con_id] * days,
            'date': [first_day + timedelta(days=offset) for offset in range(days)],
            'open': [100.0] * days,
            'high': [101.0] * days,
            'low': [99.0] * days,
            'close': [100.5] * days,
            'volume': [1000.0] * days,
            'wap': [100.2] * days,
            'bar_count': [10] * days,
            'what_to_show': ['TRADES'] * days,
            'fetched_at': [FETCHED_AT] * days,
        },
        schema=BAR_SCHEMAS['1d'],
    )


def minute_bars(con_id: int, moments: list[datetime]) -> pl.DataFrame:
    count = len(moments)
    return pl.DataFrame(
        {
            'conId': [con_id] * count,
            'ts': moments,
            'open': [100.0] * count,
            'high': [101.0] * count,
            'low': [99.0] * count,
            'close': [100.5] * count,
            'volume': [1000.0] * count,
            'wap': [100.2] * count,
            'bar_count': [10] * count,
            'what_to_show': ['TRADES'] * count,
            'fetched_at': [FETCHED_AT] * count,
        },
        schema=BAR_SCHEMAS['1min'],
    )


def run(started_at: datetime, status: str = SUCCEEDED, failures: tuple[FailedRequest, ...] = ()) -> RunRecord:
    return RunRecord('scheduled', started_at, started_at + timedelta(minutes=5), status, failures=failures)


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv('DATA_ROOT', str(tmp_path))
    return TestClient(app)


@pytest.fixture
def stored_bars(tmp_path, monkeypatch):
    universe = tmp_path / 'universe.yaml'
    universe.write_text(yaml.safe_dump({'instruments': [universe_entry('SPY', SPY), universe_entry('QQQ', QQQ)]}))
    monkeypatch.setattr(api_app, 'UNIVERSE_PATH', universe)
    write_bars(daily_bars(SPY, date(2026, 11, 23), 5), '1d', tmp_path)
    write_bars(daily_bars(QQQ, date(2026, 11, 23), 5), '1d', tmp_path)


def bars_from(response) -> pl.DataFrame:
    return pl.read_parquet(io.BytesIO(response.content))


def test_health(client):
    assert client.get('/health').json() == {'status': 'ok'}


def test_instruments_are_the_universe_with_the_details_of_each_contract(client, stored_bars):
    instruments = client.get('/instruments').json()

    assert [found['symbol'] for found in instruments] == ['SPY', 'QQQ']
    assert instruments[0]['long_name'] == 'SPY FUND' and instruments[0]['time_zone'] == 'US/Eastern'


def test_bars_come_back_complete_with_the_stored_schema(client, stored_bars):
    response = client.get('/bars/1d')

    frame = bars_from(response)
    assert response.status_code == 200
    assert frame.height == 10
    assert set(BAR_SCHEMAS['1d']) == set(frame.columns)


def test_bars_can_be_limited_to_symbols_and_dates(client, stored_bars):
    response = client.get('/bars/1d', params={'symbol': ['SPY'], 'start': '2026-11-25', 'end': '2026-11-26'})

    frame = bars_from(response)
    assert set(frame['conId']) == {SPY}
    assert frame['date'].to_list() == [date(2026, 11, 25), date(2026, 11, 26)]


def test_an_unknown_symbol_is_a_404_that_names_it(client, stored_bars):
    response = client.get('/bars/1d', params={'symbol': ['NOPE']})

    assert response.status_code == 404
    assert 'NOPE' in response.json()['detail']


def test_an_unknown_bar_size_is_refused(client, stored_bars):
    assert client.get('/bars/5min').status_code == 422


def test_bars_that_were_never_collected_are_a_404(client, stored_bars):
    assert client.get('/bars/1min').status_code == 404


def test_runs_are_listed_newest_first_and_can_be_limited(client, tmp_path):
    first = datetime(2026, 12, 1, 23, 30, tzinfo=timezone.utc)
    for day in range(3):
        write_run(run(first + timedelta(days=day)), tmp_path)

    everything = client.get('/runs').json()
    newest_only = client.get('/runs', params={'limit': 1}).json()

    assert [r['started_at'] for r in everything] == ['2026-12-03T23:30:00Z', '2026-12-02T23:30:00Z', '2026-12-01T23:30:00Z']
    assert len(newest_only) == 1
    assert newest_only[0]['started_at'] == '2026-12-03T23:30:00Z'


def test_with_no_runs_the_list_is_empty(client):
    assert client.get('/runs').json() == []


def test_status_with_no_runs_says_the_latest_run_is_not_done(client):
    status = client.get('/runs/status').json()

    assert status['latest_scheduled_run_is_done'] is False
    assert status['newest_done_run'] is None


def test_status_is_done_after_a_run_that_started_since_the_last_due_time(client, tmp_path):
    write_run(run(datetime.now(timezone.utc) - timedelta(seconds=1)), tmp_path)

    assert client.get('/runs/status').json()['latest_scheduled_run_is_done'] is True


def test_status_is_not_done_when_the_newest_run_failed(client, tmp_path):
    write_run(run(datetime.now(timezone.utc) - timedelta(seconds=1), status=FAILED), tmp_path)

    assert client.get('/runs/status').json()['latest_scheduled_run_is_done'] is False


def test_minute_bounds_in_another_time_zone_are_converted_to_utc(client, tmp_path):
    minutes = [datetime(2026, 12, 1, 14, 30, tzinfo=timezone.utc) + timedelta(minutes=offset) for offset in range(3)]
    write_bars(minute_bars(SPY, minutes), '1min', tmp_path)

    # 15:31 at +01:00 is 14:31 UTC, so only the last two bars are at or after it.
    response = client.get('/bars/1min', params={'start': '2026-12-01T15:31:00+01:00'})

    assert bars_from(response)['ts'].dt.minute().to_list() == [31, 32]


def test_a_failed_bars_request_leaves_no_temporary_file(client, stored_bars, tmp_path, monkeypatch):
    temporary_folder = tmp_path / 'temporary'
    temporary_folder.mkdir()
    monkeypatch.setattr(tempfile, 'tempdir', str(temporary_folder))

    def fail(self, path, *args, **kwargs):
        raise OSError('disk full')

    monkeypatch.setattr(pl.LazyFrame, 'sink_parquet', fail)

    with pytest.raises(OSError, match='disk full'):
        client.get('/bars/1d')

    assert list(temporary_folder.iterdir()) == []


def test_a_plain_date_bound_on_minute_bars_means_midnight_utc(client, tmp_path):
    moments = [datetime(2026, 12, 1, 23, 59, tzinfo=timezone.utc), datetime(2026, 12, 2, 0, 1, tzinfo=timezone.utc)]
    write_bars(minute_bars(SPY, moments), '1min', tmp_path)

    response = client.get('/bars/1min', params={'start': '2026-12-02'})

    assert response.status_code == 200
    assert bars_from(response)['ts'].to_list() == [moments[1]]


def test_runs_can_be_filtered_by_what_started_them(client, tmp_path):
    started = datetime(2026, 12, 1, 23, 30, tzinfo=timezone.utc)
    write_run(run(started), tmp_path)
    write_run(replace(run(started + timedelta(hours=1)), trigger='request'), tmp_path)

    triggers = [r['trigger'] for r in client.get('/runs', params={'trigger': 'scheduled'}).json()]

    assert triggers == ['scheduled']
