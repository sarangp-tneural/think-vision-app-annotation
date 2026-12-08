"""Celery tasks. Each is a thin, idempotent wrapper around the job body that lives in server.py.

`server` is imported lazily: importing it only builds the FastAPI app object (startup hooks run under an
ASGI server, not on import), and doing it inside the task keeps `celery_app` importable without the app's
heavy dependencies and avoids an import cycle (server -> routers -> jobs.tasks).

A task may be delivered more than once (worker crash, reconciler, Redis redelivery), so every wrapper first
checks the job doc and returns if the work is already finished or was cancelled.
"""
import importlib
import logging
import sys

from celery_app import BACKEND_DIR, celery
from jobs.common import now_iso, open_sync_db

logger = logging.getLogger(__name__)


def _server():
    """Import the app module inside a worker. Celery restores sys.path after loading the app (dropping the cwd it
    had added), so the backend directory must be pinned here, at the moment of use."""
    if str(BACKEND_DIR) not in sys.path:
        sys.path.insert(0, str(BACKEND_DIR))
    return importlib.import_module("server")

TRAIN_ACTIVE = ("queued", "preparing", "training")


@celery.task(name="jobs.train_yolo")
def train_yolo(model_id: str, project_id: str, model_arch: str, epochs: int, version_id=None):
    client, db = open_sync_db()
    try:
        m = db.models.find_one({"id": model_id}, {"status": 1, "cancel_requested": 1})
        if not m or m.get("status") not in TRAIN_ACTIVE:
            return  # deleted, finished, failed or cancelled while waiting in the queue
        if m.get("cancel_requested"):
            db.models.update_one({"id": model_id}, {"$set": {"status": "cancelled", "cancelled_at": now_iso()}})
            return
    finally:
        client.close()
    s = _server()
    s._train_yolo_sync(model_id, project_id, model_arch, epochs, version_id)


@celery.task(name="jobs.extract_frames")
def extract_frames(video_id: str):
    client, db = open_sync_db()
    try:
        v = db.videos.find_one({"id": video_id})
    finally:
        client.close()
    if not v or v.get("status") not in ("queued", "processing"):
        return
    s = _server()
    try:
        content, _ = s.get_object(v["storage_path"])
    except Exception as e:
        client, db = open_sync_db()
        try:
            db.videos.update_one({"id": video_id}, {"$set": {"status": "failed", "error": f"Could not load video: {e}"[:500]}})
        finally:
            client.close()
        return
    s._extract_frames_sync(
        content, video_id, v["project_id"], v.get("process_user_id") or v.get("user_id"),
        max(1, int(v.get("interval_frames") or 30)), v.get("interval_seconds"),
    )


@celery.task(name="jobs.batch_autolabel")
def batch_autolabel(job_id: str):
    s = _server()
    s._batch_autolabel_sync(job_id)


@celery.task(name="jobs.reconcile")
def reconcile():
    from jobs.reconcile import reconcile_stale_jobs
    return reconcile_stale_jobs()
