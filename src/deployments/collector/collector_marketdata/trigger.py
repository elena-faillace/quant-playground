"""Start a collection with an HTTP request, instead of waiting for the schedule.

    POST /collections    {"symbols": ["SPY"], "bar_sizes": ["1d"], "start": "2026-11-01", "end": "2026-12-01"}

Every field is optional; `{}` collects everything, like the nightly run. The answer comes straight
away (202) and the run goes on in the background: follow it in the collector log or at the API's /runs?limit=1.
A request that cannot be done is refused (422) before anything starts, and so is one that arrives while
another run is in progress (409).
"""

import threading
from datetime import datetime, timezone

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from collector_marketdata.collect import execute_run
from collector_marketdata.config import UNIVERSE_PATH
from collector_marketdata.instruments.universe import load_universe
from collector_marketdata.runs.request import CollectionRequest, as_utc, plan_collection
from collector_marketdata.runs.run_lock import RunAlreadyInProgress, run_lock
from collector_marketdata.settings import load_settings
from collector_marketdata.storage.schemas import BarSize

app = FastAPI(title='Collector')


class CollectionBody(BaseModel):
    symbols: list[str] = []
    bar_sizes: list[BarSize] = []
    start: datetime | None = None       # UTC; a date means midnight; without a start the recent window is used
    end: datetime | None = None         # UTC; without an end, until now


@app.get('/health')
def health() -> dict[str, str]:
    return {'status': 'ok'}


@app.post('/collections', status_code=202)
def start_collection(body: CollectionBody) -> CollectionRequest:
    settings = load_settings()
    request = CollectionRequest(tuple(body.symbols), tuple(body.bar_sizes), as_utc(body.start), as_utc(body.end))

    try:
        plan_collection(load_universe(UNIVERSE_PATH), request, datetime.now(timezone.utc))
    except ValueError as error:
        raise HTTPException(422, str(error)) from None

    # Taking the lock and letting it go again is how to ask whether a run is in progress.
    try:
        with run_lock(settings.data_root):
            pass
    except RunAlreadyInProgress as other_run:
        raise HTTPException(409, f'Not started: {other_run}') from None

    threading.Thread(target=execute_run, args=(settings, 'request', request), daemon=True).start()
    return request
