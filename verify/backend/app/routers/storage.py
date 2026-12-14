"""Storage & Cleanup: what the video files use, and a safe way to delete them to get disk space back.
Only the FILES are deleted: the video row, its marks, the Sakshi result and the people pictures stay."""
import shutil
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from .. import storage
from ..config import settings
from ..db import get_db
from ..deps import current_user, get_project
from ..models import Mark, PersonCrop, Project, SakshiResult, User, Video
from ..schemas import CleanPreviewOut, RemoveFilesIn, RemoveFilesOut, StorageProjectOut, StorageSummaryOut, StorageVideoOut, StorageVideosOut
from ..sql import sakshi_has_value
from .videos import with_summary

router = APIRouter(prefix="/storage", tags=["storage"])
PAGE = 50
SETTLED = ("ready", "partial", "failed")  # a recording or conversion in progress is never touched
has_marks = exists().where(Mark.video_id == Video.id)
has_result = exists().where(SakshiResult.video_id == Video.id, sakshi_has_value())
recorded = func.coalesce(Video.started_at, Video.created_at)


def _own_projects(db: Session, user: User, project_id: int | None = None) -> dict[int, Project]:
    if project_id is not None:
        p = get_project(db, user, project_id)  # 404 when it is not the user's
        return {p.id: p}
    return {p.id: p for p in db.scalars(select(Project).where(Project.owner_id == user.id).order_by(func.lower(Project.name)))}


def _with_files(pids: list[int]):
    return select(Video).where(Video.project_id.in_(pids), Video.video_removed_at.is_(None), Video.status.in_(SETTLED))


def _items(db: Session, videos: list[Video], names: dict[int, str]) -> list[StorageVideoOut]:
    people = set(db.scalars(select(PersonCrop.video_id).where(PersonCrop.video_id.in_([v.id for v in videos])).distinct())) if videos else set()
    out = []
    for o, v in zip(with_summary(db, videos), videos):
        tags = [t for t, on in (("no_marks", o.mark_total == 0), ("no_result", not o.sakshi_entered), ("has_people", v.id in people)) if on]
        out.append(StorageVideoOut(id=v.id, name=v.name, project_id=v.project_id, project_name=names.get(v.project_id, ""), source=v.source, status=v.status,
                                   recorded_at=v.started_at or v.created_at, disk_bytes=o.disk_bytes or 0, mark_total=o.mark_total,
                                   sakshi_entered=o.sakshi_entered, has_people=v.id in people, tags=tags))
    return out


@router.get("/summary", response_model=StorageSummaryOut)
def get_summary(db: Session = Depends(get_db), user: User = Depends(current_user)):
    projects = _own_projects(db, user)
    per: dict[int, list[int]] = {pid: [0, 0] for pid in projects}  # [videos, bytes]
    for v in db.scalars(_with_files(list(projects))):
        size = storage.dir_size(storage.video_path(v.id))
        if size:
            per[v.project_id][0] += 1
            per[v.project_id][1] += size
    settings.data_dir.mkdir(parents=True, exist_ok=True)  # a fresh install has no data folder yet
    usage = shutil.disk_usage(settings.data_dir)
    mine = sum(b for _, b in per.values())
    return StorageSummaryOut(total_bytes=usage.total, used_bytes=usage.used, free_bytes=usage.free, min_free_bytes=settings.min_free_disk_bytes,
                             low=usage.free < settings.min_free_disk_bytes * 2, user_videos_bytes=mine, other_bytes=max(0, usage.used - mine),
                             projects=[StorageProjectOut(id=pid, name=p.name, videos=per[pid][0], bytes=per[pid][1], cleanup_days=p.cleanup_days) for pid, p in projects.items()])


@router.get("/videos", response_model=StorageVideosOut)
def list_videos(project_id: int | None = None, sort: Literal["oldest", "newest", "largest"] = "oldest", q: str = "",
                tag: Literal["", "no_marks", "no_result", "safe"] = "", page: int = Query(1, ge=1),
                db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Videos that still have files, oldest first by default. `tag`: no_marks / no_result (nothing counted or no Sakshi result yet)
    or safe (counted AND has a Sakshi result: the ones it is least risky to clear)."""
    projects = _own_projects(db, user, project_id)
    base = _with_files(list(projects))
    if q.strip():
        base = base.where(Video.name.ilike(f"%{q.strip()}%"))
    if tag == "no_marks":
        base = base.where(~has_marks)
    elif tag == "no_result":
        base = base.where(~has_result)
    elif tag == "safe":
        base = base.where(has_marks, has_result)
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    order = {"oldest": (recorded.asc(), Video.id.asc()), "newest": (recorded.desc(), Video.id.desc()),
             "largest": (Video.file_size.desc().nulls_last(), Video.id.desc())}[sort]
    rows = list(db.scalars(base.order_by(*order).limit(PAGE).offset((page - 1) * PAGE)))
    items = _items(db, rows, {pid: p.name for pid, p in projects.items()})
    all_bytes = sum(storage.dir_size(storage.video_path(v.id)) for v in db.scalars(base)) if total <= 2000 else sum(i.disk_bytes for i in items)
    return StorageVideosOut(items=items, total=total, page=page, page_size=PAGE, total_bytes=all_bytes)


@router.post("/remove-files", response_model=RemoveFilesOut)
def remove_files(body: RemoveFilesIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Delete the video files of many videos at once. A video that cannot be cleared (not yours, still recording or being saved,
    already cleared, a file that would not delete) is skipped with the reason; the rest still go."""
    mine = {p.id for p in _own_projects(db, user).values()}
    removed: list[int] = []
    skipped: list[dict] = []
    freed = 0
    for vid in dict.fromkeys(body.video_ids):
        v = db.get(Video, vid)
        if v is None or v.project_id not in mine:
            skipped.append({"id": vid, "reason": "Not found"})
        elif v.video_removed_at is not None:
            skipped.append({"id": vid, "reason": "The file was already deleted"})
        elif v.status not in SETTLED:
            skipped.append({"id": vid, "reason": "Still recording or being saved"})
        else:
            try:
                freed += storage.remove_video_files(db, v)
                removed.append(vid)
            except OSError as e:
                db.rollback()
                skipped.append({"id": vid, "reason": f"Could not delete: {e.strerror or e}"})
    return RemoveFilesOut(freed_bytes=freed, removed=removed, skipped=skipped)


@router.get("/clean-preview", response_model=CleanPreviewOut)
def clean_preview(project_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """What the project's cleanup rule would delete now: files older than `cleanup_days` of videos that HAVE marks (an uncounted
    video is never offered). Nothing is deleted here; the page deletes with remove-files after the user confirms."""
    projects = _own_projects(db, user, project_id)
    p = projects[project_id]
    if not p.cleanup_days:
        return CleanPreviewOut(days=None, items=[], total_bytes=0)
    cutoff = datetime.now(timezone.utc) - timedelta(days=p.cleanup_days)
    rows = list(db.scalars(_with_files([project_id]).where(recorded < cutoff, has_marks).order_by(recorded.asc(), Video.id.asc())))
    items = _items(db, rows, {project_id: p.name})
    return CleanPreviewOut(days=p.cleanup_days, items=items, total_bytes=sum(i.disk_bytes for i in items))
