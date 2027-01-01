"""Where log lines go besides the console: dated files and a syslog server."""

from __future__ import annotations

import logging
import os
import queue
import re
import select
import socket
import ssl
import sys
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

_FILE = re.compile(r"kloudchat-(\d{4}-\d\d-\d\d)\.log")
_QUEUED = 20_000
_TIMEOUT = 5.0
_UDP_MAX = 8_000
#: syslog facilities: authpriv for the audit trail, local0 for the rest
_AUDIT, _REST = 10, 16
_SEVERITY = {logging.DEBUG: 7, logging.INFO: 6, logging.WARNING: 4, logging.ERROR: 3,
             logging.CRITICAL: 2}


def _complain(what: str, exc: BaseException) -> None:
    # not through logging: these handlers are its outputs
    print(f"log output: {what}: {exc}", file=sys.stderr, flush=True)


class DailyFile(logging.Handler):
    """One file per UTC day; replicas append whole lines to the same file."""

    def __init__(self, folder: str, keep_days: int) -> None:
        super().__init__()
        self.folder = Path(folder)
        self.keep_days = keep_days
        self.failing_since: float | None = None
        self._day = ""
        self._fd: int | None = None

    def _open(self, day: str) -> int:
        if self._fd is not None and day == self._day:
            return self._fd
        self.close_file()
        self.folder.mkdir(parents=True, exist_ok=True)
        self._fd = os.open(self.folder / f"kloudchat-{day}.log",
                           os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        self._day = day
        self._prune(day)
        return self._fd

    def _prune(self, today: str) -> None:
        oldest = (datetime.fromisoformat(today) - timedelta(days=self.keep_days)).date().isoformat()
        for path in self.folder.iterdir():
            found = _FILE.fullmatch(path.name)
            if found and found[1] < oldest:
                path.unlink(missing_ok=True)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            line = self.format(record) + "\n"
            day = datetime.fromtimestamp(record.created, UTC).date().isoformat()
            os.write(self._open(day), line.encode("utf-8", "replace"))
            self.failing_since = None
        except Exception as exc:  # noqa: BLE001 — a full disk must not fail the request
            if self.failing_since is None:
                self.failing_since = time.monotonic()
                _complain("file", exc)

    def close_file(self) -> None:
        if self._fd is not None:
            os.close(self._fd)
            self._fd = None

    def close(self) -> None:
        self.close_file()
        super().close()


class Syslog(logging.Handler):
    """RFC 5424 lines over UDP, TCP or TLS, sent by a thread; waits out an unreachable server."""

    def __init__(self, url: str) -> None:
        super().__init__()
        parts = urlsplit(url)
        if parts.scheme not in ("udp", "tcp", "tls") or not parts.hostname:
            raise ValueError("LOG_SYSLOG_URL must be udp://, tcp:// or tls://host:port")
        self.scheme, self.host = parts.scheme, parts.hostname
        self.port = parts.port or (6514 if parts.scheme == "tls" else 514)
        self.tls = None
        if self.scheme == "tls":
            self.tls = ssl.create_default_context(
                cafile=(parse_qs(parts.query).get("ca") or [None])[0])
        self.failing_since: float | None = None
        self.dropped = 0
        self._name = socket.gethostname()
        self._socket: socket.socket | None = None
        self._queue: queue.Queue[bytes] = queue.Queue(_QUEUED)
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="syslog", daemon=True)
        self._thread.start()

    def _line(self, record: logging.LogRecord) -> bytes:
        facility = _AUDIT if record.name == "kchat.audit" else _REST
        at = datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds")
        text = self.format(record).replace("\r", " ").replace("\n", "\\n")
        head = (f"<{facility * 8 + _SEVERITY.get(record.levelno, 6)}>1 {at} {self._name} "
                f"kloudchat {os.getpid()} {record.name[:32]} - ")
        return (head + text).encode("utf-8", "replace")

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self._queue.put_nowait(self._line(record))
        except queue.Full:
            self.dropped += 1
        except Exception:  # noqa: BLE001
            self.handleError(record)

    def _connected(self) -> socket.socket:
        found = self._socket
        if found is not None and self.scheme != "udp":
            # a peer that closed reads as an end of file, where a write would still succeed
            if select.select([found], [], [], 0)[0] and not found.recv(1024):
                self._disconnect()
                found = None
        if found is None:
            if self.scheme == "udp":
                family, kind, proto, _, where = socket.getaddrinfo(
                    self.host, self.port, type=socket.SOCK_DGRAM)[0]
                found = socket.socket(family, kind, proto)
                found.connect(where)
            else:
                found = socket.create_connection((self.host, self.port), timeout=_TIMEOUT)
                if self.tls is not None:
                    found = self.tls.wrap_socket(found, server_hostname=self.host)
            self._socket = found
        return found

    def _disconnect(self) -> None:
        if self._socket is not None:
            self._socket.close()
            self._socket = None

    def _send(self, line: bytes) -> None:
        if self.scheme == "udp":
            self._connected().send(line[:_UDP_MAX])
        else:
            self._connected().sendall(line + b"\n")

    def _run(self) -> None:
        while not (self._stop.is_set() and self._queue.empty()):
            try:
                line = self._queue.get(timeout=0.5)
            except queue.Empty:
                continue
            wait = 1.0
            while True:
                try:
                    self._send(line)
                    self.failing_since = None
                    break
                except OSError as exc:
                    self._disconnect()
                    if self.failing_since is None:
                        self.failing_since = time.monotonic()
                        _complain("syslog", exc)
                    if self._stop.wait(wait):
                        return
                    wait = min(wait * 2, 30.0)

    def close(self) -> None:
        self._stop.set()
        self._thread.join(timeout=3)
        self._disconnect()
        super().close()


def attach(folder: str, keep_days: int, syslog_url: str) -> None:
    """Add the configured outputs to the root logger."""
    root = logging.getLogger()
    form = root.handlers[0].formatter if root.handlers else None
    if folder:
        files = DailyFile(folder, keep_days)
        files.setFormatter(form)
        root.addHandler(files)
    if syslog_url:
        # its header has the time, level and name: audit lines arrive as plain JSON
        root.addHandler(Syslog(syslog_url))


def failing(seconds: float) -> list[str]:
    """Outputs (`file`, `syslog`) that have taken nothing for this long."""
    now = time.monotonic()
    return [
        "file" if isinstance(handler, DailyFile) else "syslog"
        for handler in logging.getLogger().handlers
        if isinstance(handler, (DailyFile, Syslog))
        and handler.failing_since is not None and now - handler.failing_since >= seconds
    ]
