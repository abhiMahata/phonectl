"""Live logcat streaming with a ring buffer and fan-out subscribers."""

from __future__ import annotations

import queue
import threading
from collections import deque


class LogStream:
    """One logcat process shared by every SSE client of a server."""

    def __init__(self, adb, capacity: int = 5000):
        self._adb = adb
        self._lines: deque[str] = deque(maxlen=capacity)
        self._subscribers: set[queue.Queue] = set()
        self._lock = threading.Lock()
        self._proc = None
        self._thread: threading.Thread | None = None

    def history(self, limit: int = 200) -> list[str]:
        with self._lock:
            lines = list(self._lines)
        return lines[-limit:]

    def subscribe(self) -> queue.Queue:
        subscriber: queue.Queue = queue.Queue(maxsize=1000)
        with self._lock:
            self._ensure_running_locked()
            self._subscribers.add(subscriber)
        return subscriber

    def unsubscribe(self, subscriber: queue.Queue) -> None:
        with self._lock:
            self._subscribers.discard(subscriber)
            if not self._subscribers:
                self._stop_locked()

    def _ensure_running_locked(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._proc = self._adb.stream("logcat", "-v", "threadtime")
        self._thread = threading.Thread(target=self._pump, args=(self._proc,), daemon=True)
        self._thread.start()

    def _pump(self, proc) -> None:
        try:
            for line in proc.stdout:
                line = line.rstrip("\n")
                with self._lock:
                    self._lines.append(line)
                    subscribers = list(self._subscribers)
                for subscriber in subscribers:
                    try:
                        subscriber.put_nowait(line)
                    except queue.Full:
                        pass
        finally:
            try:
                proc.terminate()
                proc.wait(timeout=2)
            except Exception:
                pass
            for pipe in (proc.stdout, proc.stderr):
                try:
                    if pipe:
                        pipe.close()
                except Exception:
                    pass
            with self._lock:
                for subscriber in list(self._subscribers):
                    try:
                        subscriber.put_nowait(None)
                    except queue.Full:
                        pass
                self._subscribers.clear()
                self._thread = None
                self._proc = None

    def _stop_locked(self) -> None:
        if self._proc is not None:
            try:
                self._proc.terminate()
            except Exception:
                pass
