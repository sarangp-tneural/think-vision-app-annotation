"""Job queue (Celery) migration: enqueue paths, idempotent tasks, resumable auto-label, crash reconciler.

No Redis or worker needed: `apply_async` is replaced by a recorder, and task bodies are called directly.
"""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import cv2  # noqa: E402
import numpy as np  # noqa: E402
import pytest  # noqa: E402
from _inprocess import fresh_db, get_client  # noqa: E402

import server  # noqa: E402
from jobs import tasks  # noqa: E402
from jobs.reconcile import reconcile_stale_jobs  # noqa: E402


@pytest.fixture(scope="module")
def db():
    yield fresh_db()


@pytest.fixture(scope="module")
def client(db):
    return get_client()


@pytest.fixture
def sent(monkeypatch):
    """Record every apply_async instead of talking to Redis."""
    calls = []
    for t in (tasks.train_yolo, tasks.extract_frames, tasks.batch_autolabel):
        monkeypatch.setattr(t, "apply_async", lambda args=None, queue=None, task_id=None, _t=t: calls.append((_t.name, args, queue, task_id)))
    return calls


def _ago(minutes):
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()


def _owner(client, db, name):
    r = client.post("/api/auth/register", json={"email": f"{name}@example.com", "password": "pw123456", "name": name})
    assert r.status_code == 200, r.text
    hdr = {"Authorization": f"Bearer {r.json()['token']}"}
    team = next(t for t in client.get("/api/teams", headers=hdr).json() if t["is_personal"])["id"]
    pid = client.post("/api/projects", json={"name": name, "team_id": team}, headers=hdr).json()["id"]
    return r.json()["user"]["id"], hdr, pid


# ---------------- enqueue ----------------
def test_process_video_enqueues_and_stores_task_id(client, db, sent):
    uid, hdr, pid = _owner(client, db, "jq_video")
    db.videos.insert_one({"id": "v1", "project_id": pid, "user_id": uid, "storage_path": "x/v1.mp4", "status": "ready"})
    r = client.post("/api/videos/v1/process", data={"interval_frames": 5}, headers=hdr)
    assert r.status_code == 200, r.text
    v = db.videos.find_one({"id": "v1"})
    assert v["status"] == "queued" and v["process_user_id"] == uid
    assert sent == [("jobs.extract_frames", ["v1"], "media", v["task_id"])]


def test_enqueue_failure_marks_failed_and_503(client, db, monkeypatch):
    uid, hdr, pid = _owner(client, db, "jq_down")
    db.videos.insert_one({"id": "v2", "project_id": pid, "user_id": uid, "storage_path": "x/v2.mp4", "status": "ready"})

    def boom(**kw):
        raise ConnectionError("redis down")
    monkeypatch.setattr(tasks.extract_frames, "apply_async", boom)
    r = client.post("/api/videos/v2/process", data={"interval_frames": 5}, headers=hdr)
    assert r.status_code == 503
    assert db.videos.find_one({"id": "v2"})["status"] == "failed"


def test_batch_autolabel_persists_ids_and_hides_them(client, db, sent):
    uid, hdr, pid = _owner(client, db, "jq_batch")
    db.images.insert_many([{"id": f"b{i}", "project_id": pid, "filename": f"{i}.jpg", "annotations": [], "annotated": False,
                            "review_status": "unassigned", "assigned_to": None, "storage_path": f"x/{i}.jpg"} for i in range(3)])
    r = client.post(f"/api/projects/{pid}/batch-auto-label", json={"only_unlabeled": True}, headers=hdr)
    assert r.status_code == 200, r.text
    jid = r.json()["id"]
    assert "image_ids" not in r.json()
    assert len(db.batch_jobs.find_one({"id": jid})["image_ids"]) == 3
    assert "image_ids" not in client.get(f"/api/batch-jobs/{jid}", headers=hdr).json()
    assert all("image_ids" not in j for j in client.get(f"/api/projects/{pid}/batch-jobs", headers=hdr).json())
    assert sent[0][:3] == ("jobs.batch_autolabel", [jid], "gpu")


def test_autolabel_resumes_from_cursor(client, db, monkeypatch):
    uid, hdr, pid = _owner(client, db, "jq_resume")
    ids = [f"r{i}" for i in range(4)]
    db.images.insert_many([{"id": i, "project_id": pid, "filename": f"{i}.jpg", "annotations": [], "annotated": False,
                            "review_status": "unassigned", "assigned_to": None, "storage_path": f"x/{i}.jpg"} for i in ids])
    db.batch_jobs.insert_one({"id": "j-res", "project_id": pid, "user_id": uid, "type": "auto_label", "status": "processing",
                              "image_ids": ids, "total": 4, "processed": 2, "labeled": 2, "failed": 0, "skipped": 0})
    seen = []

    async def fake_router(project_id, data, project=None, active=None):
        seen.append(data)
        return [{"type": "bbox", "label": "cat", "x": .1, "y": .1, "w": .2, "h": .2}], "model"
    monkeypatch.setattr(server, "_auto_label_router", fake_router)
    monkeypatch.setattr(server, "get_object", lambda path: (path.encode(), "image/jpeg"))
    server._batch_autolabel_sync("j-res")
    job = db.batch_jobs.find_one({"id": "j-res"})
    assert seen == [b"x/r2.jpg", b"x/r3.jpg"]          # r0 and r1 were done by the dead worker
    assert (job["status"], job["processed"], job["labeled"]) == ("completed", 4, 4)
    assert db.images.find_one({"id": "r0"})["annotations"] == []   # not touched again


def test_autolabel_ignores_finished_job(client, db, monkeypatch):
    db.batch_jobs.insert_one({"id": "j-done", "project_id": "p", "type": "auto_label", "status": "completed", "image_ids": ["z"], "processed": 1})
    monkeypatch.setattr(server, "_auto_label_router", lambda *a, **k: pytest.fail("must not run"))
    server._batch_autolabel_sync("j-done")


# ---------------- training task guards ----------------
def test_train_task_skips_cancelled_and_runs_queued(client, db, monkeypatch):
    ran = []
    monkeypatch.setattr(server, "_train_yolo_sync", lambda *a: ran.append(a))
    db.models.insert_many([
        {"id": "m-cancelled", "status": "cancelled"},
        {"id": "m-flagged", "status": "queued", "cancel_requested": True},
        {"id": "m-ok", "status": "queued"},
    ])
    for mid in ("m-cancelled", "m-flagged", "m-ok", "m-missing"):
        tasks.train_yolo(mid, "p", "yolov8n", 1)
    assert [a[0] for a in ran] == ["m-ok"]
    assert db.models.find_one({"id": "m-flagged"})["status"] == "cancelled"
    assert db.models.find_one({"id": "m-cancelled"})["status"] == "cancelled"


def test_cancel_queued_model_revokes_task(client, db, monkeypatch):
    uid, hdr, pid = _owner(client, db, "jq_cancel")
    db.models.insert_one({"id": "m-q", "project_id": pid, "status": "queued", "task_id": "t-123"})
    revoked = []
    monkeypatch.setattr(server, "revoke_job", revoked.append)
    assert client.post("/api/models/m-q/cancel", headers=hdr).status_code == 200
    assert db.models.find_one({"id": "m-q"})["status"] == "cancelled" and revoked == ["t-123"]


# ---------------- video extraction ----------------
def _make_video(path, frames=12):
    w = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10, (64, 48))
    for i in range(frames):
        w.write(np.full((48, 64, 3), i * 15 % 255, np.uint8))
    w.release()
    return path.read_bytes()


def test_extraction_is_idempotent_and_stops_on_delete(client, db, tmp_path, monkeypatch):
    monkeypatch.setattr(server, "put_object", lambda path, data, ct: {"path": path, "size": len(data)})
    data = _make_video(tmp_path / "v.mp4")
    db.videos.insert_one({"id": "v-ex", "project_id": "p", "status": "queued"})
    server._extract_frames_sync(data, "v-ex", "p", "u", 1)
    first = db.images.count_documents({"from_video": "v-ex"})
    assert first > 0 and db.videos.find_one({"id": "v-ex"})["status"] == "completed"
    # a redelivered job re-runs the same video: no duplicate frames
    db.videos.update_one({"id": "v-ex"}, {"$set": {"status": "queued"}})
    server._extract_frames_sync(data, "v-ex", "p", "u", 1)
    assert db.images.count_documents({"from_video": "v-ex"}) == first
    # deleting the video mid-run stops the job instead of leaving an orphan thread inserting frames
    server._extract_frames_sync(data, "v-gone", "p", "u", 1)
    assert db.images.count_documents({"from_video": "v-gone"}) < first


# ---------------- reconciler ----------------
def test_reconcile(client, db, sent):
    db.models.delete_many({}); db.videos.delete_many({}); db.batch_jobs.delete_many({})
    local = {"type": "real", "project_id": "p", "model_arch": "yolov8n", "epochs": 3}
    db.models.insert_many([
        {**local, "id": "stale", "status": "training", "heartbeat_at": _ago(10), "created_at": _ago(20)},
        {**local, "id": "fresh", "status": "training", "heartbeat_at": _ago(1), "created_at": _ago(20)},
        {**local, "id": "exhausted", "status": "training", "heartbeat_at": _ago(10), "created_at": _ago(20), "attempts": 3},
        {**local, "id": "remote", "status": "training", "source": "server", "heartbeat_at": _ago(10), "created_at": _ago(20)},
        {**local, "id": "waiting", "status": "queued", "task_id": "t", "created_at": _ago(60)},
        {**local, "id": "orphan", "status": "queued", "created_at": _ago(10)},
    ])
    db.videos.insert_one({"id": "vid", "status": "processing", "heartbeat_at": _ago(10), "created_at": _ago(20)})
    db.batch_jobs.insert_one({"id": "bj", "type": "auto_label", "status": "processing", "created_at": _ago(20)})  # never beat

    assert reconcile_stale_jobs() == {"requeued": 4, "failed": 1}
    names = sorted((n, a[0]) for n, a, q, t in sent)
    assert names == [("jobs.batch_autolabel", "bj"), ("jobs.extract_frames", "vid"), ("jobs.train_yolo", "orphan"), ("jobs.train_yolo", "stale")]
    assert db.models.find_one({"id": "exhausted"})["status"] == "failed"
    for untouched in ("fresh", "remote", "waiting"):
        assert db.models.find_one({"id": untouched}).get("attempts") is None
    assert db.models.find_one({"id": "stale"})["attempts"] == 1
    # a second pass right away finds nothing: the claim refreshed heartbeat_at
    sent.clear()
    assert reconcile_stale_jobs() == {"requeued": 0, "failed": 0} and not sent


def test_worker_can_import_server_after_celery_resets_sys_path(monkeypatch):
    """Celery restores sys.path after loading the app (dropping the cwd), and tasks lazily import `server`.
    With the backend dir gone from sys.path, _server() must put it back."""
    monkeypatch.setattr(sys, "path", [p for p in sys.path if Path(p).resolve() != tasks.BACKEND_DIR])
    assert str(tasks.BACKEND_DIR) not in sys.path
    assert tasks._server().__name__ == "server"
    assert str(tasks.BACKEND_DIR) in sys.path
