"""Log format, and sanitising outside text for log lines."""

from __future__ import annotations

import logging
import time

_MAX = 200

#: C0 controls + DEL; newlines forge entries.
_STRIP = {chr(c) for c in range(0x20)} | {chr(0x7F)}


def safe(value: object, limit: int = _MAX) -> str:
    """Control chars → space, capped at `limit`."""
    # explicit newline `.replace` recognised by static analysis as sanitiser
    text = str(value).replace("\r", " ").replace("\n", " ")
    cleaned = "".join(" " if ch in _STRIP else ch for ch in text)
    return cleaned[:limit] + ("…" if len(cleaned) > limit else "")


def configure() -> None:
    """One UTC-stamped format for every line, uvicorn's included."""
    logging.basicConfig(level=logging.INFO)
    form = logging.Formatter("%(asctime)sZ %(levelname)s %(name)s: %(message)s",
                             "%Y-%m-%dT%H:%M:%S")
    form.converter = time.gmtime
    for handler in logging.getLogger().handlers:
        handler.setFormatter(form)
    for name in ("uvicorn", "uvicorn.error"):
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.propagate = True
    # its lines carry the query string, and with it `?t=` tokens; `kchat.access` replaces them
    logging.getLogger("uvicorn.access").disabled = True
    # logs every URL called, keys and search words in the query included
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)
