"""Launch NukeProp in the browser."""

from __future__ import annotations

import argparse
import os
import threading
import time
import webbrowser

import uvicorn

from app.config import load_env

HOST = "127.0.0.1"
DEFAULT_PORT = 8786


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run NukeProp")
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("NUKEPROP_PORT", DEFAULT_PORT)),
        help="TCP port for the local web server (default: 8786)",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Do not open a browser tab on startup",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = _parse_args(argv)
    os.environ["NUKEPROP_PORT"] = str(args.port)
    load_env()
    url = f"http://{HOST}:{args.port}"
    print(f"NukeProp starting at {url}")
    print("Keep this window open while using the app. Press Ctrl+C to stop.")
    if not args.no_browser:
        def _open_browser() -> None:
            time.sleep(1.2)
            webbrowser.open(url)

        threading.Thread(target=_open_browser, daemon=True).start()
    uvicorn.run(
        "app.nukeprop.server:app",
        host=HOST,
        port=args.port,
        reload=False,
        log_level="info",
    )


if __name__ == "__main__":
    main()
