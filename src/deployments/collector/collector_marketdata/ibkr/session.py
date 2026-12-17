"""The only module that talks to IBKR, through ibapi.

ibapi is callback based: you send a request, and the answer arrives later on another
thread. `IBSession` turns that into something simple: ask for bars, wait, get a
`HistoryResult` back. It also carries what notebooks 005 and 006 taught us the hard way:

    * An error releases the waiting request at once, instead of leaving it to time out.
    * Expected IBKR answers ("no permission", "no data") are returned as data, not raised.
      Only genuinely unexpected failures raise, and they stop the job.
    * A 162 error is a permission refusal only if its message says so. The same code is
      also used for "Query failed" and for pacing violations, which are worth retrying.
    * Requests are spaced out, and a request that never answers is cancelled so it does
      not stay open (IBKR allows only about 50 open at once).
"""

import logging
import threading
import time
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass

from ibapi.client import EClient
from ibapi.common import BarData
from ibapi.contract import Contract
from ibapi.wrapper import EWrapper

from collector_marketdata.config import (
    CONNECT_TIMEOUT_SECONDS,
    INCLUDE_OUTSIDE_REGULAR_HOURS,
    MAX_SILENT_REQUESTS_IN_A_ROW,
    MIN_SECONDS_BETWEEN_REQUESTS,
    REQUEST_TIMEOUT_SECONDS,
    WAIT_AFTER_PACING_VIOLATION_SECONDS,
    WAIT_BEFORE_RETRY_SECONDS,
)
from collector_marketdata.instruments.universe import Instrument
from collector_marketdata.settings import Settings
from collector_marketdata.storage.schemas import BarSize

logger = logging.getLogger(__name__)

IB_BAR_SIZE = {'1d': '1 day', '1min': '1 min'}
EPOCH_SECONDS_FORMAT = 2              # minute bars arrive as unambiguous epoch seconds

# Notices that do not stop a request: farm connection messages, and 2188 ("the very
# latest seconds need an extra subscription"; the bars still arrive). Each is logged once per session.
INFO_CODES = {2104, 2106, 2107, 2108, 2110, 2119, 2150, 2158, 2188, 10167, 10168, 10197}

# A data farm (market data, historical data, security definitions) lost its connection.
# Rare, and what explains a Gateway that is up but does not answer, so each one is logged.
FARM_BROKEN_CODES = {2103, 2105, 2157}


# Wording of IBKR errors that mean "the service stumbled", not "this instrument is a problem".
TRANSIENT_MESSAGES = ('query failed', 'server disconnect')


@dataclass(frozen=True)
class IBError:
    code: int
    message: str


NO_REPLY = IBError(code=0, message='timeout - no reply from TWS')

CONNECTIVITY_CODES = {1100, 1101, 1102}    # IBKR's link to the Gateway lost / restored: IBKR usually restores it itself


class GatewayUnavailable(RuntimeError):
    """We cannot talk to TWS/Gateway. Expected from time to time, so it is logged as one line, not a traceback."""


class ConnectionLost(GatewayUnavailable):
    """The connection to TWS/Gateway closed in the middle of a pass. The pass cannot go on."""

    def __init__(self):
        super().__init__('Lost connection to TWS/Gateway during the pass')


class GatewaySilent(GatewayUnavailable):
    """The connection is open but the Gateway stopped answering (say, it lost its IBKR session). The pass cannot go on."""

    def __init__(self):
        super().__init__(
            f'TWS/Gateway stopped answering: {MAX_SILENT_REQUESTS_IN_A_ROW} requests in a row got no reply. '
            'Is it still logged in to IBKR?'
        )


@dataclass(frozen=True)
class HistoryResult:
    """The outcome of asking for bars: bars, or the reason there are none."""

    bars: list[BarData]
    error: IBError | None


def describe_error(error: IBError) -> str:
    """The message with IBKR's code in front; our own 'no reply' has no code."""
    return f'{error.code}: {error.message}' if error.code else error.message


def is_permission_refusal(error: IBError) -> bool:
    return error.code == 354 or (error.code == 162 and 'permission' in error.message.lower())


def is_no_data_answer(error: IBError) -> bool:
    return 'returned no data' in error.message.lower()


def is_pacing_violation(error: IBError) -> bool:
    return error.code == 162 and 'pacing' in error.message.lower()


def is_worth_retrying(error: IBError) -> bool:
    """Silence, pacing and server hiccups say nothing about the instrument, so ask again."""
    message = error.message.lower()
    return (
        error == NO_REPLY
        or is_pacing_violation(error)
        or any(phrase in message for phrase in TRANSIENT_MESSAGES)
    )


class IBSession(EWrapper, EClient):
    """ibapi wants one object that both sends requests (EClient) and receives answers (EWrapper)."""

    def __init__(self):
        EClient.__init__(self, self)
        self.ready = threading.Event()
        self.connection_lost = threading.Event()
        self.request_finished: dict[int, threading.Event] = {}
        self.request_bars: dict[int, list[BarData]] = {}
        self.request_errors: dict[int, IBError] = {}
        self.next_request_id = 1
        self.last_request_time = 0.0
        self.silent_requests_in_a_row = 0       # requests whose final answer was silence, counted since the last answer
        self.notices_seen: set[tuple[int, str]] = set()

    # --- callbacks: IBKR calls these on its own thread -----------------------------

    def nextValidId(self, orderId):
        self.ready.set()

    def historicalData(self, reqId, bar):
        self.request_bars.setdefault(reqId, []).append(bar)

    def historicalDataEnd(self, reqId, start, end):
        self.request_finished[reqId].set()

    def connectionClosed(self):
        """The socket to TWS/Gateway closed. Wake every waiting request now, instead of letting each time out."""
        self.connection_lost.set()
        for finished in list(self.request_finished.values()):
            finished.set()

    def error(self, reqId, errorTime, errorCode, errorString, advancedOrderRejectJson=''):
        if errorCode in FARM_BROKEN_CODES:
            logger.warning(f'IBKR farm {errorCode}: {errorString}')
            return
        if errorCode in CONNECTIVITY_CODES:
            logger.warning(f'IBKR connectivity {errorCode}: {errorString}')
            return
        if errorCode in INFO_CODES:
            if (errorCode, errorString) not in self.notices_seen:    # same notice again: nothing new to say
                self.notices_seen.add((errorCode, errorString))
                logger.info(f'IBKR notice {errorCode}: {errorString}')
            return
        if reqId in self.request_finished:
            self.request_errors[reqId] = IBError(errorCode, errorString)
            self.request_finished[reqId].set()
        else:
            logger.info(f'IBKR notice {errorCode}: {errorString}')

    # --- requests: our code calls these ---------------------------------------------

    def request_history(
        self, contract: Contract, what_to_show: str, duration: str, bar_size: BarSize, end: str = ''
    ) -> HistoryResult:
        """Ask for bars once and wait for the answer. Raises ConnectionLost if the connection is gone.

        `end` is when the bars stop, in UTC as 'yyyymmdd-HH:MM:SS'; empty means now.
        """
        if self.connection_lost.is_set():
            raise ConnectionLost()
        self.wait_for_pacing_gap()
        request_id = self.start_request()
        self.reqHistoricalData(
            request_id, contract, end, duration, IB_BAR_SIZE[bar_size], what_to_show,
            INCLUDE_OUTSIDE_REGULAR_HOURS, EPOCH_SECONDS_FORMAT, False, [],
        )

        if not self.request_finished[request_id].wait(REQUEST_TIMEOUT_SECONDS):
            self.cancelHistoricalData(request_id)
            return HistoryResult(bars=[], error=NO_REPLY)
        if self.connection_lost.is_set():
            raise ConnectionLost()
        return HistoryResult(
            bars=self.request_bars.pop(request_id, []),
            error=self.request_errors.pop(request_id, None),
        )

    def start_request(self) -> int:
        request_id = self.next_request_id
        self.next_request_id += 1
        self.request_finished[request_id] = threading.Event()
        return request_id

    def wait_for_pacing_gap(self) -> None:
        seconds_to_wait = MIN_SECONDS_BETWEEN_REQUESTS - (time.monotonic() - self.last_request_time)
        if seconds_to_wait > 0:
            time.sleep(seconds_to_wait)
        self.last_request_time = time.monotonic()


@contextmanager
def ib_session(settings: Settings) -> Generator[IBSession]:
    """Connect to TWS, hand over a ready session, and always disconnect afterwards."""
    session = IBSession()
    session.connect(settings.host, settings.port, settings.client_id)
    threading.Thread(target=session.run, daemon=True).start()
    try:
        if not session.ready.wait(CONNECT_TIMEOUT_SECONDS):
            raise GatewayUnavailable('No response from TWS/Gateway: is it running, logged in, with API access enabled?')
        yield session
    finally:
        session.disconnect()


def contract_for(instrument: Instrument) -> Contract:
    """The conId identifies the instrument; the other fields are what IBKR also wants to see."""
    contract = Contract()
    contract.conId = instrument.con_id
    contract.secType = instrument.sec_type
    contract.exchange = instrument.exchange
    contract.currency = instrument.currency
    return contract


def fetch_history(
    session: IBSession, instrument: Instrument, duration: str, bar_size: BarSize, end: str = ''
) -> HistoryResult:
    """Fetch bars for one instrument, asking a second time if the first answer was noise."""
    contract = contract_for(instrument)
    result = session.request_history(contract, instrument.series, duration, bar_size, end)

    if result.error and is_worth_retrying(result.error):
        pause = WAIT_AFTER_PACING_VIOLATION_SECONDS if is_pacing_violation(result.error) else WAIT_BEFORE_RETRY_SECONDS
        logger.info(f'{instrument.symbol} {bar_size}: {describe_error(result.error)}. Asking again in {pause}s')
        time.sleep(pause)
        result = session.request_history(contract, instrument.series, duration, bar_size, end)

    # Any answer, even a refusal, shows the Gateway is talking. Only unbroken silence stops the pass.
    if result.error == NO_REPLY:
        session.silent_requests_in_a_row += 1
        if session.silent_requests_in_a_row >= MAX_SILENT_REQUESTS_IN_A_ROW:
            raise GatewaySilent()
    else:
        session.silent_requests_in_a_row = 0
    return result
