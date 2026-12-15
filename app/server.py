"""Run the 3DAI web app.

Examples:
    python server.py
    python server.py --host 127.0.0.1 --port 7860
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from forge.server import run_server  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="3DAI local 3D forge")
    parser.add_argument(
        "--host",
        default=os.environ.get("FORGE_HOST", "127.0.0.1"),
        help="Bind address (default: 127.0.0.1)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("FORGE_PORT", "7860")),
        help="Port (default: 7860, 0 chooses a free port)",
    )
    parser.add_argument(
        "--log-level",
        default=os.environ.get("FORGE_LOG_LEVEL", "info"),
        choices=["critical", "error", "warning", "info", "debug", "trace"],
    )
    args = parser.parse_args()
    run_server(host=args.host, port=args.port, log_level=args.log_level)


if __name__ == "__main__":
    main()
