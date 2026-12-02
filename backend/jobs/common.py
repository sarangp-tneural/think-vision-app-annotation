"""Helpers shared by the job tasks and the API endpoints that enqueue them."""
import asyncio
import logging
import os
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

# A running job must touch its doc at least this often; reconcile treats older ones as orphaned.
STALE_AFTER_SECONDS = int(os.environ.get("JOB_STALE_SECONDS", "300"))
MAX_ATTEMPTS = 3
# CELERY_EAGER=1 (or JOB_MODE=inline): run jobs inside the API process, no Redis or worker needed.
def inline_jobs() -> bool:  # read per call: .env is loaded after this module is imported
    return os.environ.get("CELERY_EAGER") == "1" or os.environ.get("JOB_MODE") == "inline"


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def open_sync_db():
    """(client, db) on a fresh sync PyMongo client. Callers close the client."""
    from pymongo import MongoClient
    client = MongoClient(os.environ["MONGO_URL"])
    return client, client[os.environ["DB_NAME"]]


def make_beat(coll, doc_id: str, every: float = 30.0):
    """A throttled `beat()` that stamps heartbeat_at on a job doc: proof the job is alive."""
    last = [0.0]

    def beat(force: bool = False):
        t = time.monotonic()
        if force or t - last[0] >= every:
            last[0] = t
            try:
                coll.update_one({"id": doc_id}, {"$set": {"heartbeat_at": now_iso()}})
            except Exception:
                pass
    return beat


def run_coroutine(coro):
    """Run a coroutine to completion from sync code, even when this thread already has a running loop
    (eager mode inside a request). A private thread gets its own loop."""
    with ThreadPoolExecutor(max_workers=1) as ex:
        return ex.submit(asyncio.run, coro).result()


async def enqueue(task, args: list, queue: str, db, coll: str, doc_id: str):
    """Send a job to the worker and remember its Celery id on the job doc (so queued jobs can be revoked).
    If the broker is unreachable the job is marked failed and a 503 is raised, rather than leaving a doc
    that says 'queued' forever."""
    from fastapi import HTTPException
    task_id = str(uuid.uuid4())
    await db[coll].update_one({"id": doc_id}, {"$set": {"task_id": task_id, "queued_at": now_iso(), "heartbeat_at": now_iso()}})
    try:
        if inline_jobs():
            # No Redis/worker: run the task in a background thread of this API process, like before Celery.
            threading.Thread(target=task.apply, kwargs={"args": args, "task_id": task_id}, daemon=True).start()
        else:
            await asyncio.to_thread(task.apply_async, args=args, queue=queue, task_id=task_id)
    except Exception as e:
        logger.error(f"Could not enqueue {task.name} for {doc_id}: {e}")
        await db[coll].update_one({"id": doc_id}, {"$set": {"status": "failed", "error": "Job queue unavailable"}})
        raise HTTPException(status_code=503, detail="Job queue unavailable. Please try again shortly.")
    return task_id


def enqueue_sync(task, args: list, queue: str, coll, doc_id: str):
    """Same as enqueue(), for sync callers (the reconciler)."""
    task_id = str(uuid.uuid4())
    coll.update_one({"id": doc_id}, {"$set": {"task_id": task_id, "queued_at": now_iso()}})
    task.apply_async(args=args, queue=queue, task_id=task_id)
    return task_id


def revoke(task_id):
    """Best-effort: drop a still-queued Celery task. Redis being down must not block a cancel."""
    if not task_id or inline_jobs():
        return
    try:
        from celery_app import celery
        celery.control.revoke(task_id)
    except Exception as e:
        logger.warning(f"revoke({task_id}) failed: {e}")
