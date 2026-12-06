# Quant Playground

Notebooks for exploring market data APIs, and a small collector that stores Interactive Brokers bars as Parquet files.

## Run the collector locally

1. Start TWS (paper) and log in. In the paper account, API access must be enabled, and "share real-time market data with the paper account" must be on in Client Portal, otherwise spot FX is refused.
2. Copy `.env.example` to `src/quant_playground/.env` and fill in the values. `DATA_ROOT` is where the Parquet files go (default `./data`, ignored by git).
3. Run one collection pass:

   ```
   uv run collect-bars
   ```

   It reads `src/quant_playground/universe.yaml`, fetches recent daily and 1-minute bars for each instrument, and merges them into `DATA_ROOT/bars/`. Running it again is safe.

   Anything that fails is retried, up to 5 more times, 30 seconds apart. At the end the job prints a summary with two tables: what succeeded (with the range of bars now stored) and what did not (with the number of attempts and IBKR's full message). The exit code is non-zero only if something is still failing after the retries.

## Run the tests

```
uv run pytest
```

The tests need no TWS connection.

## Where to start reading

`src/quant_playground/marketdata/__init__.py` shows the data flow, one module per step.
