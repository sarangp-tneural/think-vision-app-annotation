from datetime import datetime, timezone

from sqlalchemy import JSON, BigInteger, Boolean, DateTime, Float, ForeignKey, Index, Integer, LargeBinary, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def now() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True)
    # the ThinkVision user id (uuid) this person signs in as; null only for an older account not linked yet
    external_id: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)
    # no longer used: people sign in to ThinkVision. Kept so accounts from before the merge stay valid rows.
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class UserSettings(Base):
    __tablename__ = "user_settings"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    reaction_delay_s: Mapped[float] = mapped_column(Float, default=0.4)
    sound_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    slow_after_jump: Mapped[bool] = mapped_column(Boolean, default=False)
    key_bindings: Mapped[dict] = mapped_column(JSON, default=dict)


class Project(Base):
    __tablename__ = "projects"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    # "Find / Skip still moments" is offered on this project's videos only when this is on
    still_moments: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # off (the default): converted to H.264, at most 1280 px wide, so it plays in every browser; on: the playable copy keeps the
    # stream's own format (copied, never converted)
    keep_format: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # on: each new mark is matched to the person behind it in the background (see app/vision); off by default
    identify_people: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # which detector finds the people (vision/catalog.py CHOICES); null = the server's default (config person_model)
    person_model: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # a visitor who stays shorter than this (seconds, real time between the matched IN and OUT) counts as a bounce; differs per shop
    bounce_s: Mapped[int] = mapped_column(Integer, default=120, server_default="120")
    # Storage & Cleanup rule: video files older than this many days (and already counted) may be cleared; null = no rule
    cleanup_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class MarkingType(Base):
    """One kind of mark a project can count (e.g. "Male IN", "Greeting"), with its own shortcut key.
    direction in/out adds to the IN/OUT totals; None is tracked on its own."""
    __tablename__ = "marking_types"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    label: Mapped[str] = mapped_column(String(60))
    direction: Mapped[str | None] = mapped_column(String(3), nullable=True)  # in | out | None
    key_code: Mapped[str] = mapped_column(String(20))
    color: Mapped[str | None] = mapped_column(String(7), nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    # a type that already has marks is archived instead of deleted: hidden from counting, kept for old marks
    archived: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")


class Camera(Base):
    """A saved RTSP source of a project, so a recording is one click. The link is stored encrypted and never returned."""
    __tablename__ = "cameras"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    rtsp_url_enc: Mapped[str] = mapped_column(Text)
    rtsp_url_masked: Mapped[str] = mapped_column(Text)
    default_minutes: Mapped[int] = mapped_column(Integer, default=30)
    # virtual reference lines drawn on the view; copied into each video recorded from this camera
    lines: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")
    # focus area {x, y, w, h} (normalised 0..1) used to ignore changes elsewhere when skipping still moments; null = whole frame
    roi: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # which door this camera watches (in | out | both): the starting role of its videos in a counting session
    door: Mapped[str] = mapped_column(String(4), default="both", server_default="both")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


# one name per project, ignoring case
Index("uq_cameras_project_name", Camera.project_id, func.lower(Camera.name), unique=True)


class CameraGroup(Base):
    """A saved set of cameras of a project, so "record these together" is one click."""
    __tablename__ = "camera_groups"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    # the place these cameras watch together (e.g. "Entrance"): different angles of one position
    area: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # the cameras watch the same moment (different angles), so one count covers all and they can be counted together
    same_event: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class CameraGroupMember(Base):
    __tablename__ = "camera_group_members"
    group_id: Mapped[int] = mapped_column(ForeignKey("camera_groups.id", ondelete="CASCADE"), primary_key=True)
    camera_id: Mapped[int] = mapped_column(ForeignKey("cameras.id", ondelete="CASCADE"), primary_key=True)


class RecordingGroup(Base):
    """Cameras recorded together with one click: their videos share a group, so they cover the same stretch of time."""
    __tablename__ = "recording_groups"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    minutes: Mapped[int] = mapped_column(Integer)
    area: Mapped[str | None] = mapped_column(String(100), nullable=True)  # the saved group's area, copied
    same_event: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")  # copied from the saved group
    source_group_id: Mapped[int | None] = mapped_column(ForeignKey("camera_groups.id", ondelete="SET NULL"), nullable=True, index=True)  # the saved group it was started from
    name: Mapped[str | None] = mapped_column(String(100), nullable=True)  # the saved group it came from (a copy, so it survives a rename)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class CountingSession(Base):
    """Cameras counted together: a saved row in the project so the work can be continued later. Each camera has a role (IN door,
    OUT door, or both) that decides which of its marks are identified as people, and an OUT person can be matched to an IN person
    of any camera of the session."""
    __tablename__ = "counting_sessions"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    nudges: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}")  # {video id: seconds} by hand alignment of each camera
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class CountingSessionVideo(Base):
    """A video belongs to at most one counting session (unique video_id), so "the session of this video" is never ambiguous."""
    __tablename__ = "counting_session_videos"
    session_id: Mapped[int] = mapped_column(ForeignKey("counting_sessions.id", ondelete="CASCADE"), primary_key=True)
    video_id: Mapped[int] = mapped_column(ForeignKey("videos.id", ondelete="CASCADE"), primary_key=True, unique=True)
    role: Mapped[str] = mapped_column(String(4), default="both", server_default="both")  # in | out | both


class Video(Base):
    __tablename__ = "videos"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(255))
    file_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    playback_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    source: Mapped[str] = mapped_column(String(10))  # upload | rtsp
    duration_s: Mapped[float | None] = mapped_column(Float, nullable=True)
    fps: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(15))  # processing|ready|recording|partial|failed
    status_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    rtsp_url_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    rtsp_url_masked: Mapped[str | None] = mapped_column(Text, nullable=True)
    rtsp_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # set when only the video FILE was deleted (to free disk space); the row, marks and results stay
    video_removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    camera_id: Mapped[int | None] = mapped_column(ForeignKey("cameras.id", ondelete="SET NULL"), nullable=True, index=True)
    group_id: Mapped[int | None] = mapped_column(ForeignKey("recording_groups.id", ondelete="SET NULL"), nullable=True, index=True)
    # when ffmpeg actually started / finished recording (created_at is when it was requested)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    file_size: Mapped[int | None] = mapped_column(BigInteger, nullable=True)  # bytes of the original
    playback_size: Mapped[int | None] = mapped_column(BigInteger, nullable=True)  # bytes of the playable copy
    # the playable copy's own format (the columns without a prefix are the original's)
    playback_vcodec: Mapped[str | None] = mapped_column(String(32), nullable=True)
    playback_width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    playback_height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    playback_fps: Mapped[float | None] = mapped_column(Float, nullable=True)
    # what happened after the request, in order: the recorder took the job, the playable copy was queued, its conversion
    # started, it finished (or failed)
    picked_up_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    queued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    converting_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    converted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    vcodec: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # virtual reference lines (normalised 0..1); start as a copy of the camera's, then edited per video
    lines: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")
    # focus area {x, y, w, h} (normalised 0..1) used to ignore changes elsewhere when skipping still moments; null = whole frame
    roi: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    marks: Mapped[list["Mark"]] = relationship(cascade="all, delete-orphan", order_by="Mark.time_s")


class Mark(Base):
    __tablename__ = "marks"
    id: Mapped[int] = mapped_column(primary_key=True)
    video_id: Mapped[int] = mapped_column(ForeignKey("videos.id", ondelete="CASCADE"), index=True)
    time_s: Mapped[float] = mapped_column(Float)
    direction: Mapped[str | None] = mapped_column(String(3), nullable=True)  # in | out | None; copied from the type
    gender: Mapped[str] = mapped_column(String(7), default="unknown")  # deprecated, no longer used
    marking_type_id: Mapped[int | None] = mapped_column(ForeignKey("marking_types.id"), nullable=True, index=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    # where on the picture (normalised 0..1 of the video frame); both null or both set
    x: Mapped[float | None] = mapped_column(Float, nullable=True)
    y: Mapped[float | None] = mapped_column(Float, nullable=True)
    # extension point for later: person crop / box
    extra: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class PersonCrop(Base):
    """The person behind a mark: a small picture plus where they were. It deliberately OUTLIVES the mark and the video
    (video_id / mark_id become NULL when those are deleted, so the copies below keep it understandable) and is removed only on
    purpose: by its own delete, with a video's "delete people pictures", or with the project."""
    __tablename__ = "person_crops"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    video_id: Mapped[int | None] = mapped_column(ForeignKey("videos.id", ondelete="SET NULL"), nullable=True, index=True)
    mark_id: Mapped[int | None] = mapped_column(ForeignKey("marks.id", ondelete="SET NULL"), nullable=True, unique=True)
    # copies, so the picture still means something once the video and mark are gone
    video_name: Mapped[str] = mapped_column(String(255), default="")
    time_s: Mapped[float] = mapped_column(Float, default=0.0)
    direction: Mapped[str | None] = mapped_column(String(3), nullable=True)
    marking_label: Mapped[str | None] = mapped_column(String(60), nullable=True)
    box: Mapped[list] = mapped_column(JSON)  # [x1, y1, x2, y2] of the person at `time_s`, normalised 0..1
    track: Mapped[list] = mapped_column(JSON, default=list)  # [[t, x1, y1, x2, y2], ...] normalised: their box through the window
    source: Mapped[str] = mapped_column(String(8), default="auto")  # auto: the computer was sure | reviewer: a person chose
    overridden: Mapped[bool] = mapped_column(Boolean, default=False)  # the reviewer chose someone other than the computer's first pick
    file: Mapped[str] = mapped_column(String(500))  # path of the JPEG, under data/people/{project_id}/
    # re-identification (OUT pictures): the appearance vector of the picture, computed when first needed
    embedding: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    # which earlier IN picture this OUT person is, as confirmed by a person (match_source 'reviewer'), or 'none' = checked, nobody
    matched_crop_id: Mapped[int | None] = mapped_column(ForeignKey("person_crops.id", ondelete="SET NULL"), nullable=True)
    match_source: Mapped[str | None] = mapped_column(String(8), nullable=True)
    match_rank: Mapped[int | None] = mapped_column(Integer, nullable=True)  # which suggestion was confirmed (1 = the computer's first)
    # the real time of this moment (the video's recorded-at + time_s). Copied, like video_name, so stay times still work after the video is deleted.
    clock_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class SakshiResult(Base):
    __tablename__ = "sakshi_results"
    video_id: Mapped[int] = mapped_column(ForeignKey("videos.id", ondelete="CASCADE"), primary_key=True)
    in_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    out_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    male_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    female_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # {marking_type_id: count}; the four columns above only hold results saved before markings were configurable
    counts: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    # accuracy report inputs (see metrics.py): typed by hand now, filled by timestamp matching later
    tp: Mapped[int | None] = mapped_column(Integer, nullable=True)
    gender_assigned: Mapped[int | None] = mapped_column(Integer, nullable=True)
    real_male_in_tp: Mapped[int | None] = mapped_column(Integer, nullable=True)
    real_female_in_tp: Mapped[int | None] = mapped_column(Integer, nullable=True)
    correct_male: Mapped[int | None] = mapped_column(Integer, nullable=True)
    correct_female: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # same idea per marking: {marking_type_id: TP}
    tp_by_type: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    tp_source: Mapped[str] = mapped_column(String(10), default="manual", server_default="manual")  # manual | matched
