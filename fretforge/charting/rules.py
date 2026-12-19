"""Spielbarkeitsregeln je Schwierigkeitsgrad.

Diese Werte sind die zentrale Stellschraube dafür, dass Charts spielbar bleiben.
Zeiten in Sekunden. Raster-Stufen: 0 = Eins, 1 = Viertel, 2 = Achtel, 3 = Sechzehntel,
4 = Triolen-Achtel.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class DifficultyRules:
    name: str
    min_gap: float  # kleinster Abstand zwischen zwei Noten
    max_nps: float  # max. Noten pro Sekunde (gleitendes 2-s-Fenster)
    max_level: int  # feinste erlaubte Rasterstufe (s. o.)
    allow_triplets: bool
    max_chord: int  # max. gleichzeitige Bünde
    allow_open: bool
    sustain_min: float  # ab dieser Tondauer wird gehalten
    max_jump_fast: int  # max. Spalten-Sprung bei schnellen Folgen (< fast_gap)
    fast_gap: float
    ghl_rows: tuple[str, ...]  # erlaubte GHL-Reihen
    five_lanes: tuple[str, ...]  # erlaubte 5-Bund-Farben
    density: float  # höchstens dieser Anteil der Expert-Noten (die wichtigsten bleiben)
    sustain_min_beats: float = 0.5  # kürzere Haltenoten werden normale Noten
    barre_share: float = 0.0  # 6-Bund: höchstens dieser Anteil der Akkorde als Barré (schwarz+weiß in einer Spalte)


EXPERT = DifficultyRules("Expert", min_gap=0.075, max_nps=12.0, max_level=3, allow_triplets=True, max_chord=3,
                         allow_open=True, sustain_min=0.32, max_jump_fast=2, fast_gap=0.1,
                         ghl_rows=("W", "B"), five_lanes=("G", "R", "Y", "B", "O"), density=1.0,
                         barre_share=0.15)
HARD = DifficultyRules("Hard", min_gap=0.15, max_nps=7.0, max_level=2, allow_triplets=True, max_chord=2,
                       allow_open=True, sustain_min=0.36, max_jump_fast=1, fast_gap=0.2,
                       ghl_rows=("W", "B"), five_lanes=("G", "R", "Y", "B", "O"), density=0.68,
                       sustain_min_beats=0.75)
MEDIUM = DifficultyRules("Medium", min_gap=0.26, max_nps=3.6, max_level=2, allow_triplets=False, max_chord=2,
                         allow_open=False, sustain_min=0.42, max_jump_fast=1, fast_gap=0.32,
                         ghl_rows=("W", "B"), five_lanes=("G", "R", "Y", "B"), density=0.5,
                         sustain_min_beats=1.0)
EASY = DifficultyRules("Easy", min_gap=0.42, max_nps=2.4, max_level=1, allow_triplets=False, max_chord=1,
                       allow_open=False, sustain_min=0.5, max_jump_fast=1, fast_gap=0.6,
                       ghl_rows=("W",), five_lanes=("G", "R", "Y"), density=0.32,
                       sustain_min_beats=1.5)

RULES = {r.name: r for r in (EASY, MEDIUM, HARD, EXPERT)}
ORDER = ("Expert", "Hard", "Medium", "Easy")

# Gewicht je Rasterstufe (wie "wichtig" eine Position im Takt ist)
LEVEL_WEIGHT = {0: 1.0, 1: 0.85, 2: 0.6, 3: 0.3, 4: 0.45}
# Mindest-Anschlagstärke je Rasterstufe für Expert: feine Positionen brauchen klare Belege,
# sonst entstehen aus Hall, Übersprechen oder Doppelanschlägen unspielbare Sechzehntel.
LEVEL_THRESHOLD = {0: 0.10, 1: 0.12, 2: 0.18, 3: 0.36, 4: 0.30}

# Akkorde: höchstens dieser Anteil der Noten je Stufe (die deutlichsten), nie auf Sechzehnteln/Triolen
CHORD_SHARE = {"Expert": 0.45, "Hard": 0.32, "Medium": 0.2, "Easy": 0.0}
