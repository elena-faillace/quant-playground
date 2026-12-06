"""Settings, read from the .env file that the notebooks already use."""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ENV_FILE = Path(__file__).resolve().parents[1] / '.env'
DEFAULT_DATA_ROOT = './data'
DEFAULT_CLIENT_ID = '1'


@dataclass(frozen=True)
class Settings:
    host: str
    port: int
    client_id: int
    data_root: Path


def load_settings() -> Settings:
    """Read TWS connection details and the data folder from .env."""
    load_dotenv(ENV_FILE, override=True)
    host = os.getenv('IBKR_HOST')
    port = os.getenv('IBKR_PAPER_PORT')
    if not (host and port):
        raise RuntimeError(f'Missing IBKR_HOST or IBKR_PAPER_PORT in {ENV_FILE}')

    data_root = Path(os.getenv('DATA_ROOT', DEFAULT_DATA_ROOT)).expanduser().resolve()
    return Settings(
        host=host,
        port=int(port),
        client_id=int(os.getenv('IBKR_CLIENT_ID', DEFAULT_CLIENT_ID)),
        data_root=data_root,
    )
