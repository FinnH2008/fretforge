# Änderungen

## Wiederholte Riffs werden gleich gegriffen
- Kommt ein Riff im Lied wieder, bekommt er jetzt nicht nur dieselben Bünde, sondern auch dieselbe Griffform (Akkord oder Einzelnote, Kreuzgriff, Barré). Vorher unterschieden sich Wiederholungen oft in Akkorden. Gemessen an echten Songs: 83–100 % der wiederholten Noten sind nun identisch gegriffen (vorher 43–78 %).
- Die Wahl zwischen Kreuzgriff und Nachbarn in einer Reihe hängt jetzt von Taktposition und Bund ab, nicht mehr von der Lautstärke.
- Neu intern: Qualitätswert (0–100) je Chart im Bericht, damit sich Änderungen am Generator messen lassen.

## Mehr Kreuzgriffe, ruhigerer Spielfluss, Gesang nur auf Wunsch
- Neue Griffform: Kreuzgriffe (eine schwarze und eine weiße Note nebeneinander, nicht übereinander). Sie sind jetzt die häufigste Akkordform; Barrés (übereinander) bleiben selten.
- Keine Schwierigkeitssprünge mehr: In und direkt um schnelle Läufe gibt es keine Akkorde, und ein Akkord braucht Luft zu seinen Nachbarnoten (Lauf → Einzelnote → Akkord entfällt).
- Standardmäßig folgt der Chart dem Lied (Gitarre, Keys, Groove), nicht mehr dem Gesang. Wer die Gesangsmelodie spielen will, wählt den neuen Spielstil „Gesang“.

## Songverwaltung
- Oben „Songs“: Clone-Hero-Songordner wählen (Vorschläge, Ordner-Dialog). Fertige Songs landen automatisch in einem Unterordner „FretForge“, wenn du das willst.
- Im Editor: „In Clone Hero speichern“, bei Änderungen „Änderungen speichern“. Im Stapel: „Alle in Clone Hero speichern“.
- Liste aller Songs im Ordner mit Cover, Suche, „Zeigen“ im Explorer und „Löschen“.
- Eigene frühere Fassungen werden ersetzt, fremde Dateien nie überschrieben. Beim Umbenennen verschwindet die alte Fassung.

## Richtiges Programmfenster
- FretForge öffnet sich jetzt in einem eigenen Fenster statt im Browser, ohne schwarzes Konsolenfenster.
- Speichern der `.sng` und des ZIPs läuft über den normalen Speichern-Dialog.
- Für die Fehlersuche gibt es `FretForge-Konsole.exe` (mit Konsole und Banner). Meldungen der Fenster-App stehen in `%LOCALAPPDATA%\FretForge\fretforge.log`.
- Fehlt Windows das Edge-WebView2, öffnet sich wie früher der Browser.

## Logo und Albumfarbe in Clone Hero
- Jeder Song trägt das FretForge-Logo als Songsymbol (`icon`), ein-/ausschaltbar.
- Titel und Interpret bekommen die Farbe des Covers (Clone-Hero-Textformat `<color=…>`), ebenfalls ein-/ausschaltbar. Graue Cover bleiben ungefärbt.

## Stapel: mehrere Songs auf einmal
- Mehrere Dateien auf die Bühne ziehen oder auswählen: jeder Song bekommt eine Zeile mit eigenem Fortschritt.
- Einstellbar, wie viele gleichzeitig getrennt werden (1 bis 4). Die App nennt eine Empfehlung nach Arbeitsspeicher.
- Fertige Songs lassen sich ansehen und bearbeiten, einzeln laden oder alle als ZIP.
- Weitere Songs können jederzeit nachgeschoben werden.

## Cover zuverlässiger
- Findet MusicBrainz für die gewählte Ausgabe kein Bild, werden weitere Ausgaben derselben Aufnahme und die Release-Gruppe probiert.
- Der Abruf beim Cover Art Archive meldet sich jetzt als Bildabruf, nicht als JSON. Misslingt er, steht der Grund im Protokoll.

## Update ohne Internet
- Info → Update → „Setup-Datei wählen“: eine heruntergeladene `FretForge-Setup.exe` einspielen, ohne Deinstallieren. Es werden nur neuere Versionen akzeptiert.
- Die `FretForge-Setup.exe` kann auch direkt auf `FretForge.exe` gezogen werden.
- Die Installer tragen jetzt ihre Build-Nummer in der Dateiinfo.

## Neues Logo
- Plektrum mit dem 6-Tasten-Griffbrett als App-Symbol, Favicon und Logo in der Kopfzeile.

## Neu: Build-Nummer, Fehlerberichte, Changelog und Updates
- Konsole und App zeigen jetzt die Build-Nummer. Oben rechts in der App öffnet "Info" Version, Neuigkeiten und Protokoll.
- Fehlerberichte lassen sich einblenden, kopieren und als Datei speichern. Persönliche Pfade werden entfernt.
- Die App prüft beim Start, ob es eine neuere Version gibt, und bietet die Installation an.
- Stürzt die App beim Start ab, bleibt das Konsolenfenster mit dem Bericht offen.

## Bessere Notenplatzierung
- Barré (schwarz und weiß gleichzeitig) nur noch auf Profi und nur bei den stärksten Akkorden (etwa 15 %).
- Normale Akkorde sind zwei benachbarte Bünde in einer Reihe, wie in den offiziellen Songs.
- Wiederholte Riffs bekommen dieselben Bünde. Töne werden vorher geglättet, damit weniger gesprungen wird.

## MusicBrainz-Suche und härteres Profi
- "Falscher Song? Selbst suchen": Treffer wählen, dann werden Infos, Cover und Songtext neu geholt.
- Profi ist deutlich dichter und anspruchsvoller. Schwer wurde ebenfalls angehoben.
- Fortschrittsbalken mit Prozent und Restzeit bei der Trennung.

## FLAC-Dateien unter Windows
- FLAC-Dateien mit Sonderzeichen in den Tags wurden als "keine Audiospur" abgelehnt. Behoben.

## Soli und Windows-App
- Soli werden erkannt und für Clone Hero markiert.
- Windows-App mit Installer und portabler ZIP.
