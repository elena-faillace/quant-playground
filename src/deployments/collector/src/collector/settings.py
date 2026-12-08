"""Settings, read from environment variables.

In a container the variables come from docker compose. On the laptop they come from the
.env file that the notebooks already use, if it exists. A variable that is already set
in the environment always wins over the file.
"""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

# <repo>/src/quant_playground/.env, three folders above this package. Inside a container
# this path does not exist, and load_dotenv() then quietly does nothing.
LOCAL_ENV_FILE = Path(__file__).resolve().parents[4] / 'quant_playground' / '.env'
DEFAULT_DATA_ROOT = './data'
DEFAULT_CLIENT_ID = '1'


@dataclass(frozen=True)
class Settings:
    host: str
    port: int
    client_id: int
    data_root: Path


def load_settings() -> Settings:
    """Read TWS connection details and the data folder from the environment."""
    load_dotenv(LOCAL_ENV_FILE, override=False)
    host = os.getenv('IBKR_HOST')
    port = os.getenv('IBKR_PAPER_PORT')
    if not (host and port):
        raise RuntimeError('Missing IBKR_HOST or IBKR_PAPER_PORT: set them in the environment or in .env')

    data_root = Path(os.getenv('DATA_ROOT', DEFAULT_DATA_ROOT)).expanduser().resolve()
    return Settings(
        host=host,
        port=int(port),
        client_id=int(os.getenv('IBKR_CLIENT_ID', DEFAULT_CLIENT_ID)),
        data_root=data_root,
    )
