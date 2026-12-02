"""Batched export: parts extract into one dataset folder with unique ids."""
import io
import json
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402
from _inprocess import fresh_db, get_client  # noqa: E402


@pytest.fixture(scope="module")
def db():
    yield fresh_db()


@pytest.fixture(scope="module")
def client(db):
    return get_client()


@pytest.mark.parametrize("fmt", ["yolo", "coco"])
def test_parts_merge(client, db, fmt):
    r = client.post("/api/auth/register", json={"email": f"eb_{fmt}@example.com", "password": "pw123456", "name": "eb"})
    h = {"Authorization": f"Bearer {r.json()['token']}"}
    team = next(t for t in client.get("/api/teams", headers=h).json() if t["is_personal"])["id"]
    pid = client.post("/api/projects", json={"name": "EB", "team_id": team}, headers=h).json()["id"]
    db.projects.update_one({"id": pid}, {"$set": {"classes": ["a"]}})
    ids = [f"{fmt}{i}" for i in range(5)]
    db.images.insert_many([{"id": i, "project_id": pid, "filename": f"{i}.jpg", "review_status": "approved", "annotated": True,
                            "annotations": [{"type": "bbox", "label": "a", "x": .1, "y": .1, "w": .2, "h": .2}]} for i in ids])
    names, coco_imgs, coco_anns, id_off, ann_off = set(), [], [], 0, 0
    for p, chunk in ((1, ids[:3]), (2, ids[3:])):
        res = client.post(f"/api/projects/{pid}/export", json={"format": fmt, "image_ids": chunk, "part": p, "total_parts": 2,
                                                              "id_offset": id_off, "ann_offset": ann_off}, headers=h)
        assert res.status_code == 200, res.text
        assert f"part{p}of2" in res.headers["content-disposition"]
        id_off += int(res.headers["x-exported-count"]); ann_off += int(res.headers["x-annotation-count"])
        z = zipfile.ZipFile(io.BytesIO(res.content))
        names |= set(z.namelist())
        if fmt == "coco":
            c = json.loads(z.read(f"dataset/annotations_part{p}.json"))
            coco_imgs += c["images"]; coco_anns += c["annotations"]
    assert "dataset/classes.txt" in names
    if fmt == "yolo":
        assert {f"dataset/labels/{i}.txt" for i in ids} <= names
    else:
        assert "dataset/annotations.json" not in names
        assert sorted(i["id"] for i in coco_imgs) == list(range(5))
        assert sorted(a["id"] for a in coco_anns) == list(range(1, 6))
        assert {a["image_id"] for a in coco_anns} == set(range(5))


def test_export_marks_images_and_ids_filters(client, db):
    r = client.post("/api/auth/register", json={"email": "eb_mark@example.com", "password": "pw123456", "name": "eb"})
    h = {"Authorization": f"Bearer {r.json()['token']}"}
    team = next(t for t in client.get("/api/teams", headers=h).json() if t["is_personal"])["id"]
    pid = client.post("/api/projects", json={"name": "EBM", "team_id": team}, headers=h).json()["id"]
    db.projects.update_one({"id": pid}, {"$set": {"classes": ["a"]}})
    ids = [f"m{i:02d}" for i in range(12)]
    db.images.insert_many([{"id": i, "project_id": pid, "filename": f"{i}.jpg", "review_status": "approved", "annotated": True,
                            "created_at": f"2026-01-01T00:00:{n:02d}", "annotations": []} for n, i in enumerate(ids)])
    q = {"status": "approved", "sort": "created_asc"}
    first = client.get(f"/api/projects/{pid}/images/ids", params=q, headers=h).json()
    assert [i["id"] for i in first] == ids
    res = client.post(f"/api/projects/{pid}/export", json={"format": "yolo", "image_ids": ids[:5]}, headers=h)
    assert res.status_code == 200, res.text
    left = client.get(f"/api/projects/{pid}/images/ids", params={**q, "exported": "false"}, headers=h).json()
    assert [i["id"] for i in left] == ids[5:]
    nxt = client.get(f"/api/projects/{pid}/images/ids", params={**q, "exported": "false", "limit": 3}, headers=h).json()
    assert [i["id"] for i in nxt] == ids[5:8]
    done = client.get(f"/api/projects/{pid}/images/ids", params={**q, "exported": "true"}, headers=h).json()
    assert [i["id"] for i in done] == ids[:5]


def test_ids_date_filter(client, db):
    r = client.post("/api/auth/register", json={"email": "eb_date@example.com", "password": "pw123456", "name": "eb"})
    h = {"Authorization": f"Bearer {r.json()['token']}"}
    team = next(t for t in client.get("/api/teams", headers=h).json() if t["is_personal"])["id"]
    pid = client.post("/api/projects", json={"name": "EBD", "team_id": team}, headers=h).json()["id"]
    days = ["2026-03-01T10:00:00+00:00", "2026-03-02T23:59:00+00:00", "2026-03-03T00:00:00+00:00", "2026-03-05T08:00:00+00:00"]
    db.images.insert_many([{"id": f"d{n}", "project_id": pid, "filename": f"d{n}.jpg", "review_status": "approved",
                            "annotated": True, "created_at": c, "annotations": []} for n, c in enumerate(days)])
    get = lambda **p: [i["id"] for i in client.get(f"/api/projects/{pid}/images/ids", params={"sort": "created_asc", **p}, headers=h).json()]
    assert get(date_from="2026-03-02", date_to="2026-03-03") == ["d1", "d2"]  # to-date is inclusive
    assert get(date_from="2026-03-04") == ["d3"]
    assert get(date_to="2026-03-01") == ["d0"]
    assert client.get(f"/api/projects/{pid}/images/ids", params={"date_from": "bad"}, headers=h).status_code == 422
