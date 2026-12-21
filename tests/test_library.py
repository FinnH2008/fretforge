"""Songverwaltung: Ausgabeordner, Speichern ohne Fremdes zu überschreiben, Liste, Löschen."""

import pytest
from fastapi.testclient import TestClient

from fretforge import library
from fretforge.formats.sng import SngPackage, read_file, read_info
from fretforge.web import server


def _sng(name="Neon", charter="FretForge", cover=b"JPEGBYTES"):
    return SngPackage(metadata={"name": f"<color=#FF0000>{name}</color>", "artist": "Demo", "charter": charter,
                                "diff_guitarghl": "3", "diff_guitar": "-1"},
                      files={"notes.chart": b"x" * 50, "album.jpg": cover, "song.opus": b"A" * 5000}).to_bytes()


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("FRETFORGE_WORKDIR", str(tmp_path / "work"))
    monkeypatch.delenv("FRETFORGE_OUTPUT_DIR", raising=False)
    out = tmp_path / "Songs"
    library.save_settings(str(out), "FretForge", True)
    return out


def test_partial_read_matches_full_read(tmp_path):
    f = tmp_path / "a.sng"
    f.write_bytes(_sng())
    meta, files, _ = read_info(f)
    assert meta["artist"] == "Demo" and set(files) == {"notes.chart", "album.jpg", "song.opus"}
    assert read_file(f, "album.jpg") == b"JPEGBYTES"
    assert read_file(f, "gibtsnicht") is None


def test_save_replaces_own_file_but_not_foreign_ones(home):
    p1 = library.save_song(_sng(), "Demo", "Neon")
    assert p1 == home / "FretForge" / "Demo - Neon.sng"
    assert library.save_song(_sng(), "Demo", "Neon") == p1  # eigene Datei: ersetzen, kein Duplikat
    p1.write_bytes(_sng(charter="Jemand anderes"))
    p2 = library.save_song(_sng(), "Demo", "Neon")  # fremde Datei bleibt unberührt
    assert p2.name == "Demo - Neon (2).sng" and read_info(p1)[0]["charter"] == "Jemand anderes"


def test_rename_removes_old_file(home):
    p1 = library.save_song(_sng(), "Demo", "Alt")
    p2 = library.save_song(_sng(), "Demo", "Neu", previous=str(p1))
    assert not p1.exists() and p2.exists()


def test_list_hides_color_tags_and_serves_cover(home):
    library.save_song(_sng(), "Demo", "Neon")
    songs = library.list_songs()
    assert songs[0]["name"] == "Neon" and songs[0]["ghl"] and not songs[0]["five"] and songs[0]["ours"]
    assert library.cover(songs[0]["path"]) == (b"JPEGBYTES", "image/jpeg")


def test_paths_outside_folder_are_refused(home, tmp_path):
    stray = tmp_path / "geheim.sng"
    stray.write_bytes(_sng())
    for bad in (stray, home / "FretForge" / ".." / ".." / "geheim.sng", home / "FretForge" / "x.txt"):
        with pytest.raises(ValueError):
            library.inside(bad)


def test_api_requires_guard_and_deletes(home):
    c = TestClient(server.app)
    song = library.save_song(_sng(), "Demo", "Neon")
    h = {"X-FretForge": "1", "Host": "127.0.0.1:8765"}
    assert c.delete("/api/library/song", params={"path": str(song)}).status_code == 403  # ohne Schutz-Header
    assert song.exists()
    assert c.delete("/api/library/song", params={"path": str(home.parent / "x.sng")}, headers=h).status_code == 400
    r = c.delete("/api/library/song", params={"path": str(song)}, headers=h)
    assert r.status_code == 200 and not song.exists() and r.json()["songs"] == []
    bad = c.post("/api/library/settings", json={"output_dir": "relativ/pfad"}, headers=h)
    assert bad.status_code == 400
