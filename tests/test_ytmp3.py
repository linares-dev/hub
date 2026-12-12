import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.config import get_settings
from app.services import ytqueue
from app.services.ytqueue import UrlError, validate_url

VID = "dQw4w9WgXcQ"
CANON = f"https://www.youtube.com/watch?v={VID}"


@pytest.mark.parametrize("url", [
    f"https://www.youtube.com/watch?v={VID}", f"https://youtube.com/watch?v={VID}", f"https://m.youtube.com/watch?v={VID}",
    f"https://music.youtube.com/watch?v={VID}", f"https://youtu.be/{VID}", f"https://youtu.be/{VID}?t=30",
    f"https://www.youtube.com/shorts/{VID}", f"https://www.youtube.com/live/{VID}", f"https://www.youtube.com/embed/{VID}",
    f"https://www.youtube.com/watch?v={VID}&list=PLabc123&index=2", f"  https://www.youtube.com/watch?v={VID}  ",
    f"https://WWW.YOUTUBE.COM/watch?v={VID}&feature=share", f"https://www.youtube.com:443/watch?v={VID}",
])
def test_valid_urls_are_canonicalized(url):
    assert validate_url(url) == (VID, CANON)


@pytest.mark.parametrize("url", [
    "", "   ", None, 123, "x" * 400,
    f"http://www.youtube.com/watch?v={VID}", f"ftp://www.youtube.com/watch?v={VID}", f"javascript:alert(1)//youtube.com/watch?v={VID}",
    "file:///etc/passwd", f"//www.youtube.com/watch?v={VID}", f"www.youtube.com/watch?v={VID}",
    f"https://evil.com/watch?v={VID}", f"https://youtube.com.evil.com/watch?v={VID}", f"https://evilyoutube.com/watch?v={VID}",
    f"https://youtu.be.evil.com/{VID}", f"https://notyoutu.be/{VID}", f"https://evil.com/?u=https://www.youtube.com/watch?v={VID}",
    f"https://user:pass@www.youtube.com/watch?v={VID}", f"https://www.youtube.com@evil.com/watch?v={VID}", f"https://evil.com#@www.youtube.com/watch?v={VID}",
    f"https://www.youtube.com:8080/watch?v={VID}", f"https://www.youtube.com:evil/watch?v={VID}",
    "https://www.youtube.com/playlist?list=PLabc123", f"https://www.youtube.com/playlist?v={VID}&list=PL1",
    "https://www.youtube.com/@canal", "https://www.youtube.com/channel/UC1234567890123456789012", "https://www.youtube.com/",
    "https://www.youtube.com/watch", "https://www.youtube.com/watch?v=", "https://www.youtube.com/watch?v=corto",
    f"https://www.youtube.com/watch?v={VID}x", f"https://www.youtube.com/watch?v={VID[:-1]}$", "https://www.youtube.com/watch?v=;id",
    f"https://www.youtube.com/watch?v={VID}&v=aaaaaaaaaaa", f"https://www.youtube.com/watch?v={VID}\nx", f"https://www.youtube.com/watch?v={VID} --exec id",
    f"https://www.youtube.com/watch?v={VID}\\evil", f"https://www.youtube.com/watch?v={VID}\"", "https://www.youtube.com/watch?v=$(id)",
    f"https://yοutube.com/watch?v={VID}", f"https://www.youtube.com/shorts/{VID}/extra", f"https://youtu.be/{VID}/extra",
    f"https://www.youtube.com/v/{VID}/x", "-o /tmp/x", f"--exec id https://www.youtube.com/watch?v={VID}",
])
def test_invalid_urls_are_rejected(url):
    with pytest.raises(UrlError):
        validate_url(url)


def fake_cmd(content=b"ID3fakemp3", rc=0, title="Mi canción", sleep=0):
    def build(job, workdir):
        code = (f"import time,sys;print({title!r});print('[download]  50.0% of 3MiB');print('[download] 100% of 3MiB');"
                f"time.sleep({sleep});open(sys.argv[1]+'/'+{job['video_id']!r}+'.mp3','wb').write({content!r});"
                f"print('ERROR: roto') if {rc} else None;sys.exit({rc})")
        return [sys.executable, "-c", code, str(workdir)]
    return build


def test_build_command_is_a_safe_list(env):
    job = {"bitrate": 192, "url": CANON, "id": "a" * 32}
    cmd = ytqueue.build_command(job, Path("/tmp/x"))
    assert isinstance(cmd, list) and all(isinstance(c, str) for c in cmd)
    assert cmd[-2:] == ["--", CANON]
    assert "--no-playlist" in cmd and "--ignore-config" in cmd and "192K" in cmd and "-x" in cmd


def test_api_rejects_bad_input(client):
    assert client.post("/api/ytmp3/jobs", json={"url": "https://evil.com/x", "bitrate": 192}).status_code == 422
    assert client.post("/api/ytmp3/jobs", json={"url": CANON, "bitrate": 999}).status_code == 422
    assert client.post("/api/ytmp3/jobs", json={"url": CANON, "bitrate": "alto"}).status_code == 422
    assert client.post("/api/ytmp3/jobs", json={}).status_code == 422
    assert client.post("/api/ytmp3/jobs", json={"url": "https://www.youtube.com/playlist?list=PL1"}).status_code == 422


def test_job_lifecycle_and_download(client, monkeypatch):
    monkeypatch.setattr(ytqueue, "build_command", fake_cmd())
    r = client.post("/api/ytmp3/jobs", json={"url": f"https://youtu.be/{VID}", "bitrate": 128})
    assert r.status_code == 202
    job = r.json()
    assert job["status"] == "queued" and job["bitrate"] == 128 and "url" not in job
    assert client.get(f"/api/ytmp3/jobs/{job['id']}/file").status_code == 409          # aún no está listo
    ytqueue.run_job(job["id"])
    done = client.get(f"/api/ytmp3/jobs/{job['id']}").json()
    assert done["status"] == "done" and done["progress"] == 100 and done["title"] == "Mi canción" and done["downloadable"]
    f = client.get(f"/api/ytmp3/jobs/{job['id']}/file")
    assert f.status_code == 200 and f.headers["content-type"] == "audio/mpeg" and f.content == b"ID3fakemp3"
    assert 'filename="Mi_cancion.mp3"' in f.headers["content-disposition"]
    assert any(j["id"] == job["id"] for j in client.get("/api/ytmp3/jobs").json()["jobs"])
    assert client.delete(f"/api/ytmp3/jobs/{job['id']}").status_code == 204
    assert client.get(f"/api/ytmp3/jobs/{job['id']}").status_code == 404


def test_failed_job_reports_error(client, monkeypatch):
    monkeypatch.setattr(ytqueue, "build_command", fake_cmd(rc=1))
    job = client.post("/api/ytmp3/jobs", json={"url": CANON}).json()
    ytqueue.run_job(job["id"])
    j = client.get(f"/api/ytmp3/jobs/{job['id']}").json()
    assert j["status"] == "error" and "roto" in j["error"] and not j["downloadable"]


@pytest.mark.parametrize("bad", ["..", "../../etc/passwd", "%2e%2e%2f", "a" * 32 + "/../..", "ZZ" * 16, "x"])
def test_job_id_path_traversal(client, bad):
    assert client.get(f"/api/ytmp3/jobs/{bad}").status_code in (404, 405, 422)
    assert client.get(f"/api/ytmp3/jobs/{bad}/file").status_code in (404, 405, 422)
    assert client.delete(f"/api/ytmp3/jobs/{bad}").status_code in (404, 405, 422)


def test_download_filename_cannot_escape(client, monkeypatch, raw_db):
    monkeypatch.setattr(ytqueue, "build_command", fake_cmd())
    job = client.post("/api/ytmp3/jobs", json={"url": CANON}).json()
    ytqueue.run_job(job["id"])
    raw_db.execute("UPDATE ytmp3_jobs SET filename='../../../../etc/passwd' WHERE id=?", (job["id"],))
    raw_db.commit()
    assert client.get(f"/api/ytmp3/jobs/{job['id']}/file").status_code == 400


def test_ttl_cleanup_removes_files(client, monkeypatch, env):
    monkeypatch.setattr(ytqueue, "build_command", fake_cmd())
    job = client.post("/api/ytmp3/jobs", json={"url": CANON}).json()
    ytqueue.run_job(job["id"])
    d = ytqueue.jobs_root() / job["id"]
    assert d.is_dir() and ytqueue.cleanup_expired() == 0                       # reciente: se conserva
    later = datetime.now(timezone.utc) + timedelta(minutes=61)
    assert ytqueue.cleanup_expired(later) == 1
    assert not d.exists()
    j = client.get(f"/api/ytmp3/jobs/{job['id']}").json()
    assert j["status"] == "expired" and not j["downloadable"]
    assert client.get(f"/api/ytmp3/jobs/{job['id']}/file").status_code == 409


def test_orphan_dirs_are_cleaned(env):
    orphan = ytqueue.jobs_root() / ("b" * 32)
    orphan.mkdir()
    old = time.time() - 3 * 3600
    os.utime(orphan, (old, old))
    assert ytqueue.cleanup_expired() == 1 and not orphan.exists()


def test_concurrency_setting(env, monkeypatch):
    assert ytqueue.worker_count() == 1
    monkeypatch.setenv("YT_CONCURRENCY", "2")
    get_settings.cache_clear()
    assert ytqueue.worker_count() == 2
    monkeypatch.setenv("YT_CONCURRENCY", "9")
    get_settings.cache_clear()
    assert ytqueue.worker_count() == 2                                          # tope


def test_workers_process_queue(client, monkeypatch):
    monkeypatch.setattr(ytqueue, "build_command", fake_cmd(sleep=0.2))
    ytqueue.start()
    try:
        ids = [client.post("/api/ytmp3/jobs", json={"url": f"https://youtu.be/{'abcdefghij' + c}"}).json()["id"] for c in "ABC"]
        sts = []
        for _ in range(100):
            sts = [client.get(f"/api/ytmp3/jobs/{i}").json()["status"] for i in ids]
            if all(s == "done" for s in sts):
                break
            time.sleep(0.1)
        assert sts == ["done"] * 3
    finally:
        ytqueue.stop()


def test_restart_marks_running_as_error(client, raw_db):
    raw_db.execute("INSERT INTO ytmp3_jobs(id,video_id,url,bitrate,status,created_at) VALUES (?,?,?,?,?,?)",
                   ("c" * 32, VID, CANON, 192, "running", "2026-01-01T00:00:00Z"))
    raw_db.commit()
    ytqueue.start()
    ytqueue.stop()
    assert client.get(f"/api/ytmp3/jobs/{'c' * 32}").json()["status"] == "error"


def test_info_endpoint(client):
    d = client.get("/api/ytmp3/info").json()
    assert d["bitrates"] == [128, 192, 256, 320] and d["ttl_minutes"] == 60 and "yt_dlp" in d
