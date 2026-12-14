"""Counting sessions: which cameras were counted together, the role of each, and what that means for people.

Role of a camera in a session: "in" (an entrance: only IN marks are about people it sees), "out" (an exit: only OUT marks) or
"both" (as a single camera works). A video that is in no session is unaffected by any of this."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Camera, CountingSession, CountingSessionVideo, Video

ROLES = ("in", "out", "both")


def session_of(db: Session, video_id: int | None) -> CountingSession | None:
    if video_id is None:
        return None
    return db.scalar(select(CountingSession).join(CountingSessionVideo, CountingSessionVideo.session_id == CountingSession.id)
                     .where(CountingSessionVideo.video_id == video_id))


def role_of(db: Session, video_id: int) -> str | None:
    """The camera's role in its session, None when the video is in no session."""
    return db.scalar(select(CountingSessionVideo.role).where(CountingSessionVideo.video_id == video_id))


def default_role(db: Session, video_id: int) -> str:
    """The role a video starts with in a new counting session: the door of the camera that recorded it, else both."""
    door = db.scalar(select(Camera.door).join(Video, Video.camera_id == Camera.id).where(Video.id == video_id))
    return door or "both"


def role_allows(role: str | None, direction: str | None) -> bool:
    """May a mark with this direction be identified as a person, on a camera with this role? No session, or "both": yes (as always).
    An entrance camera identifies IN marks, an exit camera OUT marks; a mark with no direction (a greeting) is not about anyone entering
    or leaving, so it is skipped there."""
    if role in (None, "both"):
        return True
    return direction == role


def session_video_ids(db: Session, session_id: int) -> list[int]:
    return list(db.scalars(select(CountingSessionVideo.video_id).where(CountingSessionVideo.session_id == session_id)))


def same_scope(db: Session, a_video: int | None, b_video: int | None) -> bool:
    """Can pictures of these two videos be matched to each other? Same video, or two videos of one counting session."""
    if a_video is None or b_video is None:
        return False
    if a_video == b_video:
        return True
    sa = session_of(db, a_video)
    return sa is not None and b_video in session_video_ids(db, sa.id)


def scope_video_ids(db: Session, video_id: int) -> list[int]:
    """The videos whose pictures this video's pictures may be matched with: itself, plus its session's cameras."""
    s = session_of(db, video_id)
    return session_video_ids(db, s.id) if s else [video_id]
