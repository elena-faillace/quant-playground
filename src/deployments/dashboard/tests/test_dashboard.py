"""Tests for the dashboard, with a stand-in for the data API that answers from a dict."""

import io
import json
from datetime import date, datetime, timedelta, timezone

import httpx2 as httpx
import polars as pl
import pytest
from dashboard_view import app as dashboard
from fastapi.testclient import TestClient

INSTRUMENTS = [
    {'symbol': 'SPY', 'group': 'Risk appetite', 'exchange': 'ARCA', 'currency': 'USD', 'sec_type': 'STK', 'role': 'signal', 'bar_sizes': ['1d', '1min']},
    {'symbol': 'EURUSD', 'group': 'FX spot', 'exchange': 'IDEALPRO', 'currency': 'USD', 'sec_type': 'CASH', 'role': 'tradable', 'bar_sizes': ['1d', '1min']},
    {'symbol': 'VIX', 'group': 'Risk appetite', 'exchange': 'CBOE', 'currency': 'USD', 'sec_type': 'IND', 'role': 'signal', 'bar_sizes': ['1d']},
]
LATEST_DUE = '2026-12-11T23:30:00Z'
NEXT_DUE = '2026-12-14T23:30:00Z'

STATUS = {
    'latest_scheduled_run': LATEST_DUE,
    'latest_scheduled_run_is_done': True,
    'newest_done_run': '2026-12-13T08:25:43Z',
    'next_scheduled_run': NEXT_DUE,
}


def run(status: str = 'succeeded', successful: int = 135, failures: list | None = None, error: str = '', **request) -> dict:
    return {
        'trigger': 'scheduled',
        'started_at': '2026-12-13T08:25:43Z',
        'finished_at': '2026-12-13T08:31:39Z',
        'status': status,
        'requests': 135,
        'successful': successful,
        'retry_rounds': 0,
        'failures': failures or [],
        'summary': '',
        'error': error,
        'request': {'full_collection': True, 'symbols': [], 'bar_sizes': [], 'start': None, 'end': None} | request,
    }


def daily_bars(closes: list[float]) -> bytes:
    count = len(closes)
    bars = pl.DataFrame({
        'date': [date(2026, 12, 1) + timedelta(days=day) for day in range(count)],
        'open': closes, 'high': [close + 1 for close in closes], 'low': [close - 1 for close in closes],
        'close': closes, 'volume': [1000.0] * count,
    })
    buffer = io.BytesIO()
    bars.write_parquet(buffer)
    return buffer.getvalue()


class FakeApi:
    """The data API as the dashboard sees it: paths in, answers out. `calls` keeps what was asked."""

    def __init__(self):
        self.answers: dict[str, httpx.Response] = {
            '/runs/status': httpx.Response(200, json=STATUS),
            '/runs': httpx.Response(200, json=[run()]),
            '/instruments': httpx.Response(200, json=INSTRUMENTS),
            '/bars/1d': httpx.Response(200, content=daily_bars([100.0, 101.0, 103.02])),
        }
        self.calls: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        return self.answers[request.url.path]


@pytest.fixture
def fake_api(monkeypatch) -> FakeApi:
    fake = FakeApi()
    monkeypatch.setattr(dashboard, 'api', httpx.Client(base_url='http://api', transport=httpx.MockTransport(fake)))
    return fake


@pytest.fixture
def client(fake_api) -> TestClient:
    return TestClient(dashboard.app)


def chart_data(page: str) -> dict:
    """The data the browser draws, read back out of the data-chart attribute."""
    return json.loads(page.split("data-chart='")[1].split("'>")[0])


def test_status_panel_says_up_to_date_with_the_latest_run(client):
    page = client.get('/panels/status').text

    assert 'Up to date' in page
    assert 'Fri 11 Dec, 23:30 UTC' in page
    assert 'Succeeded' in page
    assert '135 of 135 requests in 5 min 56 s' in page
    assert 'Mon 14 Dec, 23:30' in page


def test_status_panel_when_the_nightly_run_is_not_done(client, fake_api):
    fake_api.answers['/runs/status'] = httpx.Response(200, json=STATUS | {'latest_scheduled_run_is_done': False})

    page = client.get('/panels/status').text

    assert 'Nightly run not done' in page
    assert 'tries again within the hour' in page


def test_status_panel_lists_what_failed_in_the_latest_run(client, fake_api):
    failure = {'symbol': 'GLD', 'bar_size': '1min', 'status': 'error', 'attempts': 3, 'message': 'Gateway timeout'}
    fake_api.answers['/runs'] = httpx.Response(200, json=[run('partial', 134, [failure])])

    page = client.get('/panels/status').text

    assert 'Partial' in page
    assert 'Unsuccessful requests in the latest run' in page
    assert 'GLD' in page and 'Gateway timeout' in page


def test_status_panel_shows_why_a_run_failed(client, fake_api):
    fake_api.answers['/runs'] = httpx.Response(200, json=[run('failed', 0, error='Could not connect to the Gateway')])

    assert 'Could not connect to the Gateway' in client.get('/panels/status').text


def test_status_panel_says_what_a_partial_request_collected(client, fake_api):
    request = {'full_collection': False, 'symbols': ['SPY'], 'bar_sizes': ['1d']}
    fake_api.answers['/runs'] = httpx.Response(200, json=[run(**request)])

    shown = ' '.join(client.get('/panels/status').text.split())      # a browser collapses the white space
    assert 'SPY, 1d (scheduled)' in shown


def test_status_panel_before_any_run(client, fake_api):
    fake_api.answers['/runs'] = httpx.Response(200, json=[])
    fake_api.answers['/runs/status'] = httpx.Response(
        200, json=STATUS | {'latest_scheduled_run_is_done': False, 'newest_done_run': None}
    )

    page = client.get('/panels/status').text

    assert 'No runs recorded yet' in page
    assert 'none yet' in page


def test_status_page_is_a_shell_that_loads_its_panel(client):
    page = client.get('/').text

    assert 'hx-get="/panels/status"' in page
    assert 'Quant Playground' in page


def test_prices_page_is_a_catalogue_by_group_with_spy_selected(client):
    page = client.get('/prices').text

    assert page.index('<h2>FX spot</h2>') < page.index('>EURUSD<') < page.index('<h2>Risk appetite</h2>') < page.index('class="symbol">SPY<')
    assert 'value="SPY" checked' in page
    assert 'name="category" value="Risk appetite" checked' in page         # the panel of SPY's category is the one shown
    assert 'data-role="tradable"' in page and 'data-role="signal"' in page      # what the role filter reads
    assert 'CBOE, daily only' in page                                            # an instrument without minute bars says so


def test_chart_panel_hands_the_bars_to_the_browser(client, fake_api):
    page = client.get('/panels/chart', params={'symbol': 'SPY', 'bar_size': '1d', 'days': 30, 'kind': 'ohlc'}).text

    chart = chart_data(page)
    assert chart['kind'] == 'ohlc'
    assert chart['x'] == ['2026-12-01', '2026-12-02', '2026-12-03']
    assert chart['close'] == [100.0, 101.0, 103.02]
    assert '103.02' in page and '+2.00%' in page      # last close, change on the bar before
    assert 'Risk appetite, ARCA, USD' in page         # what the catalogue knows about the instrument
    asked = fake_api.calls[-1].url
    assert asked.params['symbol'] == 'SPY'
    assert asked.params['start'] == (datetime.now(timezone.utc) - timedelta(days=30)).date().isoformat()


def test_chart_panel_without_a_range_asks_for_everything_stored(client, fake_api):
    client.get('/panels/chart', params={'symbol': 'SPY', 'days': 0})

    assert 'start' not in fake_api.calls[-1].url.params


def test_chart_panel_shows_only_the_latest_bars_and_says_so(client, fake_api, monkeypatch):
    monkeypatch.setattr(dashboard, 'MAX_BARS', 2)

    page = client.get('/panels/chart', params={'symbol': 'SPY'}).text

    assert chart_data(page)['x'] == ['2026-12-02', '2026-12-03']
    assert 'Showing the latest 2 of 3 bars' in page


def test_chart_panel_with_no_bars_says_so(client, fake_api):
    fake_api.answers['/bars/1d'] = httpx.Response(200, content=daily_bars([]))

    assert 'No bars stored for SPY in this range' in client.get('/panels/chart', params={'symbol': 'SPY'}).text


def test_chart_panel_refuses_an_unknown_kind_of_chart(client):
    assert client.get('/panels/chart', params={'symbol': 'SPY', 'kind': 'pie'}).status_code == 422


def test_a_panel_says_when_the_api_has_nothing_to_show(client, fake_api):
    fake_api.answers['/bars/1d'] = httpx.Response(404, json={'detail': 'Unknown symbols'})

    response = client.get('/panels/chart', params={'symbol': 'NOPE'}, headers={'HX-Request': 'true'})

    assert response.status_code == 502
    assert 'The data API answered 404' in response.text
    assert '<html' not in response.text        # a panel, not a whole page


def test_a_page_says_when_the_api_cannot_be_reached(monkeypatch):
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError('refused')

    monkeypatch.setattr(dashboard, 'api', httpx.Client(base_url='http://api', transport=httpx.MockTransport(refuse)))

    response = TestClient(dashboard.app).get('/prices')

    assert response.status_code == 502
    assert "Cannot reach the data API" in response.text
    assert '<html' in response.text            # inside the page, so the navigation stays


def test_static_files_are_served(client):
    for name in ('style.css', 'app.js', 'htmx-2.0.4.min.js', 'plotly-finance-3.0.1.min.js'):
        assert client.get(f'/static/{name}').status_code == 200
