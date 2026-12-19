"""Real-time macOS notification detector via `log stream` on `usernoted`."""

from __future__ import annotations

import queue
import re
import subprocess
import threading

DEFAULT_COOLDOWN = 2.0
LOG_BINARY = "/usr/bin/log"
LOG_PREDICATE = 'process == "usernoted" AND eventMessage BEGINSWITH "Presenting "'
APP_PATTERN = re.compile(r'app:"([^"]+)"')


class NotificationWatcher:
    """Streams `usernoted` presentation events in a background reader thread."""

    def __init__(self, cooldown: float = DEFAULT_COOLDOWN) -> None:
        self._cooldown = cooldown
        self._last_triggered: float = -cooldown
        self._events: queue.Queue[str] = queue.Queue()
        self._proc: subprocess.Popen[str] | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._proc is not None:
            return
        try:
            self._proc = subprocess.Popen(
                [LOG_BINARY, "stream", "--style", "compact", "--predicate", LOG_PREDICATE],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                bufsize=1,
            )
        except OSError:
            self._proc = None
            return
        self._thread = threading.Thread(target=self._reader_loop, daemon=True)
        self._thread.start()

    def _reader_loop(self) -> None:
        proc = self._proc
        if proc is None or proc.stdout is None:
            return
        for line in proc.stdout:
            if "Presenting <NotificationRecord" not in line:
                continue
            match = APP_PATTERN.search(line)
            app_id = match.group(1) if match else "notification"
            self._events.put(app_id)

    def poll(self, now: float) -> str | None:
        """Return the notifying app bundle ID when a new notification arrives, else None."""
        latest_app: str | None = None
        while True:
            try:
                latest_app = self._events.get_nowait()
            except queue.Empty:
                break
        if latest_app is None:
            return None
        if now - self._last_triggered < self._cooldown:
            return None
        self._last_triggered = now
        return latest_app

    def close(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is None:
            return
        proc.terminate()
        try:
            proc.wait(timeout=1.0)
        except subprocess.TimeoutExpired:
            proc.kill()
