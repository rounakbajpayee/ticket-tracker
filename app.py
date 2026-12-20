"""CLI entrypoint to run Ticket Tracker locally or behind a reverse proxy."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import uvicorn

ROOT = Path(__file__).resolve().parent
SRC_DIR = ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Ticket Tracker HTTP server.")
    parser.add_argument("--host", default=os.environ.get("TICKET_TRACKER_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("TICKET_TRACKER_PORT", "8765")))
    args = parser.parse_args()
    uvicorn.run("ticket_tracker.server:app", host=args.host, port=args.port, log_level="info")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
