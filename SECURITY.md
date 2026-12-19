# Sicherheit

FretForge läuft lokal auf deinem Rechner und lauscht nur auf `127.0.0.1`. Der Docker-Container lauscht auf Port 8000;
stelle ihn nicht ungeschützt ins Internet, die Oberfläche hat keine Anmeldung.

Eine Sicherheitslücke bitte **nicht** als öffentliches Issue melden, sondern über
„Security → Report a vulnerability“ im GitHub-Repository. Ich antworte so schnell ich kann.

Das automatische Update lädt nur den Installer aus den Releases dieses Repositories und prüft, wenn GitHub eine
Prüfsumme liefert, den SHA-256-Wert. Die EXE ist nicht code-signiert, Windows SmartScreen warnt deshalb beim ersten Start.
