from app import storage
from app.db import SessionLocal
from app.models import Video
from tests.conftest import make_user
from tests.test_marks_api import mk


def new_video(client, auth, name="v", **kw):
    pid = client.post("/api/verify/projects", json={"name": "p"}, headers=auth).json()["id"]
    with SessionLocal() as db:
        v = Video(project_id=pid, name=name, source="upload", status="ready", duration_s=100, **kw)
        db.add(v)
        db.commit()
        return v.id


def with_files(vid):
    folder = storage.video_dir(vid)
    (folder / "original.avi").write_bytes(b"ORIG")
    (folder / "playback.mp4").write_bytes(b"PLAY")
    with SessionLocal() as db:
        v = db.get(Video, vid)
        v.file_path, v.playback_path = str(folder / "original.avi"), str(folder / "playback.mp4")
        db.commit()


def test_download_original_and_playback(client, auth):
    vid = new_video(client, auth, name="my clip.avi")
    with_files(vid)
    r = client.get(f"/api/verify/videos/{vid}/download", headers=auth)
    assert r.status_code == 200 and r.content == b"ORIG"
    assert "my%20clip.avi" in r.headers["content-disposition"]
    r = client.get(f"/api/verify/videos/{vid}/download?kind=playback", headers=auth)
    assert r.content == b"PLAY" and ".mp4" in r.headers["content-disposition"]
    assert client.get(f"/api/verify/videos/{vid}/download?kind=bogus", headers=auth).status_code == 422


def test_download_errors(client, auth):
    vid = new_video(client, auth)
    assert client.get(f"/api/verify/videos/{vid}/download", headers=auth).status_code == 409  # no files
    with_files(vid)
    other = make_user("b@x.com")[1]
    assert client.get(f"/api/verify/videos/{vid}/download", headers=other).status_code == 404
    assert client.get(f"/api/verify/videos/{vid}/download").status_code == 401
    assert client.delete(f"/api/verify/videos/{vid}/file", headers=auth).status_code == 200
    assert client.get(f"/api/verify/videos/{vid}/download", headers=auth).status_code == 410


def test_export_then_import_round_trip(client, auth):
    a = new_video(client, auth)
    m = mk(client, auth, a, 5, "Male IN").json()
    mk(client, auth, a, 9, "Female OUT")
    client.put(f"/api/verify/marks/{m['id']}/point", json={"x": 0.25, "y": 0.5}, headers=auth)
    r = client.get(f"/api/verify/videos/{a}/markings.json", headers=auth)
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    data = r.json()
    assert data["version"] == 1 and [x["label"] for x in data["marks"]] == ["Male IN", "Female OUT"]
    assert data["marks"][0]["x"] == 0.25

    b = new_video(client, auth)  # a different project, with its own default markings
    r = client.post(f"/api/verify/videos/{b}/marks/import", json={"mode": "append", "data": data}, headers=auth)
    assert r.status_code == 200 and r.json() == {"imported": 2, "skipped": 0, "created_types": [], "people": 0}
    marks = client.get(f"/api/verify/videos/{b}/marks", headers=auth).json()
    assert [(x["time_s"], x["direction"], x["x"]) for x in marks] == [(5, "in", 0.25), (9, "out", None)]
    assert marks[0]["created_at"].startswith(m["created_at"][:19])


def test_append_vs_replace(client, auth):
    vid = new_video(client, auth)
    mk(client, auth, vid, 1)
    data = {"version": 1, "marks": [{"time_s": 7, "label": "Male IN"}]}
    client.post(f"/api/verify/videos/{vid}/marks/import", json={"mode": "append", "data": data}, headers=auth)
    assert [m["time_s"] for m in client.get(f"/api/verify/videos/{vid}/marks", headers=auth).json()] == [1, 7]
    client.post(f"/api/verify/videos/{vid}/marks/import", json={"mode": "replace", "data": data}, headers=auth)
    assert [m["time_s"] for m in client.get(f"/api/verify/videos/{vid}/marks", headers=auth).json()] == [7]


def test_unknown_label_creates_type_and_far_marks_are_skipped(client, auth):
    vid = new_video(client, auth)
    pid = client.get(f"/api/verify/videos/{vid}", headers=auth).json()["project_id"]
    data = {"version": 1,
            "marking_types": [{"label": "Child IN", "direction": "in", "key_code": "KeyF", "color": "#112233"}],
            "marks": [{"time_s": 3, "label": "Child IN"}, {"time_s": 3, "label": "male in"},
                      {"time_s": 999, "label": "Child IN"}]}
    r = client.post(f"/api/verify/videos/{vid}/marks/import", json={"mode": "append", "data": data}, headers=auth).json()
    assert r == {"imported": 2, "skipped": 1, "created_types": ["Child IN"], "people": 0}
    ts = client.get(f"/api/verify/projects/{pid}/marking-types", headers=auth).json()
    new = next(t for t in ts if t["label"] == "Child IN")
    assert new["direction"] == "in" and new["color"] == "#112233"
    keys = [t["key_code"] for t in ts if not t["archived"]]
    assert len(keys) == len(set(keys))  # a colliding key is replaced by a free one


def test_import_validation_and_permissions(client, auth):
    vid = new_video(client, auth)
    url = f"/api/verify/videos/{vid}/marks/import"
    bad = [{"version": 2}, {"version": 1, "marks": [{"time_s": -1, "label": "x"}]},
           {"version": 1, "marks": [{"time_s": 1, "label": "Male IN", "x": 0.5}]},
           {"version": 1, "marks": [{"time_s": 1, "label": "Male IN", "x": 2, "y": 0}]}]
    for d in bad:
        assert client.post(url, json={"mode": "append", "data": d}, headers=auth).status_code == 422
    ok = {"mode": "append", "data": {"version": 1}}
    assert client.post(url, json=ok, headers=make_user("b@x.com")[1]).status_code == 404
    assert client.delete(f"/api/verify/videos/{vid}/file", headers=auth).status_code == 200
    assert client.post(url, json=ok, headers=auth).status_code == 409


def test_bundle_zip_has_video_and_importable_markings(client, auth):
    import io, json, zipfile
    vid = new_video(client, auth, name="my clip.avi")
    with_files(vid)
    mk(client, auth, vid, 5, "Male IN")
    r = client.get(f"/api/verify/videos/{vid}/bundle.zip", headers=auth)
    assert r.status_code == 200 and "with-markings.zip" in r.headers["content-disposition"]
    z = zipfile.ZipFile(io.BytesIO(r.content))
    assert z.testzip() is None and sorted(z.namelist()) == ["markings.json", "my clip.avi"]
    assert z.read("my clip.avi") == b"ORIG"
    data = json.loads(z.read("markings.json"))
    assert [m["label"] for m in data["marks"]] == ["Male IN"]
    other = new_video(client, auth)
    assert client.post(f"/api/verify/videos/{other}/marks/import", json={"mode": "append", "data": data}, headers=auth).json()["imported"] == 1
    assert client.get(f"/api/verify/videos/{vid}/bundle.zip?kind=playback", headers=auth).status_code == 200
    assert client.get(f"/api/verify/videos/{vid}/bundle.zip", headers=make_user("b@x.com")[1]).status_code == 404
    client.delete(f"/api/verify/videos/{vid}/file", headers=auth)
    assert client.get(f"/api/verify/videos/{vid}/bundle.zip", headers=auth).status_code == 410


def test_in_side_survives_markings_export_and_import(client, auth):
    a = new_video(client, auth)
    line = {"id": "l1", "name": "Door", "x1": 0.1, "y1": 0.5, "x2": 0.9, "y2": 0.5, "color": "#ffcc00", "in_side": "left"}
    assert client.put(f"/api/verify/videos/{a}/lines", json={"lines": [line]}, headers=auth).status_code == 200
    data = client.get(f"/api/verify/videos/{a}/markings.json", headers=auth).json()
    assert data["lines"][0]["in_side"] == "left"
    b = new_video(client, auth)
    r = client.post(f"/api/verify/videos/{b}/marks/import", json={"mode": "replace", "data": data}, headers=auth)
    assert r.status_code == 200
    assert client.get(f"/api/verify/videos/{b}", headers=auth).json()["lines"][0]["in_side"] == "left"


def test_zip_entry_keeps_the_files_real_date(tmp_path):
    import os, zipfile, io
    from app.routers import export
    f = tmp_path / "v.mp4"
    f.write_bytes(b"x" * 10)
    os.utime(f, (1700000000, 1700000000))
    z = zipfile.ZipFile(io.BytesIO(b"".join(export._zip_stream(f, "v.mp4", "{}"))))
    assert z.getinfo("v.mp4").date_time[0] == 2023
