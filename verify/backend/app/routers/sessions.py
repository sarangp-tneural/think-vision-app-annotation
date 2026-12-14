"""Counting sessions: cameras counted together, saved in the project so the work can be continued later."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import sessions as sess
from ..db import get_db
from ..deps import current_user, get_project, get_video
from ..models import Camera, CountingSession, CountingSessionVideo, Mark, PersonCrop, User, Video
from ..schemas import PersonCropOut, SessionIn, SessionOut, SessionPatch, SessionVideoOut, VisitsOut
from .. import visits as visits_mod

router = APIRouter(tags=["sessions"])


def _owned(db: Session, user: User, session_id: int) -> CountingSession:
    s = db.get(CountingSession, session_id)
    if not s:
        raise HTTPException(404, "Session not found")
    get_project(db, user, s.project_id)  # 404 when the project is not the user's
    return s


def _out(db: Session, ss: list[CountingSession]) -> list[SessionOut]:
    if not ss:
        return []
    rows = db.execute(select(CountingSessionVideo, Video, Camera.name).join(Video, Video.id == CountingSessionVideo.video_id)
                      .outerjoin(Camera, Camera.id == Video.camera_id)
                      .where(CountingSessionVideo.session_id.in_([s.id for s in ss])).order_by(Video.started_at.nulls_last(), Video.id)).all()
    counts: dict[int, dict[str, int]] = {}
    ids = [v.id for _, v, _ in rows]
    if ids:
        for vid, d, n in db.execute(select(Mark.video_id, Mark.direction, func.count()).where(Mark.video_id.in_(ids)).group_by(Mark.video_id, Mark.direction)):
            counts.setdefault(vid, {})[d or ""] = n
    by: dict[int, list[SessionVideoOut]] = {}
    for link, v, cam in rows:
        c = counts.get(v.id, {})
        by.setdefault(link.session_id, []).append(SessionVideoOut(
            video_id=v.id, role=link.role, name=v.name, camera_name=cam, status=v.status, started_at=v.started_at, duration_s=v.duration_s,
            video_removed_at=v.video_removed_at, mark_in=c.get("in", 0), mark_out=c.get("out", 0)))
    return [SessionOut(id=s.id, project_id=s.project_id, name=s.name, nudges={int(k): v for k, v in (s.nudges or {}).items()},
                       created_at=s.created_at, updated_at=s.updated_at, videos=by.get(s.id, [])) for s in ss]


@router.post("/projects/{project_id}/sessions", response_model=SessionOut, status_code=201)
def open_session(project_id: int, body: SessionIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Counting these cameras together: continue the session they already belong to (adding any camera it lacks), or start a new one.
    A video is in one session only; cameras that already belong to two different sessions cannot be joined."""
    get_project(db, user, project_id)
    ids = list(dict.fromkeys(body.video_ids))
    if len(ids) < 2:
        raise HTTPException(422, "Pick at least two different videos")
    vids = [get_video(db, user, i) for i in ids]
    if any(v.project_id != project_id for v in vids):
        raise HTTPException(422, "Every video must belong to this project")
    existing = {s.id: s for v in vids if (s := sess.session_of(db, v.id))}
    if len(existing) > 1:
        raise HTTPException(409, "These cameras already belong to different counting sessions")
    if existing:
        s = next(iter(existing.values()))
        have = set(sess.session_video_ids(db, s.id))
        for v in vids:
            if v.id not in have:
                db.add(CountingSessionVideo(session_id=s.id, video_id=v.id, role=sess.default_role(db, v.id)))
        db.commit()
        return _out(db, [s])[0]
    n = db.scalar(select(func.count()).select_from(CountingSession).where(CountingSession.project_id == project_id)) or 0
    s = CountingSession(project_id=project_id, name=f"Counting session {n + 1}", nudges={})
    db.add(s)
    db.flush()
    for v in vids:
        db.add(CountingSessionVideo(session_id=s.id, video_id=v.id, role=sess.default_role(db, v.id)))
    db.commit()
    return _out(db, [s])[0]


@router.get("/projects/{project_id}/sessions", response_model=list[SessionOut])
def list_sessions(project_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    get_project(db, user, project_id)
    return _out(db, list(db.scalars(select(CountingSession).where(CountingSession.project_id == project_id).order_by(CountingSession.created_at.desc(), CountingSession.id.desc()))))


@router.get("/videos/{video_id}/session", response_model=SessionOut | None)
def video_session(video_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """The counting session this video belongs to, or null."""
    get_video(db, user, video_id)
    s = sess.session_of(db, video_id)
    return _out(db, [s])[0] if s else None


@router.get("/sessions/{session_id}", response_model=SessionOut)
def get_session(session_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    return _out(db, [_owned(db, user, session_id)])[0]


@router.patch("/sessions/{session_id}", response_model=SessionOut)
def patch_session(session_id: int, body: SessionPatch, db: Session = Depends(get_db), user: User = Depends(current_user)):
    s = _owned(db, user, session_id)
    members = set(sess.session_video_ids(db, s.id))
    if body.name is not None:
        s.name = body.name.strip() or s.name
    if body.nudges is not None:
        if set(body.nudges) - members:
            raise HTTPException(422, "A nudge names a video that is not in this session")
        s.nudges = {str(k): v for k, v in body.nudges.items()}
    if body.roles is not None:
        if set(body.roles) - members:
            raise HTTPException(422, "A role names a video that is not in this session")
        for link in db.scalars(select(CountingSessionVideo).where(CountingSessionVideo.session_id == s.id, CountingSessionVideo.video_id.in_(list(body.roles)))):
            link.role = body.roles[link.video_id]
    db.commit()
    return _out(db, [s])[0]


@router.delete("/sessions/{session_id}", status_code=204)
def delete_session(session_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Forget the grouping only: the videos, their marks and pictures stay."""
    db.delete(_owned(db, user, session_id))
    db.commit()


@router.get("/sessions/{session_id}/crops", response_model=list[PersonCropOut])
def session_crops(session_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Every saved person picture of the session's cameras."""
    s = _owned(db, user, session_id)
    ids = sess.session_video_ids(db, s.id)
    return list(db.scalars(select(PersonCrop).where(PersonCrop.video_id.in_(ids)).order_by(PersonCrop.clock_at.nulls_last(), PersonCrop.time_s, PersonCrop.id)))


@router.get("/sessions/{session_id}/visits", response_model=VisitsOut)
def session_visits(session_id: int, video_id: int | None = None, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Stay times and bounce rate over all the session's cameras: an OUT on the exit camera matched to an IN on the entrance camera
    is one visit. `video_id` only says whose recorded-at to report."""
    s = _owned(db, user, session_id)
    members = sess.session_video_ids(db, s.id)
    crops = list(db.scalars(select(PersonCrop).where(PersonCrop.video_id.in_(members))))
    bounce_s = get_project(db, user, s.project_id).bounce_s
    started = db.get(Video, video_id).started_at if video_id in members else None
    return VisitsOut(**visits_mod.build_visits(crops, bounce_s), started_at=started)
