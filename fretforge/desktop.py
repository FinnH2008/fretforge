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


def _redirect_without_console() -> None:
    """Die Fenster-App hat keine Konsole: Ausgaben landen in einer Logdatei statt zu einem Absturz zu führen."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    log = _data_dir() / "fretforge.log"
    try:
        if log.exists() and log.stat().st_size > 1_000_000:
            log.unlink()
        fh = open(log, "a", encoding="utf-8", errors="replace", buffering=1)
    except OSError:
        fh = open(os.devnull, "w")
    sys.stdout = sys.stdout or fh
    sys.stderr = sys.stderr or fh


def _attach_console() -> None:
    """Songs auf die Fenster-App ziehen: Für den Fortschritt ein Konsolenfenster öffnen."""
    if os.name != "nt" or not getattr(sys, "frozen", False):
        return
    try:
        import ctypes

        if ctypes.windll.kernel32.GetConsoleWindow() == 0 and ctypes.windll.kernel32.AllocConsole():
            sys.stdout = open("CONOUT$", "w", encoding="utf-8", errors="replace", buffering=1)
            sys.stderr = sys.stdout
            sys.stdin = open("CONIN$", "r", encoding="utf-8", errors="replace")
    except Exception:
        pass


def _message_box(title: str, text: str) -> None:
    if os.name == "nt":
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(0, text, title, 0x10)
            return
        except Exception:
            pass
    print(f"{title}\n{text}")


def _prepare_env() -> None:
    _redirect_without_console()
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


class _DesktopApi:
    """Wird dem Seitenskript als window.pywebview.api angeboten: Dinge, die nur ein echtes Fenster kann."""

    def pick_folder(self, start: str = "") -> str:
        import webview

        kind = getattr(getattr(webview, "FileDialog", None), "FOLDER", None) or getattr(webview, "FOLDER_DIALOG")
        res = webview.windows[0].create_file_dialog(kind, directory=start or "")
        return str(res[0]) if res else ""


def _open_window(url: str, test: bool = False) -> bool:
    """Öffnet die Oberfläche in einem eigenen Programmfenster (Edge WebView2). False, wenn das nicht geht."""
    if os.environ.get("FRETFORGE_BROWSER") == "1":
        return False
    try:
        import webview
    except Exception:
        return False
    result = {"ok": False}
    try:
        webview.settings["ALLOW_DOWNLOADS"] = True  # .sng und ZIP: Speichern-Dialog statt Browser-Download
        win = webview.create_window("FretForge", url, width=1360, height=880, min_size=(980, 660),
                                    background_color="#07040f", hidden=test, text_select=True, js_api=_DesktopApi())

        def selftest():
            win.events.loaded.wait(30)
            title = win.evaluate_js("document.title") or ""
            print("Fenstertest:", title)
            result["ok"] = "FretForge" in title
            win.destroy()

        webview.start(selftest if test else None, gui="edgechromium" if os.name == "nt" else None,
                      private_mode=False, storage_path=str(_data_dir() / "webview"))
    except Exception as exc:  # z. B. WebView2 fehlt: dann eben im Browser
        print(f"  Programmfenster nicht möglich ({exc.__class__.__name__}: {exc}), öffne den Browser.")
        return False
    return result["ok"] if test else True


def run_app(test_window: bool = False) -> None:
    _prepare_env()
    if _is_ours(PREFERRED_PORT):  # läuft schon: nur ein weiteres Fenster darauf öffnen
        url = f"http://127.0.0.1:{PREFERRED_PORT}/"
        if not _open_window(url):
            webbrowser.open(url)
        return
    import logging

    import uvicorn

    from .web.server import app

    port = _free_port()
    url = f"http://127.0.0.1:{port}/"
    _banner(url)
    logging.basicConfig(level=logging.WARNING, format="  %(message)s")

    class Server(uvicorn.Server):
        def install_signal_handlers(self):  # läuft nicht im Hauptthread
            pass

    server = Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(300):
        if _is_ours(port):
            break
        time.sleep(0.1)
    if test_window:
        ok = _open_window(url, test=True)
        server.should_exit = True
        sys.exit(0 if ok else 1)
    if not _open_window(url):
        webbrowser.open(url)
        thread.join()  # Browser-Betrieb: Konsole offen lassen, Schließen beendet die App
        return
    server.should_exit = True  # Fenster zu = App beendet


def run_files(files: list[str]) -> int:
    _prepare_env()
    _attach_console()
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

        report = diagnostics.build_report("Absturz beim Start", traceback.format_exc())
        print("\n  FretForge ist abgestürzt. Diesen Bericht bitte weitergeben:\n")
        print(report)
        if getattr(sys, "frozen", False) and not (sys.stdin and sys.stdin.isatty()):
            _message_box("FretForge ist abgestürzt", f"{report[-1500:]}\n\nDer vollständige Bericht steht in\n{_data_dir() / 'fretforge.log'}")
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
        _attach_console()
        sys.exit(cli_main(args[1:] if args[0] == "--cli" else args) or 0)
    if args and args[0] == "--window-test":
        run_app(test_window=True)
        return
    if "--browser" in args:  # Notausgang: im Browser statt im Programmfenster
        os.environ["FRETFORGE_BROWSER"] = "1"
        args = [a for a in args if a != "--browser"]
    files = [a for a in args if Path(a).is_file()]
    setups = [f for f in files if Path(f).suffix.lower() == ".exe" and "setup" in Path(f).name.lower()]
    if setups:  # FretForge-Setup.exe auf die App gezogen: Update einspielen statt Song bauen
        _prepare_env()
        from . import update

        try:
            print("  Update:", update.install_file(Path(setups[0])))
        except (ValueError, RuntimeError) as e:
            print(f"  {e}")
            _message_box("Update nicht möglich", str(e))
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
