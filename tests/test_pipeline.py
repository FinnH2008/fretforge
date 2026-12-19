"""Ende-zu-Ende-Tests mit synthetischen Songs (bekanntes Tempo, bekannte Noten)."""

import numpy as np
import pytest

from fretforge.audio.separation import Stems
from fretforge.charting.model import Instrument
from fretforge.formats.sng import SngPackage
from fretforge.pipeline import BuildOptions, SongMeta, analyze_audio, build_package

from .synth import make_song


def _run(mode="auto", **kw):
    mix, stems, info = make_song(**kw)
    an = analyze_audio(mix, stems=Stems(mix=mix, stems=stems, separated=True))
    return build_package(an, SongMeta(title="Test", artist="Synth"), BuildOptions(mode=mode)), info, an


@pytest.fixture(scope="module")
def rock():
    return _run(bpm=128)


def test_tempo_and_grid(rock):
    res, info, an = rock
    assert abs(an.beats.bpm - 128) < 0.05
    assert len(res.song.tempo.markers) == 1  # konstantes Tempo -> genau ein Marker
    g = res.grid
    first_downbeat = info["downbeats"][0] + g.pad
    tick = g.sec_to_tick(first_downbeat)
    assert abs(tick - round(tick / g.bar_ticks) * g.bar_ticks) < 2  # Eins liegt auf Taktanfang


def test_expert_hits_every_riff_note(rock):
    res, info, _ = rock
    g = res.grid
    notes = res.song.tracks[(Instrument.GHL, "Expert")].notes
    times = np.array([g.tick_to_sec(n.tick) - g.pad for n in notes])
    for t, _ in info["notes"]:
        assert np.min(np.abs(times - t)) < 0.01
    assert len(notes) == len(info["notes"])  # keine erfundenen Zusatznoten


def test_same_pitch_same_lane_and_contour(rock):
    res, info, _ = rock
    notes = res.song.tracks[(Instrument.GHL, "Expert")].notes
    # erste Hälfte: Riff 52 52 55 57 52 59 57 55 -> gleicher Ton immer gleicher Bund
    lane_of = {}
    for n, (_, midi) in zip(notes, info["notes"][: len(info["notes"]) // 2]):
        lane_of.setdefault(midi, set()).add(n.lanes)
    assert all(len(v) == 1 for v in lane_of.values())


def test_all_difficulties_playable(rock):
    res, _, _ = rock
    assert all(not p for p in res.report.problems.values()), res.report.problems
    counts = res.report.note_counts
    for inst in ("ghl", "five"):
        assert counts[f"{inst}/Expert"] >= counts[f"{inst}/Hard"] >= counts[f"{inst}/Medium"] >= counts[f"{inst}/Easy"] > 0


def test_package_contents(rock):
    res, _, _ = rock
    pkg = SngPackage.from_bytes(res.sng)
    assert {"notes.chart", "song.opus", "guitar.opus"} <= set(pkg.files)
    assert pkg.metadata["name"] == "Test" and pkg.metadata["charter"] == "FretForge"
    assert pkg.files["song.opus"][:4] == b"OggS"


def test_song_without_guitar_uses_groove():
    res, _, _ = _run(guitar=False, bpm=118, bars=12)
    assert res.report.sources.get("groove", 0) > 0.9
    easy = res.song.tracks[(Instrument.GHL, "Easy")].notes
    assert len({n.lanes for n in easy}) >= 2  # nicht nur ein einziger Bund


def test_swing_detected_as_triplets():
    res, _, _ = _run(swing=True, bpm=100, bars=12)
    assert res.report.triplet_feel
    ticks = [n.tick for n in res.song.tracks[(Instrument.GHL, "Expert")].notes]
    assert any(t % 192 in (64, 128) for t in ticks)
