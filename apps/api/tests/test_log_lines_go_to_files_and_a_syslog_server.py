"""Log lines also go to dated files and a syslog server, and an unreachable one is noticed."""

from __future__ import annotations

import logging
import socket
import time

import pytest

from app.core import log_output


def _record(text: str, name: str = "kchat.access", at: float | None = None):
    record = logging.LogRecord(name, logging.INFO, "", 0, text, (), None)
    if at is not None:
        record.created = at
    return record


def _until(condition) -> None:
    for _ in range(100):
        if condition():
            return
        time.sleep(0.05)
    raise AssertionError("timed out")


def test_a_file_a_day_and_old_ones_go(tmp_path):
    (tmp_path / "kloudchat-2026-01-01.log").write_text("old")
    (tmp_path / "notes.txt").write_text("mine")
    handler = log_output.DailyFile(str(tmp_path), keep_days=30)
    day = 86_400
    start = 1_798_761_600  # 2027-01-01
    handler.emit(_record("one", at=start))
    handler.emit(_record("둘", at=start + 1))
    handler.emit(_record("next", at=start + day))
    handler.close()
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "kloudchat-2027-01-01.log", "kloudchat-2027-01-02.log", "notes.txt"]
    assert (tmp_path / "kloudchat-2027-01-01.log").read_text() == "one\n둘\n"
    assert (tmp_path / "kloudchat-2027-01-01.log").stat().st_mode & 0o777 == 0o600


def test_a_folder_that_cannot_be_written_fails_quietly_and_is_noticed(tmp_path, monkeypatch):
    (tmp_path / "file").write_text("")
    handler = log_output.DailyFile(str(tmp_path / "file" / "x"), keep_days=30)
    handler.emit(_record("lost"))
    monkeypatch.setattr(logging.getLogger(), "handlers", [handler])
    assert log_output.failing(0) == ["file"] and log_output.failing(60) == []


def test_udp_lines_are_rfc_5424():
    server = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    server.bind(("127.0.0.1", 0))
    server.settimeout(5)
    handler = log_output.Syslog(f"udp://127.0.0.1:{server.getsockname()[1]}")
    handler.emit(_record("a\nb", name="kchat.audit"))
    line = server.recv(4096).decode()
    handler.close()
    server.close()
    assert line.startswith("<86>1 ") and line.endswith(" kchat.audit - a\\nb")


def test_tcp_waits_for_the_server_and_loses_nothing_when_it_returns():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    handler = log_output.Syslog(f"tcp://127.0.0.1:{port}")
    handler.emit(_record("first"))
    _until(lambda: handler.failing_since is not None)
    server = socket.create_server(("127.0.0.1", port))
    server.settimeout(5)
    link, _ = server.accept()
    link.settimeout(5)
    assert link.recv(4096).endswith(b"first\n")
    _until(lambda: handler.failing_since is None)
    # the server restarts: the next line goes over a new connection
    link.close()
    time.sleep(0.1)
    handler.emit(_record("second"))
    link, _ = server.accept()
    link.settimeout(5)
    assert link.recv(4096).endswith(b"second\n")
    link.close()
    handler.close()
    server.close()


@pytest.mark.parametrize("url", ["http://logs:514", "logs:514", "tcp://"])
def test_an_unusable_address_is_refused_at_start(url):
    with pytest.raises(ValueError, match="LOG_SYSLOG_URL"):
        log_output.Syslog(url)
