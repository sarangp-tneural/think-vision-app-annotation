"""Celery application for long-running jobs (local training, video extraction, batch auto-label).

Run workers from backend/ (see scripts/run_worker.sh):
    celery -A celery_app worker -Q gpu   -c 1 -n gpu@%h
    celery -A celery_app worker -Q media -c 2 -n media@%h -B     # -B: the periodic stale-job reconciler

Job state lives in MongoDB (models / videos / batch_jobs), so no result backend is used.
"""
import os
from pathlib import Path

from celery import Celery
from celery.signals import worker_ready
from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent
load_dotenv(BACKEND_DIR / ".env")

REDIS_URL = os.environ.get("REDIS_URL", "redis://localhost:6379/0")

celery = Celery("thinkvision", broker=REDIS_URL, include=["jobs.tasks"])
celery.conf.update(
    task_default_queue="media",
    task_routes={
        "jobs.train_yolo": {"queue": "gpu"},
        "jobs.batch_autolabel": {"queue": "gpu"},
        "jobs.extract_frames": {"queue": "media"},
        "jobs.reconcile": {"queue": "media"},
    },
    task_acks_late=True,                 # message stays in Redis until the job finishes...
    task_reject_on_worker_lost=True,     # ...and is requeued if the worker process dies
    worker_prefetch_multiplier=1,        # a busy GPU worker must not hoard queued jobs
    task_ignore_result=True,
    # Redis redelivers unacked messages after this long. It must exceed the longest job, or a healthy
    # training run would be handed to a second worker. Crash recovery doesn't wait for it: see jobs/reconcile.py.
    broker_transport_options={"visibility_timeout": 24 * 3600},
    broker_connection_retry_on_startup=True,
    task_always_eager=os.environ.get("CELERY_EAGER") == "1",
    task_eager_propagates=False,
    beat_schedule={
        "reconcile-stale-jobs": {"task": "jobs.reconcile", "schedule": 60.0},
    },
)


@worker_ready.connect
def _reconcile_on_start(**_):
    """A restarted worker re-adopts jobs the previous process left half-done."""
    try:
        from jobs.reconcile import reconcile_stale_jobs
        reconcile_stale_jobs()
    except Exception:  # never stop a worker from starting
        import logging
        logging.getLogger(__name__).exception("startup reconcile failed")
