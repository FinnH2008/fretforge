# Drittanbieter-Software und -Dienste

FretForge selbst steht unter der [MIT-Lizenz](LICENSE). Die Windows-App und das Docker-Image enthalten oder laden
die folgenden Komponenten, die jeweils ihre eigene Lizenz haben. Maßgeblich sind immer die Lizenztexte der
jeweiligen Projekte. Diese Liste ist eine Orientierung, keine Rechtsberatung.

| Komponente | Verwendung | Lizenz |
| --- | --- | --- |
| [Demucs](https://github.com/adefossez/demucs) (`htdemucs_6s`, Modellgewichte) | Trennung in Gitarre, Bass, Schlagzeug, Gesang, Klavier, Rest | MIT |
| [PyTorch](https://pytorch.org) / torchaudio | Ausführung des Modells | BSD-3-Clause |
| [librosa](https://librosa.org) | Beat-Tracking, Onsets, Tonhöhen | ISC |
| NumPy, SciPy, scikit-learn, numba | Signalverarbeitung | BSD-3-Clause |
| [soundfile](https://github.com/bastibe/python-soundfile) / libsndfile | Audiodateien lesen und schreiben | BSD-3-Clause / LGPL-2.1 |
| [FastAPI](https://fastapi.tiangolo.com), Starlette, pydantic | Weboberfläche und API | MIT |
| [uvicorn](https://www.uvicorn.org), [httpx](https://www.python-httpx.org) | Server und HTTP-Client | BSD-3-Clause |
| [FFmpeg](https://ffmpeg.org) (LGPL-Build von [BtbN](https://github.com/BtbN/FFmpeg-Builds)) | Audio und Video lesen, Opus schreiben. Wird in der Windows-App als eigenständige `ffmpeg.exe`/`ffprobe.exe` mitgeliefert, nicht eingebunden | LGPL-2.1-or-later |
| [PyInstaller](https://pyinstaller.org) | Bau der Windows-App | GPL-2.0 mit Ausnahme für Bootloader; die erzeugte App darf beliebig lizenziert werden |
| [Inno Setup](https://jrsoftware.org/isinfo.php) | Windows-Installer | Inno-Setup-Lizenz (frei, auch kommerziell) |

## Online-Dienste (nur bei Bedarf, ohne Schlüssel)

| Dienst | Was FretForge abfragt | Hinweise |
| --- | --- | --- |
| [MusicBrainz](https://musicbrainz.org) | Titel, Interpret, Album, Jahr, Genre | Die Stammdaten sind CC0. Anfragen mit höchstens einer pro Sekunde und eigenem User-Agent. |
| [Cover Art Archive](https://coverartarchive.org) | Coverbild | Jedes Cover gehört seinem Rechteinhaber. |
| [LRCLIB](https://lrclib.net) | Songtext, synchronisiert | Songtexte sind urheberrechtlich geschützt. |
| GitHub Releases | Update-Prüfung der Windows-App | Nur eine Abfrage des öffentlichen Releases. |

## Marken

„Clone Hero“, „Guitar Hero“, „Guitar Hero Live“ und weitere genannte Namen sind Marken ihrer jeweiligen
Inhaber. FretForge ist ein unabhängiges Projekt und steht in keiner Verbindung zu ihnen.
