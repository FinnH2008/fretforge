import struct

from fretforge.charting.model import Instrument, Note, Song, StarPower, TempoMap, TempoMarker, Track
from fretforge.formats.chart import write_chart
from fretforge.formats.sng import SngPackage, _mask


def test_mask_matches_spec_pseudocode():
    mask = bytes(range(16, 32))
    data = bytes((i * 7) % 256 for i in range(1000))
    expected = bytes(b ^ (mask[i % 16] ^ (i & 0xFF)) for i, b in enumerate(data))
    assert _mask(data, mask) == expected
    assert _mask(expected, mask) == data


def test_sng_roundtrip_and_layout():
    pkg = SngPackage(metadata={"name": "Lied; mit\nUmbruch", "artist": "Band"},
                     files={"notes.chart": b"abc", "song.opus": bytes(range(256)) * 3})
    raw = pkg.to_bytes(xor_mask=bytes(16))
    assert raw[:6] == b"SNGPKG"
    assert struct.unpack_from("<I", raw, 6)[0] == 1
    back = SngPackage.from_bytes(raw)
    assert back.files == pkg.files
    assert back.metadata == {"name": "Lied, mit Umbruch", "artist": "Band"}
    # Datei-Offsets zeigen auf maskierte Daten am Ende
    assert len(raw) == raw.index(b"song.opus") + len(b"song.opus") + 16 + 8 + 3 + 768


def test_tempo_map_roundtrip():
    tm = TempoMap([TempoMarker(0, 120), TempoMarker(768, 150)])
    assert abs(tm.tick_to_sec(768) - 2.0) < 1e-9
    assert abs(tm.tick_to_sec(768 + 192) - 2.4) < 1e-9
    for t in (0, 100, 768, 1000, 5000):
        assert abs(tm.sec_to_tick(tm.tick_to_sec(t)) - t) < 1e-6


def test_chart_contains_ghl_codes():
    song = Song(tempo=TempoMap([TempoMarker(0, 120)]))
    song.tracks[(Instrument.GHL, "Expert")] = Track(
        notes=[Note(0, ("W1",)), Note(192, ("B3",), sustain=96), Note(384, ("W2", "B2"))],
        star_power=[StarPower(0, 384)])
    txt = write_chart(song, name="X")
    assert "[ExpertGHLGuitar]" in txt
    assert "192 = N 8 96" in txt
    assert "384 = N 1 0" in txt and "384 = N 4 0" in txt
    assert "0 = S 2 384" in txt
    assert "0 = B 120000" in txt
