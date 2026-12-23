<p align="center">
  <img src="fretforge/web/static/logo.svg" width="120" alt="FretForge-Logo">
</p>

<h1 align="center">FretForge</h1>
<p align="center"><b>Song rein. Chart raus.</b><br>
Aus jeder Audio- oder Videodatei ein fertiger Clone-Hero-Song: Chart, Audio, Cover, Songtext und Infos in einer <code>.sng</code>.</p>

<p align="center">
  <a href="https://github.com/FinnH2008/fretforge/actions/workflows/tests.yml"><img src="https://github.com/FinnH2008/fretforge/actions/workflows/tests.yml/badge.svg" alt="Tests"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/Lizenz-MIT-ff2bd6" alt="MIT-Lizenz"></a>
  <img src="https://img.shields.io/badge/6--Bund-GHL-b6ff3b" alt="6-Bund GHL">
  <img src="https://img.shields.io/badge/5--Bund-inklusive-ffb02e" alt="5-Bund">
</p>

<p align="center">
  <img src="docs/img/editor.jpg" alt="FretForge: Vorschau der Notenbahn mit Schwierigkeiten, Spielstil und Songinfos" width="860">
</p>

> **English in short:** FretForge turns any audio or video file into a Clone Hero `.sng` (6-fret GHL and 5-fret charts on
> four difficulties, audio, cover, synced lyrics, metadata). It separates the guitar with Demucs, follows beat and bar,
> marks solos and keeps every difficulty within fixed playability rules. Runs locally as a Windows app, in Docker or
> from Python. The UI and docs are German; issues in English are welcome.

## Was FretForge kann

- **Alles reinziehen:** MP3, MP4, WAV, FLAC, OGG, M4A, MKV … Videos werden zu Audio, das Video kann optional als Hintergrund mit in die `.sng`.
- **Eine Datei, alles drin:** Chart für **6-Bund (Guitar Hero Live)** und **5-Bund**, je Easy bis Expert, dazu Audio, Gitarrenspur zum Ausblenden, Cover, synchroner Songtext (LRCLIB) und Metadaten (MusicBrainz).
- **Folgt Takt und Beat:** Tempokarte mit Taktart und „Eins“, auch bei Swing und leicht schwankendem Live-Tempo.
- **Auch ohne Gitarre spielbar:** Pro Abschnitt wählt FretForge zwischen Gitarre, Lead (Synth, Klavier) und Groove aus Schlagzeug und Bass. Pop, Elektro und Hip-Hop funktionieren damit ebenfalls.
- **Spielbar statt wild:** Feste Regeln je Schwierigkeit, ein Validator prüft jede Spur. Barré-Akkorde (schwarz und weiß zugleich) sind selten und nur auf Expert.
- **Soli, Star Power, Haltenoten** werden gesetzt.
- **Songverwaltung:** Ausgabeordner (z. B. dein Clone-Hero-Songordner) wählen, fertige Songs werden direkt dort abgelegt. Liste mit Cover, Suche und Löschen.
- **Stapel:** Viele Songs auf einmal reinziehen, 1 bis 4 gleichzeitig trennen lassen, am Ende alle als ZIP laden.
- **Eigener Look in Clone Hero:** FretForge-Logo als Songsymbol und Titel/Interpret in der Farbe des Albumcovers (beides abschaltbar).
- **Vorschau im Browser:** Notenbahn mit Musik, Songinfos und Cover vor dem Export ändern, falschen Song per MusicBrainz-Suche korrigieren.
- **Läuft lokal:** Deine Musik verlässt den Rechner nicht. Online gehen nur die Abfragen nach Infos, Cover und Songtext raus (abschaltbar).

<p align="center">
  <img src="docs/img/drop.jpg" alt="Startseite: Song auf die Bühne ziehen" width="420">
  <img src="docs/img/progress.jpg" alt="Fortschritt mit Prozent und Restzeit" width="420">
</p>

## Schnellstart

**Windows:** Unter [Releases](https://github.com/FinnH2008/fretforge/releases) die `FretForge-Setup.exe` laden und installieren, dann
FretForge starten, Song auf die Bühne ziehen, Chart ansehen, **„Auf die Bühne“** klicken und die `.sng` in den
Clone-Hero-Songordner legen. Mehr dazu unten unter [Starten](#starten).

> Die Charts sind automatisch erzeugt und keine handgemachten Meisterwerke. Sie sind ein guter, spielbarer Start,
> den man bei Bedarf in einem Chart-Editor (z. B. Moonscraper, `--chart` legt eine `notes.chart` dazu) nachschleifen kann.

## So funktioniert's

```
Datei ─► ffmpeg ─► Demucs (Gitarre, Bass, Drums, Gesang, Piano, Rest trennen)
                     │
                     ├─► Takt & Tempo (Beat-Tracking, Taktart, Eins) ──► Tempokarte
                     ├─► Noten je Spur (Anschlag ±1 ms, Tonhöhe, Akkord, Dauer)
                     └─► Songstruktur (Abschnitte)
                                 │
      Quellenwahl je 2 Takte: Gitarre ▸ Hybrid ▸ Lead (Synth/Piano) ▸ Groove (Drums & Bass)
                                 │
      Expert ─► Hard ─► Medium ─► Easy   (feste Spielbarkeitsregeln je Stufe)
                                 │
      Bünde nach Tonverlauf, Haltenoten, Star Power, Soli, Lyrics (LRCLIB), Cover & Infos (MusicBrainz)
                                 │
                              .sng
```

### Spielstile

| Modus | Was passiert |
| --- | --- |
| **Automatisch** | Pro Abschnitt wird geschaut, was gerade spielt: Gitarre, wenn sie hörbar ist, sonst das Lead-Instrument, sonst wird zu Schlagzeug & Bass gegroovt. Das Genre (MusicBrainz) verschiebt die Schwelle: Bei Pop/Elektro muss die Gitarre deutlicher sein, bei Rock/Metal reicht weniger. |
| **Gitarre** | Gitarre bevorzugen, wo immer sie zu hören ist. |
| **Groove** | Im Takt mitspielen: Bass-Drum, Snare und Basslinie bestimmen die Noten. Gut für Pop, Elektro, Hip-Hop. |
| **Gesang** | Die Gesangsmelodie wird gespielt (Gesangsgitarre). Ohne diese Wahl folgt der Chart immer dem Lied, nicht dem Gesang. |

**Hybrid:** Bei Wänden aus verzerrten Gitarren (Shoegaze, Grunge, Live-Aufnahmen) liefern die Anschläge der
Gitarrenspur oft kein sauberes Rhythmusmuster. Jede Quelle bekommt deshalb einen Rhythmus-Check: Liegen ihre
Anschläge nicht deutlich öfter auf Achteln als zufällig, nimmt FretForge den Rhythmus von Bass-Drum, Snare und
Bass und die Töne, Akkorde und Haltelängen weiter von der Gitarre. So bleibt der Chart im Takt und folgt trotzdem
dem Riff. Schwankt das Tempo (Live-Band ohne Klick), wird die Tempokarte geglättet statt in hunderte Marker zerlegt.

### Spielbarkeit

Die Regeln stehen zentral in [`fretforge/charting/rules.py`](fretforge/charting/rules.py):

| | Mindestabstand | max. Noten/s | feinstes Raster | Akkorde | Bünde (6-Bund) |
| --- | --- | --- | --- | --- | --- |
| Expert | 75 ms | 12 | 1/16, Triolen | bis 3 (≈45 %) | alle + Open |
| Hard | 150 ms | 7 | 1/8, Triolen | bis 2 (≈32 %) | alle + Open |
| Medium | 260 ms | 3,6 | 1/8 | bis 2 (≈20 %) | alle |
| Easy | 420 ms | 2,4 | 1/4 | keine | nur weiße Reihe |

Die Prozente sind Obergrenzen für den Akkordanteil; es bleiben die Akkorde auf den wichtigsten Zählzeiten.
Zusätzlich hat jede Stufe eine Zieldichte (Hard ≈ 68 %, Medium ≈ 50 %, Easy ≈ 32 % der Expert-Noten), damit
sich die Stufen spürbar unterscheiden, und Haltenoten erst ab einer Mindestlänge (Hard ¾, Medium 1, Easy 1½ Schläge).

Leichtere Stufen sind immer eine Auswahl aus Expert (die wichtigsten Noten zuerst: Eins > Viertel > Achtel >
Sechzehntel, starke Anschläge und Tonwechsel bevorzugt). Feine Rasterpositionen brauchen deutlich stärkere
Belege, damit aus Hall und Doppelanschlägen keine unmöglichen Sechzehntel werden. Zum Schluss prüft ein Validator
jede Spur und wirft verbleibende Regelverstöße raus.

**Soli:** Clone Hero zeigt bei markierten Soli einen Trefferzähler und gibt am Ende einen Bonus. FretForge
markiert ein Solo, wenn das Instrument, dem der Chart folgt (Gitarre, Synth oder Keys), mindestens vier Takte
ohne Gesang deutlich dichter, höher, abwechslungsreicher oder lauter spielt als sonst im Song. Vor dem ersten
Gesang gibt es nie ein Solo (Intro-Riff), insgesamt höchstens 30 % der Takte. Ohne Stem-Trennung werden keine
Soli gesetzt, weil dann unklar ist, wer gerade spielt. Lieber ein Solo zu wenig als ein falsches.

**Bundzuordnung (6-Bund):** Die Regeln folgen offiziellen Guitar-Hero-Live-Charts
([Guitar Hero Wiki: Chords](https://guitarhero.fandom.com/wiki/Chords)) und den Schwierigkeits-Richtlinien von
[Custom Songs Central](https://customsongscentral.com/diff-guitar):

- Gleicher Ton in einer Phrase gibt immer den gleichen Bund. Höherer Ton geht nach rechts oder oben.
- Phrasen mit wenigen Tönen bleiben in einer Reihe (tiefe Lage weiß, hohe schwarz). Nur weite Melodien (Soli,
  Leads) laufen über die Leiter W1 → B1 → W2 → B2 → W3 → B3.
- Wiederholt sich ein Riff, bekommt er dieselben Bünde wie beim ersten Mal. Verglichen wird ein 16tel-Raster der
  Töne, damit leichte Abweichungen in der Erkennung nicht zu neuen Bünden führen.
- Erkannte Tonhöhen werden vorher geglättet: Oktavfehler, einzelne Ausreißer und Halbton-Wackeln. Wenn der
  Rhythmus vom Schlagzeug kommt, gilt pro Schlag der häufigste Ton.
- Akkorde sind meist zwei benachbarte Bünde in einer Reihe. Barrés (schwarz und weiß in einer Spalte, schwer zu
  greifen) gibt es nur auf Profi, und nur auf den ~15 % am stärksten betonten Akkorden, höchstens einer pro
  Schlag. Auf leichteren Stufen werden daraus zwei weiße Nachbarn.
- Tiefe, schnell wiederholte Grundtöne werden Open-Notes.

## Starten

### Windows-App

Unter [Releases](https://github.com/FinnH2008/fretforge/releases) liegen `FretForge-Setup.exe` (Installer, ohne Adminrechte) und `FretForge-portable.zip`
(entpacken, `FretForge.exe` starten). ffmpeg und das Demucs-Modell sind dabei, sonst muss nichts installiert werden.

* **Doppelklick:** FretForge öffnet sich in einem eigenen Programmfenster (Edge WebView2, bei Windows 10/11 dabei). Fenster schließen beendet die App. Fehlt WebView2, öffnet sich stattdessen der Browser.
* **`FretForge-Konsole.exe`** startet dasselbe mit Konsolenfenster, Banner und Meldungen. Gut für die Fehlersuche. Die Fenster-App schreibt ihr Protokoll nach `%LOCALAPPDATA%\FretForge\fretforge.log`.
* **Songs auf `FretForge.exe` ziehen:** Die `.sng` landet direkt neben dem Song, ohne Browser.
* **Updates:** Die App prüft beim Start, ob eine neuere Version im Release liegt, und installiert sie auf Wunsch (Info → Update).
  Ohne Internet: neue `FretForge-Setup.exe` unter Info → Update → „Setup-Datei wählen“ einspielen oder einfach auf `FretForge.exe` ziehen.
  Auch ein direkter Doppelklick auf die neue Setup.exe aktualisiert über die alte Installation, Deinstallieren ist nie nötig.
  Die portable Version aktualisierst du, indem du den Ordner `_internal` löschst und die neue ZIP darüber entpackst.
* Bei Problemen: „Fehlerbericht anzeigen“ oder Info → Protokoll, kopieren und ins Issue einfügen.
* Die Stem-Trennung läuft auf der CPU: je nach Rechner etwa 1–3 Minuten pro Song.
* Windows SmartScreen warnt beim ersten Start, weil die EXE nicht signiert ist: „Weitere Informationen“ →
  „Trotzdem ausführen“.

Gebaut wird die App von [`.github/workflows/windows-app.yml`](.github/workflows/windows-app.yml) (Actions →
„Windows-App“ → „Run workflow“, oder ein Tag `v*` pushen). Lokal: `pip install ".[separation,app]"`,
dann `pyinstaller packaging/fretforge.spec` (ffmpeg nach `build/ffmpeg/`, Modell nach `build/models/` legen).

### Docker

```bash
docker compose up -d --build
```

Danach läuft FretForge unter <http://localhost:8000>. Beim Bauen wird das Demucs-Modell mit heruntergeladen,
danach funktioniert die Analyse offline. Nur die Suche nach Songinfos, Cover und Songtext braucht Internet.

Mit NVIDIA-Grafikkarte geht die Stem-Trennung deutlich schneller (Sekunden statt ein bis zwei Minuten pro Song):

```bash
docker build -t fretforge --build-arg TORCH_INDEX=https://download.pytorch.org/whl/cu124 .
```

und in `docker-compose.yml` den `deploy`-Block einkommentieren.

### Lokal (Python ≥ 3.11, ffmpeg)

```bash
python -m venv .venv && . .venv/bin/activate
pip install torch torchaudio            # passend zur Hardware, siehe pytorch.org
pip install -e ".[separation,dev]"
fretforge serve                         # Weboberfläche auf http://localhost:8000
```

Ohne Demucs läuft FretForge im **Schnellmodus**: Analysiert wird dann der Gesamtmix. Das geht, ist für
Gitarrencharts aber klar ungenauer.

### Kommandozeile

```bash
fretforge "Interpret - Titel.mp3"              # -> "Interpret - Titel.sng"
fretforge *.flac -o ~/CloneHero/Songs --mode groove
fretforge video.mp4 --only ghl --chart          # nur 6-Bund, notes.chart zusätzlich ablegen
```

## Entwicklung

```bash
pytest
```

Die Tests erzeugen synthetische Songs mit exakt bekanntem Tempo, Takt und Noten. Sie prüfen Timing (unter 10 ms),
Tempokarte, Bundzuordnung, Spielbarkeit aller Stufen, den Groove-Modus bei Songs ohne Gitarre, das Erkennen von
Swing/Triolen und das `.sng`-Format.

Aufbau:

```
fretforge/
  audio/      io (ffmpeg), separation (Demucs/HPSS), beats (Takt), features (Noten)
  charting/   grid (Tempokarte), events (Quellenwahl, Raster, Auswahl), rules, lanes, finish, generate
  formats/    chart (.chart), sng (.sng)
  meta/       identify (MusicBrainz, Cover Art Archive), lyrics (LRCLIB), sections
  web/        server (FastAPI) + static (Oberfläche)
  pipeline.py Analyse -> Chart -> Paket
```

## Externe Dienste

- [MusicBrainz](https://musicbrainz.org) und das [Cover Art Archive](https://coverartarchive.org): Titel, Interpret, Album, Jahr, Genre, Cover
- [LRCLIB](https://lrclib.net): synchronisierte Songtexte

Alle drei sind frei und kommen ohne API-Schlüssel aus. Über `FRETFORGE_CONTACT` lässt sich eine Kontaktangabe für
den User-Agent setzen, so wie MusicBrainz es sich wünscht. Mit `FRETFORGE_OFFLINE=1` bleiben alle Online-Abfragen aus.

## Formate

- `.sng`: [SngFileFormat](https://github.com/mdsitton/SngFileFormat) (Version 1)
- `.chart`: Moonscraper/Clone-Hero-Textformat, Auflösung 192, GHL-Bünde W1–W3 = 0–2, B1/B2 = 3/4, B3 = 8, Open = 7

## Rechtliches und Datenschutz

- FretForge ist ein Werkzeug. **Nimm nur Musik, die du rechtmäßig besitzt.** Eine erzeugte `.sng` enthält das Lied, Songtext und
  Cover und ist damit urheberrechtlich geschützt. Bitte nicht öffentlich verbreiten, wenn du die Rechte nicht hast.
  Dieses Repository enthält keine Musik.
- Unabhängiges Projekt, **nicht verbunden mit** Clone Hero, Guitar Hero, Activision, FreeStyleGames, MusicBrainz, LRCLIB
  oder den Anbietern der genutzten Bibliotheken. Alle Marken gehören ihren Inhabern.
- Die Songs werden lokal verarbeitet. Online abgefragt werden nur Titel und Interpret (MusicBrainz, LRCLIB, Cover Art
  Archive) und die Update-Prüfung (GitHub). Fehlerberichte entstehen lokal und entfernen Benutzername und Pfade, du gibst
  sie selbst weiter.
- Lizenzen der enthaltenen Komponenten: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Mitmachen

Rückmeldungen zu Charts („Song X, bei 1:20, Expert, zu schwer / falscher Takt“) sind das Wertvollste. Siehe
[CONTRIBUTING.md](CONTRIBUTING.md) und [SECURITY.md](SECURITY.md). Änderungen stehen im [Changelog](fretforge/CHANGELOG.md).

## Lizenz

[MIT](LICENSE) © 2026 FinnH2008
