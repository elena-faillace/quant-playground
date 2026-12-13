"""Start a collection with an HTTP request, instead of waiting for the schedule.

    POST /collections    {"full_collection": true}
    POST /collections    {"full_collection": false, "symbols": ["SPY"], "bar_sizes": ["1d"], "start": "2026-12-10"}

`full_collection` is required: true is the nightly pass and takes nothing else, false collects only what the other
fields name. The answer comes straight away (202) and the run goes on in the background: follow it in the collector
log or at the API's /runs?limit=1. A request that cannot be done is refused (422) before anything starts, and so is
one that arrives while another run is in progress (409). `/docs` explains how to call it.
"""

import threading
from datetime import datetime, timezone
from typing import Annotated

from fastapi import Body, FastAPI, HTTPException
from pydantic import BaseModel, Field

from collector_marketdata.collect import execute_run
from collector_marketdata.config import MAX_REQUEST_DAYS, UNIVERSE_PATH
from collector_marketdata.instruments.universe import load_universe
from collector_marketdata.runs.request import CollectionRequest, as_utc, plan_collection
from collector_marketdata.runs.run_lock import RunAlreadyInProgress, run_lock
from collector_marketdata.settings import load_settings
from collector_marketdata.storage.schemas import BarSize

app = FastAPI(
    title='Collector',
    description='Starts a collection now. The nightly schedule runs on its own without it. '
    'There is no login, so reach it over Tailscale only. All times are UTC.',
)

HOW_TO_CALL = f"""\
**Call it** (the collector listens on port 4220 of the NAS, over Tailscale):

```
curl -X POST http://<nas tailscale address>:4220/collections \\
  -H 'content-type: application/json' \\
  -d '{{"full_collection": true}}'
```

Or here: choose an example below, press **Try it out**, then **Execute**.

**Body** (JSON):
- `full_collection` (required): `true` is the nightly pass, every instrument and bar size over the recent window,
  and takes nothing else. `false` collects only what the other fields name.
- `symbols`, `bar_sizes`: with `false` only. Empty means all of them.
- `start`, `end`: with `false` only. A plain date means midnight. Without `start` the recent window is collected;
  without `end` the range runs until now. One IBKR request returns at most {MAX_REQUEST_DAYS['1min']} days of
  `1min` bars or {MAX_REQUEST_DAYS['1d']} days of `1d` bars, so a longer range is refused: that is the backfill job.
  A range cannot be asked for continuous futures.

**Answer:** `202` with the request as understood; the run continues in the background. Follow it in the
collector's log or at the API's `GET /runs?limit=1`. `409`: a run is already in progress. `422`: the request
cannot be done, and `detail` says why. Nothing starts in either case.

Only a full collection counts as the night's run. The Gateway must be logged in, otherwise the run is recorded as failed.
"""

EXAMPLES = {
    'one_instrument': {
        'summary': 'One instrument, recent window',
        'value': {'full_collection': False, 'symbols': ['SPY'], 'bar_sizes': ['1d']},
    },
    'full_collection': {
        'summary': 'Full collection, like the nightly run',
        'value': {'full_collection': True},
    },
}


class CollectionBody(BaseModel):
    full_collection: bool = Field(description='true: the nightly pass, and nothing else may be given. false: only what is named')
    symbols: list[str] = Field([], description='Instruments to collect, by symbol. Empty: all of them')
    bar_sizes: list[BarSize] = Field([], description='1d, 1min or both. Empty: every size each instrument collects')
    start: datetime | None = Field(None, description='A plain date means midnight. Without it the usual recent window is collected')
    end: datetime | None = Field(None, description='Needs a start. Without it the range runs until now')


@app.get('/health', summary='Is the collector up')
def health() -> dict[str, str]:
    return {'status': 'ok'}


@app.post(
    '/collections',
    status_code=202,
    summary='Collect now',
    description=HOW_TO_CALL,
    responses={
        409: {'description': 'A run is already in progress; nothing was started'},
        422: {'description': 'The request cannot be done (unknown symbol, range too long, ...); nothing was started'},
    },
)
def start_collection(body: Annotated[CollectionBody, Body(openapi_examples=EXAMPLES)]) -> CollectionRequest:
    settings = load_settings()
    request = CollectionRequest(
        body.full_collection, tuple(body.symbols), tuple(body.bar_sizes), as_utc(body.start), as_utc(body.end)
    )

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
