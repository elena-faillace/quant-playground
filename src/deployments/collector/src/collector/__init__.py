"""Collect market data from Interactive Brokers into Parquet files.

The data flows through the package one module at a time:

    universe.yaml
        |  universe.py        which instruments do we collect?
        v
    IBKR (TWS)
        |  ib_session.py      ask IBKR for bars; classify its answers
        v
    raw IBKR bars
        |  ib_bars.py         convert to a typed Polars frame
        v
    typed frame
        |  bar_store.py       validate, merge with what is stored, write atomically
        v
    DATA_ROOT/bars/<bar size>/conId=<id>/<year>.parquet

`collect.py` wires these steps into one runnable pass: `uv run collect-bars`.
"""
