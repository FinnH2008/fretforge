"""Build-Nummer, Changelog, Update-Prüfung und Fehlerbericht."""

from pathlib import Path

from fastapi.testclient import TestClient

from fretforge import buildinfo, diagnostics, update
from fretforge.web import server

REL = {
    "html_url": "https://github.com/x/y/releases/tag/windows-dev",
    "body": "Neu: Dinge\n\n<!-- build:42 commit:abc -->",
    "assets": [
        {"name": "FretForge-portable.zip", "browser_download_url": "https://github.com/x/zip", "size": 1},
        {"name": "FretForge-Setup.exe", "browser_download_url": "https://github.com/x/y/releases/download/windows-dev/FretForge-Setup.exe",
         "size": 300 * 1048576, "state": "uploaded", "digest": "sha256:" + "0" * 64},
    ],
}


def test_parse_release():
    p = update.parse_release(REL)
    assert p["latest"] == 42 and p["asset_url"].endswith("FretForge-Setup.exe")
    assert "build:" not in p["notes"] and "Neu: Dinge" in p["notes"]


def test_update_offered_only_when_newer(monkeypatch):
    monkeypatch.setattr(update, "_fetch_release", lambda: REL)
    monkeypatch.setattr(buildinfo, "BUILD", 41)
    assert update.check(force=True)["available"] is True
    monkeypatch.setattr(buildinfo, "BUILD", 42)
    assert update.check(force=True)["available"] is False
    monkeypatch.setattr(buildinfo, "BUILD", 0)  # Entwicklungsstand: nie anbieten
    assert update.check(force=True)["available"] is False


def test_update_without_asset_is_not_offered(monkeypatch):
    rel = dict(REL, assets=[])
    monkeypatch.setattr(update, "_fetch_release", lambda: rel)
    monkeypatch.setattr(buildinfo, "BUILD", 1)
    assert update.check(force=True)["available"] is False


def test_update_check_never_raises(monkeypatch):
    def boom():
        raise LookupError("privat")

    monkeypatch.setattr(update, "_fetch_release", boom)
    r = update.check(force=True)
    assert r["available"] is False and "privat" in r["error"]


def test_changelog_is_parsed():
    entries = update.changelog()
    assert entries and entries[0]["items"]


def test_banner_shows_build(monkeypatch):
    monkeypatch.setattr(buildinfo, "BUILD", 7)
    monkeypatch.setattr(buildinfo, "COMMIT", "abc1234")
    text = buildinfo.banner("http://127.0.0.1:8765/")
    assert "Build 7" in text and "abc1234" in text and "127.0.0.1:8765" in text
    assert "_____" in text  # ASCII-Schriftzug


def test_report_hides_home_directory():
    home = str(Path.home())
    rep = diagnostics.build_report("kaputt", f'File "{home}/musik/x.flac", line 3')
    assert home not in rep and "kaputt" in rep and buildinfo.label() in rep


def test_api_exposes_build_changelog_and_log():
    c = TestClient(server.app)
    assert "label" in c.get("/api/health").json()["build"]
    assert c.get("/api/changelog").json()["entries"]
    assert "FretForge-Fehlerbericht" in c.get("/api/log").json()["report"]
    assert c.get("/api/update").status_code == 200


def test_failed_job_carries_report(tmp_path):
    job = server.Job(id="t1", filename="Layla.flac", dir=tmp_path)
    server.JOBS["t1"] = job
    server._process(job, tmp_path / "gibt-es-nicht.flac")
    c = TestClient(server.app)
    data = c.get("/api/jobs/t1").json()
    assert data["stage"] == "error"
    assert "FretForge-Fehlerbericht" in data["report"] and "Traceback" in data["report"]
    assert "Layla" not in data["report"]  # Dateiname bleibt privat
    server.JOBS.pop("t1", None)


def _fake_installer(tmp_path, build, with_marker=True, mz=True):
    body = (b"MZ" if mz else b"XX") + b"\0" * 5000
    if with_marker:
        body += "FretForge Setup Build ".encode("utf-16-le") + str(build).encode("utf-16-le")
    f = tmp_path / "FretForge-Setup.exe"
    f.write_bytes(body + b"\0" * 5000)
    return f


def test_installer_build_is_read(tmp_path):
    assert update.installer_build(_fake_installer(tmp_path, 123)) == 123
    assert update.installer_build(_fake_installer(tmp_path, 5, with_marker=False)) is None
    assert update.installer_build(_fake_installer(tmp_path, 5, mz=False)) is None


def test_install_file_checks_build(tmp_path, monkeypatch):
    import pytest

    launched = []
    monkeypatch.setattr(update, "_launch", lambda p: launched.append(p))
    monkeypatch.setattr(buildinfo, "FROZEN", True)
    monkeypatch.setattr(update.os, "name", "nt")
    monkeypatch.setattr(buildinfo, "BUILD", 10)
    with pytest.raises(ValueError, match="kein FretForge-Installer"):
        update.install_file(_fake_installer(tmp_path, 5, with_marker=False))
    with pytest.raises(ValueError, match="schon Build 10"):
        update.install_file(_fake_installer(tmp_path, 10))
    assert update.install_file(_fake_installer(tmp_path, 11)) == {"build": 11}
    assert len(launched) == 1


def test_file_update_rejects_foreign_pages():
    c = TestClient(server.app)
    files = {"file": ("x.exe", b"MZ")}
    assert c.post("/api/update/file", files=files).status_code == 403  # ohne eigenen Header
    h = {"X-FretForge": "1", "Origin": "https://boese.example"}
    assert c.post("/api/update/file", files=files, headers=h).status_code == 403
    assert c.post("/api/update/file", files=files, headers={"X-FretForge": "1", "Host": "evil.example"}).status_code == 403
    ok = c.post("/api/update/file", files=files, headers={"X-FretForge": "1", "Host": "127.0.0.1:8765"})
    assert ok.status_code == 400  # Host passt, aber hier läuft keine Windows-App


def test_cover_tries_other_releases_and_sends_image_accept():
    import httpx

    from fretforge.meta.identify import MusicBrainz

    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append((req.url.path, req.headers.get("accept")))
        return httpx.Response(200, content=b"JPEGDATA") if "/release/B/front-500" in req.url.path else httpx.Response(404)

    mb = MusicBrainz(httpx.Client(transport=httpx.MockTransport(handler), headers={"Accept": "application/json"}))
    assert mb.cover("A", "G", ["B"], []) == b"JPEGDATA"
    assert any("/release/A/front" in p for p, _ in seen)  # erst die gewählte Ausgabe
    assert all("image" in a for _, a in seen)
    assert MusicBrainz(httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(404)))).cover("A") is None


def test_limiter_caps_parallel_jobs():
    import threading
    import time

    lim = server.Limiter(2)
    peak, cur, lock = [0], [0], threading.Lock()

    def work():
        with lim:
            with lock:
                cur[0] += 1
                peak[0] = max(peak[0], cur[0])
            time.sleep(0.05)
            with lock:
                cur[0] -= 1

    ts = [threading.Thread(target=work) for _ in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert peak[0] == 2
    lim.set(99)
    assert lim.limit == server.MAX_PARALLEL


def test_settings_and_batch_zip(tmp_path):
    import zipfile

    c = TestClient(server.app)
    assert c.post("/api/settings", json={"parallel": 9}).status_code == 400
    old = server.GATE.limit
    assert c.post("/api/settings", json={"parallel": 3}).json()["parallel"] == 3
    server.GATE.set(old)

    class R:
        sng = b"SNGPKG-fake"

    ids = []
    for n, (artist, title) in enumerate([("A", "Song"), ("A", "Song")]):
        job = server.Job(id=f"z{n}", filename="x.flac", dir=tmp_path, stage="done")
        job.meta.artist, job.meta.title, job.result = artist, title, R()
        server.JOBS[job.id] = job
        ids.append(job.id)
    r = c.get("/api/batch.zip", params={"ids": ",".join(ids)})
    assert r.status_code == 200
    out = tmp_path / "o.zip"
    out.write_bytes(r.content)
    names = sorted(zipfile.ZipFile(out).namelist())
    assert names == ["A - Song (2).sng", "A - Song.sng"]  # gleiche Namen werden nicht überschrieben
    for i in ids:
        server.JOBS.pop(i, None)
    assert c.get("/api/batch.zip", params={"ids": "gibtsnicht"}).status_code == 409
