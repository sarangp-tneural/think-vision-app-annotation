import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from sqlalchemy import and_, exists, func, not_, or_, select
from sqlalchemy.orm import Session

from .. import control, liveness, person_store, rtsp, storage, stills, worker
from ..orphans import settle_orphan
from ..recording import start_recording
from ..config import settings
from ..db import get_db
from ..deps import current_user, get_project, get_video, media_user
from ..models import Camera, Mark, RecordingGroup, Project, SakshiResult, User, Video, now
from ..sql import sakshi_has_value
from ..schemas import LinesIn, RoiIn, RtspIn, RtspPreviewIn, VideoFileRemovedOut, VideoListOut, VideoOut, VideoPatch

router = APIRouter(tags=["videos"])


STATUSES = ("ready", "connecting", "recording", "processing", "partial", "failed")
BUSY = ("connecting", "recording", "processing")
ACTIVE = ("connecting", "recording")  # still being recorded, or waiting for the camera
StatusT = Literal["ready", "connecting", "recording", "processing", "partial", "failed"]


def with_summary(db: Session, videos: list[Video]) -> list[VideoOut]:
    """VideoOut for each video, with its mark counts and whether a Sakshi result was entered (two small grouped queries)."""
    outs = [VideoOut.model_validate(v) for v in videos]
    if not outs:
        return outs
    by_id = {o.id: o for o in outs}
    ids = list(by_id)
    for vid, direction, type_id, n in db.execute(
        select(Mark.video_id, Mark.direction, Mark.marking_type_id, func.count()).where(Mark.video_id.in_(ids))
        .group_by(Mark.video_id, Mark.direction, Mark.marking_type_id)
    ):
        o = by_id[vid]
        o.mark_total += n
        if direction == "in":
            o.mark_in += n
        elif direction == "out":
            o.mark_out += n
        if type_id is not None:
            o.mark_types[str(type_id)] = o.mark_types.get(str(type_id), 0) + n
    for (vid,) in db.execute(select(SakshiResult.video_id).where(SakshiResult.video_id.in_(ids), sakshi_has_value())):
        by_id[vid].sakshi_entered = True
    for o in outs:
        if o.video_removed_at is None:
            size = storage.dir_size(storage.video_path(o.id))
            o.disk_bytes = size or None
    group_ids = {o.group_id for o in outs if o.group_id}
    if group_ids:
        # the whole group is on air from the moment its last camera connected
        starts = db.execute(select(Video.group_id, func.max(Video.started_at)).where(Video.group_id.in_(group_ids)).group_by(Video.group_id))
        common = {gid: t for gid, t in starts if t is not None}
        info = {}
        for g in db.scalars(select(RecordingGroup).where(RecordingGroup.id.in_(group_ids))):
            n = db.scalar(select(func.count()).select_from(Video).where(Video.group_id == g.id))
            # the number counts this group's recordings in the project in order (same saved group, or all unnamed ones)
            same = RecordingGroup.name == g.name if g.name else RecordingGroup.name.is_(None)
            no = db.scalar(select(func.count()).select_from(RecordingGroup).where(RecordingGroup.project_id == g.project_id, same, RecordingGroup.id <= g.id))
            info[g.id] = (g.name, n, no, g.created_at, g.area, g.same_event)
        for o in outs:
            name, n, no, at, area, same = info.get(o.group_id, (None, None, None, None, None, False))
            o.group_area, o.group_same_event = area, same
            o.group_name, o.group_size, o.group_no, o.group_at = name or "Together", n, no, at
            t0, mine = _utc(common.get(o.group_id)), _utc(o.started_at)
            if t0 and mine:
                o.sync_offset_s = max(0.0, (t0 - mine).total_seconds())
    cam_ids = {o.camera_id for o in outs if o.camera_id}
    if cam_ids:
        names = dict(db.execute(select(Camera.id, Camera.name).where(Camera.id.in_(cam_ids))).all())
        for o in outs:
            o.camera_name = names.get(o.camera_id)
    return outs


def _utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


def _like(text: str) -> str:
    """Escape LIKE wildcards so a search for '50%' matches the text, not everything."""
    return "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


@router.get("/projects/{project_id}/videos", response_model=VideoListOut)
def list_videos(
    project_id: int,
    q: str | None = Query(None, max_length=100),
    status: list[StatusT] = Query(default=[]),
    source: Literal["upload", "rtsp"] | None = None,
    progress: Literal["not_started", "counting", "compared"] | None = None,
    added_from: datetime | None = None,
    added_to: datetime | None = None,
    video: Literal["available", "removed"] | None = None,
    sort: Literal["newest", "oldest", "name", "duration", "size"] = "newest",
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=100),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    """Videos of a project with search, filters, sort and paging. A constant number of queries however many videos exist."""
    get_project(db, user, project_id)
    added_from, added_to = _utc(added_from), _utc(added_to)
    if added_from and added_to and added_from > added_to:
        raise HTTPException(422, "added_from must not be after added_to")

    marks = select(Mark.video_id.label("vid"), func.count().label("n")).group_by(Mark.video_id).subquery()
    sakshi = select(SakshiResult.video_id.label("vid")).where(sakshi_has_value()).subquery()
    n_marks = func.coalesce(marks.c.n, 0)
    compared = sakshi.c.vid.isnot(None)

    def joined(stmt):
        return stmt.select_from(Video).outerjoin(marks, marks.c.vid == Video.id).outerjoin(sakshi, sakshi.c.vid == Video.id)

    def conditions(with_status: bool):
        c = [Video.project_id == project_id]
        if q and q.strip():
            c.append(Video.name.ilike(_like(q.strip()), escape="\\"))
        if with_status and status:
            c.append(Video.status.in_(status))
        if source:
            c.append(Video.source == source)
        if progress == "compared":
            c.append(compared)
        elif progress == "counting":
            c.append(and_(n_marks > 0, not_(compared)))
        elif progress == "not_started":
            c.append(and_(n_marks == 0, not_(compared)))
        if video == "available":
            c.append(Video.video_removed_at.is_(None))
        elif video == "removed":
            c.append(Video.video_removed_at.isnot(None))
        if added_from:
            c.append(Video.created_at >= added_from)
        if added_to:
            c.append(Video.created_at <= added_to)
        return c

    total = db.scalar(joined(select(func.count(Video.id))).where(*conditions(True))) or 0

    counts = {s: 0 for s in STATUSES}
    for st, n in db.execute(joined(select(Video.status, func.count())).where(*conditions(False)).group_by(Video.status)):
        counts[st] = n
    status_counts = {"all": sum(counts.values()), **counts}

    busy = bool(db.scalar(select(exists().where(Video.project_id == project_id, Video.status.in_(BUSY)))))

    order = {
        "newest": (Video.created_at.desc(), Video.id.desc()),
        "oldest": (Video.created_at.asc(), Video.id.asc()),
        "name": (func.lower(Video.name).asc(), Video.id.asc()),
        "duration": (Video.duration_s.desc().nulls_last(), Video.id.desc()),
        # biggest first; videos whose file is already deleted take no space, so they go last
        "size": (Video.video_removed_at.is_(None).desc(), Video.file_size.desc().nulls_last(), Video.id.desc()),
    }[sort]
    rows = list(db.scalars(joined(select(Video)).where(*conditions(True)).order_by(*order)
                           .limit(page_size).offset((page - 1) * page_size)).all())
    return VideoListOut(items=with_summary(db, rows), total=total, page=page, page_size=page_size,
                        status_counts=status_counts, busy=busy)


@router.post("/projects/{project_id}/videos/upload", response_model=VideoOut, status_code=201)
async def upload_video(project_id: int, file: UploadFile = File(...), recorded_at: str | None = Form(None),
                       db: Session = Depends(get_db), user: User = Depends(current_user)):
    get_project(db, user, project_id)
    started = None
    if recorded_at:  # when the footage really started (an ISO time with a zone); a bad value is refused before the big upload is read
        try:
            started = VideoPatch(started_at=datetime.fromisoformat(recorded_at.replace("Z", "+00:00"))).started_at
        except ValueError as e:
            raise HTTPException(422, f"recorded_at: {e}") from None
    ext = storage.check_upload_name(file.filename or "")
    storage.ensure_disk_space(0)
    v = Video(project_id=project_id, name=Path(file.filename).name[:255], source="upload", status="processing", started_at=started)
    db.add(v)
    db.flush()
    try:
        dest = storage.video_dir(v.id) / f"original{ext}"
        size = await storage.save_upload(file, dest)
    except BaseException:
        db.rollback()
        shutil.rmtree(storage.video_dir(v.id), ignore_errors=True)
        raise
    v.file_path = str(dest)
    v.file_size = size
    worker.mark_queued(v)
    db.commit()
    worker.enqueue(worker.process_upload, v.id)
    db.refresh(v)
    return v


@router.post("/projects/{project_id}/videos/rtsp", response_model=VideoOut, status_code=201)
def record_video(project_id: int, body: RtspIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    get_project(db, user, project_id)
    return start_recording(db, project_id=project_id, url=body.url.strip(), minutes=body.minutes, name=body.name)


@router.post("/projects/{project_id}/rtsp/preview")
def rtsp_preview(project_id: int, body: RtspPreviewIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """A single JPEG frame so the user can see the camera before recording. The link is in the body, never the URL."""
    get_project(db, user, project_id)
    url = body.url.strip()
    if err := rtsp.validate_rtsp_url(url):
        raise HTTPException(422, err)
    try:
        jpeg = rtsp.grab_frame(url)
    except RuntimeError as e:
        raise HTTPException(502, rtsp.scrub(str(e), url))
    return Response(jpeg, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.post("/videos/{video_id}/stop", response_model=VideoOut)
def stop_recording(video_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Ask the worker to stop an RTSP recording now (or cancel its attempt to connect). The video recorded so far is kept."""
    return stop_video(db, get_video(db, user, video_id))


def stop_video(db: Session, v: Video) -> Video:
    if v.status not in ACTIVE:
        raise HTTPException(409, "This video is not recording")
    control.request_stop(v.id)
    live = liveness.live_among([v.id], worker.celery)
    if live is not None and v.id not in live:
        # nothing is recording it (its worker was restarted or crashed): there is nobody to read the stop flag, so finish it here
        settle_orphan(db, v)
        db.refresh(v)
    return v


@router.post("/videos/{video_id}/convert", response_model=VideoOut)
def convert_video(video_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Convert this video to H.264 (at most 1280 px wide), for when its own format (e.g. HEVC) does not play in a browser.
    It waits for its turn on the media worker; if the conversion fails the video stays as it was."""
    v = get_video(db, user, video_id)
    if v.video_removed_at is not None or not v.file_path:
        raise HTTPException(410, "The video file was deleted")
    if v.status not in ("ready", "partial"):
        raise HTTPException(409, "Wait until the video is saved")
    if v.playback_vcodec == "h264":
        raise HTTPException(409, "This video is already H.264")
    previous = v.status
    v.status = "processing"
    worker.mark_queued(v)
    db.commit()
    worker.convert_to_h264.delay(v.id, previous)
    db.refresh(v)
    return with_summary(db, [v])[0]


@router.get("/videos/{video_id}", response_model=VideoOut)
def get_video_ep(video_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    return with_summary(db, [get_video(db, user, video_id)])[0]


@router.patch("/videos/{video_id}", response_model=VideoOut)
def patch_video(video_id: int, body: VideoPatch, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Set (or clear) when the video really started. The real time of every saved person picture of it follows."""
    v = get_video(db, user, video_id)
    if "started_at" in body.model_fields_set:
        if v.source == "rtsp" and v.started_at is not None and body.started_at is None:
            raise HTTPException(409, "A recording knows when it started; it cannot be cleared")
        v.started_at = body.started_at
        person_store.refresh_clock(db, v)
    db.commit()
    return with_summary(db, [v])[0]


@router.put("/videos/{video_id}/lines", response_model=VideoOut)
def put_video_lines(video_id: int, body: LinesIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Replace this video's lines (the camera and other videos are not touched)."""
    v = get_video(db, user, video_id)
    v.lines = [ln.model_dump(exclude_none=True) for ln in body.lines]
    db.commit()
    return with_summary(db, [v])[0]


def _stills_path(v: Video) -> Path:
    if v.video_removed_at is not None:
        raise HTTPException(410, "The video file was deleted")
    if v.status not in ("ready", "partial") or not v.playback_path:
        raise HTTPException(409, "Video is not ready")
    return storage.video_path(v.id) / stills.FILE_NAME


def _start_stills(video_id: int) -> None:
    control.stills_start(video_id)
    worker.enqueue(worker.analyze_stills, video_id)


@router.put("/videos/{video_id}/roi", response_model=VideoOut)
def put_video_roi(video_id: int, body: RoiIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Set (or clear) the focus area. If the still moments were already found (or are being found) they are redone with it;
    otherwise it is just saved and used the next time they are found."""
    v = get_video(db, user, video_id)
    v.roi = body.roi.model_dump() if body.roi else None
    db.commit()
    if v.status in ("ready", "partial") and v.video_removed_at is None:
        f = storage.video_path(v.id) / stills.FILE_NAME
        if f.exists() or control.stills_running(v.id):
            f.unlink(missing_ok=True)  # the old result no longer fits
            _start_stills(v.id)
    return with_summary(db, [v])[0]


@router.get("/videos/{video_id}/keyframes")
def get_keyframes(video_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """{"state": "none" | "running" | "failed" | "ready"}, plus the moments (see stills.py) when ready."""
    v = get_video(db, user, video_id)
    data = stills.load(_stills_path(v))
    if control.stills_running(v.id):
        return {"state": "running"}
    if data is not None:
        return {"state": "ready", **data}
    return {"state": "failed" if control.stills_failed(v.id) else "none"}


@router.post("/videos/{video_id}/keyframes", status_code=202)
def find_keyframes(video_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Start finding the still moments of this video (nothing does this automatically). No-op if it is already running."""
    v = get_video(db, user, video_id)
    _stills_path(v)
    if not db.get(Project, v.project_id).still_moments:
        raise HTTPException(409, "Still moments are turned off for this project (Project settings)")
    if not control.stills_running(v.id):
        _start_stills(v.id)
    return {"state": "running"}


@router.post("/videos/{video_id}/keyframes/cancel", status_code=204)
def cancel_keyframes(video_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Stop a running analysis. The video and any earlier result are untouched."""
    v = get_video(db, user, video_id)
    control.stills_clear(v.id)


@router.get("/videos/{video_id}/stream")
def stream(video_id: int, db: Session = Depends(get_db), user: User = Depends(media_user)):
    v = get_video(db, user, video_id)
    if v.video_removed_at is not None:
        raise HTTPException(410, "The video file was deleted")
    if not v.playback_path or not Path(v.playback_path).exists():
        raise HTTPException(409, "Video is not ready")
    return FileResponse(v.playback_path, media_type="video/mp4")  # Starlette handles Range


def pick_video_file(v: Video, kind: str) -> tuple[Path, str]:
    """The file to hand out (path, download name). 'original' falls back to the playable copy if the original is gone."""
    if v.video_removed_at is not None:
        raise HTTPException(410, "The video file was deleted")
    path = None
    for cand in ((v.file_path, v.playback_path) if kind == "original" else (v.playback_path,)):
        if cand and Path(cand).is_file():
            path = Path(cand)
            break
    if path is None:
        raise HTTPException(409, "Video file is not available")
    stem = re.sub(r'[^\w.\- ]+', "_", Path(v.name or "").stem).strip(" ._") or f"video-{v.id}"
    return path, f"{stem}{path.suffix}"


@router.get("/videos/{video_id}/download")
def download(video_id: int, kind: Literal["original", "playback"] = "original",
             db: Session = Depends(get_db), user: User = Depends(media_user)):
    """Download the video file as an attachment: the original upload/recording, or the browser-playable copy."""
    path, name = pick_video_file(get_video(db, user, video_id), kind)
    return FileResponse(path, media_type="video/mp4" if path.suffix.lower() == ".mp4" else "application/octet-stream",
                        filename=name)


@router.delete("/videos/{video_id}/file", response_model=VideoFileRemovedOut)
def remove_video_file(video_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Delete only the video FILES (original and playable copy) to free disk space. The row, marks, Sakshi result and all
    details stay. Cannot be undone. The files go first: if that fails the database is left untouched, so a retry can finish."""
    v = get_video(db, user, video_id)
    if v.video_removed_at is not None:
        raise HTTPException(409, "The video file was already deleted")
    if v.status not in ("ready", "partial", "failed"):
        raise HTTPException(409, "Wait until the video is saved, or stop the recording first")
    try:
        freed = storage.remove_video_files(db, v)
    except OSError as e:
        raise HTTPException(500, f"Could not delete the video file: {e.strerror or e}") from None
    return VideoFileRemovedOut(video=with_summary(db, [v])[0], freed_bytes=freed)


@router.delete("/videos/{video_id}", status_code=204)
def delete_video(video_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    delete_video_row(db, get_video(db, user, video_id))


def delete_video_row(db: Session, v: Video) -> None:
    """The deletion itself: 409 while the video is really being recorded."""
    if v.status in ACTIVE:
        live = liveness.live_among([v.id], worker.celery)
        if live is None or v.id in live:
            raise HTTPException(409, "Cannot delete while recording. Stop it first.")
        control.clear_stop(v.id)  # a recording row nothing is recording any more can be removed
    vid = v.id
    db.delete(v)
    db.commit()
    shutil.rmtree(settings.data_dir / "videos" / str(vid), ignore_errors=True)
