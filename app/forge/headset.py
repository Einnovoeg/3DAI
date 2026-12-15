"""Optional tokenized tunnel for WebXR headsets.

WebXR requires a secure context on headsets. A localhost browser is fine, but a
standalone headset needs HTTPS; this module starts a user-initiated cloudflared
quick tunnel. It also creates a random per-session token. The token is carried in
the shared link, while remote API access is read-only so an exposed tunnel can
show finished objects but cannot change settings or run a custom engine.
"""
from __future__ import annotations

import atexit
import re
import secrets
import subprocess
import threading
import time
from typing import Any, Dict, List, Optional

from .errors import UserError
from .util import detect_lan_ip, find_binary

URL_PATTERN = re.compile(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com")


class HeadsetTunnel:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._process: Optional[subprocess.Popen] = None
        self._url: Optional[str] = None
        self._token: Optional[str] = None
        self._logs: List[str] = []
        self._reader: Optional[threading.Thread] = None
        atexit.register(self.stop)

    @property
    def running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    @property
    def token(self) -> Optional[str]:
        return self._token if self.running else None

    def status(self, port: int) -> Dict[str, Any]:
        url = self._url if self.running else None
        lan_ip = detect_lan_ip()
        lan_url = f"http://{lan_ip}:{port}" if lan_ip else None
        return {
            "local_url": f"http://127.0.0.1:{port}",
            "lan_url": lan_url,
            "https_url": url,
            "access_token": self._token if url else None,
            "tunnel_running": self.running,
            "cloudflared_available": bool(find_binary("cloudflared")),
            "note": (
                "Use the tokenized, view-only link below to open 3DAI VR on a standalone headset."
                if url
                else (
                    "WebXR works on this computer at the local URL. For a standalone headset, "
                    "start a secure tunnel or serve the app over HTTPS."
                )
            ),
        }

    def _read_output(self) -> None:
        process = self._process
        if process is None:
            return
        stream = process.stderr or process.stdout
        if stream is None:
            return
        for line in iter(stream.readline, ""):
            if not line:
                break
            text = line.strip()
            if text:
                self._logs.append(text)
                if len(self._logs) > 120:
                    self._logs = self._logs[-120:]
                match = URL_PATTERN.search(text)
                if match and not self._url:
                    self._url = match.group(0)

    def start(self, port: int, timeout: float = 25.0) -> Dict[str, Any]:
        with self._lock:
            if self.running:
                return self.status(port)
            self._token = secrets.token_urlsafe(24)
            cloudflared = find_binary("cloudflared")
            if not cloudflared:
                raise UserError(
                    "cloudflared was not found. Install it (brew install cloudflared) or open "
                    "the app on this computer to use WebXR."
                )
            self._url = None
            self._logs = []
            try:
                self._process = subprocess.Popen(
                    [
                        cloudflared,
                        "tunnel",
                        "--url",
                        f"http://127.0.0.1:{port}",
                        "--no-autoupdate",
                    ],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    bufsize=1,
                )
            except Exception as exc:
                self._process = None
                raise UserError(f"Could not start cloudflared: {exc}") from exc
            self._reader = threading.Thread(target=self._read_output, daemon=True)
            self._reader.start()
            deadline = time.time() + timeout
            while time.time() < deadline:
                if self._url:
                    return self.status(port)
                if not self.running:
                    break
                time.sleep(0.2)
            tail = "\n".join(self._logs[-8:])
            self.stop()
            raise UserError(
                "The secure tunnel did not become ready. Check the cloudflared output below."
                + (("\n" + tail) if tail else "")
            )

    def stop(self) -> bool:
        process = self._process
        if process is None:
            self._url = None
            self._token = None
            return False
        try:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        except Exception:
            pass
        if process.poll() is None:
            # Keep the URL and token enforced while cloudflared is still alive.
            return False
        self._process = None
        self._url = None
        self._token = None
        return True


tunnel = HeadsetTunnel()
