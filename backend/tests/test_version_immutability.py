"""Dataset versions freeze annotations and the class list; later edits never change them."""
import io
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402
from _inprocess import fresh_db, get_client  # noqa: E402

NOW = datetime.now(timezone.utc).isoformat()


@pytest.fixture(scope="module")
def db():
    yield fresh_db()


@pytest.fixture(scope="module")
def client(db):
    return get_client()


@pytest.fixture(scope="module")
def world(client, db):
    r = client.post("/api/auth/register", json={"email": "vowner@example.com", "password": "pw123456", "name": "vowner"})
    assert r.status_code == 200, r.text
    h = {"Authorization": f"Bearer {r.json()['token']}"}
    team = next(t for t in client.get("/api/teams", headers=h).json() if t["is_personal"])
    pid = client.post("/api/projects", json={"name": "Ver", "team_id": team["id"]}, headers=h).json()["id"]
    return {"h": h, "pid": pid}


def _box(label, x=.1):
    return {"type": "bbox", "label": label, "x": x, "y": .1, "w": .2, "h": .2}


def _setup(db, pid):
    db.projects.update_one({"id": pid}, {"$set": {"classes": ["dog", "cat"]}})
    db.images.delete_many({"project_id": pid})
    db.version_items.delete_many({"project_id": pid})
    db.versions.delete_many({"project_id": pid})
    for iid in ("v1", "v2"):
        db.images.insert_one({"id": iid, "project_id": pid, "review_status": "approved", "annotated": True,
                              "annotations": [_box("dog"), _box("cat", .5)], "filename": f"{iid}.jpg",
                              "storage_path": f"missing/{iid}.jpg", "width": 100, "height": 100, "created_at": NOW})


def test_version_freezes_annotations_and_classes(client, db, world):
    pid, h = world["pid"], world["h"]
    _setup(db, pid)
    v = client.post(f"/api/projects/{pid}/versions", json={"name": "v1"}, headers=h).json()
    assert v["frozen"] and v["classes"] == ["dog", "cat"] and v["image_count"] == 2
    assert db.version_items.count_documents({"version_id": v["id"]}) == 2

    # edit labels, rename a class, delete an image
    db.images.update_one({"id": "v1"}, {"$set": {"annotations": []}})
    assert client.patch(f"/api/projects/{pid}/classes/dog", json={"new_name": "wolf"}, headers=h).status_code == 200
    db.images.delete_one({"id": "v2"})

    items = client.get(f"/api/projects/{pid}/versions/{v['id']}/items", headers=h).json()
    assert items["classes"] == ["dog", "cat"]
    by_id = {i["image_id"]: i for i in items["items"]}
    assert set(by_id) == {"v1", "v2"}
    assert [a["label"] for a in by_id["v1"]["annotations"]] == ["dog", "cat"]
    assert client.get(f"/api/projects/{pid}/versions/{v['id']}", headers=h).json()["classes"] == ["dog", "cat"]


def test_export_from_version_uses_frozen_labels(client, db, world):
    pid, h = world["pid"], world["h"]
    _setup(db, pid)
    v = client.post(f"/api/projects/{pid}/versions", json={"name": "v1"}, headers=h).json()
    db.images.update_one({"id": "v1"}, {"$set": {"annotations": []}})
    db.projects.update_one({"id": pid}, {"$set": {"classes": ["wolf"]}})
    r = client.get(f"/api/projects/{pid}/export?format=yolo&version_id={v['id']}", headers=h)
    assert r.status_code == 200, r.text
    z = zipfile.ZipFile(io.BytesIO(r.content))
    assert z.read("dataset/classes.txt").decode().split() == ["dog", "cat"]
    assert len(z.read("dataset/labels/v1.txt").decode().strip().splitlines()) == 2


def test_legacy_version_is_flagged_and_not_usable_for_frozen_export(client, db, world):
    pid, h = world["pid"], world["h"]
    _setup(db, pid)
    db.versions.insert_one({"id": "old", "project_id": pid, "name": "old", "image_count": 1, "snapshot_image_ids": ["v1"], "created_at": NOW})
    listed = {v["id"]: v for v in client.get(f"/api/projects/{pid}/versions", headers=h).json()}
    assert listed["old"]["legacy"] is True
    assert client.get(f"/api/projects/{pid}/export?version_id=old", headers=h).status_code == 400


def test_file_survives_image_delete_while_a_version_uses_it(client, db, world, tmp_path, monkeypatch):
    import server
    monkeypatch.setattr(server, "STORAGE_DIR", str(tmp_path))
    pid, h = world["pid"], world["h"]
    _setup(db, pid)
    path = server.put_object(f"{server.APP_NAME}/projects/{pid}/keep.jpg", b"x", "image/jpeg")["path"]
    db.images.update_one({"id": "v1"}, {"$set": {"storage_path": path}})
    client.post(f"/api/projects/{pid}/versions", json={"name": "v1"}, headers=h)
    r = client.post(f"/api/projects/{pid}/images/bulk-delete", json={"image_ids": ["v1"], "include_approved": True}, headers=h)
    assert r.status_code == 200, r.text
    assert db.images.count_documents({"id": "v1"}) == 0
    assert (tmp_path / path).exists()  # the version still needs the file


def test_deleting_project_removes_version_items(client, db, world):
    pid, h = world["pid"], world["h"]
    _setup(db, pid)
    client.post(f"/api/projects/{pid}/versions", json={"name": "v1"}, headers=h)
    assert db.version_items.count_documents({"project_id": pid}) == 2
    assert client.delete(f"/api/projects/{pid}", headers=h).status_code == 200
    assert db.version_items.count_documents({"project_id": pid}) == 0
