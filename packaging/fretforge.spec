# PyInstaller-Spezifikation für die Desktop-App.
#   pyinstaller packaging/fretforge.spec --noconfirm
# Erwartet optional (vom Build-Skript vorbereitet):
#   build/ffmpeg/   ffmpeg(.exe) und ffprobe(.exe)
#   build/models/   TORCH_HOME mit dem vorab geladenen Demucs-Modell
# Ergebnis: dist/FretForge/ (FretForge.exe + _internal/)

import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules

ROOT = Path(SPECPATH).parent
BUILD = ROOT / "build"

datas, binaries, hidden = [], [], []
for pkg in ("librosa", "demucs", "lazy_loader", "soundfile", "julius", "openunmix", "dora", "webview", "pythonnet", "clr_loader"):
    try:
        d, b, h = collect_all(pkg)
    except Exception:
        continue
    datas += d
    binaries += b
    hidden += h
hidden += collect_submodules("uvicorn") + collect_submodules("sklearn.utils") + [
    "sklearn.cluster", "sklearn.decomposition", "sklearn.neighbors", "fastapi", "multipart", "python_multipart",
    "fretforge._build", "webview.platforms.edgechromium", "clr", "httpx", "anyio._backends._asyncio", "websockets", "httptools", "fretforge.web.server",
]
datas += [(str(ROOT / "fretforge" / "web" / "static"), "fretforge/web/static"),
          (str(ROOT / "fretforge" / "CHANGELOG.md"), "fretforge"),
          (str(ROOT / "fretforge" / "assets"), "fretforge/assets")]
if (BUILD / "models").is_dir():
    datas += [(str(BUILD / "models"), "models")]
if (BUILD / "ffmpeg").is_dir():
    for f in (BUILD / "ffmpeg").iterdir():
        binaries += [(str(f), "ffmpeg")]

a = Analysis(
    [str(ROOT / "packaging" / "launch.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hidden,
    excludes=["tkinter", "matplotlib", "IPython", "pytest", "torch.utils.tensorboard", "tensorboard"],
    noarchive=False,
)
pyz = PYZ(a.pure)
ICON = str(ROOT / "packaging" / "fretforge.ico")
# Zwei Starter, ein gemeinsamer Programmordner:
#   FretForge.exe          Programmfenster ohne Konsole (normaler Start)
#   FretForge-Konsole.exe  mit Konsole, zeigt Banner und Meldungen (zur Fehlersuche)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="FretForge", icon=ICON, console=False, upx=False)
exe_console = EXE(pyz, a.scripts, [], exclude_binaries=True, name="FretForge-Konsole", icon=ICON, console=True, upx=False)
coll = COLLECT(exe, exe_console, a.binaries, a.datas, strip=False, upx=False, name="FretForge")
