"""Versions- und Build-Angaben. `fretforge/_build.py` wird nur vom Windows-Build erzeugt (CI-Laufnummer, Commit)."""

from __future__ import annotations

import platform
import sys

from . import __version__

try:  # nur in gebauten Apps vorhanden
    from ._build import BUILD, BUILT, COMMIT  # type: ignore[import-not-found]
except ImportError:
    BUILD, COMMIT, BUILT = 0, "dev", ""

FROZEN = bool(getattr(sys, "frozen", False))

_LOGO = r"""
   _____ ____  _____ _____ _____ ___  ____   ____ _____
  |  ___|  _ \| ____|_   _|  ___/ _ \|  _ \ / ___| ____|
  | |_  | |_) |  _|   | | | |_ | | | | |_) | |  _|  _|
  |  _| |  _ <| |___  | | |  _|| |_| |  _ <| |_| | |___
  |_|   |_| \_\_____| |_| |_|   \___/|_| \_\\____|_____|
"""

_NECK = r"""
  ====o====o====o====o====o====o====o====o====o====o====o====
  --W1-------------W2-------------W3-------------------------
  --B1-----------------B2-----------------B3-----------------
  ====o====o====o====o====o====o====o====o====o====o====o====
"""


def label() -> str:
    """Kurze Versionsangabe, z. B. 'v0.1.0 · Build 42 (a1b2c3d)'."""
    if BUILD:
        return f"v{__version__} · Build {BUILD} ({COMMIT})"
    return f"v{__version__} · Entwicklungsstand"


def info() -> dict:
    return {"version": __version__, "build": BUILD, "commit": COMMIT, "built": BUILT, "frozen": FROZEN,
            "label": label(), "python": platform.python_version(), "platform": platform.platform()}


def banner(url: str | None = None) -> str:
    """ASCII-Bild für die Konsole: Schriftzug, Griffbrett, Versionsangabe."""
    lines = [_LOGO.rstrip("\n"), "", _NECK.strip("\n"), ""]
    lines.append(f"  Song rein. Chart raus.     {label()}")
    if BUILT:
        lines.append(f"  Gebaut am {BUILT}")
    if url:
        lines += ["", f"  Läuft auf {url}", "  Dieses Fenster offen lassen. Zum Beenden einfach schließen.",
                  "  Fehler stehen hier unten und in der App unter 'Info' > 'Protokoll'."]
    return "\n".join(lines) + "\n"
