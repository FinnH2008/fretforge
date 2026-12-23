"""Erzeugt aus den Audio-Merkmalen komplette Charts für alle Schwierigkeitsgrade."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field, replace

import numpy as np

from ..audio.features import SourceFeatures
from . import lanes as L
from .quality import chart_metrics, quality_score
from .events import AUTO, Candidate, build_candidates, expert_filter, plan_sources, select
from .finish import apply_star_power, difficulty_rating, make_notes, star_power_ranges, validate
from .grid import ChartGrid
from .model import Instrument, Song, Track
from .solos import find_solos
from .rules import CHORD_SHARE, ORDER, RULES


@dataclass
class ChartReport:
    triplet_feel: bool
    sources: dict[str, float]  # Anteil der Songzeit je Quelle
    stems_used: dict[str, float] = field(default_factory=dict)  # Anteil je Stem (Tonhöhe/Rhythmus)
    note_counts: dict[str, int] = field(default_factory=dict)
    problems: dict[str, list[str]] = field(default_factory=dict)
    rating: dict[str, int] = field(default_factory=dict)
    solos: list[tuple[float, float]] = field(default_factory=list)  # Sekunden im Chart-Audio
    quality: dict[str, int] = field(default_factory=dict)  # Qualitätswert 0–100 je Instrument/Stufe
    metrics: dict[str, dict[str, float]] = field(default_factory=dict)  # Kennzahlen je Instrument/Stufe


def _repair(notes, rules, grid, instrument):
    """Letzte Sicherung: verstößt eine Note gegen die Regeln, fliegt sie raus."""
    for _ in range(3):
        problems = validate(notes, rules, grid, instrument)
        if not problems:
            return notes
        bad_ticks = {int(p.split(":")[0].split()[1]) for p in problems if p.startswith("Tick")}
        keep = []
        for n in notes:
            if n.tick in bad_ticks and "überlappt" not in " ".join(p for p in problems if p.startswith(f"Tick {n.tick}:")):
                continue
            keep.append(n)
        for i, n in enumerate(keep[:-1]):
            if n.sustain and n.tick + n.sustain >= keep[i + 1].tick:
                n.sustain = 0
        notes = keep
    return notes


def _chord_budget(cands: list[Candidate], share: float) -> list[Candidate]:
    """Nur die deutlichsten Akkorde bleiben Akkorde – sonst wird jede verzerrte Gitarre zum Dauer-Barré.

    Höchstens `share` aller Noten werden Akkorde, nie auf Sechzehnteln oder Triolen.
    """
    eligible = sorted((i for i, c in enumerate(cands) if c.chord >= 0.5 and c.level <= 2),
                      key=lambda i: (-cands[i].chord, -cands[i].strength))
    keep = set(eligible[: int(share * len(cands))])
    return [c if i in keep else (replace(c, chord=0.0) if c.chord else c) for i, c in enumerate(cands)]


def apply_solos(track: Track, solos: list[tuple[int, int]]) -> None:
    """Solo-Marker je Spur: von der ersten bis zur letzten Note dieser Stufe im Solo-Bereich."""
    for start, end in solos:
        inside = [n.tick for n in track.notes if start <= n.tick < end]
        if len(inside) >= 2:
            track.solos.append((inside[0], inside[-1]))


def generate_song(features: dict[str, SourceFeatures], mix_rms: np.ndarray, grid: ChartGrid, *,
                  mode: str = AUTO, genre: str | None = None, separated: bool = True, duration: float,
                  instruments: tuple[Instrument, ...] = (Instrument.GHL, Instrument.FIVE)) -> tuple[Song, ChartReport]:
    end_tick = int(grid.sec_to_tick(duration + grid.pad))
    plans = plan_sources(features, mix_rms, grid, mode, genre, separated, end_tick)
    cands, triplet = build_candidates(features, plans, grid, separated)

    expert: list[Candidate] = select(expert_filter(cands), RULES["Expert"])
    expert = _chord_budget(L.smooth_flow(expert, RULES["Expert"]), CHORD_SHARE["Expert"])
    per_diff: dict[str, list[Candidate]] = {"Expert": expert}
    for name in ORDER[1:]:
        per_diff[name] = L.smooth_flow(_chord_budget(select(expert, RULES[name]), CHORD_SHARE[name]), RULES[name])

    song = Song(tempo=grid.tempo, end_tick=end_tick)
    src_count = Counter(p.source.split(":")[0] for p in plans)
    total = sum(src_count.values()) or 1
    stem_count = Counter(p.source.split(":")[-1] for p in plans)
    report = ChartReport(triplet_feel=triplet, sources={k: v / total for k, v in src_count.items()},
                         stems_used={k: v / total for k, v in stem_count.items()})
    sp = star_power_ranges(expert, grid.bar_ticks, grid)
    solos = find_solos(expert, plans, features, mix_rms, grid, end_tick, separated)
    report.solos = [(grid.tick_to_sec(a), grid.tick_to_sec(b)) for a, b in solos]

    for inst in instruments:
        if inst == Instrument.GHL:
            exp_lanes = L.ghl_expert(expert, grid.bar_ticks, RULES["Expert"].barre_share)
        else:
            exp_lanes = L.five_expert(expert, grid.bar_ticks)
        lane_by_tick = {c.tick: ln for c, ln in zip(expert, exp_lanes)}
        for name in ORDER:
            rules = RULES[name]
            cands_d = per_diff[name]
            adapt = L.ghl_adapt if inst == Instrument.GHL else L.five_adapt
            lanes = adapt(cands_d, lane_by_tick, rules)
            notes = make_notes(cands_d, lanes, rules, grid)
            notes = _repair(notes, rules, grid, inst.value)
            track = Track(notes=notes)
            apply_star_power(track, sp)
            apply_solos(track, solos)
            song.tracks[(inst, name)] = track
            key = f"{inst.value}/{name}"
            report.note_counts[key] = len(notes)
            report.problems[key] = validate(notes, rules, grid, inst.value)
            met = chart_metrics(notes, grid, grid.bar_ticks, ghl=inst == Instrument.GHL)
            report.metrics[key] = met
            report.quality[key] = quality_score(met)
        report.rating[inst.value] = difficulty_rating(song.tracks[(inst, "Expert")].notes, grid)
    return song, report
