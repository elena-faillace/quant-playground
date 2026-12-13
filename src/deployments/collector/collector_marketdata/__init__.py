"""Collect market data from Interactive Brokers into Parquet files.

The code is grouped by what it does. Data flows through the folders in this order:

    instruments/universe.yaml
        |  instruments/universe.py    which instruments do we collect?
        v
    IBKR (TWS or Gateway)
        |  ibkr/session.py            ask IBKR for bars; classify its answers
        v
    raw IBKR bars
        |  ibkr/bars.py               convert to a typed Polars frame
        v
    typed frame
        |  storage/bar_store.py       validate, merge with what is stored, write atomically
        v
    DATA_ROOT/bars/<bar size>/conId=<id>/<year>.parquet

Around that sits `runs/`: the result of each request (outcomes), the text summary (report),
the JSON record of each run (run_log), the lock that allows one pass at a time (run_lock) and
when runs happen (schedule).

Two commands wire it together:
    collect.py   one pass now           `uv run collect-bars`
    service.py   a pass on a schedule   `collector-service` (what the container runs)
    trigger.py   a pass on request      POST /collections, answered by the service on port 4220

Every assumption (folders, windows, timeouts, schedule defaults, log format) is in `config.py`.
"""
