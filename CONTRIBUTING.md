# Mitmachen

Schön, dass du helfen willst. Der schnellste Weg, FretForge besser zu machen, sind **konkrete Rückmeldungen zu
Charts**: Welcher Song, welche Stelle, was fühlt sich falsch an (zu schwer, falscher Takt, komisches Bundmuster)?
Bitte gib dabei die Build-Nummer an (oben rechts in der App) und hänge den Fehlerbericht an, wenn es einen gibt.

## Entwicklung

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"          # mit Stem-Trennung zusätzlich: pip install torch torchaudio && pip install -e ".[separation,dev]"
pytest
```

- ffmpeg und ffprobe müssen im `PATH` liegen.
- Tests nutzen ausschließlich **synthetische Songs** (`tests/synth.py`). Bitte lade keine urheberrechtlich geschützte
  Musik, Songtexte oder Cover ins Repository, auch nicht als kurzen Ausschnitt.
- Spielbarkeitsregeln stehen in `fretforge/charting/rules.py`, die Bundzuordnung in `fretforge/charting/lanes.py`.
  Wer daran dreht, ergänzt bitte einen Test und nennt in der Beschreibung die Quelle oder Messung.
- Texte in der Oberfläche sind Deutsch. Code-Kommentare ebenfalls.

## Pull Requests

Klein halten, ein Thema pro PR, `pytest` muss grün sein. Wenn sich für Spieler etwas ändert, bitte einen Satz
in `fretforge/CHANGELOG.md` ganz oben ergänzen.
