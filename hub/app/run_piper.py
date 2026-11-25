"""wyoming-piper for an install without Docker (services.py starts it with the hub's Python):

    python run_piper.py --uri tcp://127.0.0.1:10200 --voice tr_TR-dfki-medium --data-dir ...

wyoming-piper's main sets SIGINT/SIGTERM handlers on the asyncio loop, which Windows' loop does not have
(NotImplementedError, 2026-11-24). On Windows the handlers are skipped: the hub stops the process itself.
"""

import asyncio
import os
import sys

if os.name == "nt":
    asyncio.AbstractEventLoop.add_signal_handler = lambda *a, **k: None
    asyncio.ProactorEventLoop.add_signal_handler = lambda *a, **k: None

from wyoming_piper.__main__ import run  # noqa: E402

if __name__ == "__main__":
    sys.exit(run())
