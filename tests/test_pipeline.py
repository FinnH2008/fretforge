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


def test_barre_chords_are_rare_and_expert_only(rock):
    res, _, _ = rock

    def barres(diff):
        notes = res.song.tracks[(Instrument.GHL, diff)].notes
        chords = [n for n in notes if len(n.lanes) == 2]
        return [n for n in chords if n.lanes[0][1] == n.lanes[1][1]], chords

    b, chords = barres("Expert")
    assert len(b) <= 0.2 * max(1, len(chords)) + 1
    for diff in ("Hard", "Medium", "Easy"):
        assert not barres(diff)[0]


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


def test_random_onsets_are_not_triplets():
    from fretforge.charting.events import detect_triplet_feel
    from fretforge.charting.grid import ChartGrid
    from fretforge.charting.model import TempoMap, TempoMarker

    grid = ChartGrid(tempo=TempoMap([TempoMarker(0, 120)]), pad=0.0, beats=np.arange(0, 200, 0.5), meter=4)
    rng = np.random.default_rng(3)
    assert not detect_triplet_feel(list(rng.uniform(0, 180, 2000)), grid)


def test_sustained_guitar_without_attacks_uses_drum_rhythm():
    """Fuzz-Wand ohne klare Anschläge: Rhythmus von Drums/Bass, Töne weiter von der Gitarre."""
    mix, stems, info = make_song(bpm=120, bars=12)
    sr = 44100
    t = np.arange(stems["guitar"].shape[1]) / sr
    # Gitarre als durchgehender, leicht schwankender Akkord ohne Rhythmus
    pad = 0.3 * np.tanh(3 * (np.sin(2 * np.pi * 82.4 * t) + 0.7 * np.sin(2 * np.pi * 123.5 * t)))
    pad *= 1 + 0.15 * np.sin(2 * np.pi * 0.37 * t)
    stems["guitar"] = np.stack([pad, pad]).astype(np.float32)
    mix = (stems["drums"] + stems["guitar"] + stems["bass"]).astype(np.float32)
    an = analyze_audio(mix, stems=Stems(mix=mix, stems=stems, separated=True))
    res = build_package(an, SongMeta(title="T"), BuildOptions())
    assert res.report.sources.get("hybrid", 0) > 0.6, res.report.sources
    notes = res.song.tracks[(Instrument.GHL, "Expert")].notes
    assert len(notes) > 40
    assert all(n.tick % 96 == 0 for n in notes)  # Beats und Achtel wie das Schlagzeug


def test_solo_is_marked():
    res, info, _ = _run(bpm=120, bars=24, vocals=True, solo=(12, 18))
    g = res.grid
    a, b = info["solo"]
    t0 = info["downbeats"][a] + g.pad
    t1 = info["downbeats"][b] + g.pad if b < len(info["downbeats"]) else 1e9
    assert len(res.report.solos) == 1
    s0, s1 = res.report.solos[0]
    assert abs(s0 - t0) < 0.6 * 60 / 120 * 4 and abs(s1 - t1) < 60 / 120 * 4 + 0.6  # ± ein Takt
    track = res.song.tracks[(Instrument.GHL, "Expert")]
    assert len(track.solos) == 1
    assert "E solo" in res.chart_text and "E soloend" in res.chart_text


def test_no_solo_in_plain_riff(rock):
    res, _, _ = rock
    assert res.report.solos == []
    assert "E solo" not in res.chart_text


def _jpg(color):
    import subprocess

    return subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"color=c={color}:s=64x64", "-frames:v", "1",
                           "-f", "image2", "-c:v", "mjpeg", "-"], capture_output=True, check=True).stdout


def test_text_color_follows_cover():
    from fretforge.meta.style import accent_color

    red = accent_color(_jpg("red"))
    blue = accent_color(_jpg("blue"))
    assert red and red[1:3] > "C0" and red[3:5] < "C0"  # rötlich: viel Rot, wenig Grün
    assert blue and blue[5:7] > "C0" and blue[1:3] < "C0"
    assert accent_color(_jpg("gray")) is None  # graue Cover: keine erfundene Farbe


def test_sng_has_icon_and_styled_text(rock):
    _, _, an = rock
    meta = SongMeta(title="Neon", artist="Demo", album="Alb", cover_jpg=_jpg("red"))
    res = build_package(an, meta, BuildOptions())
    pkg = SngPackage.from_bytes(res.sng)
    assert pkg.metadata["icon"] == "fretforge" and "fretforge.png" in pkg.files
    assert pkg.files["fretforge.png"][:4] == b"\x89PNG"
    assert pkg.metadata["name"].startswith("<color=#") and pkg.metadata["name"].endswith("Neon</color>")
    assert "Demo</color>" in pkg.metadata["artist"] and pkg.metadata["album"] == "Alb"
    plain = SngPackage.from_bytes(build_package(an, meta, BuildOptions(brand_icon=False, style_text=False)).sng)
    assert "icon" not in plain.metadata and plain.metadata["name"] == "Neon" and "fretforge.png" not in plain.files
