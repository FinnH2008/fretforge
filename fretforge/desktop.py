"""Startpunkt der Windows-App (FretForge.exe).

* Doppelklick: startet den Server lokal und öffnet FretForge im Browser. Fenster schließen = beenden.
* Songs auf die EXE ziehen: baut direkt die .sng-Dateien neben den Songs, ohne Browser.

Im gepackten Zustand liegen ffmpeg und das Demucs-Modell im Programmordner; hier werden die Pfade gesetzt,
bevor irgendetwas davon geladen wird.
"""

from __future__ import annotations

import os
import socket
import sys
import tempfile
import threading
import time
import webbrowser
from pathlib import Path

PREFERRED_PORT = 8765


def _bundle_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent.parent


def _data_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local/share")
    d = Path(base) / "FretForge"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _prepare_env() -> None:
    for stream in (sys.stdout, sys.stderr):  # Windows-Konsolen ohne UTF-8 sollen an ♪ und ✔ nicht scheitern
        try:
            stream.reconfigure(errors="replace")
        except Exception:
            pass
    bundle = _bundle_dir()
    for sub in ("ffmpeg", "ffmpeg/bin"):
        p = bundle / sub
        if p.is_dir():
            os.environ["PATH"] = str(p) + os.pathsep + os.environ.get("PATH", "")
    models = bundle / "models"
    if models.is_dir():
        os.environ.setdefault("TORCH_HOME", str(models))
    data = _data_dir()
    os.environ.setdefault("FRETFORGE_WORKDIR", str(data))
    # numba möchte kompilierte Funktionen cachen; im Programmordner geht das nicht
    os.environ.setdefault("NUMBA_CACHE_DIR", str(Path(tempfile.gettempdir()) / "fretforge-numba"))


def _is_ours(port: int) -> bool:
    import httpx

    try:
        r = httpx.get(f"http://127.0.0.1:{port}/api/health", timeout=1.0)
        return r.status_code == 200 and "modes" in r.json()
    except Exception:
        return False


def _free_port() -> int:
    for port in (PREFERRED_PORT, 0):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return s.getsockname()[1]
            except OSError:
                continue
    raise RuntimeError("Kein freier Port gefunden")


def _banner(url: str) -> None:
    from . import buildinfo

    if os.name == "nt":
        os.system(f"title FretForge Build {buildinfo.BUILD or 'dev'}")
    print(buildinfo.banner(url))


def run_app() -> None:
    _prepare_env()
    if _is_ours(PREFERRED_PORT):  # läuft schon: nur den Browser öffnen
        webbrowser.open(f"http://127.0.0.1:{PREFERRED_PORT}/")
        return
    import logging

    import uvicorn

    from .web.server import app

    port = _free_port()
    url = f"http://127.0.0.1:{port}/"
    _banner(url)
    logging.basicConfig(level=logging.WARNING, format="  %(message)s")

    def open_when_ready():
        for _ in range(200):
            if _is_ours(port):
                webbrowser.open(url)
                return
            time.sleep(0.1)

    threading.Thread(target=open_when_ready, daemon=True).start()
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


def run_files(files: list[str]) -> int:
    _prepare_env()
    from .cli import main as cli_main

    code = 0
    for f in files:
        out = str(Path(f).resolve().parent)
        try:
            code |= cli_main([f, "-o", out]) or 0
        except SystemExit as e:
            code |= int(e.code or 0)
        except Exception as e:  # weiter mit dem nächsten Song
            print(f"  Fehler bei {f}: {e}")
            code = 1
    if getattr(sys, "frozen", False) and os.name == "nt" and sys.stdin and sys.stdin.isatty():
        try:
            input("\n  Fertig. Enter drücken zum Schließen …")
        except EOFError:
            pass
    return code


def main() -> None:
    try:
        _main()
    except SystemExit:
        raise
    except BaseException:  # Absturz: Bericht zeigen und das Fenster offen lassen, sonst sieht man ihn nie
        import traceback

        from . import diagnostics

        print("\n  FretForge ist abgestürzt. Diesen Bericht bitte weitergeben:\n")
        print(diagnostics.build_report("Absturz beim Start", traceback.format_exc()))
        if getattr(sys, "frozen", False) and sys.stdin and sys.stdin.isatty():
            try:
                input("\n  Enter drücken zum Schließen …")
            except EOFError:
                pass
        sys.exit(1)


def _main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("-psn_")]
    if args and args[0] in ("serve", "--cli"):
        from .cli import main as cli_main

        _prepare_env()
        sys.exit(cli_main(args[1:] if args[0] == "--cli" else args) or 0)
    files = [a for a in args if Path(a).is_file()]
    setups = [f for f in files if Path(f).suffix.lower() == ".exe" and "setup" in Path(f).name.lower()]
    if setups:  # FretForge-Setup.exe auf die App gezogen: Update einspielen statt Song bauen
        _prepare_env()
        from . import update

        try:
            print("  Update:", update.install_file(Path(setups[0])))
        except (ValueError, RuntimeError) as e:
            print(f"  {e}")
            sys.exit(1)
        time.sleep(5)
        return
    if files:
        sys.exit(run_files(files))
    run_app()


if __name__ == "__main__":
    import multiprocessing

    multiprocessing.freeze_support()
    main()
