"""Programmfenster-Start: Ausgabe ohne Konsole, Rückfall auf den Browser."""

import sys

from fretforge import desktop


def test_no_console_output_goes_to_logfile(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    desktop._redirect_without_console()
    print("Hallo ♪")  # darf ohne Konsole nicht abstürzen
    sys.stdout.flush()
    assert "Hallo" in (tmp_path / "FretForge" / "fretforge.log").read_text(encoding="utf-8")


def test_browser_fallback(monkeypatch):
    monkeypatch.setenv("FRETFORGE_BROWSER", "1")
    assert desktop._open_window("http://127.0.0.1:1/") is False
    monkeypatch.delenv("FRETFORGE_BROWSER")
    monkeypatch.setitem(sys.modules, "webview", None)  # nicht installiert
    assert desktop._open_window("http://127.0.0.1:1/") is False
