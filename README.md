# Quant Playground

Notebooks for exploring market data APIs, and a small collector that stores Interactive Brokers bars as Parquet files.

## Run the collector locally

1. Start TWS (paper) and log in. In the paper account, API access must be enabled, and "share real-time market data with the paper account" must be on in Client Portal, otherwise spot FX is refused.
2. Copy `.env.example` to `src/quant_playground/.env` and fill in the values. `DATA_ROOT` is where the Parquet files go (default `./data`, ignored by git).
3. Run one collection pass:

   ```
   uv run collect-bars
   ```

   It reads `src/config/universe.yaml`, fetches recent daily and 1-minute bars for each instrument, and merges them into `DATA_ROOT/bars/`. Running it again is safe.

   Anything that fails is retried, up to 5 more times, 30 seconds apart. At the end the job prints a summary with two tables: what succeeded (with the range of bars now stored) and what did not (with the number of attempts and IBKR's full message). The exit code is non-zero only if something is still failing after the retries.

## Run it on the NAS

Nothing is built on the NAS. Images are built on the laptop and pulled from GitHub's registry. The files are in `src/deployments/`.

**On the laptop**, once: install OrbStack, create a GitHub token with `write:packages`, run `docker login ghcr.io -u <github user>` and `export GITHUB_OWNER=<github user, lower case>`. Then for each release:

```
./src/deployments/release.sh 0.1.0     # build the four amd64 images, push, tag (needs a clean git tree)
git push origin main v0.1.0
```

**On the NAS** (UGREEN Docker app):

1. The images must be pullable: set all four packages to public on GitHub for the pull, or log the NAS in to `ghcr.io`.
2. In the Files app create a project folder (e.g. `/volume2/docker/quant-playground`) and the data folder `/volume1/<share>/market-data` (the path in the compose file).
3. Copy `docker-compose.example.yaml` into the project folder as `docker-compose.yml` (git ignores that name) and replace every `CHANGE_ME`: the IBKR paper login and the data folder. Check the image versions and the `user:` (uid and gid from `id` on the NAS).
4. Close TWS on the laptop: only one session per paper login can be active.
5. Create a Project from the folder and start it. The gateway logs in; once it is healthy the collector stays running and collects at the scheduled time on weekdays (`SCHEDULE_*` in the compose file), and checks every hour whether the latest scheduled run is done: if the container was down, or the run failed (for example the Gateway was not logged in, or the connection dropped mid-run), it collects again at the next check. Each run leaves a record in `<data folder>/meta/collector_runs/`. For a one-off pass, run `collect-bars` in the collector container's terminal.

To update, set the new version in all four image lines and recreate the project. If the Gateway needs a manual login, use `docker-compose.vnc.yml` (see that file).

## Connect from the laptop without the TWS app

`./src/quant_playground/start-local-gateway.sh` starts the Gateway container on the laptop and waits until it is logged in; it then prints the command to run the collector against it. A paper login can be active in only one place, so stop the NAS Gateway first.

## Run the tests

```
uv run pytest
```

The tests need no TWS connection.

## The dashboard

`dashboard-service` is a web page with two views: **Status** (did the nightly run happen, and what the latest runs did) and **Prices** (a catalogue of every instrument, grouped by IBKR asset class and listing exchange and searchable by name, symbol or currency, with its stored bars as candlesticks or OHLC bars). It has no access to the data files: it reads everything from the data API, so it needs `API_URL`.

Put the NAS's address in `src/quant_playground/.env` (the file the collector already reads; see `.env.example`), then:

```
API_URL=http://<nas tailscale address>:4200

uv run dashboard-service     # open http://localhost:4210: the page is local, the data is the NAS's
```

To try it on the laptop's own `./data` instead, run `uv run api-service` and set `API_URL=http://localhost:4200`.

On the NAS the `dashboard` container reaches the API container directly (`http://api:4200`), so no traffic leaves the NAS; open it at port 4210 over Tailscale. Like the API it has no login: never forward its port on the router. The page looks the same on a phone and a computer, and follows the device's light or dark theme.

## Read the data through the API

`api-service` serves what the collector stored (`uv run api-service` on the laptop; the `api` container on the NAS, port 4200, reached over Tailscale). `/docs` lists every endpoint.

```python
import polars as pl
base = 'http://<nas tailscale address>:4200'
bars = pl.read_parquet(f'{base}/bars/1min?symbol=SPY&symbol=QQQ&start=2026-12-01')   # complete, never truncated
runs = pl.DataFrame(requests.get(f'{base}/runs?limit=5').json())                      # did the collector run?
```

`/runs/status` says whether the latest scheduled run is done, by the same rule the collector's service uses.

## Collect now

The collector service takes requests on port 4220 (over Tailscale, like the API). `/docs` on that port explains the call and lets you try it. `full_collection` is required: `true` is the nightly pass and takes nothing else; `false` collects only what you name.

```bash
# The nightly pass, now
curl -X POST http://<nas tailscale address>:4220/collections -H 'content-type: application/json' \
  -d '{"full_collection": true}'

# One instrument, daily bars, from a date until now
curl -X POST http://<nas tailscale address>:4220/collections -H 'content-type: application/json' \
  -d '{"full_collection": false, "symbols": ["SPY"], "bar_sizes": ["1d"], "start": "2026-12-10"}'
```

`symbols` and `bar_sizes` left empty mean all of them. Times are UTC and a plain date means midnight; without `start` the usual recent window is collected, and without `end` the range runs until now. The answer comes at once (202) and the run goes on in the background: follow it in the collector's log or at the API's `/runs?limit=1`. A request that cannot be done is refused (422), and so is one that arrives while another run is in progress (409).

One request asks IBKR for at most 365 days of daily bars or 2 days of 1-minute bars, so longer ranges are refused: cutting them into requests is the backfill job, which does not exist yet. Ranges cannot be asked for continuous futures. Only a full collection counts as the night's run, so a run for some instruments or a range never hides a missing one: the hourly check still does the full pass. `/runs?trigger=request` lists the requested runs.

## Where to start reading

`src/deployments/collector/collector_marketdata/__init__.py` shows the data flow, one module per step.
