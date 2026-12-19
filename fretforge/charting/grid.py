"""Beat-Raster -> Tempokarte mit Vorlauf.

Tick 0 soll auf einer Eins liegen und vor der ersten Note genug Vorlauf haben. Dazu wird
vorne Stille an das Audio gehängt (`pad`). Alle Zeiten im Chart beziehen sich auf das
verlängerte Audio.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from ..audio.beats import BeatGrid
from .model import RESOLUTION, TempoMap, TempoMarker, TimeSignature


@dataclass
class ChartGrid:
    tempo: TempoMap
    pad: float  # Sekunden Stille, die vor das Original-Audio gesetzt werden
    beats: np.ndarray  # Beat-Zeiten im verlängerten Audio; beats[k] liegt bei Tick k*RESOLUTION
    meter: int

    def sec_to_tick(self, t: float) -> float:
        return self.tempo.sec_to_tick(t)

    def tick_to_sec(self, tick: float) -> float:
        return self.tempo.tick_to_sec(tick)

    @property
    def bar_ticks(self) -> int:
        return self.meter * RESOLUTION


def build_chart_grid(grid: BeatGrid, first_event_time: float, lead_in: float = 3.0) -> ChartGrid:
    beats = grid.beats
    m = grid.meter
    d = grid.downbeat_index
    first_down = float(beats[d])
    p0 = float(beats[d + 1] - beats[d])
    bar0 = m * p0
    need = max(0.0, lead_in - first_event_time)  # Vorlauf vor der ersten Note
    bars = 0
    while bars * bar0 - first_down < need - 1e-9:
        bars += 1
    pad = bars * bar0 - first_down

    pre = [first_down - j * p0 for j in range(bars * m, 0, -1)]
    padded = np.array(pre + list(beats[d:]), dtype=np.float64) + pad
    padded[0] = 0.0

    markers: list[TempoMarker] = []
    last = None
    for k in range(len(padded) - 1):
        bpm = round(60.0 / (padded[k + 1] - padded[k]), 3)
        if last is None or abs(bpm - last) > 1e-9:
            markers.append(TempoMarker(k * RESOLUTION, bpm))
            last = bpm
    tempo = TempoMap(markers, [TimeSignature(0, m, 4)])
    return ChartGrid(tempo=tempo, pad=pad, beats=padded, meter=m)
