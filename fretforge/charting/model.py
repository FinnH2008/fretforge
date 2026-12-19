"""Datenmodell für Charts: Tempokarte, Noten, Spuren."""

from __future__ import annotations

import bisect
from dataclasses import dataclass, field
from enum import Enum

RESOLUTION = 192  # Ticks pro Viertelnote (Clone-Hero-Standard)

DIFFICULTIES = ("Easy", "Medium", "Hard", "Expert")


class Instrument(str, Enum):
    GHL = "ghl"  # 6-Bund (Guitar Hero Live)
    FIVE = "five"  # 5-Bund


# Bundbezeichnungen
GHL_LANES = ("W1", "W2", "W3", "B1", "B2", "B3")  # W = weiß (unten), B = schwarz (oben)
FIVE_LANES = ("G", "R", "Y", "B", "O")
OPEN = "OPEN"


@dataclass
class Note:
    tick: int
    lanes: tuple[str, ...]  # sortiert; (OPEN,) für Open-Note
    sustain: int = 0  # Länge in Ticks
    forced: bool = False
    tap: bool = False

    @property
    def is_chord(self) -> bool:
        return len(self.lanes) > 1


@dataclass
class StarPower:
    tick: int
    length: int


@dataclass
class Track:
    notes: list[Note] = field(default_factory=list)
    star_power: list[StarPower] = field(default_factory=list)
    solos: list[tuple[int, int]] = field(default_factory=list)  # (erste Note, letzte Note) je Solo


@dataclass
class TempoMarker:
    tick: int
    bpm: float


@dataclass
class TimeSignature:
    tick: int
    numerator: int = 4
    denominator: int = 4


class TempoMap:
    """Abbildung Ticks <-> Sekunden über stückweise konstante BPM-Werte.

    Zeit 0 entspricht Tick 0 (Audio wird so vorbereitet, dass das passt).
    """

    def __init__(self, markers: list[TempoMarker], time_signatures: list[TimeSignature] | None = None,
                 resolution: int = RESOLUTION):
        if not markers or markers[0].tick != 0:
            raise ValueError("Tempokarte braucht einen Marker bei Tick 0")
        self.resolution = resolution
        # In .chart werden BPM mit 3 Nachkommastellen gespeichert: gleich hier runden,
        # damit interne Berechnungen exakt zur geschriebenen Datei passen.
        self.markers = [TempoMarker(m.tick, round(m.bpm, 3)) for m in sorted(markers, key=lambda m: m.tick)]
        self.time_signatures = time_signatures or [TimeSignature(0, 4, 4)]
        self._ticks = [m.tick for m in self.markers]
        self._secs = [0.0]
        for a, b in zip(self.markers, self.markers[1:]):
            self._secs.append(self._secs[-1] + (b.tick - a.tick) * 60.0 / (a.bpm * resolution))

    def tick_to_sec(self, tick: float) -> float:
        i = max(0, bisect.bisect_right(self._ticks, tick) - 1)
        m = self.markers[i]
        return self._secs[i] + (tick - m.tick) * 60.0 / (m.bpm * self.resolution)

    def sec_to_tick(self, sec: float) -> float:
        i = max(0, bisect.bisect_right(self._secs, sec) - 1)
        m = self.markers[i]
        return m.tick + (sec - self._secs[i]) * m.bpm * self.resolution / 60.0

    def bpm_at(self, tick: float) -> float:
        i = max(0, bisect.bisect_right(self._ticks, tick) - 1)
        return self.markers[i].bpm

    def beat_length_sec(self, tick: float) -> float:
        return 60.0 / self.bpm_at(tick)


@dataclass
class LyricWord:
    tick: int
    text: str  # mit "-" am Ende, wenn Silbe zum nächsten Wort gehört


@dataclass
class LyricPhrase:
    start: int
    end: int
    words: list[LyricWord]


@dataclass
class Song:
    tempo: TempoMap
    tracks: dict[tuple[Instrument, str], Track] = field(default_factory=dict)
    sections: list[tuple[int, str]] = field(default_factory=list)
    lyrics: list[LyricPhrase] = field(default_factory=list)
    end_tick: int = 0
