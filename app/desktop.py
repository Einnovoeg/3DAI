"""Open 3DAI as a desktop app.

The window hosts the studio UI and the engine runs inside the same process on
loopback, so the app never exposes itself to the network.

Examples:
    python desktop.py
    python desktop.py --browser
    python desktop.py --no-window   # start the engine, verify it, then exit
"""
from __future__ import annotations

import argparse
import sys
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from forge import APP_NAME, PACKAGE_VERSION  # noqa: E402
from forge.server import app as fastapi_app, free_port  # noqa: E402

WINDOW_BG = "#0b0d11"
WINDOW_SIZE = (1360, 900)
WINDOW_MIN = (960, 640)


def wait_for_health(url: str, timeout: float = 45.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url + "/api/health", timeout=1.0) as response:
                if response.status == 200:
                    return True
        except Exception:
            pass
        time.sleep(0.1)
    return False


class Engine:
    """Run the built-in engine in a background thread of the app."""

    def __init__(self, host: str = "127.0.0.1", port: int = 0) -> None:
        self.host = host
        self.port = port or free_port()
        self.server = None
        self.thread: threading.Thread | None = None

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.port}"

    def start(self) -> str:
        import uvicorn

        fastapi_app.state.port = self.port
        self.server = uvicorn.Server(
            uvicorn.Config(
                fastapi_app, host=self.host, port=self.port, log_level="info"
            )
        )
        self.thread = threading.Thread(
            target=self.server.run, name="3dai-engine", daemon=True
        )
        self.thread.start()
        if not wait_for_health(self.url):
            self.stop()
            raise RuntimeError(
                "The 3DAI engine did not answer /api/health in time."
            )
        return self.url

    def stop(self) -> None:
        if self.server is not None:
            self.server.should_exit = True
        if self.thread is not None:
            self.thread.join(timeout=10)
        self.server = None
        self.thread = None


def open_window(url: str) -> bool:
    """Show the native window. False means this computer cannot show it."""
    try:
        import webview
    except ImportError:
        print(
            "The native window needs pywebview. Run Update dependencies to install it.",
            flush=True,
        )
        return False
    try:
        window = webview.create_window(
            f"{APP_NAME} {PACKAGE_VERSION}",
            url,
            width=WINDOW_SIZE[0],
            height=WINDOW_SIZE[1],
            min_size=WINDOW_MIN,
            background_color=WINDOW_BG,
        )
        webview.start()
        del window
        return True
    except Exception as exc:  # no WebView runtime, a headless session, …
        print(f"The app window could not open: {exc}", flush=True)
        return False


def open_browser(url: str) -> None:
    import webbrowser

    print(f"Opening {APP_NAME} in your default browser instead.", flush=True)
    webbrowser.open(url)
    try:
        while True:
            time.sleep(1.0)
    except KeyboardInterrupt:
        pass


def main() -> None:
    parser = argparse.ArgumentParser(description=f"Open {APP_NAME} as a desktop app")
    parser.add_argument("--host", default="127.0.0.1", help="Loopback address only")
    parser.add_argument("--port", type=int, default=0, help="0 chooses a free port")
    parser.add_argument(
        "--browser",
        action="store_true",
        help="Use the default browser instead of the app window",
    )
    parser.add_argument(
        "--no-window",
        action="store_true",
        help="Start the engine, verify it, then exit",
    )
    args = parser.parse_args()

    engine = Engine(args.host, args.port)
    url = engine.start()
    print(f"{APP_NAME} {PACKAGE_VERSION} app ready on {url}", flush=True)
    print(f"FORGE_READY {url}", flush=True)
    try:
        if args.no_window:
            return
        if not args.browser and open_window(url):
            return
        open_browser(url)
    finally:
        engine.stop()
        print(f"{APP_NAME} stopped.", flush=True)


if __name__ == "__main__":
    main()
