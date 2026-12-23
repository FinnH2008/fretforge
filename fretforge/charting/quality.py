"""Qualitäts-Messer: bewertet einen fertigen Chart mit Zahlen statt Bauchgefühl.

Die Kennzahlen stammen aus Spielbarkeits-Grundsätzen der Charting-Community (Custom Songs Central:
Hard ohne 32tel, Wechsel auf betonten Zählzeiten; Guitar-Hero-Live-Griffformen) und aus Beschwerden
über generierte Charts: Dichtesprünge, Akkord nach schnellem Lauf, Dauer-Barré, endlose gleiche Noten,
unruhige Wiederholungen. Jede Kennzahl ist nach Möglichkeit 0 = gut. Der Gesamtwert (0–100) dient
dazu, Änderungen am Generator vorher/nachher zu vergleichen, nicht als Urteil über einen Song.
"""

from __future__ import annotations

import bisect
from collections import defaultdict

from .grid import ChartGrid
from .model import OPEN, Note


_FIVE = "GRYBO"


def _col(n: Note) -> int | None:
    """Spalte 0–2 (GHL) bzw. 0–4 (5-Fret); None bei Open-Noten."""
    if n.lanes == (OPEN,):
        return None
    return min(int(x[1]) - 1 if x[1:].isdigit() else _FIVE.index(x[0]) for x in n.lanes)


def _is_barre(n: Note) -> bool:
    return len(n.lanes) == 2 and OPEN not in n.lanes and n.lanes[0][1] == n.lanes[1][1]


def _is_cross(n: Note) -> bool:
    return len(n.lanes) == 2 and OPEN not in n.lanes and n.lanes[0][0] != n.lanes[1][0] \
        and n.lanes[0][1] != n.lanes[1][1]


def chart_metrics(notes: list[Note], grid: ChartGrid, bar_ticks: int, ghl: bool = True) -> dict[str, float]:
    n = len(notes)
    if n < 8:
        return {"notes": float(n)}
    t = [grid.tick_to_sec(x.tick) for x in notes]
    gaps = [b - a for a, b in zip(t, t[1:])]
    chords = [i for i, x in enumerate(notes) if len(x.lanes) > 1]
    m: dict[str, float] = {"notes": float(n), "chord_share": len(chords) / n}

    # Dichte je 2 s -> Sprünge zwischen benachbarten Fenstern
    span = t[-1] - t[0]
    wins = max(1, int(span // 2))
    dens = [0] * wins
    for x in t:
        k = min(wins - 1, int((x - t[0]) // 2))
        dens[k] += 1
    cliffs = sum(1 for a, b in zip(dens, dens[1:]) if max(a, b) >= 6 and max(a, b) >= 3.5 * max(1, min(a, b)))
    m["density_cliffs_per_min"] = cliffs / max(span / 60, 1e-6)

    # Akkord direkt neben einem schnellen Lauf (Abstand < 0.16 s zu einer Nachbarnote)
    m["chord_in_fast_pct"] = 100 * sum(
        1 for i in chords if (i and gaps[i - 1] < 0.16) or (i < len(gaps) and gaps[i] < 0.16)) / max(1, len(chords))

    # "Lauf -> Einzelnote -> Akkord": Einzelnote mit Lücke, davor Lauf, danach Akkord
    pattern = 0
    for i in range(3, n - 1):
        run = all(g < 0.2 for g in gaps[i - 3:i - 1])
        if run and gaps[i - 1] > 0.35 and len(notes[i].lanes) == 1 and len(notes[i + 1].lanes) > 1 and gaps[i] < 0.35:
            pattern += 1
    m["run_single_chord_per_min"] = pattern / max(span / 60, 1e-6)

    # schnelle Spaltensprünge
    cols = [_col(x) for x in notes]
    jumps = sum(1 for i, g in enumerate(gaps) if g < 0.2 and cols[i] is not None and cols[i + 1] is not None
                and abs(cols[i] - cols[i + 1]) >= 2)
    m["fast_jump_pct"] = 100 * jumps / max(1, sum(1 for g in gaps if g < 0.2))

    # längste Kette gleicher Noten
    longest = cur = 1
    for a, b in zip(notes, notes[1:]):
        cur = cur + 1 if a.lanes == b.lanes else 1
        longest = max(longest, cur)
    m["longest_same_run"] = float(longest)

    # Reihenwechsel (schwarz/weiß) je Sekunde bei Einzelnoten
    if ghl:
        sw = sum(1 for a, b in zip(notes, notes[1:]) if len(a.lanes) == len(b.lanes) == 1 and OPEN not in a.lanes + b.lanes
                 and a.lanes[0][0] != b.lanes[0][0])
        m["row_switch_pct"] = 100 * sw / n
        m["barre_pct_of_chords"] = 100 * sum(_is_barre(notes[i]) for i in chords) / max(1, len(chords))
        m["cross_pct_of_chords"] = 100 * sum(_is_cross(notes[i]) for i in chords) / max(1, len(chords))

    # Wiederholte Takte -> gleiche Bünde? (Riff-Treue)
    bars: dict[int, list[Note]] = defaultdict(list)
    for x in notes:
        bars[x.tick // bar_ticks].append(x)
    sig: dict[tuple, list[tuple]] = defaultdict(list)
    for ns in bars.values():
        if len(ns) >= 3:
            sig[tuple(x.tick % bar_ticks for x in ns)].append(tuple(x.lanes for x in ns))
    same = total = 0
    for seqs in sig.values():
        for a, b in zip(seqs, seqs[1:]):
            total += 1
            same += a == b
    m["riff_fidelity_pct"] = 100 * same / total if total else 100.0

    m["sustain_pct"] = 100 * sum(1 for x in notes if x.sustain) / n
    return m


def quality_score(m: dict[str, float]) -> int:
    """0–100; Abzüge für die Ärgernisse aus dem Modul-Kopf."""
    if "chord_in_fast_pct" not in m:
        return 100
    s = 100.0
    s -= min(20, 4 * m["density_cliffs_per_min"])
    s -= min(20, 0.4 * m["chord_in_fast_pct"])
    s -= min(15, 5 * m["run_single_chord_per_min"])
    s -= min(15, 0.5 * m["fast_jump_pct"])
    s -= min(10, max(0.0, m["longest_same_run"] - 12) * 0.8)
    s -= min(10, max(0.0, m.get("barre_pct_of_chords", 0) - 30) * 0.3)
    s -= min(10, max(0.0, 70 - m["riff_fidelity_pct"]) * 0.25)
    s -= min(5, max(0.0, m.get("row_switch_pct", 0) - 35) * 0.2)
    return int(max(0, min(100, round(s))))
