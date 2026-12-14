"""Counting sessions: saved cameras counted together, roles for people, matching across cameras."""
from datetime import datetime, timedelta, timezone

from app import sessions as sess
from app.db import SessionLocal
from app.models import Camera, PersonCrop, Video
from tests.test_people_api import LINE, crops_in_db, run_tasks, setup  # noqa: F401  (run_tasks is a fixture)
from tests.test_reid import GREEN_BLACK, RED_BLUE, YELLOW_WHITE, crop, reid_on  # noqa: F401
from tests.test_marks_api import mk

T0 = datetime(2026, 12, 1, 7, 55, tzinfo=timezone.utc)


def two_videos(client, auth):
    """Two videos of one project (an entrance camera and an exit camera) that really started at the same time."""
    pid, a = setup(client, auth)
    with SessionLocal() as db:
        b = Video(project_id=pid, name="exit.mp4", source="upload", status="ready", duration_s=8.0, started_at=T0)
        db.add(b)
        db.get(Video, a).started_at = T0
        db.commit()
        return pid, a, b.id


def open_session(client, auth, pid, ids):
    return client.post(f"/api/verify/projects/{pid}/sessions", json={"video_ids": ids}, headers=auth)


def test_a_session_is_saved_found_again_and_extended(client, auth):
    pid, a, b = two_videos(client, auth)
    r = open_session(client, auth, pid, [a, b])
    assert r.status_code == 201
    s = r.json()
    assert s["name"] == "Counting session 1" and {v["video_id"]: v["role"] for v in s["videos"]} == {a: "both", b: "both"}
    again = open_session(client, auth, pid, [b, a]).json()  # the same cameras: the same session, to continue
    assert again["id"] == s["id"] and len(client.get(f"/api/verify/projects/{pid}/sessions", headers=auth).json()) == 1
    assert client.get(f"/api/verify/videos/{a}/session", headers=auth).json()["id"] == s["id"]
    with SessionLocal() as db:
        c = Video(project_id=pid, name="third.mp4", source="upload", status="ready", duration_s=8.0)
        db.add(c)
        db.commit()
        cid = c.id
    assert client.get(f"/api/verify/videos/{cid}/session", headers=auth).json() is None  # not in a session
    ext = open_session(client, auth, pid, [a, cid]).json()  # one of them is in the session: the other joins it
    assert ext["id"] == s["id"] and {v["video_id"] for v in ext["videos"]} == {a, b, cid}


def test_roles_nudges_and_name_are_kept_and_checked(client, auth):
    pid, a, b = two_videos(client, auth)
    sid = open_session(client, auth, pid, [a, b]).json()["id"]
    r = client.patch(f"/api/verify/sessions/{sid}", json={"name": "Entrance + exit", "roles": {a: "in", b: "out"}, "nudges": {b: 1.5}}, headers=auth).json()
    assert r["name"] == "Entrance + exit" and {v["video_id"]: v["role"] for v in r["videos"]} == {a: "in", b: "out"} and r["nudges"] == {str(b): 1.5}  # JSON keys are text
    assert client.patch(f"/api/verify/sessions/{sid}", json={"roles": {a: "sideways"}}, headers=auth).status_code == 422
    assert client.patch(f"/api/verify/sessions/{sid}", json={"roles": {99999: "in"}}, headers=auth).status_code == 422
    assert client.patch(f"/api/verify/sessions/{sid}", json={"nudges": {b: 99999}}, headers=auth).status_code == 422
    assert client.patch(f"/api/verify/sessions/{sid}", json={"name": ""}, headers=auth).status_code == 422
    assert client.delete(f"/api/verify/sessions/{sid}", headers=auth).status_code == 204  # only the grouping goes
    assert client.get(f"/api/verify/sessions/{sid}", headers=auth).status_code == 404
    assert client.get(f"/api/verify/videos/{a}", headers=auth).status_code == 200


def test_validation_and_ownership(client, auth):
    pid, a, b = two_videos(client, auth)
    assert open_session(client, auth, pid, [a, a]).status_code == 422
    assert open_session(client, auth, pid, [a]).status_code == 422
    assert open_session(client, auth, pid, [a, 99999]).status_code == 404
    other = client.post("/api/verify/projects", json={"name": "other"}, headers=auth).json()["id"]
    assert open_session(client, auth, other, [a, b]).status_code == 422  # videos of another project
    sid = open_session(client, auth, pid, [a, b]).json()["id"]
    assert client.get(f"/api/verify/sessions/{sid}").status_code == 401


def test_role_decides_which_marks_are_identified():
    assert sess.role_allows(None, "in") and sess.role_allows("both", "out") and sess.role_allows("both", None)
    assert sess.role_allows("in", "in") and not sess.role_allows("in", "out") and not sess.role_allows("in", None)
    assert sess.role_allows("out", "out") and not sess.role_allows("out", "in")


def test_a_session_starts_with_the_door_of_each_camera(client, auth):
    pid, a, b = two_videos(client, auth)
    with SessionLocal() as db:
        cams = [Camera(project_id=pid, name="Entrance", rtsp_url_enc="x", rtsp_url_masked="x", door="in"),
                Camera(project_id=pid, name="Exit", rtsp_url_enc="x", rtsp_url_masked="x", door="out")]
        db.add_all(cams)
        db.flush()
        db.get(Video, a).camera_id, db.get(Video, b).camera_id = cams[0].id, cams[1].id
        db.commit()
        exit_id = cams[1].id
    s = open_session(client, auth, pid, [a, b]).json()
    assert {v["video_id"]: v["role"] for v in s["videos"]} == {a: "in", b: "out"}
    with SessionLocal() as db:
        db.get(Camera, exit_id).door = "in"  # changing the camera later does not rewrite a saved session
        db.commit()
    again = open_session(client, auth, pid, [a, b]).json()
    assert {v["video_id"]: v["role"] for v in again["videos"]} == {a: "in", b: "out"}


def test_an_upload_without_a_camera_starts_as_both(client, auth):
    pid, a, b = two_videos(client, auth)
    assert {v["role"] for v in open_session(client, auth, pid, [a, b]).json()["videos"]} == {"both"}


def test_a_mark_on_the_wrong_camera_is_not_identified_but_a_single_camera_is_unchanged(client, auth, run_tasks):
    pid, a, b = two_videos(client, auth)
    solo = mk(client, auth, a, 3.0, "Male IN").json()
    assert client.get(f"/api/verify/marks/{solo['id']}/person", headers=auth).json()["state"] == "chosen"  # no session: exactly as before
    sid = open_session(client, auth, pid, [a, b]).json()["id"]
    client.patch(f"/api/verify/sessions/{sid}", json={"roles": {a: "out"}}, headers=auth)  # a is now an EXIT camera
    wrong = mk(client, auth, a, 4.0, "Male IN").json()  # an IN mark on the exit camera: not about anyone it sees
    assert client.get(f"/api/verify/marks/{wrong['id']}/person", headers=auth).json()["state"] == "none"
    right = mk(client, auth, a, 3.5, "Male OUT").json()
    assert client.get(f"/api/verify/marks/{right['id']}/person", headers=auth).json()["state"] in ("chosen", "needs_choice")
    client.patch(f"/api/verify/sessions/{sid}", json={"roles": {a: "both"}}, headers=auth)
    again = mk(client, auth, a, 5.0, "Male IN").json()
    assert client.get(f"/api/verify/marks/{again['id']}/person", headers=auth).json()["state"] == "chosen"


def test_detect_and_click_on_the_wrong_camera_are_refused(client, auth, run_tasks):
    pid, a, b = two_videos(client, auth)
    sid = open_session(client, auth, pid, [a, b]).json()["id"]
    client.patch(f"/api/verify/sessions/{sid}", json={"roles": {a: "out"}}, headers=auth)
    wrong = mk(client, auth, a, 4.0, "Male IN").json()
    assert client.post(f"/api/verify/marks/{wrong['id']}/person/detect", headers=auth).status_code == 409
    assert client.put(f"/api/verify/marks/{wrong['id']}/person/manual", json={"x": 0.5, "y": 0.5, "t": 4.0}, headers=auth).status_code == 409
    right = mk(client, auth, a, 3.5, "Male OUT").json()
    assert client.post(f"/api/verify/marks/{right['id']}/person/detect", headers=auth).status_code == 202


def test_the_review_list_of_a_camera_only_has_its_own_door(client, auth, run_tasks):
    pid, a, b = two_videos(client, auth)
    old = mk(client, auth, a, 4.0, "Male IN").json()  # made before any session: looked at here, as a single camera
    sid = open_session(client, auth, pid, [a, b]).json()["id"]
    client.patch(f"/api/verify/sessions/{sid}", json={"roles": {a: "out"}}, headers=auth)
    p = client.get(f"/api/verify/videos/{a}/people", headers=auth).json()
    assert old["id"] not in p["needs_choice"] + p["running"] + p["searched_empty"]


def test_people_of_a_session_cover_every_camera_on_request(client, auth, run_tasks):
    pid, a, b = two_videos(client, auth)
    sid = open_session(client, auth, pid, [a, b]).json()["id"]
    client.patch(f"/api/verify/sessions/{sid}", json={"roles": {a: "in", b: "out"}}, headers=auth)
    i = mk(client, auth, a, 3.0, "Male IN").json()
    o = mk(client, auth, b, 3.0, "Male OUT").json()
    with SessionLocal() as db:  # the exit camera's own picture (that video has no file here to search)
        db.add(PersonCrop(project_id=pid, video_id=b, mark_id=o["id"], direction="out", box=[0, 0, 1, 1], file="x.jpg"))
        db.commit()
    alone = client.get(f"/api/verify/videos/{a}/people", headers=auth).json()
    assert [c["mark_id"] for c in alone["crops"]] == [i["id"]]
    both = client.get(f"/api/verify/videos/{a}/people?scope=session", headers=auth).json()
    assert {c["mark_id"] for c in both["crops"]} == {i["id"], o["id"]}


def test_an_out_on_one_camera_is_matched_to_an_in_on_another_in_real_time(client, auth, reid_on):
    pid, a, b = two_videos(client, auth)
    with SessionLocal() as db:
        db.get(Video, b).started_at = T0 + timedelta(seconds=30)  # the exit camera started 30 s later
        db.commit()
    entering = crop(a, 20, "in", GREEN_BLACK, pid)    # real time 07:55:20
    other = crop(a, 25, "in", RED_BLUE, pid)
    leaving = crop(b, 100, "out", GREEN_BLACK, pid)   # real time 07:57:10 (video time 100 s of ANOTHER video)
    with SessionLocal() as db:
        for cid, vid, t in ((entering, a, 20), (other, a, 25), (leaving, b, 100)):
            c = db.get(PersonCrop, cid)
            c.clock_at = db.get(Video, vid).started_at + timedelta(seconds=t)
        db.commit()
    r = client.get(f"/api/verify/person-crops/{leaving}/suggestions", headers=auth).json()
    assert r["suggestions"] == []  # no session yet: the other camera's pictures are not candidates
    assert client.put(f"/api/verify/person-crops/{leaving}/match", json={"in_crop_id": entering, "rank": 1}, headers=auth).status_code == 422
    open_session(client, auth, pid, [a, b])
    r = client.get(f"/api/verify/person-crops/{leaving}/suggestions", headers=auth).json()
    assert r["suggestions"][0]["crop_id"] == entering and r["suggestions"][0]["video_id"] == a and r["suggestions"][0]["video_name"] == "v"
    ok = client.put(f"/api/verify/person-crops/{leaving}/match", json={"in_crop_id": entering, "rank": 1}, headers=auth)
    assert ok.status_code == 200 and ok.json()["matched_crop_id"] == entering
    v = client.get(f"/api/verify/videos/{b}/visits", headers=auth).json()
    assert v["stats"]["matched"] == 0  # the entrance picture is not in the exit video's own list...
    sid = client.get(f"/api/verify/videos/{a}/session", headers=auth).json()["id"]
    sv = client.get(f"/api/verify/sessions/{sid}/visits?video_id={b}", headers=auth).json()  # ...but the session sees the pair
    assert sv["stats"]["matched"] == 1 and sv["visits"][0]["stay_s"] == 110 and sv["visits"][0]["in_video_id"] == a and sv["visits"][0]["out_video_id"] == b
    assert sv["stats"]["still_inside"] == 1 and sv["started_at"].startswith("2026-12-01T07:55:30")
    assert {c["id"] for c in client.get(f"/api/verify/sessions/{sid}/crops", headers=auth).json()} == {entering, other, leaving}


def test_an_in_that_is_later_in_real_time_is_never_suggested(client, auth, reid_on):
    pid, a, b = two_videos(client, auth)
    late = crop(a, 500, "in", GREEN_BLACK, pid)       # 07:55 + 500 s
    leaving = crop(b, 100, "out", GREEN_BLACK, pid)   # 07:55 + 100 s
    with SessionLocal() as db:
        db.get(PersonCrop, late).clock_at = T0 + timedelta(seconds=500)
        db.get(PersonCrop, leaving).clock_at = T0 + timedelta(seconds=100)
        db.commit()
    open_session(client, auth, pid, [a, b])
    assert client.get(f"/api/verify/person-crops/{leaving}/suggestions", headers=auth).json()["suggestions"] == []
