"""What happened when we asked IBKR for one instrument's bars.

Kept in its own small module because both the runner (`collect.py`) and the report
(`report.py`) need it, and neither should import the other.
"""

from dataclasses import dataclass

from collector_marketdata.instruments.universe import Instrument
from collector_marketdata.storage.schemas import BarSize


@dataclass(frozen=True)
class CollectionOutcome:
    """The result of one request for one instrument and bar size."""

    instrument: Instrument
    bar_size: BarSize
    status: str          # ok, no_data, refused or error
    rows_fetched: int
    detail: str          # IBKR's message when status is not ok
    attempts: int = 1    # how many times this request has been tried so far


def is_successful(outcome: CollectionOutcome) -> bool:
    return outcome.status == 'ok'
