"""Feinschliff: Haltenoten, Star Power, Prüfung der Spielbarkeit."""

from __future__ import annotations

import bisect

from .events import Candidate
from .grid import ChartGrid
from .model import OPEN, RESOLUTION, Note, StarPower, Track
from .rules import DifficultyRules

SIXTEENTH = RESOLUTION // 4


def make_notes(cands: list[Candidate], lanes: list[tuple[str, ...]], rules: DifficultyRules,
               grid: ChartGrid) -> list[Note]:
    notes: list[Note] = []
    for i, (c, ln) in enumerate(zip(cands, lanes)):
        sustain = 0
        if c.duration >= rules.sustain_min and ln != (OPEN,) or (ln == (OPEN,) and c.duration >= 2 * rules.sustain_min):
            end_tick = grid.sec_to_tick(c.time + c.duration)
            if i + 1 < len(cands):
                nxt = cands[i + 1]
                gap_ticks = max(SIXTEENTH, grid.sec_to_tick(nxt.time) - grid.sec_to_tick(nxt.time - 0.15))
                end_tick = min(end_tick, nxt.tick - gap_ticks)
            length = int((end_tick - c.tick) // SIXTEENTH * SIXTEENTH)
            if length >= rules.sustain_min_beats * RESOLUTION:
                sustain = length
        notes.append(Note(tick=c.tick, lanes=ln, sustain=sustain))
    return notes


def star_power_ranges(expert: list[Candidate], bar_ticks: int, grid: ChartGrid,
                      every_sec: float = 28.0) -> list[tuple[int, int]]:
    ranges: list[tuple[int, int]] = []
    if not expert:
        return ranges
    ticks = [c.tick for c in expert]
    next_time = expert[0].time + 12.0  # erste Phrase nicht gleich am Anfang
    end_tick = ticks[-1]
    bar = (grid.sec_to_tick(next_time) // bar_ticks) * bar_ticks
    while bar < end_tick:
        start, stop = int(bar), int(bar + 2 * bar_ticks)
        n = bisect.bisect_left(ticks, stop) - bisect.bisect_left(ticks, start)
        if n >= 5:
            last = ticks[bisect.bisect_left(ticks, stop) - 1]
            ranges.append((start, last - start + 1))
            bar = (grid.sec_to_tick(grid.tick_to_sec(stop) + every_sec) // bar_ticks) * bar_ticks
        else:
            bar += bar_ticks
    return ranges


def apply_star_power(track: Track, ranges: list[tuple[int, int]]) -> None:
    ticks = [n.tick for n in track.notes]
    for start, length in ranges:
        a = bisect.bisect_left(ticks, start)
        b = bisect.bisect_left(ticks, start + length)
        if b - a >= 1:
            first, last = ticks[a], ticks[b - 1]
            track.star_power.append(StarPower(first, last - first + 1))


# ---------------------------------------------------------------- Prüfung

GHL_ALLOWED_CHORDS = {
    frozenset(s) for s in (
        ("W1", "B1"), ("W2", "B2"), ("W3", "B3"),  # Barré
        ("W1", "W2"), ("W2", "W3"), ("B1", "B2"), ("B2", "B3"),  # benachbart
        ("W1", "W2", "W3"), ("B1", "B2", "B3"),  # ganze Reihe
        ("W1", "B2"), ("W2", "B1"), ("W2", "B3"), ("W3", "B2"),  # Kreuzgriff: schwarz + weiß nebeneinander
    )
}


def validate(notes: list[Note], rules: DifficultyRules, grid: ChartGrid, instrument: str) -> list[str]:
    """Gibt eine Liste von Regelverstößen zurück (leer = spielbar)."""
    problems: list[str] = []
    times = [grid.tick_to_sec(n.tick) for n in notes]
    for i, n in enumerate(notes):
        if i and n.tick <= notes[i - 1].tick:
            problems.append(f"Tick {n.tick}: Noten nicht aufsteigend")
        if i and times[i] - times[i - 1] < rules.min_gap - 1e-3:
            problems.append(f"Tick {n.tick}: Abstand {times[i] - times[i - 1]:.3f}s < {rules.min_gap}s")
        if len(n.lanes) > rules.max_chord:
            problems.append(f"Tick {n.tick}: Akkord mit {len(n.lanes)} Bünden")
        if OPEN in n.lanes and (len(n.lanes) > 1 or not rules.allow_open):
            problems.append(f"Tick {n.tick}: Open-Note nicht erlaubt")
        if instrument == "ghl":
            for lane in n.lanes:
                if lane != OPEN and lane[0] not in rules.ghl_rows:
                    problems.append(f"Tick {n.tick}: Reihe {lane} nicht erlaubt")
            if len(n.lanes) > 1 and frozenset(n.lanes) not in GHL_ALLOWED_CHORDS:
                problems.append(f"Tick {n.tick}: ungünstige Griffform {n.lanes}")
        else:
            for lane in n.lanes:
                if lane not in rules.five_lanes:
                    problems.append(f"Tick {n.tick}: Bund {lane} nicht erlaubt")
        if n.sustain and i + 1 < len(notes) and n.tick + n.sustain >= notes[i + 1].tick:
            problems.append(f"Tick {n.tick}: Haltenote überlappt nächste Note")
    j = 0
    cap = int(rules.max_nps * 2.0)
    for k in range(len(times)):
        while times[k] - times[j] >= 2.0:
            j += 1
        if k - j + 1 > cap:
            problems.append(f"Tick {notes[k].tick}: mehr als {rules.max_nps} Noten/s")
            break
    return problems


def difficulty_rating(expert_notes: list[Note], grid: ChartGrid) -> int:
    """Grobe Einstufung 0–6 für song.ini (anhand der Notendichte in aktiven Passagen)."""
    if len(expert_notes) < 2:
        return 0
    times = [grid.tick_to_sec(n.tick) for n in expert_notes]
    dens = []
    j = 0
    for k in range(len(times)):
        while times[k] - times[j] > 4.0:
            j += 1
        dens.append((k - j + 1) / 4.0)
    dens.sort()
    active = dens[int(len(dens) * 0.75)]
    return int(max(0, min(6, round((active - 1.5) / 1.4))))
