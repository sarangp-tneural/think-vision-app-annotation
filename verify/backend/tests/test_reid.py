"""Matching an OUT person with an earlier IN person: scoring, the API, and that a person always confirms."""
import io

import cv2
import numpy as np
import pytest

from app import person_store
from app.config import settings
from app.db import SessionLocal
from app.models import PersonCrop, Video
from app.vision import reid
from tests.conftest import make_user
from tests.test_export_import import new_video
from tests.test_marks_api import mk


def photo(bgr, path):
    img = np.zeros((128, 64, 3), np.uint8)
    img[:64] = bgr[0]  # shirt
    img[64:] = bgr[1]  # trousers
    cv2.imwrite(str(path), img)


RED_BLUE, GREEN_BLACK, YELLOW_WHITE = ((0, 0, 255), (255, 0, 0)), ((0, 255, 0), (10, 10, 10)), ((0, 255, 255), (250, 250, 250))


class FakeReid:
    """Stands in for the model: the 'appearance' is just the mean colour, so the same clothes give the same vector."""
    batch = 0

    def features(self, imgs):
        out = []
        for i in imgs:
            e = np.zeros(reid.EMB, np.float32)
            e[:3] = i.reshape(-1, 3).mean(axis=0) / 255
            e /= max(np.linalg.norm(e), 1e-6)
            out.append(reid.pack(e, reid.colour(i)))
        return out


@pytest.fixture
def reid_on(monkeypatch):
    (settings.data_dir / "models").mkdir(parents=True, exist_ok=True)
    (settings.data_dir / "models" / settings.reid_model).write_bytes(b"x")
    monkeypatch.setattr(person_store, "get_reid", lambda: FakeReid())


def crop(vid, t, direction, clothes, project_id):
    folder = settings.data_dir / "people" / str(project_id)
    folder.mkdir(parents=True, exist_ok=True)
    with SessionLocal() as db:
        c = PersonCrop(project_id=project_id, video_id=vid, video_name="v", time_s=t, direction=direction, box=[0, 0, 1, 1],
                       track=[], file="")
        db.add(c)
        db.flush()
        c.file = str(folder / f"{c.id}.jpg")
        photo(clothes, c.file)
        db.commit()
        return c.id


def setup_video(client, auth):
    vid = new_video(client, auth)
    with SessionLocal() as db:
        pid = db.get(Video, vid).project_id
    return vid, pid


def test_rank_ins_only_earlier_and_penalises_taken():
    a = reid.pack(np.eye(reid.EMB, dtype=np.float32)[0], np.ones(reid.HIST, np.float32) / np.sqrt(reid.HIST))
    b = reid.pack(np.eye(reid.EMB, dtype=np.float32)[1], np.ones(reid.HIST, np.float32) / np.sqrt(reid.HIST))
    ins = [{"id": 1, "time_s": 5, "feat": a, "taken": None}, {"id": 2, "time_s": 6, "feat": a, "taken": 9},
           {"id": 3, "time_s": 7, "feat": b, "taken": None}, {"id": 4, "time_s": 50, "feat": a, "taken": None},
           {"id": 5, "time_s": 8, "feat": None, "taken": None}]
    r = reid.rank_ins(a, 20, ins, 0.3)
    assert [x["id"] for x in r] == [1, 2, 3]  # 4 is later than the OUT, 5 has no vector; the taken one ranks below the free twin
    assert r[0]["score"] > r[1]["score"] > r[2]["score"]
    assert reid.rank_ins(a, 20, ins, 0.3, n=1)[0]["id"] == 1


def test_unpack_rejects_wrong_size():
    assert reid.unpack(b"123") is None
    assert reid.similarity(b"1", b"2", 0.3) == 0.0


def test_suggestions_rank_the_same_clothes_first(client, auth, reid_on):
    vid, pid = setup_video(client, auth)
    a = crop(vid, 5, "in", RED_BLUE, pid)
    b = crop(vid, 8, "in", GREEN_BLACK, pid)
    c = crop(vid, 9, "in", YELLOW_WHITE, pid)
    out = crop(vid, 30, "out", GREEN_BLACK, pid)
    r = client.get(f"/api/verify/person-crops/{out}/suggestions", headers=auth).json()
    assert r["available"] is True and r["suggestions"][0]["crop_id"] == b
    assert {s["crop_id"] for s in r["suggestions"]} == {a, b, c}
    assert r["matched_crop_id"] is None and r["suggestions"][0]["score"] > r["suggestions"][1]["score"]
    with SessionLocal() as db:
        assert db.get(PersonCrop, b).embedding is not None  # computed once and kept


def test_a_woman_out_is_not_offered_a_man_in(client, auth, reid_on):
    vid, pid = setup_video(client, auth)
    man = crop(vid, 5, "in", GREEN_BLACK, pid)
    woman = crop(vid, 6, "in", RED_BLUE, pid)
    unknown = crop(vid, 7, "in", YELLOW_WHITE, pid)
    out = crop(vid, 30, "out", GREEN_BLACK, pid)  # the man's clothes, but this OUT is marked Female
    with SessionLocal() as db:
        db.get(PersonCrop, man).marking_label = "Male IN"
        db.get(PersonCrop, woman).marking_label = "Female IN"
        db.get(PersonCrop, unknown).marking_label = "IN (gender unknown)"
        db.get(PersonCrop, out).marking_label = "Female OUT"
        db.commit()
    got = {s["crop_id"] for s in client.get(f"/api/verify/person-crops/{out}/suggestions", headers=auth).json()["suggestions"]}
    assert got == {woman, unknown}
    with SessionLocal() as db:
        db.get(PersonCrop, out).marking_label = "OUT (gender unknown)"  # no gender on the OUT: everyone is possible
        db.commit()
    assert len(client.get(f"/api/verify/person-crops/{out}/suggestions", headers=auth).json()["suggestions"]) == 3


def test_only_earlier_in_pictures_are_suggested(client, auth, reid_on):
    vid, pid = setup_video(client, auth)
    crop(vid, 50, "in", RED_BLUE, pid)  # after the OUT
    out = crop(vid, 30, "out", RED_BLUE, pid)
    assert client.get(f"/api/verify/person-crops/{out}/suggestions", headers=auth).json()["suggestions"] == []
    inn = crop(vid, 5, "in", RED_BLUE, pid)
    assert client.get(f"/api/verify/person-crops/{inn}/suggestions", headers=auth).status_code == 409  # only OUT people are matched


def test_model_missing_is_reported_not_an_error(client, auth):
    vid, pid = setup_video(client, auth)
    out = crop(vid, 30, "out", RED_BLUE, pid)
    r = client.get(f"/api/verify/person-crops/{out}/suggestions", headers=auth)
    assert r.status_code == 200 and r.json() == {"available": False, "matched_crop_id": None, "match_source": None, "suggestions": []}
    assert client.get(f"/api/verify/videos/{vid}/people", headers=auth).json()["reid"] is False


def test_confirm_none_and_undo(client, auth, reid_on):
    vid, pid = setup_video(client, auth)
    a = crop(vid, 5, "in", RED_BLUE, pid)
    o1, o2 = crop(vid, 30, "out", RED_BLUE, pid), crop(vid, 40, "out", RED_BLUE, pid)
    r = client.put(f"/api/verify/person-crops/{o1}/match", json={"in_crop_id": a, "rank": 1}, headers=auth)
    assert r.status_code == 200 and r.json()["matched_crop_id"] == a and r.json()["match_source"] == "reviewer"
    # the second OUT now sees that IN as already taken
    s = client.get(f"/api/verify/person-crops/{o2}/suggestions", headers=auth).json()["suggestions"]
    assert s[0]["crop_id"] == a and s[0]["taken_by"] == o1
    r = client.put(f"/api/verify/person-crops/{o2}/match", json={"in_crop_id": None}, headers=auth).json()
    assert r["matched_crop_id"] is None and r["match_source"] == "none"
    assert client.delete(f"/api/verify/person-crops/{o2}/match", headers=auth).status_code == 204
    pe = client.get(f"/api/verify/videos/{vid}/people", headers=auth).json()["crops"]
    assert {c["id"]: (c["matched_crop_id"], c["match_source"]) for c in pe}[o2] == (None, None)
    st = client.get(f"/api/verify/projects/{pid}/people-stats", headers=auth).json()
    assert st["matched"] == 1 and st["match_first_right"] == 1.0


def test_match_validation_and_permissions(client, auth, reid_on):
    vid, pid = setup_video(client, auth)
    a = crop(vid, 5, "in", RED_BLUE, pid)
    o = crop(vid, 30, "out", RED_BLUE, pid)
    o2 = crop(vid, 31, "out", RED_BLUE, pid)
    vid2, pid2 = setup_video(client, auth)
    other_in = crop(vid2, 5, "in", RED_BLUE, pid2)
    url = f"/api/verify/person-crops/{o}/match"
    for bad in (o2, other_in, 99999):
        assert client.put(url, json={"in_crop_id": bad}, headers=auth).status_code == 422
    stranger = make_user("b@x.com")[1]
    assert client.put(url, json={"in_crop_id": a}, headers=stranger).status_code == 404
    assert client.get(f"/api/verify/person-crops/{o}/suggestions", headers=stranger).status_code == 404


def test_deleting_the_in_picture_clears_the_match(client, auth, reid_on):
    vid, pid = setup_video(client, auth)
    a = crop(vid, 5, "in", RED_BLUE, pid)
    o = crop(vid, 30, "out", RED_BLUE, pid)
    client.put(f"/api/verify/person-crops/{o}/match", json={"in_crop_id": a, "rank": 2}, headers=auth)
    assert client.delete(f"/api/verify/person-crops/{a}", headers=auth).status_code == 204
    c = next(c for c in client.get(f"/api/verify/videos/{vid}/people", headers=auth).json()["crops"] if c["id"] == o)
    assert c["matched_crop_id"] is None and c["match_source"] is None


def test_pair_survives_export_and_import(client, auth, reid_on):
    vid, pid = setup_video(client, auth)
    mi = mk(client, auth, vid, 5, "Male IN").json()
    mo = mk(client, auth, vid, 30, "Male OUT").json()
    a, o = crop(vid, 5, "in", RED_BLUE, pid), crop(vid, 30, "out", RED_BLUE, pid)
    with SessionLocal() as db:
        db.get(PersonCrop, a).mark_id, db.get(PersonCrop, o).mark_id = mi["id"], mo["id"]
        db.commit()
    client.put(f"/api/verify/person-crops/{o}/match", json={"in_crop_id": a, "rank": 1}, headers=auth)
    data = client.get(f"/api/verify/videos/{vid}/markings.json", headers=auth).json()
    out_mark = next(m for m in data["marks"] if m["label"] == "Male OUT")
    assert out_mark["person"]["match_in_time_s"] == 5 and out_mark["person"]["match_source"] == "reviewer"
    vid2, _ = setup_video(client, auth)
    assert client.post(f"/api/verify/videos/{vid2}/marks/import", json={"mode": "replace", "data": data}, headers=auth).json()["people"] == 2
    crops = client.get(f"/api/verify/videos/{vid2}/people", headers=auth).json()["crops"]
    cin, cout = (next(c for c in crops if c["direction"] == d) for d in ("in", "out"))
    assert cout["matched_crop_id"] == cin["id"] and cout["match_source"] == "reviewer"
