"""The dashboard: its pages and page panels, built from the data API, and `dashboard-service`, the command that serves them.

A page is plain HTML. It loads its panels from the routes under /panels with HTMX, so a panel can be
refreshed on its own, and the prices are drawn in the browser by Plotly (static/app.js). Nothing here
reads the data files: every number comes from the data API at API_URL.
"""

import io
import logging
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

import httpx2 as httpx
import polars as pl
import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

HERE = Path(__file__).parent
# On the laptop, API_URL comes from the same .env file as the collector's settings (the NAS's Tailscale address).
# In the container there is no such file: compose sets API_URL. A variable already set always wins over the file.
load_dotenv(HERE.parents[2] / 'quant_playground' / '.env')
API_URL = os.getenv('API_URL', 'http://localhost:4200').rstrip('/')
DEFAULT_PORT = '4210'
RECENT_RUNS = 10
MAX_BARS = 5000     # a chart of more bars than this is slow, most of all on a phone
# IBKR's own classification, turned into the names the catalogue shows: security type, and for stocks the stock type.
# The order is the order of the catalogue, and each class keeps its colour (its position in this list).
ASSET_CLASSES = ['Stocks', 'ETFs', 'ETCs', 'Futures', 'Forex', 'Indices', 'CFDs', 'Commodities']
SEC_TYPE_CLASSES = {'CONTFUT': 'Futures', 'FUT': 'Futures', 'CASH': 'Forex', 'IND': 'Indices', 'CFD': 'CFDs', 'CMDTY': 'Commodities'}
STOCK_TYPE_CLASSES = {'ETF': 'ETFs', 'ETC': 'ETCs'}      # any other stock type (COMMON, ADR...) is a plain stock

RANGES = {'1W': 7, '1M': 30, '3M': 91, '6M': 182, '1Y': 365, 'All': 0}     # label: days, 0 is no limit
DEFAULT_RANGE_DAYS = 30
DEFAULT_SYMBOL = 'SPY'

api = httpx.Client(base_url=API_URL, timeout=60)
app = FastAPI(title='Dashboard')
app.mount('/static', StaticFiles(directory=HERE / 'static'), name='static')
templates = Jinja2Templates(directory=HERE / 'templates')
templates.env.globals['api_url'] = API_URL
# Added to the style and script addresses, so a browser fetches them again whenever they change (not a stale copy).
templates.env.globals['asset_version'] = int(max(path.stat().st_mtime for path in (HERE / 'static').iterdir()))


def when(moment: str | None) -> str:
    """A time from the API (UTC, ISO text) as 'Sun 13 Dec, 08:25'."""
    return datetime.fromisoformat(moment).strftime('%a %d %b, %H:%M') if moment else 'none yet'


def took(run: dict) -> str:
    seconds = round((datetime.fromisoformat(run['finished_at']) - datetime.fromisoformat(run['started_at'])).total_seconds())
    minutes, seconds = divmod(seconds, 60)
    return f'{minutes} min {seconds} s' if minutes else f'{seconds} s'


def price(value: float) -> str:
    """Two decimals for prices from 10 up, four below (currency pairs and yields need them)."""
    return f'{value:,.2f}' if abs(value) >= 10 else f'{value:,.4f}'


templates.env.filters.update(when=when, took=took, price=price)


def ask_api(path: str, **params: str | int) -> httpx.Response:
    """GET from the data API. An error answer raises, and `api_is_unavailable` shows it on the page."""
    response = api.get(path, params=params)
    response.raise_for_status()
    return response


@app.exception_handler(httpx.HTTPError)
def api_is_unavailable(request: Request, error: httpx.HTTPError):
    if isinstance(error, httpx.HTTPStatusError):
        message = f'The data API answered {error.response.status_code}: {error.response.text[:200]}'
    else:
        message = f"Cannot reach the data API at {API_URL}."
    # A panel asked for by HTMX gets just the message; a whole page gets it inside the page.
    layout = 'bare.html' if request.headers.get('HX-Request') else 'base.html'
    context = {'layout': layout, 'message': message, 'page': ''}
    return templates.TemplateResponse(request, 'error.html', context, status_code=502)


@app.get('/health', include_in_schema=False)
def health() -> dict[str, str]:
    return {'status': 'ok'}


@app.get('/', include_in_schema=False)
def status_page(request: Request):
    return templates.TemplateResponse(request, 'status.html', {'page': 'status'})


def classify(instrument: dict) -> dict:
    """The instrument with its IBKR asset class and the exchange it is listed on, which the catalogue groups by."""
    if instrument['sec_type'] == 'STK':
        asset_class = STOCK_TYPE_CLASSES.get(instrument.get('stock_type'), 'Stocks')
    else:
        asset_class = SEC_TYPE_CLASSES.get(instrument['sec_type'], instrument['sec_type'])
    return instrument | {'asset_class': asset_class, 'listing': instrument.get('primary_exchange') or instrument['exchange']}


@app.get('/prices', include_in_schema=False)
def prices_page(request: Request):
    instruments = [classify(instrument) for instrument in ask_api('/instruments').json()]
    # classes -> exchanges -> instruments, each level sorted; a class we do not know goes after the known ones
    classes: dict[str, dict[str, list[dict]]] = {}
    for instrument in sorted(instruments, key=lambda instrument: instrument['symbol']):
        classes.setdefault(instrument['asset_class'], {}).setdefault(instrument['listing'], []).append(instrument)
    known = ASSET_CLASSES + sorted(set(classes) - set(ASSET_CLASSES))
    catalogue = [
        {'name': name, 'tone': known.index(name), 'count': sum(map(len, classes[name].values())), 'exchanges': dict(sorted(classes[name].items()))}
        for name in known if name in classes
    ]
    symbols = [instrument['symbol'] for instrument in instruments]
    default_symbol = DEFAULT_SYMBOL if DEFAULT_SYMBOL in symbols else min(symbols)
    context = {
        'page': 'prices',
        'catalogue': catalogue,
        'currencies': sorted({instrument['currency'] for instrument in instruments}),
        'total': len(instruments),
        'default_symbol': default_symbol,
        'default_class': next(instrument['asset_class'] for instrument in instruments if instrument['symbol'] == default_symbol),
        'ranges': RANGES,
        'default_range_days': DEFAULT_RANGE_DAYS,
    }
    return templates.TemplateResponse(request, 'prices.html', context)


@app.get('/panels/status', include_in_schema=False)
def status_panel(request: Request):
    context = {'status': ask_api('/runs/status').json(), 'runs': ask_api('/runs', limit=RECENT_RUNS).json()}
    return templates.TemplateResponse(request, 'panels/status.html', context)


@app.get('/panels/chart', include_in_schema=False)
def chart_panel(
    request: Request,
    symbol: str,
    bar_size: Literal['1d', '1min'] = '1d',
    days: int = DEFAULT_RANGE_DAYS,
    kind: Literal['candlestick', 'ohlc'] = 'candlestick',
):
    instrument = next((classify(found) for found in ask_api('/instruments').json() if found['symbol'] == symbol), {})
    params = {'symbol': symbol}
    if days:
        params['start'] = (datetime.now(timezone.utc) - timedelta(days=days)).date().isoformat()
    bars = pl.read_parquet(io.BytesIO(ask_api(f'/bars/{bar_size}', **params).content))
    if bars.is_empty():
        return templates.TemplateResponse(request, 'panels/chart.html', {'chart': None, 'symbol': symbol, 'instrument': instrument})

    # The API's bars are keyed by `date` (daily) or `ts` (minute). The page gets plain lists to draw.
    time_column, time_format = ('date', '%Y-%m-%d') if bar_size == '1d' else ('ts', '%Y-%m-%d %H:%M')
    shown = bars.tail(MAX_BARS)
    chart = {
        'kind': kind,
        'x': shown[time_column].dt.strftime(time_format).to_list(),
        **{column: shown[column].to_list() for column in ('open', 'high', 'low', 'close', 'volume')},
    }
    close = shown['close']
    figures = {
        'last_close': close[-1],
        'change': close[-1] / close[-2] - 1 if len(close) > 1 else None,    # against the bar before
        'high': shown['high'].max(),
        'low': shown['low'].min(),
        'last_bar': chart['x'][-1],
    }
    context = {'chart': chart, 'figures': figures, 'symbol': symbol, 'instrument': instrument, 'bars_in_range': bars.height, 'shown': shown.height}
    return templates.TemplateResponse(request, 'panels/chart.html', context)


class UtcFormatter(logging.Formatter):
    converter = time.gmtime    # the standard formatter uses local time unless told otherwise


def main() -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(UtcFormatter('%(asctime)s | %(message)s', '%Y-%m-%d %H:%M:%S'))    # as in the other services
    logging.basicConfig(level=os.getenv('LOG_LEVEL', 'INFO').upper(), handlers=[handler], force=True)
    logging.getLogger('httpx2').setLevel(logging.WARNING)    # it logs every call to the API; uvicorn already logs each page
    port = int(os.getenv('DASHBOARD_PORT', DEFAULT_PORT))
    logging.getLogger(__name__).info(f'Serving the dashboard on port {port}, reading the data API at {API_URL}')
    # log_config=None lets uvicorn's lines use the format above instead of its own.
    uvicorn.run(app, host='0.0.0.0', port=port, log_config=None)
