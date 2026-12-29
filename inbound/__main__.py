"""Module execution entrypoint: `python -m inbound --host 0.0.0.0 --port 7860`."""

from __future__ import annotations

import utils.clients
import utils.http_session
from inbound.server import main

if __name__ == "__main__":
    main()
