# Quant Playground

Notebooks for exploring market data APIs, and a small collector that stores Interactive Brokers bars as Parquet files.

## Run the collector locally

1. Start TWS (paper) and log in. In the paper account, API access must be enabled, and "share real-time market data with the paper account" must be on in Client Portal, otherwise spot FX is refused.
2. Copy `.env.example` to `src/quant_playground/.env` and fill in the values. `DATA_ROOT` is where the Parquet files go (default `./data`, ignored by git).
3. Run one collection pass:

   ```
   uv run collect-bars
   ```

   It reads `src/deployments/collector/src/collector/universe.yaml`, fetches recent daily and 1-minute bars for each instrument, and merges them into `DATA_ROOT/bars/`. Running it again is safe.

   Anything that fails is retried, up to 5 more times, 30 seconds apart. At the end the job prints a summary with two tables: what succeeded (with the range of bars now stored) and what did not (with the number of attempts and IBKR's full message). The exit code is non-zero only if something is still failing after the retries.

## Run it on the NAS

Nothing is built on the NAS. Images are built on the laptop and pulled from GitHub's private registry. The files are in `src/deployments/`.

One-time setup:

1. Laptop: install OrbStack (or Docker Desktop). Create a GitHub token with `write:packages`, run `docker login ghcr.io -u <github user>` and `export GITHUB_OWNER=<github user, lower case>`.
2. NAS: create a folder for the data. Log in to the registry with a **read-only** token (`read:packages`): `docker login ghcr.io -u <github user>`.
3. NAS: put `docker-compose.yml` and a filled-in `.env` (from `.env.example`) in one folder.

To release and run:

```
./src/deployments/release.sh 0.1.0     # laptop: build both amd64 images, push, tag (needs a clean git tree)
docker compose pull                    # NAS
docker compose up -d gateway           # NAS: logs in to IBKR; wait for "healthy"
docker compose run --rm collector      # NAS: one collection pass and the summary
```

To update, change `VERSION` in the NAS `.env` and run `docker compose pull && docker compose up -d`. If the Gateway needs a manual login, add `-f docker-compose.vnc.yml` (see that file). Only one session per paper login can be active: close TWS on the laptop while the NAS Gateway is running.

## Run the tests

```
uv run pytest
```

The tests need no TWS connection.

## Where to start reading

`src/deployments/collector/src/collector/__init__.py` shows the data flow, one module per step.
