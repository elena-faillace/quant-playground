"""Serve what the collector stored: instruments, bars and run records, read from DATA_ROOT.

The API only reads files that the collector (`collector_marketdata`) writes, and uses the collector's own
functions for it, so the file layout and the rule for "is the latest run done?" are defined once.

    GET /instruments               the universe in universe.yaml, with contract details (JSON)
    GET /bars/{bar_size}           bars as a Parquet file, complete and untruncated
    GET /runs                      run records, newest first (JSON); ?limit=1 is the latest
    GET /runs/status               is the latest scheduled run done, and when is the next one
    GET /health                    answers when the API is up

`GET /docs` lists every parameter. Everything is in `app.py`.
"""
