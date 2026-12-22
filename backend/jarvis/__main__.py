"""`python -m jarvis` entry point (run from backend/ or with backend on PYTHONPATH)."""
from __future__ import annotations

import argparse
import secrets
import socket
import sys
from pathlib import Path

import uvicorn

if __package__ in (None, ""):  # pragma: no cover
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from jarvis.app import create_app
else:
    from .app import create_app


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(prog="jarvis-backend")
    parser.add_argument("--port", type=int, default=0, help="Port to bind (0 = pick a free port)")
    parser.add_argument("--token", default=None, help="Auth token (generated if omitted)")
    parser.add_argument("--data-dir", default=None, help="User data directory")
    args = parser.parse_args(argv)
    port = args.port or _free_port()
    token = args.token or secrets.token_urlsafe(24)
    app = create_app(data_dir=args.data_dir, token=token)
    # Machine-readable lines for the Electron shell. The token is printed to
    # stdout only (never written to the log file).
    print(f"JARVIS_PORT={port}", flush=True)
    print(f"JARVIS_TOKEN={token}", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="info")


if __name__ == "__main__":
    main()
