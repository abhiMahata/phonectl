"""Stdlib HTTP console: JSON endpoints, SSE logs, one inline page."""

from __future__ import annotations

import json
import queue
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from phonectl.act import packages as package_actions
from phonectl.analyze import device as device_inventory
from phonectl.analyze.logs import LogStream
from phonectl.analyze.packages import list_packages
from phonectl.core.adb import AdbClient, AdbError
from phonectl.ui.page import PAGE


class Cache:
    """Tiny TTL cache; loaders run outside the lock."""

    def __init__(self, ttl: float = 60):
        self.ttl = ttl
        self._data: dict[str, tuple[float, object]] = {}
        self._lock = threading.Lock()

    def get(self, key: str, loader, refresh: bool = False):
        with self._lock:
            entry = self._data.get(key)
            if entry and not refresh and time.monotonic() - entry[0] < self.ttl:
                return entry[1]
        value = loader()
        with self._lock:
            self._data[key] = (time.monotonic(), value)
        return value

    def invalidate(self) -> None:
        with self._lock:
            self._data.clear()


class PhonectlServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, adb: AdbClient):
        self.adb = adb
        self.logs = LogStream(adb)
        self.cache = Cache(ttl=60)
        super().__init__(address, Handler)


class Handler(BaseHTTPRequestHandler):
    server_version = "phonectl"
    protocol_version = "HTTP/1.1"

    @property
    def app(self) -> PhonectlServer:
        return self.server  # type: ignore[return-value]

    def log_message(self, fmt, *args):
        pass

    # -- GET -------------------------------------------------------------

    def do_GET(self):
        url = urlparse(self.path)
        refresh = "refresh" in parse_qs(url.query)
        try:
            if url.path == "/":
                self._send(200, PAGE.encode("utf-8"), "text/html; charset=utf-8")
            elif url.path == "/api/state":
                self._json(self.app.cache.get("state", lambda: device_inventory.overview(self.app.adb), refresh=refresh))
            elif url.path == "/api/packages":
                data = self.app.cache.get("packages", lambda: list_packages(self.app.adb), refresh=refresh)
                self._json({"packages": data, "count": len(data)})
            elif url.path == "/api/processes":
                data = self.app.cache.get("processes", lambda: device_inventory.processes(self.app.adb), refresh=refresh)
                self._json({"processes": data})
            elif url.path == "/api/props":
                data = self.app.cache.get("props", lambda: device_inventory.props(self.app.adb), refresh=refresh)
                self._json({"props": data})
            elif url.path == "/api/logs":
                self._sse()
            else:
                self._json({"error": "not found"}, 404)
        except AdbError as exc:
            self._json({"error": str(exc)}, 503)
        except (BrokenPipeError, ConnectionResetError):
            pass

    # -- POST ------------------------------------------------------------

    def do_POST(self):
        url = urlparse(self.path)
        try:
            body = self._read_body()
            if url.path == "/api/action":
                result = package_actions.execute(
                    self.app.adb,
                    action=str(body.get("action", "")),
                    package=str(body.get("package", "")),
                    armed=bool(body.get("armed")),
                    dry_run=bool(body.get("dry_run")),
                )
                if not body.get("dry_run"):
                    self.app.cache.invalidate()
                self._json(result)
            elif url.path == "/api/shell":
                if not body.get("armed"):
                    self._json({"error": "shell is disarmed"}, 403)
                    return
                command = str(body.get("command") or "").strip()
                if not command:
                    self._json({"error": "empty command"}, 400)
                    return
                self._json({"ok": True, "output": self.app.adb.shell(command, timeout=30)})
            else:
                self._json({"error": "not found"}, 404)
        except PermissionError as exc:
            self._json({"error": str(exc)}, 403)
        except ValueError as exc:
            self._json({"error": str(exc)}, 400)
        except AdbError as exc:
            self._json({"error": str(exc)}, 503)
        except (BrokenPipeError, ConnectionResetError):
            pass

    # -- helpers ---------------------------------------------------------

    def _read_body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        if not raw:
            return {}
        try:
            body = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(f"invalid JSON body: {exc.msg}") from None
        if not isinstance(body, dict):
            raise ValueError("JSON body must be an object")
        return body

    def _json(self, data, status: int = 200) -> None:
        self._send(status, json.dumps(data).encode("utf-8"), "application/json")

    def _send(self, status: int, payload: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)

    def _sse(self) -> None:
        self.app.adb.ensure_device()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        subscriber = self.app.logs.subscribe()
        try:
            for line in self.app.logs.history(200):
                self._sse_line(line)
            while True:
                try:
                    line = subscriber.get(timeout=15)
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
                    continue
                if line is None:
                    break
                self._sse_line(line)
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            self.close_connection = True
            self.app.logs.unsubscribe(subscriber)

    def _sse_line(self, line: str) -> None:
        self.wfile.write(b"data: " + json.dumps({"line": line}).encode("utf-8") + b"\n\n")
        self.wfile.flush()


def serve(adb: AdbClient, host: str = "127.0.0.1", port: int = 8765, open_browser: bool = True) -> None:
    server = PhonectlServer((host, port), adb)
    url = f"http://{host}:{port}/"
    print(f"phonectl web console: {url}")
    print("Press Ctrl+C to stop.")
    if open_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping.")
    finally:
        server.server_close()
