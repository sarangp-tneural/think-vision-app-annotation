"""The person behind a mark, end to end with a stub detector (no model) and a small generated clip."""
import subprocess
from pathlib import Path

import pytest

from app import control, storage, worker
from app.db import SessionLocal
from app.models import PersonCrop, Video
from tests.conftest import make_user
from tests.test_marks_api import mk

W, H = 160, 90
LINE = {"id": "l1", "name": "Door", "x1": 0.0, "y1": 0.5, "x2": 1.0, "y2": 0.5, "color": "#ffcc00", "in_side": "right"}


def walker_detector(name=None):
    """A new stub per detection: one person walks down through the line (feet y 20 -> 87), another stands still inside."""
    calls = {"n": 0}

    def det(frame):
        i = calls["n"]
        calls["n"] += 1
        fy = 20 + 4.5 * i
        return [(75, fy - 20, 85, fy), (20, 62, 30, 82)]

    return det


@pytest.fixture
def run_tasks(monkeypatch):
    """Tasks run inline, and the detector is the stub."""
    monkeypatch.setattr(worker, "enqueue", lambda task, mark_id: task.delay(mark_id))
    monkeypatch.setattr(worker, "get_detector", walker_detector)


def make_clip(path: Path):
    subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-f", "lavfi", "-i", f"testsrc=size={W}x{H}:rate=10:duration=8",
                    "-pix_fmt", "yuv420p", str(path)], check=True)


def setup(client, auth, identify=True, line=True):
    pid = client.post("/api/verify/projects", json={"name": "p"}, headers=auth).json()["id"]
    if identify:
        assert client.patch(f"/api/verify/projects/{pid}", json={"identify_people": True}, headers=auth).json()["identify_people"] is True
    with SessionLocal() as db:
        v = Video(project_id=pid, name="door.mp4", source="upload", status="ready", duration_s=8.0, width=W, height=H, fps=10.0,
                  playback_width=W, playback_height=H, playback_fps=10.0)
        db.add(v)
        db.commit()
        vid = v.id
    folder = storage.video_dir(vid)
    make_clip(folder / "playback.mp4")
    with SessionLocal() as db:
        db.get(Video, vid).playback_path = str(folder / "playback.mp4")
        db.commit()
    if line:
        assert client.put(f"/api/verify/videos/{vid}/lines", json={"lines": [LINE]}, headers=auth).status_code == 200
    return pid, vid


def crops_in_db():
    with SessionLocal() as db:
        return [(c.id, c.project_id, c.video_id, c.mark_id, c.file) for c in db.query(PersonCrop).all()]


def test_switch_defaults_off_and_detect_is_refused_until_it_is_on(client, auth, run_tasks):
    pid, vid = setup(client, auth, identify=False)
    assert [p["identify_people"] for p in client.get("/api/verify/projects", headers=auth).json() if p["id"] == pid] == [False]
    m = mk(client, auth, vid, 3.0, "Male IN").json()
    assert crops_in_db() == [] and client.get(f"/api/verify/marks/{m['id']}/person", headers=auth).json()["state"] == "none"
    r = client.post(f"/api/verify/marks/{m['id']}/person/detect", headers=auth)
    assert r.status_code == 409 and "turned off" in r.json()["detail"]


def test_refused_without_a_line_or_a_video_file(client, auth, run_tasks):
    _, vid = setup(client, auth, line=False)
    m = mk(client, auth, vid, 3.0, "Male IN").json()
    assert client.post(f"/api/verify/marks/{m['id']}/person/detect", headers=auth).status_code == 409
    client.put(f"/api/verify/videos/{vid}/lines", json={"lines": [LINE]}, headers=auth)
    assert client.post(f"/api/verify/marks/{m['id']}/person/detect", headers=auth).status_code == 202
    assert client.delete(f"/api/verify/videos/{vid}/file", headers=auth).status_code == 200
    assert client.post(f"/api/verify/marks/{m['id']}/person/detect", headers=auth).status_code == 410


def test_a_sure_answer_is_saved_by_itself_and_served(client, auth, run_tasks):
    _, vid = setup(client, auth)
    from tests.conftest import tv_token
    token = tv_token("tv-a@x.com", media=True)  # file links carry ThinkVision's media token
    m = mk(client, auth, vid, 3.0, "Male IN").json()  # the person walks in; the mark says IN
    s = client.get(f"/api/verify/marks/{m['id']}/person", headers=auth).json()
    assert s["state"] == "chosen" and s["confident"] is True and s["person"]["source"] == "auto" and s["person"]["overridden"] is False
    assert s["candidates"][0]["reason"] == "crossing" and len(s["candidates"]) == 2  # the one who stands still is offered too
    cid = s["person"]["id"]
    r = client.get(f"/api/verify/person-crops/{cid}/image?mt={token}")
    assert r.status_code == 200 and r.content[:2] == b"\xff\xd8"
    assert client.get(f"/api/verify/marks/{m['id']}/person/candidates/2.jpg", headers=auth).status_code == 200
    assert client.get(f"/api/verify/marks/{m['id']}/person/candidates/9.jpg", headers=auth).status_code == 404
    assert [x["person_crop_id"] for x in client.get(f"/api/verify/videos/{vid}/marks", headers=auth).json()] == [cid]
    assert s["person"]["video_name"] == "door.mp4" and s["person"]["marking_label"] == "Male IN" and s["person"]["direction"] == "in"
    assert Path(crops_in_db()[0][4]).parent == storage.people_path(crops_in_db()[0][1])  # outside the video's folder


def test_an_unsure_answer_waits_for_a_choice(client, auth, run_tasks):
    _, vid = setup(client, auth)
    m = mk(client, auth, vid, 3.0, "Male OUT").json()  # the person walks IN, but the mark says OUT: nobody crossed that way
    s = client.get(f"/api/verify/marks/{m['id']}/person", headers=auth).json()
    assert s["state"] == "needs_choice" and s["confident"] is False and s["person"] is None and crops_in_db() == []
    r = client.put(f"/api/verify/marks/{m['id']}/person", json={"rank": 2}, headers=auth).json()
    assert r["state"] == "chosen" and r["person"]["source"] == "reviewer" and r["person"]["overridden"] is True
    r = client.put(f"/api/verify/marks/{m['id']}/person", json={"rank": 1}, headers=auth).json()  # choosing again replaces it
    assert r["person"]["overridden"] is False and len(crops_in_db()) == 1
    assert client.put(f"/api/verify/marks/{m['id']}/person", json={"rank": 7}, headers=auth).status_code == 404
    assert client.put(f"/api/verify/marks/{m['id']}/person", json={"rank": 0}, headers=auth).status_code == 422
    assert client.delete(f"/api/verify/marks/{m['id']}/person", headers=auth).status_code == 204
    s = client.get(f"/api/verify/marks/{m['id']}/person", headers=auth).json()
    assert s["state"] == "needs_choice" and crops_in_db() == []  # the candidates stay, so another can be chosen


def test_a_pinned_person_goes_first(client, auth, run_tasks):
    _, vid = setup(client, auth)
    m = mk(client, auth, vid, 3.0, "Male IN").json()
    client.put(f"/api/verify/marks/{m['id']}/point", json={"x": 25 / W, "y": 70 / H}, headers=auth)  # on the one who stands still
    client.post(f"/api/verify/marks/{m['id']}/person/detect", headers=auth)
    s = client.get(f"/api/verify/marks/{m['id']}/person", headers=auth).json()
    assert s["candidates"][0]["reason"] == "pin" and s["confident"] is False and s["state"] == "chosen"  # still the earlier auto choice


def test_the_picture_outlives_its_mark_its_video_file_and_its_video_but_not_its_project(client, auth, run_tasks):
    pid, vid = setup(client, auth)
    m = mk(client, auth, vid, 3.0, "Male IN").json()
    cid, _, _, _, f = crops_in_db()[0]
    assert client.delete(f"/api/verify/marks/{m['id']}", headers=auth).status_code == 204
    assert crops_in_db()[0][3] is None and Path(f).is_file()
    assert client.delete(f"/api/verify/videos/{vid}/file", headers=auth).status_code == 200
    assert Path(f).is_file()
    assert client.delete(f"/api/verify/videos/{vid}", headers=auth).status_code == 204
    assert crops_in_db()[0][2] is None and Path(f).is_file()
    listed = client.get(f"/api/verify/projects/{pid}/person-crops", headers=auth).json()
    assert [(c["id"], c["video_id"], c["mark_id"], c["video_name"]) for c in listed] == [(cid, None, None, "door.mp4")]
    assert client.get(f"/api/verify/person-crops/{cid}/image", headers=auth).status_code == 200
    assert client.delete(f"/api/verify/projects/{pid}", headers=auth).status_code == 204
    assert crops_in_db() == [] and not Path(f).exists() and not storage.people_path(pid).exists()


def test_pictures_are_deleted_on_purpose_one_by_one_or_per_video(client, auth, run_tasks):
    pid, vid = setup(client, auth)
    a = mk(client, auth, vid, 3.0, "Male IN").json()
    b = mk(client, auth, vid, 3.2, "Female IN").json()
    assert len(crops_in_db()) == 2
    one = crops_in_db()[0]
    assert client.delete(f"/api/verify/person-crops/{one[0]}", headers=auth).status_code == 204
    assert len(crops_in_db()) == 1 and not Path(one[4]).exists()
    assert client.delete(f"/api/verify/videos/{vid}/person-crops", headers=auth).status_code == 204
    assert crops_in_db() == [] and client.get(f"/api/verify/marks/{a['id']}/person", headers=auth).json()["state"] in ("needs_choice", "none")
    assert len(client.get(f"/api/verify/videos/{vid}/marks", headers=auth).json()) == 2


def test_other_users_get_404_and_anonymous_401(client, auth, run_tasks):
    pid, vid = setup(client, auth)
    m = mk(client, auth, vid, 3.0, "Male IN").json()
    cid = crops_in_db()[0][0]
    other = make_user("other@x.com")[1]
    for method, url in [("get", f"/api/verify/marks/{m['id']}/person"), ("post", f"/api/verify/marks/{m['id']}/person/detect"),
                        ("delete", f"/api/verify/marks/{m['id']}/person"), ("get", f"/api/verify/person-crops/{cid}/image"),
                        ("delete", f"/api/verify/person-crops/{cid}"), ("get", f"/api/verify/projects/{pid}/person-crops"),
                        ("delete", f"/api/verify/videos/{vid}/person-crops"), ("get", f"/api/verify/marks/{m['id']}/person/candidates/1.jpg")]:
        assert getattr(client, method)(url, headers=other).status_code == 404, (method, url)
    assert client.put(f"/api/verify/marks/{m['id']}/person", json={"rank": 1}, headers=other).status_code == 404
    assert client.get(f"/api/verify/marks/{m['id']}/person").status_code == 401
    assert len(crops_in_db()) == 1


def test_a_failing_detector_marks_it_failed_and_never_breaks_marking(client, auth, monkeypatch):
    monkeypatch.setattr(worker, "enqueue", lambda task, mark_id: task.delay(mark_id))

    def boom(name=None):
        raise FileNotFoundError("no model")

    monkeypatch.setattr(worker, "get_detector", boom)
    _, vid = setup(client, auth)
    r = mk(client, auth, vid, 3.0, "Male IN")
    assert r.status_code == 201
    s = client.get(f"/api/verify/marks/{r.json()['id']}/person", headers=auth).json()
    assert s["state"] == "failed" and crops_in_db() == []


def test_redis_trouble_does_not_stop_a_mark_being_made(client, auth, monkeypatch):
    _, vid = setup(client, auth)

    def broken(_mark_id):
        raise RuntimeError("redis is down")

    monkeypatch.setattr(control, "person_start", broken)
    assert mk(client, auth, vid, 3.0, "Male IN").status_code == 201


def test_an_older_video_without_a_stored_playable_size_is_measured_from_the_file(client, auth, run_tasks):
    _, vid = setup(client, auth)
    with SessionLocal() as db:
        v = db.get(Video, vid)
        v.playback_width = v.playback_height = None
        db.commit()
    m = mk(client, auth, vid, 3.0, "Male IN").json()
    assert client.get(f"/api/verify/marks/{m['id']}/person", headers=auth).json()["state"] == "chosen"


def test_switch_off_means_nothing_runs_for_new_marks(client, auth, run_tasks):
    _, vid = setup(client, auth, identify=False)
    m = mk(client, auth, vid, 3.0, "Male IN").json()
    assert crops_in_db() == [] and not control.person_running(m["id"])


def test_video_people_in_one_request(client, auth, run_tasks, monkeypatch):
    _, vid = setup(client, auth)
    sure = mk(client, auth, vid, 3.0, "Male IN").json()      # saved by itself
    unsure = mk(client, auth, vid, 3.5, "Male OUT").json()   # waits for a choice
    r = client.get(f"/api/verify/videos/{vid}/people", headers=auth).json()
    assert [c["mark_id"] for c in r["crops"]] == [sure["id"]] and r["needs_choice"] == [unsure["id"]] and r["running"] == []
    assert r["crops"][0]["track"] and r["crops"][0]["box"]
    control.person_start(unsure["id"])                       # now being looked at again
    r = client.get(f"/api/verify/videos/{vid}/people", headers=auth).json()
    assert r["running"] == [unsure["id"]] and r["needs_choice"] == []
    control.person_clear(unsure["id"])
    client.put(f"/api/verify/marks/{unsure['id']}/person", json={"rank": 1}, headers=auth)
    r = client.get(f"/api/verify/videos/{vid}/people", headers=auth).json()
    assert len(r["crops"]) == 2 and r["needs_choice"] == []
    other_vid = setup(client, auth)[1]                       # another video's people never leak in
    assert client.get(f"/api/verify/videos/{other_vid}/people", headers=auth).json() == {"crops": [], "needs_choice": [], "running": [], "searched_empty": [], "reid": False}
    assert client.get(f"/api/verify/videos/{vid}/people", headers=make_user("o@x.com")[1]).status_code == 404
    assert client.get(f"/api/verify/videos/{vid}/people").status_code == 401


def test_none_of_these_dismisses_the_candidates_but_keeps_a_chosen_person(client, auth, run_tasks):
    _, vid = setup(client, auth)
    unsure = mk(client, auth, vid, 3.0, "Male OUT").json()
    sure = mk(client, auth, vid, 3.5, "Female IN").json()
    assert client.get(f"/api/verify/videos/{vid}/people", headers=auth).json()["needs_choice"] == [unsure["id"]]
    assert client.delete(f"/api/verify/marks/{unsure['id']}/person/candidates", headers=auth).status_code == 204
    assert client.get(f"/api/verify/videos/{vid}/people", headers=auth).json()["needs_choice"] == []
    assert client.get(f"/api/verify/marks/{unsure['id']}/person", headers=auth).json()["state"] == "none"
    assert client.delete(f"/api/verify/marks/{sure['id']}/person/candidates", headers=auth).status_code == 204  # the chosen one stays
    assert client.get(f"/api/verify/marks/{sure['id']}/person", headers=auth).json()["state"] == "chosen"
    assert client.delete(f"/api/verify/marks/{unsure['id']}/person/candidates", headers=make_user("o2@x.com")[1]).status_code == 404
    control.person_start(unsure["id"])
    assert client.delete(f"/api/verify/marks/{unsure['id']}/person/candidates", headers=auth).status_code == 409


# ---- the person travels in the markings file ----
def test_markings_file_carries_the_person_and_import_restores_the_picture(client, auth, run_tasks):
    pid, vid = setup(client, auth)
    m = mk(client, auth, vid, 3.0, "Male IN").json()
    data = client.get(f"/api/verify/videos/{vid}/markings.json", headers=auth).json()
    p = data["marks"][0]["person"]
    assert p["source"] == "auto" and len(p["box"]) == 4 and p["track"] and p["image"].startswith("/9j/")  # base64 of a JPEG
    other_pid, other = setup(client, auth, identify=False)
    r = client.post(f"/api/verify/videos/{other}/marks/import", json={"mode": "append", "data": data}, headers=auth).json()
    assert r["imported"] == 1 and r["people"] == 1
    marks = client.get(f"/api/verify/videos/{other}/marks", headers=auth).json()
    cid = marks[0]["person_crop_id"]
    assert cid is not None
    assert client.get(f"/api/verify/person-crops/{cid}/image", headers=auth).content[:2] == b"\xff\xd8"
    s = client.get(f"/api/verify/marks/{marks[0]['id']}/person", headers=auth).json()
    assert s["state"] == "chosen" and s["person"]["video_name"] == "door.mp4" and s["person"]["marking_label"] == "Male IN"
    assert s["person"]["project_id"] == other_pid and s["person"]["track"] == p["track"]
    assert Path(crops_in_db()[-1][4]).parent == storage.people_path(other_pid)


def test_import_ignores_a_bad_picture_but_keeps_the_mark_and_old_files_still_import(client, auth, run_tasks):
    _, vid = setup(client, auth)
    mk(client, auth, vid, 3.0, "Male IN")
    good = client.get(f"/api/verify/videos/{vid}/markings.json", headers=auth).json()
    _, other = setup(client, auth, identify=False)
    url = f"/api/verify/videos/{other}/marks/import"
    for bad_image in ["not base64 !!", "aGVsbG8="]:  # not base64; base64 of "hello", which is not a JPEG
        d = {**good, "marks": [{**good["marks"][0], "person": {**good["marks"][0]["person"], "image": bad_image}}]}
        r = client.post(url, json={"mode": "append", "data": d}, headers=auth)
        assert r.status_code == 200 and r.json()["imported"] == 1 and r.json()["people"] == 0
    d = {**good, "marks": [{**good["marks"][0], "person": {**good["marks"][0]["person"], "box": [0, 0, 2, 1]}}]}
    assert client.post(url, json={"mode": "append", "data": d}, headers=auth).status_code == 422  # a box outside the picture
    old = {**good, "marks": [{k: v for k, v in good["marks"][0].items() if k != "person"}]}      # a file from before this existed
    assert client.post(url, json={"mode": "append", "data": old}, headers=auth).json()["people"] == 0
    assert len(crops_in_db()) == 1  # only the original crop exists: nothing was restored


def test_replacing_marks_leaves_the_old_pictures_alone(client, auth, run_tasks):
    _, vid = setup(client, auth)
    mk(client, auth, vid, 3.0, "Male IN")
    data = client.get(f"/api/verify/videos/{vid}/markings.json", headers=auth).json()
    f = crops_in_db()[0][4]
    client.post(f"/api/verify/videos/{vid}/marks/import", json={"mode": "replace", "data": data}, headers=auth)
    rows = crops_in_db()
    assert len(rows) == 2 and Path(f).is_file() and sorted(r[3] is None for r in rows) == [False, True]  # kept on purpose, now without a mark


# ---- identify all marks ----
def test_identify_all_queues_only_marks_that_have_no_person_yet(client, auth, monkeypatch):
    queued = []
    monkeypatch.setattr(worker, "enqueue", lambda task, mark_id: queued.append(mark_id))
    pid, vid = setup(client, auth, identify=False)
    a, b, c = (mk(client, auth, vid, t, "Male IN").json() for t in (1.0, 2.0, 3.0))
    assert client.post(f"/api/verify/videos/{vid}/people/detect-all", headers=auth).status_code == 409  # the switch is off
    client.patch(f"/api/verify/projects/{pid}", json={"identify_people": True}, headers=auth)
    control.person_start(b["id"])  # b is being looked at already
    r = client.post(f"/api/verify/videos/{vid}/people/detect-all", headers=auth)
    assert r.status_code == 202 and r.json() == {"queued": 2} and queued == [a["id"], c["id"]]
    assert control.person_running(a["id"]) and control.person_running(c["id"])
    # asking again queues nothing new
    queued.clear()
    assert client.post(f"/api/verify/videos/{vid}/people/detect-all", headers=auth).json() == {"queued": 0} and queued == []
    # cancel: every flag goes, so the tasks still waiting do nothing
    assert client.post(f"/api/verify/videos/{vid}/people/cancel", headers=auth).status_code == 204
    assert not any(control.person_running(m["id"]) for m in (a, b, c))
    assert client.get(f"/api/verify/videos/{vid}/people", headers=auth).json()["running"] == []


def test_identify_all_runs_through_and_skips_what_is_saved_or_waiting(client, auth, run_tasks):
    pid, vid = setup(client, auth, identify=False)
    sure = mk(client, auth, vid, 3.0, "Male IN").json()
    unsure = mk(client, auth, vid, 3.5, "Male OUT").json()
    client.patch(f"/api/verify/projects/{pid}", json={"identify_people": True}, headers=auth)
    assert client.post(f"/api/verify/videos/{vid}/people/detect-all", headers=auth).json() == {"queued": 2}
    s = client.get(f"/api/verify/videos/{vid}/people", headers=auth).json()
    assert [c["mark_id"] for c in s["crops"]] == [sure["id"]] and s["needs_choice"] == [unsure["id"]] and s["running"] == []
    assert client.post(f"/api/verify/videos/{vid}/people/detect-all", headers=auth).json() == {"queued": 0}  # nothing left to do
    other = make_user("o3@x.com")[1]
    assert client.post(f"/api/verify/videos/{vid}/people/detect-all", headers=other).status_code == 404
    assert client.post(f"/api/verify/videos/{vid}/people/cancel", headers=other).status_code == 404


# ---- how often the first pick was right ----
def test_people_stats_count_auto_confirmed_and_corrected(client, auth, run_tasks):
    pid, vid = setup(client, auth)
    assert client.get(f"/api/verify/projects/{pid}/people-stats", headers=auth).json() == {"total": 0, "auto": 0, "confirmed": 0, "corrected": 0, "first_pick_right": None, "matched": 0, "match_first_right": None}
    mk(client, auth, vid, 3.0, "Male IN")                                    # saved by itself
    b = mk(client, auth, vid, 3.5, "Male OUT").json()                       # unsure: the reviewer takes the first pick
    c = mk(client, auth, vid, 4.0, "Female OUT").json()                     # unsure: the reviewer takes the second
    client.put(f"/api/verify/marks/{b['id']}/person", json={"rank": 1}, headers=auth)
    client.put(f"/api/verify/marks/{c['id']}/person", json={"rank": 2}, headers=auth)
    st = client.get(f"/api/verify/projects/{pid}/people-stats", headers=auth).json()
    assert st == {"total": 3, "auto": 1, "confirmed": 1, "corrected": 1, "first_pick_right": 0.6667, "matched": 0, "match_first_right": None}
    assert client.get(f"/api/verify/projects/{pid}/people-stats", headers=make_user("o4@x.com")[1]).status_code == 404
    assert client.get(f"/api/verify/projects/{pid}/people-stats").status_code == 401


def test_a_mark_where_nobody_was_found_is_reported_and_not_queued_again(client, auth, run_tasks, monkeypatch):
    _, vid = setup(client, auth)
    monkeypatch.setattr(worker, "get_detector", lambda name=None: (lambda frame: []))  # nobody in any frame
    m = mk(client, auth, vid, 3.0, "Male IN").json()
    r = client.get(f"/api/verify/videos/{vid}/people", headers=auth).json()
    assert r["searched_empty"] == [m["id"]] and r["needs_choice"] == [] and r["crops"] == []
    assert client.post(f"/api/verify/videos/{vid}/people/detect-all", headers=auth).json() == {"queued": 0}
    assert client.get(f"/api/verify/marks/{m['id']}/person", headers=auth).json()["state"] == "none"  # ...and the screen says "nobody found"


def test_project_chooses_the_detector(client, auth):
    pid = client.post("/api/verify/projects", json={"name": "P"}, headers=auth).json()["id"]
    assert client.get(f"/api/verify/projects", headers=auth).json()[0]["person_model"] is None
    r = client.patch(f"/api/verify/projects/{pid}", json={"person_model": "yolo26m"}, headers=auth)
    assert r.status_code == 200 and r.json()["person_model"] == "yolo26m"
    assert client.patch(f"/api/verify/projects/{pid}", json={"person_model": "gpt-4"}, headers=auth).status_code == 422
    assert client.patch(f"/api/verify/projects/{pid}", json={"person_model": ""}, headers=auth).json()["person_model"] is None  # back to default
    got = client.get("/api/verify/person-models", headers=auth).json()
    assert [m["name"] for m in got["models"]] == ["yolo26s", "yolo26m", "yolo11n", "yolo11s"] and "default" in got


def test_the_reviewer_can_click_the_person_themselves(client, auth, run_tasks):
    _, vid = setup(client, auth)
    m = mk(client, auth, vid, 3.0, "Male OUT").json()
    # a click on the person who stands still (box 20..30 x 62..82 in a W x H picture): that detection is saved
    r = client.put(f"/api/verify/marks/{m['id']}/person/manual", json={"x": 25 / W, "y": 70 / H, "t": 3.0}, headers=auth)
    assert r.status_code == 202
    s = client.get(f"/api/verify/marks/{m['id']}/person", headers=auth).json()
    assert s["state"] == "chosen" and s["person"]["source"] == "reviewer" and s["person"]["overridden"] is True
    b = s["person"]["box"]
    assert abs(b[0] - 20 / W) < 0.02 and abs(b[3] - 82 / H) < 0.02
    # a click where the detector sees nobody: a person-sized box round the click, and it replaces the earlier choice
    client.put(f"/api/verify/marks/{m['id']}/person/manual", json={"x": 0.5, "y": 0.2, "t": 3.0}, headers=auth)
    s = client.get(f"/api/verify/marks/{m['id']}/person", headers=auth).json()
    b = s["person"]["box"]
    assert len(crops_in_db()) == 1 and b[0] < 0.5 < b[2] and b[1] < 0.2 < b[3] and s["candidates"][0]["reason"] == "manual"
    assert client.put(f"/api/verify/marks/{m['id']}/person/manual", json={"x": 2, "y": 0.2, "t": 3.0}, headers=auth).status_code == 422


def test_a_saved_person_gets_its_real_time_from_the_videos_recorded_at(client, auth, run_tasks):
    _, vid = setup(client, auth)
    client.patch(f"/api/verify/videos/{vid}", json={"started_at": "2026-12-01T07:55:00Z"}, headers=auth)
    m = mk(client, auth, vid, 3.0, "Male IN").json()
    s = client.get(f"/api/verify/marks/{m['id']}/person", headers=auth).json()
    assert s["state"] == "chosen" and s["person"]["clock_at"].startswith("2026-12-01T07:55:03")
