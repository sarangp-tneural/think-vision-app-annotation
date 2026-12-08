"""Crash recovery for jobs whose worker died.

A job doc in a running state ('preparing'/'training'/'processing') is refreshed every <=30s via heartbeat_at.
If it hasn't been for STALE_AFTER_SECONDS its worker is gone (kill -9, OOM, host reboot), and Redis won't
redeliver the message for up to the 24h visibility timeout. So we re-enqueue it here, at most MAX_ATTEMPTS
times, then mark it failed. Also adopts docs left 'queued' with no task id (the API died between inserting
the doc and enqueueing it).

Does not touch: remote (SSH) training (its models carry a `source` field), dataset imports, deploy pipelines.
Queued jobs that DO have a task id are left alone: they are legitimately waiting behind a busy GPU.
"""
import logging
from datetime import datetime, timedelta, timezone

from jobs.common import MAX_ATTEMPTS, STALE_AFTER_SECONDS, enqueue_sync, now_iso, open_sync_db

logger = logging.getLogger(__name__)


def _specs():
    from jobs import tasks
    return [
        # coll, running statuses, extra filter, task, queue, args-from-doc
        ("models", ["preparing", "training"], {"type": "real", "source": {"$exists": False}}, tasks.train_yolo, "gpu",
         lambda d: [d["id"], d["project_id"], d["model_arch"], d["epochs"], d.get("version_id")]),
        ("videos", ["processing"], {}, tasks.extract_frames, "media", lambda d: [d["id"]]),
        ("batch_jobs", ["processing"], {"type": "auto_label"}, tasks.batch_autolabel, "gpu", lambda d: [d["id"]]),
    ]


def reconcile_stale_jobs(now=None) -> dict:
    now = now or datetime.now(timezone.utc)
    cutoff = (now - timedelta(seconds=STALE_AFTER_SECONDS)).isoformat()
    out = {"requeued": 0, "failed": 0}
    client, db = open_sync_db()
    try:
        for coll_name, running, extra, task, queue, args_of in _specs():
            coll = db[coll_name]
            stale_running = {**extra, "status": {"$in": running}, "$or": [
                {"heartbeat_at": {"$lt": cutoff}},
                {"heartbeat_at": {"$exists": False}, "created_at": {"$lt": cutoff}},
            ]}
            orphan_queued = {**extra, "status": "queued", "task_id": {"$exists": False}, "created_at": {"$lt": cutoff}}
            for flt in (stale_running, orphan_queued):
                for d in list(coll.find(flt)):
                    # Atomic claim: only one reconciler wins, and the fresh heartbeat hides it from the next pass.
                    claimed = coll.update_one(
                        {"id": d["id"], "status": d["status"], "heartbeat_at": d.get("heartbeat_at")} if "heartbeat_at" in d
                        else {"id": d["id"], "status": d["status"], "heartbeat_at": {"$exists": False}},
                        {"$set": {"heartbeat_at": now_iso()}, "$inc": {"attempts": 1}},
                    )
                    if claimed.modified_count != 1:
                        continue
                    if int(d.get("attempts", 0)) + 1 > MAX_ATTEMPTS:
                        coll.update_one({"id": d["id"]}, {"$set": {"status": "failed", "error": "Worker lost"}})
                        out["failed"] += 1
                        logger.warning(f"{coll_name}/{d['id']}: giving up after {MAX_ATTEMPTS} attempts")
                        continue
                    try:
                        enqueue_sync(task, args_of(d), queue, coll, d["id"])
                        out["requeued"] += 1
                        logger.warning(f"{coll_name}/{d['id']}: stale ({d['status']}), re-enqueued")
                    except Exception as e:
                        logger.error(f"{coll_name}/{d['id']}: re-enqueue failed: {e}")
    finally:
        client.close()
    return out
