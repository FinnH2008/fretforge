"""Fehlerberichte: Protokoll der letzten Meldungen und ein kopierbarer Bericht ohne persönliche Pfade."""

from __future__ import annotations

import collections
import logging
import os
import platform
import re
import threading
from datetime import datetime
from pathlib import Path

from . import buildinfo

_LINES: collections.deque[str] = collections.deque(maxlen=300)
_LOCK = threading.Lock()
_INSTALLED = False


class _Ring(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        try:
            text = f"{datetime.fromtimestamp(record.created):%H:%M:%S} {record.levelname:<7} {record.getMessage()}"
            if record.exc_info:
                text += "\n" + (logging.Formatter().formatException(record.exc_info))
            with _LOCK:
                _LINES.append(text)
        except Exception:
            pass


def install() -> None:
    """Hängt das Protokoll an das Logging; mehrfaches Aufrufen schadet nicht."""
    global _INSTALLED
    if _INSTALLED:
        return
    _INSTALLED = True
    h = _Ring(level=logging.INFO)
    for name in ("fretforge", "uvicorn.error"):
        lg = logging.getLogger(name)
        lg.addHandler(h)
        if lg.level == logging.NOTSET or lg.level > logging.INFO:
            lg.setLevel(logging.INFO)


def clean(text: str) -> str:
    """Entfernt Benutzername und Pfade aus dem Text, damit man den Bericht gefahrlos weitergeben kann."""
    out = text
    home = str(Path.home())
    for needle in {home, home.replace("\\", "/"), os.environ.get("USERNAME", ""), os.environ.get("USER", "")}:
        if needle and len(needle) > 2:
            out = out.replace(needle, "~" if needle == home or "/" in needle or "\\" in needle else "<user>")
    return re.sub(r"(?i)[a-z]:\\users\\[^\\\s]+", r"C:\\Users\\<user>", out)


def recent_log(n: int = 80) -> str:
    with _LOCK:
        return "\n".join(list(_LINES)[-n:])


def build_report(message: str = "", trace: str = "", context: dict | None = None) -> str:
    """Text zum Kopieren: Version, System, Fehler, Ablauf davor."""
    info = buildinfo.info()
    parts = [
        "FretForge-Fehlerbericht",
        f"Version:  {info['label']}",
        f"System:   {info['platform']} · Python {info['python']} · {'App' if info['frozen'] else 'Quellcode'}",
        f"Zeit:     {datetime.now():%Y-%m-%d %H:%M:%S}",
    ]
    for k, v in (context or {}).items():
        parts.append(f"{k + ':':<9} {v}")
    if message:
        parts += ["", "Meldung:", message]
    if trace:
        parts += ["", "Details:", trace.strip()]
    log = recent_log()
    if log:
        parts += ["", "Letzte Protokollzeilen:", log]
    return clean("\n".join(parts))


def system_summary() -> str:
    return f"{platform.system()} {platform.release()}"
