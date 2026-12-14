import copy

from cryptography.fernet import InvalidToken
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import control, liveness, rtsp, storage, worker
from ..orphans import settle_orphan
from ..db import get_db
from ..config import settings
from ..deps import current_user, get_camera, get_project
from ..models import Camera, CameraGroup, CameraGroupMember, RecordingGroup, User, Video
from ..recording import start_recording
from ..schemas import LastRunOut, CameraGroupIn, CameraGroupPatch, CameraGroupOut, CameraIn, CameraOut, CameraPatch, LinesIn, RecordCameraIn, RecordCamerasIn, RecordingGroupOut, RoiIn, VideoOut

router = APIRouter(tags=["cameras"])

MAX_CAMERAS_PER_PROJECT = 20
ACTIVE = ("connecting", "recording")
UNREADABLE = ("The saved link can't be read any more (the server's secret key changed). "
              "Edit the camera and enter the link again.")


def _checked(name: str | None = None, url: str | None = None, minutes: int | None = None) -> None:
    if url is not None and (err := rtsp.validate_rtsp_url(url)):
        raise HTTPException(422, err)
    if minutes is not None and (err := rtsp.validate_minutes(minutes)):
        raise HTTPException(422, err)
    if name is not None and not name.strip():
        raise HTTPException(422, "Give the camera a name")


def _name_taken(db: Session, project_id: int, name: str, except_id: int | None = None) -> bool:
    q = select(Camera.id).where(Camera.project_id == project_id, func.lower(Camera.name) == name.strip().lower())
    if except_id:
        q = q.where(Camera.id != except_id)
    return db.scalar(q) is not None


def _saved_link(c: Camera) -> str:
    try:
        return rtsp.decrypt_url(c.rtsp_url_enc)
    except InvalidToken:
        raise HTTPException(409, UNREADABLE) from None


def _out(db: Session, cams: list[Camera]) -> list[CameraOut]:
    outs = [CameraOut(id=c.id, project_id=c.project_id, name=c.name, rtsp_url_masked=c.rtsp_url_masked,
                      default_minutes=c.default_minutes, created_at=c.created_at, lines=c.lines or [], roi=c.roi, door=c.door or "both") for c in cams]
    if not outs:
        return outs
    by_id = {o.id: o for o in outs}
    ids = list(by_id)
    for cid, last in db.execute(select(Video.camera_id, func.max(func.coalesce(Video.started_at, Video.created_at)))
                                .where(Video.camera_id.in_(ids)).group_by(Video.camera_id)):
        by_id[cid].last_recorded_at = last
    for cid, vid, status, started, created, minutes, note, gid in db.execute(
        select(Video.camera_id, Video.id, Video.status, Video.started_at, Video.created_at, Video.rtsp_minutes, Video.status_reason, Video.group_id)
        .where(Video.camera_id.in_(ids), Video.status.in_(ACTIVE)).order_by(Video.id.desc())
    ):
        o = by_id[cid]
        o.recording_video_id, o.recording_status, o.recording_note = vid, status, note  # the oldest active one wins
        o.recording_started_at, o.recording_created_at, o.recording_minutes = started, created, minutes
        o.recording_group_id = gid
    return outs


@router.get("/projects/{project_id}/cameras", response_model=list[CameraOut])
def list_cameras(project_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    get_project(db, user, project_id)
    cams = list(db.scalars(select(Camera).where(Camera.project_id == project_id).order_by(func.lower(Camera.name))).all())
    return _out(db, cams)


@router.post("/projects/{project_id}/cameras", response_model=CameraOut, status_code=201)
def create_camera(project_id: int, body: CameraIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    get_project(db, user, project_id)
    url, name = body.url.strip(), body.name.strip()
    _checked(name, url, body.default_minutes)
    if (db.scalar(select(func.count(Camera.id)).where(Camera.project_id == project_id)) or 0) >= MAX_CAMERAS_PER_PROJECT:
        raise HTTPException(409, f"A project can have at most {MAX_CAMERAS_PER_PROJECT} cameras")
    if _name_taken(db, project_id, name):
        raise HTTPException(409, "A camera with this name already exists in the project")
    c = Camera(project_id=project_id, name=name, rtsp_url_enc=rtsp.encrypt_url(url), rtsp_url_masked=rtsp.mask_url(url),
               default_minutes=body.default_minutes, door=body.door)
    db.add(c)
    try:
        db.commit()
    except IntegrityError:  # two creates with the same name at once
        db.rollback()
        raise HTTPException(409, "A camera with this name already exists in the project") from None
    return _out(db, [c])[0]


@router.patch("/cameras/{camera_id}", response_model=CameraOut)
def patch_camera(camera_id: int, body: CameraPatch, db: Session = Depends(get_db), user: User = Depends(current_user)):
    c = get_camera(db, user, camera_id)
    url = body.url.strip() if body.url is not None else None
    name = body.name.strip() if body.name is not None else None
    _checked(name, url, body.default_minutes)
    if name is not None:
        if _name_taken(db, c.project_id, name, except_id=c.id):
            raise HTTPException(409, "A camera with this name already exists in the project")
        c.name = name
    if url is not None:  # no url = keep the saved link
        c.rtsp_url_enc, c.rtsp_url_masked = rtsp.encrypt_url(url), rtsp.mask_url(url)
    if body.default_minutes is not None:
        c.default_minutes = body.default_minutes
    if body.door is not None:
        c.door = body.door
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "A camera with this name already exists in the project") from None
    return _out(db, [c])[0]


@router.put("/cameras/{camera_id}/lines", response_model=CameraOut)
def put_camera_lines(camera_id: int, body: LinesIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Replace the camera's lines. Only recordings started afterwards get them; existing videos keep their own."""
    c = get_camera(db, user, camera_id)
    c.lines = [ln.model_dump(exclude_none=True) for ln in body.lines]
    db.commit()
    return _out(db, [c])[0]


@router.put("/cameras/{camera_id}/roi", response_model=CameraOut)
def put_camera_roi(camera_id: int, body: RoiIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Set (or clear) the focus area. Only recordings started afterwards get it; existing videos keep their own."""
    c = get_camera(db, user, camera_id)
    c.roi = body.roi.model_dump() if body.roi else None
    db.commit()
    return _out(db, [c])[0]


@router.delete("/cameras/{camera_id}", status_code=204)
def delete_camera(camera_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Recordings already made are kept (they just lose the link to the camera)."""
    db.delete(get_camera(db, user, camera_id))
    db.commit()


@router.post("/cameras/{camera_id}/record", response_model=VideoOut, status_code=201)
def record_camera(camera_id: int, body: RecordCameraIn | None = None, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """One click: record from the saved link, for `minutes` or the camera's saved length."""
    get_camera(db, user, camera_id)
    # lock the camera row so two quick clicks cannot both pass the "already recording" check
    c = db.scalar(select(Camera).where(Camera.id == camera_id).with_for_update())
    if db.scalar(select(Video.id).where(Video.camera_id == camera_id, Video.status.in_(ACTIVE))) is not None:
        db.rollback()
        raise HTTPException(409, "This camera is already recording")
    minutes = body.minutes if body and body.minutes is not None else c.default_minutes
    try:
        link = _saved_link(c)
        stamp = func.to_char(func.now(), "YYYY-MM-DD HH24:MI")  # name like "Entrance 2026-11-10 18:17"
        label = db.scalar(select(stamp))
        return start_recording(db, project_id=c.project_id, url=link, minutes=minutes, name=f"{c.name} {label}", camera_id=c.id,
                               lines=copy.deepcopy(c.lines or []), roi=copy.deepcopy(c.roi))
    except HTTPException:
        db.rollback()
        raise


@router.post("/cameras/{camera_id}/preview")
def camera_preview(camera_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """One JPEG frame from the saved camera, so you can check the view before recording."""
    c = get_camera(db, user, camera_id)
    link = _saved_link(c)
    try:
        jpeg = rtsp.grab_frame(link)
    except RuntimeError as e:
        raise HTTPException(502, rtsp.scrub(str(e), link)) from None
    return Response(jpeg, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.post("/projects/{project_id}/recordings/start", response_model=RecordingGroupOut, status_code=201)
def record_cameras_together(project_id: int, body: RecordCamerasIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Start several saved cameras at once. All or none: if one is busy or unreadable, nothing starts."""
    get_project(db, user, project_id)
    ids = sorted(set(body.camera_ids))
    if len(ids) < 2:
        raise HTTPException(422, "Pick at least two different cameras")
    # lock in id order so two group starts cannot wait on each other
    cams = db.scalars(select(Camera).where(Camera.id.in_(ids), Camera.project_id == project_id).order_by(Camera.id).with_for_update()).all()
    if len(cams) != len(ids):
        db.rollback()
        raise HTTPException(404, "Camera not found")
    busy = db.scalars(select(Video.camera_id).where(Video.camera_id.in_(ids), Video.status.in_(ACTIVE))).all()
    if busy:
        names = ", ".join(c.name for c in cams if c.id in set(busy))
        db.rollback()
        raise HTTPException(409, f"Already recording: {names}")
    minutes = body.minutes if body.minutes is not None else min(c.default_minutes for c in cams)
    try:
        links = {c.id: _saved_link(c) for c in cams}
        if err := rtsp.validate_minutes(minutes):
            raise HTTPException(422, err)
        storage.ensure_disk_space(len(cams) * minutes * settings.rtsp_bytes_per_minute)
        group = RecordingGroup(project_id=project_id, minutes=minutes, name=(body.name or "").strip() or None, area=(body.area or "").strip() or None, same_event=body.same_event,
                               source_group_id=db.scalar(select(CameraGroup.id).where(CameraGroup.id == body.camera_group_id, CameraGroup.project_id == project_id)) if body.camera_group_id else None)
        db.add(group)
        db.flush()
        label = db.scalar(select(func.to_char(func.now(), "YYYY-MM-DD HH24:MI")))
        videos = [start_recording(db, project_id=project_id, url=links[c.id], minutes=minutes, name=f"{c.name} {label}", camera_id=c.id,
                                  lines=copy.deepcopy(c.lines or []), roi=copy.deepcopy(c.roi), group_id=group.id, check_disk=False, commit=False)
                  for c in cams]
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    for v in videos:  # queue them back to back, only once every row is saved
        worker.enqueue(worker.record_rtsp, v.id)
    for v in videos:
        db.refresh(v)
    return RecordingGroupOut(id=group.id, videos=[VideoOut.model_validate(v) for v in videos])


@router.get("/recording-groups/{group_id}", response_model=RecordingGroupOut)
def get_recording_group(group_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """The videos recorded together in one go, so they can be opened side by side."""
    from .videos import with_summary  # videos.py imports the recorder; keep the import out of module load
    g = db.get(RecordingGroup, group_id)
    if not g:
        raise HTTPException(404, "Recording not found")
    get_project(db, user, g.project_id)
    vids = db.scalars(select(Video).where(Video.group_id == group_id).order_by(Video.id)).all()
    return RecordingGroupOut(id=g.id, videos=with_summary(db, list(vids)))


@router.post("/recording-groups/{group_id}/stop", response_model=RecordingGroupOut)
def stop_group(group_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Stop every camera of the group together (or cancel those still connecting). What was recorded so far is kept."""
    g = db.get(RecordingGroup, group_id)
    if not g:
        raise HTTPException(404, "Recording not found")
    get_project(db, user, g.project_id)
    vids = db.scalars(select(Video).where(Video.group_id == group_id).order_by(Video.id)).all()
    active = [v for v in vids if v.status in ACTIVE]
    if not active:
        raise HTTPException(409, "This recording is not running")
    for v in active:
        control.request_stop(v.id)
    live = liveness.live_among([v.id for v in active], worker.celery)
    if live is not None:
        for v in active:
            if v.id not in live:
                settle_orphan(db, v)
    for v in vids:
        db.refresh(v)
    return RecordingGroupOut(id=g.id, videos=[VideoOut.model_validate(v) for v in vids])


def _group_out(db: Session, groups: list[CameraGroup]) -> list[CameraGroupOut]:
    members: dict[int, list[int]] = {g.id: [] for g in groups}
    for gid, cid in db.execute(select(CameraGroupMember.group_id, CameraGroupMember.camera_id)
                               .where(CameraGroupMember.group_id.in_(list(members))).order_by(CameraGroupMember.camera_id)):
        members[gid].append(cid)
    # the newest together-recording of each saved group, with the videos that can be opened
    runs: dict[int, LastRunOut] = {}
    for r in db.scalars(select(RecordingGroup).where(RecordingGroup.source_group_id.in_(list(members))).order_by(RecordingGroup.id.desc())):
        if r.source_group_id in runs:
            continue
        ids = db.scalars(select(Video.id).where(Video.group_id == r.id, Video.status.in_(("ready", "partial")), Video.video_removed_at.is_(None)).order_by(Video.id)).all()
        runs[r.source_group_id] = LastRunOut(id=r.id, at=r.created_at, same_event=r.same_event, video_ids=list(ids))
    return [CameraGroupOut(id=g.id, name=g.name, area=g.area, same_event=g.same_event, camera_ids=members[g.id], last_run=runs.get(g.id)) for g in groups]


@router.get("/projects/{project_id}/camera-groups", response_model=list[CameraGroupOut])
def list_camera_groups(project_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    get_project(db, user, project_id)
    return _group_out(db, list(db.scalars(select(CameraGroup).where(CameraGroup.project_id == project_id).order_by(CameraGroup.name))))


@router.post("/projects/{project_id}/camera-groups", response_model=CameraGroupOut, status_code=201)
def create_camera_group(project_id: int, body: CameraGroupIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Save a set of cameras under a name, to record them together later with one click."""
    get_project(db, user, project_id)
    name, ids = body.name.strip(), sorted(set(body.camera_ids))
    if not name:
        raise HTTPException(422, "Give the group a name")
    if len(ids) < 2:
        raise HTTPException(422, "Pick at least two different cameras")
    if db.scalar(select(func.count()).select_from(Camera).where(Camera.id.in_(ids), Camera.project_id == project_id)) != len(ids):
        raise HTTPException(404, "Camera not found")
    if db.scalar(select(CameraGroup.id).where(CameraGroup.project_id == project_id, func.lower(CameraGroup.name) == name.lower())):
        raise HTTPException(409, "A group with this name already exists")
    g = CameraGroup(project_id=project_id, name=name, area=(body.area or "").strip() or None, same_event=body.same_event)
    db.add(g)
    db.flush()
    db.add_all(CameraGroupMember(group_id=g.id, camera_id=i) for i in ids)
    db.commit()
    return _group_out(db, [g])[0]


@router.patch("/camera-groups/{group_id}", response_model=CameraGroupOut)
def update_camera_group(group_id: int, body: CameraGroupPatch, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Rename a group and/or change which cameras are in it."""
    g = db.get(CameraGroup, group_id)
    if not g:
        raise HTTPException(404, "Group not found")
    get_project(db, user, g.project_id)
    if body.name is not None:
        name = body.name.strip()
        if not name:
            raise HTTPException(422, "Give the group a name")
        if db.scalar(select(CameraGroup.id).where(CameraGroup.project_id == g.project_id, CameraGroup.id != g.id, func.lower(CameraGroup.name) == name.lower())):
            raise HTTPException(409, "A group with this name already exists")
        g.name = name
    if body.area is not None:
        g.area = body.area.strip() or None
    if body.same_event is not None:
        g.same_event = body.same_event
    if body.camera_ids is not None:
        ids = set(body.camera_ids)
        if len(ids) < 2:
            raise HTTPException(422, "Pick at least two different cameras")
        if db.scalar(select(func.count()).select_from(Camera).where(Camera.id.in_(ids), Camera.project_id == g.project_id)) != len(ids):
            raise HTTPException(404, "Camera not found")
        db.query(CameraGroupMember).filter(CameraGroupMember.group_id == g.id).delete()
        db.add_all(CameraGroupMember(group_id=g.id, camera_id=i) for i in sorted(ids))
    db.commit()
    return _group_out(db, [g])[0]


@router.delete("/camera-groups/{group_id}", status_code=204)
def delete_camera_group(group_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    g = db.get(CameraGroup, group_id)
    if not g:
        raise HTTPException(404, "Group not found")
    get_project(db, user, g.project_id)
    db.delete(g)
    db.commit()
