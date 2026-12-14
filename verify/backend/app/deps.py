from fastapi import Depends, HTTPException, Query, Request
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import thinkvision
from .db import get_db
from .models import Camera, Mark, PersonCrop, Project, User, Video
from .security import decode_login_token, decode_media_token


def _header_token(request: Request) -> str | None:
    auth = request.headers.get("authorization", "")
    return auth[7:] if auth.lower().startswith("bearer ") else None


def _provision(db: Session, external_id: str, login_token: str) -> User:
    """First visit of a ThinkVision user: create their Verify user from ThinkVision's own answer about the token.
    An email that already belongs to an older, unlinked Verify account is never taken over automatically:
    run scripts/link_thinkvision_users.py to link those on purpose."""
    info = thinkvision.fetch_user(login_token)
    email = str(info.get("email") or "").strip().lower()
    if info.get("id") != external_id or not email:
        raise HTTPException(401, "Not authenticated")
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(409, "This email already has an older Sakshi Verify account that is not linked to ThinkVision yet. Ask an admin to run the link script.")
    user = User(external_id=external_id, email=email, password_hash=None)
    db.add(user)
    try:
        db.commit()
    except IntegrityError:  # two requests from a new user at once: the other one won
        db.rollback()
        user = db.scalar(select(User).where(User.external_id == external_id))
        if not user:
            raise
    return user


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    """The ThinkVision login token in the Authorization header. Nothing in a URL is accepted here."""
    raw = _header_token(request)
    sub = decode_login_token(raw) if raw else None
    if not sub:
        raise HTTPException(401, "Not authenticated")
    return db.scalar(select(User).where(User.external_id == sub)) or _provision(db, sub, raw)


def media_user(request: Request, db: Session = Depends(get_db), mt: str | None = Query(None)) -> User:
    """For the file endpoints only (<video>, <img>, download links, which cannot send a header): the login token in the
    header, or ThinkVision's short-lived media token as ?mt=. A media token cannot create a user: they must have opened
    Verify with a login token first."""
    raw = _header_token(request)
    if raw:
        return current_user(request, db)
    sub = decode_media_token(mt) if mt else None
    user = db.scalar(select(User).where(User.external_id == sub)) if sub else None
    if not user:
        raise HTTPException(401, "Not authenticated")
    return user


def get_project(db: Session, user: User, project_id: int) -> Project:
    p = db.get(Project, project_id)
    if not p or p.owner_id != user.id:
        raise HTTPException(404, "Project not found")
    return p


def get_video(db: Session, user: User, video_id: int) -> Video:
    v = db.get(Video, video_id)
    if not v or db.get(Project, v.project_id).owner_id != user.id:
        raise HTTPException(404, "Video not found")
    return v


def get_mark(db: Session, user: User, mark_id: int) -> Mark:
    m = db.get(Mark, mark_id)
    if not m:
        raise HTTPException(404, "Mark not found")
    get_video(db, user, m.video_id)
    return m


def get_person_crop(db: Session, user: User, crop_id: int) -> PersonCrop:
    """A saved person picture. It may have lost its video and mark, so ownership goes through its project."""
    c = db.get(PersonCrop, crop_id)
    if not c:
        raise HTTPException(404, "Picture not found")
    get_project(db, user, c.project_id)
    return c


def get_camera(db: Session, user: User, camera_id: int) -> Camera:
    c = db.get(Camera, camera_id)
    if not c:
        raise HTTPException(404, "Camera not found")
    get_project(db, user, c.project_id)  # 404 when the project is not the user's
    return c
