"""Tests for starting a collection by HTTP. The run itself is replaced by a stand-in."""

import threading

import pytest
from collector_marketdata import trigger
from collector_marketdata.instruments.universe import Instrument
from collector_marketdata.runs.request import CollectionRequest
from collector_marketdata.runs.run_lock import run_lock
from fastapi.testclient import TestClient


def instrument(symbol: str) -> Instrument:
    return Instrument(symbol, hash(symbol) % 100_000, 'STK', 'ARCA', 'USD', 'TRADES', ('1d', '1min'), 'signal', 'test')


class StartedRuns:
    """The runs the endpoint started, as (trigger, request). A run goes on in its own thread, so `wait` for it."""

    def __init__(self):
        self.runs = []
        self.one_started = threading.Event()

    def run(self, settings, trigger_name, request):
        self.runs.append((trigger_name, request))
        self.one_started.set()

    def wait(self):
        assert self.one_started.wait(timeout=5), 'no run was started'
        return self.runs


@pytest.fixture
def started(tmp_path, monkeypatch):
    stand_in = StartedRuns()
    monkeypatch.setenv('IBKR_HOST', 'gateway')
    monkeypatch.setenv('IBKR_PAPER_PORT', '4004')
    monkeypatch.setenv('DATA_ROOT', str(tmp_path))
    monkeypatch.setattr(trigger, 'load_universe', lambda path: [instrument('SPY'), instrument('QQQ')])
    monkeypatch.setattr(trigger, 'execute_run', stand_in.run)
    return stand_in


@pytest.fixture
def client():
    return TestClient(trigger.app)


def test_a_full_collection_starts_a_run_of_everything(client, started):
    response = client.post('/collections', json={'full_collection': True})

    assert response.status_code == 202
    assert started.wait() == [('request', CollectionRequest())]


def test_the_named_instruments_and_range_reach_the_run(client, started):
    body = {'full_collection': False, 'symbols': ['SPY'], 'bar_sizes': ['1d'], 'start': '2026-12-01', 'end': '2026-12-10T12:00:00+01:00'}

    response = client.post('/collections', json=body)

    (_, request), = started.wait()
    assert response.status_code == 202
    assert (request.symbols, request.bar_sizes) == (('SPY',), ('1d',))
    assert (request.start.isoformat(), request.end.isoformat()) == ('2026-12-01T00:00:00+00:00', '2026-12-10T11:00:00+00:00')


def test_an_unknown_symbol_is_refused_and_nothing_starts(client, started):
    response = client.post('/collections', json={'full_collection': False, 'symbols': ['NOPE']})

    assert response.status_code == 422
    assert 'NOPE' in response.json()['detail']
    assert started.runs == []


def test_a_range_that_is_too_long_is_refused(client, started):
    response = client.post('/collections', json={'full_collection': False, 'bar_sizes': ['1min'], 'start': '2026-01-01'})

    assert response.status_code == 422
    assert 'backfill' in response.json()['detail']


def test_an_unknown_bar_size_is_refused(client, started):
    assert client.post('/collections', json={'full_collection': False, 'bar_sizes': ['5min']}).status_code == 422


def test_a_request_while_a_run_is_in_progress_is_refused_with_since_when(client, started, tmp_path):
    with run_lock(tmp_path):
        response = client.post('/collections', json={'full_collection': True})

    assert response.status_code == 409
    assert response.json()['detail'].startswith('Not started: another collection run has been running since')
    assert started.runs == []


def test_the_flag_is_required_so_an_empty_body_starts_nothing(client, started):
    assert client.post('/collections', json={}).status_code == 422
    assert started.runs == []


def test_a_full_collection_with_anything_else_is_refused(client, started):
    response = client.post('/collections', json={'full_collection': True, 'symbols': ['SPY']})

    assert response.status_code == 422
    assert 'takes nothing else' in response.json()['detail']
    assert started.runs == []


def test_a_collection_that_is_not_full_must_name_something(client, started):
    response = client.post('/collections', json={'full_collection': False})

    assert response.status_code == 422
    assert 'Name what to collect' in response.json()['detail']


def test_every_example_in_the_docs_can_be_run(client, started):
    """The examples are what someone presses Execute on: they must be accepted, with the real universe."""
    examples = trigger.EXAMPLES.values()

    for example in examples:
        assert client.post('/collections', json=example['value']).status_code in (202, 409), example['summary']
    openapi_examples = client.get('/openapi.json').json()['paths']['/collections']['post']['requestBody']
    assert len(openapi_examples['content']['application/json']['examples']) == len(examples)
