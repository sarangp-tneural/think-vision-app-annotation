from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)


class TokenOut(BaseModel):
    token: str


class ProjectIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class ProjectPatch(BaseModel):
    still_moments: bool | None = None
    keep_format: bool | None = None
    identify_people: bool | None = None
    person_model: str | None = None  # one of vision/catalog.py CHOICES, or "" to go back to the server's default
    bounce_s: int | None = Field(default=None, ge=5, le=86400)  # a visit shorter than this is a bounce
    cleanup_days: int | None = Field(default=None, ge=0, le=3650)  # 0 turns the cleanup rule off

    @field_validator("person_model")
    @classmethod
    def _known_model(cls, v: str | None) -> str | None:
        from .vision.catalog import CHOICES
        if v not in (None, "") and v not in CHOICES:
            raise ValueError(f"person_model must be one of {', '.join(CHOICES)}")
        return v


class ProjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    still_moments: bool = False  # Find / Skip still moments is offered on this project's videos
    keep_format: bool = False  # videos are converted to H.264 (True: they keep the stream's own format)
    identify_people: bool = False  # each new mark is matched to the person behind it
    person_model: str | None = None  # the detector chosen for this project; None = the server's default
    bounce_s: int = 120  # a matched visit shorter than this many seconds is a bounce
    cleanup_days: int | None = None  # Storage & Cleanup: files older than this many days may be cleared (None = no rule)
    created_at: datetime
    # filled in by the list endpoint (zeros for a project that was just created)
    video_count: int = 0
    recording_count: int = 0
    connecting_count: int = 0  # recordings still attempting to connect
    processing_count: int = 0
    failed_count: int = 0
    camera_count: int = 0
    mark_total: int = 0
    mark_in: int = 0
    mark_out: int = 0
    compared_count: int = 0  # videos with a Sakshi result entered
    total_duration_s: float = 0.0
    last_activity_at: datetime | None = None  # newest of: project created, video added, mark counted


MAX_LINES = 20
Unit = Annotated[float, Field(ge=0, le=1)]


class VirtualLine(BaseModel):
    """A reference line on the picture, in normalised 0..1 frame coordinates."""
    id: str = Field(min_length=1, max_length=40)
    name: str = Field(default="", max_length=40)
    x1: Unit
    y1: Unit
    x2: Unit
    y2: Unit
    color: str = Field(default="#ffcc00", pattern=r"^#[0-9a-fA-F]{6}$")
    # Which side of the arrow p1->p2 counts as IN, as seen on screen (y down). None = not set.
    in_side: Literal["left", "right"] | None = None


class VideoPatch(BaseModel):
    """started_at: when the video REALLY started (needed for stay times). Send null to clear it."""
    started_at: datetime | None = None

    @field_validator("started_at")
    @classmethod
    def _aware_and_sane(cls, v: datetime | None) -> datetime | None:
        if v is None:
            return None
        if v.tzinfo is None:
            raise ValueError("started_at needs a time zone (send an ISO time with Z or an offset)")
        if not (2000 <= v.year <= 2100):
            raise ValueError("started_at is not a plausible date")
        return v


class LinesIn(BaseModel):
    lines: list[VirtualLine] = Field(max_length=MAX_LINES)


class Roi(BaseModel):
    """The focus area, in normalised 0..1 frame coordinates."""
    x: Unit
    y: Unit
    w: Annotated[float, Field(gt=0.02, le=1)]
    h: Annotated[float, Field(gt=0.02, le=1)]

    @model_validator(mode="after")
    def _inside(self):
        if self.x + self.w > 1.0001 or self.y + self.h > 1.0001:
            raise ValueError("The focus area must stay inside the picture")
        return self


class RoiIn(BaseModel):
    roi: Roi | None = None  # null = the whole frame


MAX_GROUP = 8  # the recorder worker runs this many recordings at once


class VideoOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    project_id: int
    name: str
    source: str
    status: str
    status_reason: str | None
    duration_s: float | None
    fps: float | None
    rtsp_url_masked: str | None
    rtsp_minutes: int | None
    created_at: datetime
    started_at: datetime | None = None
    ended_at: datetime | None = None
    file_size: int | None = None
    playback_size: int | None = None
    playback_vcodec: str | None = None
    playback_width: int | None = None
    playback_height: int | None = None
    playback_fps: float | None = None
    picked_up_at: datetime | None = None
    queued_at: datetime | None = None
    converting_at: datetime | None = None
    converted_at: datetime | None = None
    width: int | None = None
    height: int | None = None
    vcodec: str | None = None
    # filled by the list/get endpoints
    mark_total: int = 0
    mark_in: int = 0
    mark_out: int = 0
    mark_types: dict[str, int] = {}  # marks per marking type id
    sakshi_entered: bool = False
    camera_id: int | None = None
    camera_name: str | None = None
    group_id: int | None = None  # recorded together with other cameras
    group_name: str | None = None  # what to call that session: the saved group's name, else "Together"
    group_size: int | None = None  # how many cameras were recorded in it
    group_area: str | None = None
    group_same_event: bool = False
    group_no: int | None = None  # which recording of that group this is: 1 for the first time, 2 for the next...
    group_at: datetime | None = None  # when this together-recording was started
    sync_offset_s: float | None = None  # seconds into this video where the whole group is on air (skip this much to line up)
    video_removed_at: datetime | None = None  # the video file was deleted to free space; everything else stays
    disk_bytes: int | None = None  # what the video files take on disk now (None once removed or if there are none)
    lines: list[VirtualLine] = []
    roi: Roi | None = None


class VideoFileRemovedOut(BaseModel):
    video: VideoOut
    freed_bytes: int


class VideoListOut(BaseModel):
    items: list[VideoOut]
    total: int  # all videos matching the filters (not just this page)
    page: int
    page_size: int
    status_counts: dict[str, int]  # per status under every active filter except the status filter itself, plus "all"
    busy: bool  # any video of the project is recording or processing (ignores filters)


class CameraIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    url: str = Field(max_length=2000)
    default_minutes: int = 30
    door: Literal["in", "out", "both"] = "both"  # which door it watches; the starting role in a counting session


class CameraPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    url: str | None = Field(default=None, max_length=2000)  # leave out to keep the saved link
    default_minutes: int | None = None
    door: Literal["in", "out", "both"] | None = None


class CameraOut(BaseModel):
    id: int
    project_id: int
    name: str
    rtsp_url_masked: str  # the real link is never returned
    default_minutes: int
    created_at: datetime
    door: Literal["in", "out", "both"] = "both"
    lines: list[VirtualLine] = []
    roi: Roi | None = None
    last_recorded_at: datetime | None = None
    recording_video_id: int | None = None  # the recording (or attempt) in progress, if any
    recording_status: str | None = None  # "connecting" (attempting) or "recording"
    recording_note: str | None = None  # while attempting: the latest try and why it failed
    recording_started_at: datetime | None = None
    recording_created_at: datetime | None = None
    recording_minutes: int | None = None
    recording_group_id: int | None = None  # set when the recording in progress is part of a group


class RecordCameraIn(BaseModel):
    minutes: int | None = None  # default: the camera's saved length


class RecordCamerasIn(BaseModel):
    camera_ids: list[int] = Field(min_length=2, max_length=MAX_GROUP)
    minutes: int | None = None  # default: the shortest saved length among the cameras
    name: str | None = Field(default=None, max_length=100)  # the saved group being recorded, if any
    area: str | None = Field(default=None, max_length=100)
    same_event: bool = False
    camera_group_id: int | None = None  # the saved group this run is started from


class CameraGroupIn(BaseModel):
    name: str = Field(max_length=100)
    area: str | None = Field(default=None, max_length=100)  # where these cameras look, e.g. "Entrance"
    same_event: bool = False  # different angles of the same moment: can be counted together
    camera_ids: list[int] = Field(min_length=2, max_length=MAX_GROUP)


class CameraGroupPatch(BaseModel):
    name: str | None = Field(default=None, max_length=100)
    area: str | None = Field(default=None, max_length=100)  # "" clears it
    same_event: bool | None = None
    camera_ids: list[int] | None = Field(default=None, min_length=2, max_length=MAX_GROUP)


class LastRunOut(BaseModel):
    id: int  # the recording group
    at: datetime
    same_event: bool
    video_ids: list[int]  # the ones that can be opened now (ready, file still there)


class CameraGroupOut(BaseModel):
    id: int
    name: str
    area: str | None = None
    same_event: bool = False
    camera_ids: list[int]
    last_run: LastRunOut | None = None


class RecordingGroupOut(BaseModel):
    id: int
    videos: list[VideoOut]


class RtspIn(BaseModel):
    url: str = Field(max_length=2000)
    minutes: int
    name: str | None = Field(default=None, max_length=255)


class RtspPreviewIn(BaseModel):
    url: str = Field(max_length=2000)


Direction = Literal["in", "out"]
KeyCode = Annotated[str, Field(min_length=1, max_length=20)]
HexColor = Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")]


class MarkingTypeIn(BaseModel):
    label: str = Field(min_length=1, max_length=60)
    direction: Direction | None = None  # None: tracked on its own, not part of the IN/OUT totals
    key_code: KeyCode
    color: HexColor | None = None


class MarkingTypePatch(BaseModel):
    label: str | None = Field(default=None, min_length=1, max_length=60)
    direction: Direction | None = None
    key_code: KeyCode | None = None
    color: HexColor | None = None


class MarkingTypeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    project_id: int
    label: str
    direction: str | None
    key_code: str
    color: str | None
    sort_order: int
    archived: bool
    mark_count: int = 0


class MarkingOrderIn(BaseModel):
    ids: list[int]


class MarkIn(BaseModel):
    time_s: float = Field(ge=0)
    marking_type_id: int


class MarkPatch(BaseModel):
    time_s: float | None = Field(default=None, ge=0)
    marking_type_id: int | None = None


class PointIn(BaseModel):
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)


class MarkOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    video_id: int
    time_s: float
    direction: str | None
    marking_type_id: int | None
    x: float | None = None
    y: float | None = None
    created_at: datetime
    person_crop_id: int | None = None  # the saved picture of the person behind this mark, if any


class PersonCandidateOut(BaseModel):
    rank: int  # 1 = the computer's first pick
    reason: str  # pin (the reviewer pinned this person) | crossing (their feet crossed the line the right way) | nearest
    t: float  # seconds into the video of the moment that best shows them
    dist_px: float | None
    box: list[float]  # [x1, y1, x2, y2] at t, normalised 0..1
    track: list[list[float]]  # [[t, x1, y1, x2, y2], ...] their box through the window, normalised


class PersonCropOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    project_id: int
    video_id: int | None  # null once the video was deleted
    mark_id: int | None
    video_name: str
    time_s: float
    direction: str | None
    marking_label: str | None
    box: list[float]
    track: list[list[float]]
    source: str  # auto | reviewer
    overridden: bool
    matched_crop_id: int | None = None  # OUT pictures: the earlier IN picture a person confirmed as the same person
    match_source: str | None = None  # reviewer (matched) | none (checked, nobody) | null (not checked yet)
    clock_at: datetime | None = None  # the real time of this moment; null when the video has no recorded-at
    created_at: datetime


SessionRole = Literal["in", "out", "both"]


class SessionIn(BaseModel):
    video_ids: list[int] = Field(min_length=2, max_length=3)  # the cameras counted together (the page shows up to 3)


class SessionPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    nudges: dict[int, float] | None = None  # {video id: seconds}: by-hand alignment of each camera
    roles: dict[int, SessionRole] | None = None  # {video id: role}

    @field_validator("nudges")
    @classmethod
    def _small(cls, v):
        if v is not None and any(abs(x) > 3600 for x in v.values()):
            raise ValueError("a nudge is at most an hour")
        return v


class SessionVideoOut(BaseModel):
    video_id: int
    role: SessionRole
    name: str
    camera_name: str | None = None
    status: str
    started_at: datetime | None = None
    duration_s: float | None = None
    video_removed_at: datetime | None = None
    mark_in: int = 0
    mark_out: int = 0


class SessionOut(BaseModel):
    id: int
    project_id: int
    name: str
    nudges: dict[int, float]
    created_at: datetime
    updated_at: datetime
    videos: list[SessionVideoOut]


class VisitOut(BaseModel):
    in_id: int  # the IN picture
    out_id: int  # the OUT picture
    in_at: datetime  # real times
    out_at: datetime
    stay_s: float
    bounced: bool
    in_video_id: int | None
    out_video_id: int | None
    in_video_name: str
    out_video_name: str


class VisitProblemOut(BaseModel):
    in_id: int
    out_id: int
    why: Literal["no_clock", "out_before_in"]  # the video has no recorded-at | the OUT is earlier than its IN


class VisitStatsOut(BaseModel):
    matched: int
    average_s: float | None
    median_s: float | None
    shortest_s: float | None
    longest_s: float | None
    bounced: int
    bounce_rate: float | None  # 0..1; null with no visits
    still_inside: int  # IN pictures nobody left as
    out_no_in: int  # OUT pictures checked and found to have no IN
    out_unchecked: int  # OUT pictures not matched yet


class VisitsOut(BaseModel):
    visits: list[VisitOut]
    problems: list[VisitProblemOut]
    stats: VisitStatsOut
    bounce_s: int
    started_at: datetime | None  # the video's real start (null: set "Recorded at" to get real times)


class PersonStateOut(BaseModel):
    state: Literal["none", "running", "failed", "needs_choice", "chosen"]
    confident: bool | None = None
    candidates: list[PersonCandidateOut] = []
    person: PersonCropOut | None = None


class VideoPeopleOut(BaseModel):
    """Everything the counting screen needs about the people of one video, in one request."""
    crops: list[PersonCropOut]  # the saved pictures of this video's marks
    needs_choice: list[int]  # marks with candidates waiting for a choice
    running: list[int]  # marks being looked at right now
    searched_empty: list[int] = []  # marks that were looked at and nobody was found
    reid: bool = False  # the re-identification model is installed, so OUT people can be matched with IN people


class ReidSuggestionOut(BaseModel):
    crop_id: int  # the IN picture
    score: float
    time_s: float
    video_id: int | None = None  # which camera it is from (a session: may be another video than the OUT picture's)
    video_name: str = ""
    clock_at: datetime | None = None
    taken_by: int | None = None  # another OUT picture already matched with this IN picture


class ReidSuggestionsOut(BaseModel):
    available: bool  # false: the re-identification model is not installed
    matched_crop_id: int | None = None
    match_source: str | None = None
    suggestions: list[ReidSuggestionOut] = []


class MatchIn(BaseModel):
    in_crop_id: int | None = None  # null: a person checked and there is no matching IN person
    rank: int | None = Field(default=None, ge=1, le=9)  # which suggestion it was, for the accuracy numbers


class PersonChoiceIn(BaseModel):
    rank: int = Field(ge=1, le=10)


class PersonClickIn(BaseModel):
    x: float = Field(ge=0, le=1)  # where the reviewer clicked, 0..1 across the picture
    y: float = Field(ge=0, le=1)
    t: float = Field(ge=0)  # the video time of the picture they clicked on, seconds
    # set when the reviewer drew a box round the person instead of clicking (the opposite corner, 0..1): x,y is then one corner
    x2: float | None = Field(default=None, ge=0, le=1)
    y2: float | None = Field(default=None, ge=0, le=1)


class MarkingsFileType(BaseModel):
    label: str = Field(min_length=1, max_length=60)
    direction: Direction | None = None
    key_code: str | None = Field(default=None, max_length=20)
    color: HexColor | None = None


class MarkingsFilePerson(BaseModel):
    """The person behind a mark, as saved in a markings file (the picture travels inside as base64 JPEG)."""
    box: list[float] = Field(min_length=4, max_length=4)
    track: list[Annotated[list[float], Field(min_length=5, max_length=5)]] = Field(default=[], max_length=300)
    source: Literal["auto", "reviewer"] = "reviewer"
    overridden: bool = False
    image: str = Field(max_length=500_000)  # base64 of the JPEG
    # OUT pictures: which IN person it is, named by that IN mark's time (the pair survives export -> import)
    match_in_time_s: float | None = None
    match_source: Literal["reviewer", "none"] | None = None
    match_rank: int | None = Field(default=None, ge=1, le=9)

    @model_validator(mode="after")
    def _inside(self):
        if any(not (0 <= v <= 1) for v in self.box) or any(not (0 <= v <= 1) for row in self.track for v in row[1:]):
            raise ValueError("person boxes are fractions of the picture (0..1)")
        return self


class MarkingsFileMark(BaseModel):
    time_s: float = Field(ge=0)
    label: str = Field(min_length=1, max_length=60)
    x: float | None = Field(default=None, ge=0, le=1)
    y: float | None = Field(default=None, ge=0, le=1)
    created_at: datetime | None = None
    person: MarkingsFilePerson | None = None

    @model_validator(mode="after")
    def _both_or_none(self):
        if (self.x is None) != (self.y is None):
            raise ValueError("x and y must both be set or both be empty")
        return self


class MarkingsFile(BaseModel):
    """The file written by GET /videos/{id}/markings.json."""
    version: Literal[1]
    lines: list[VirtualLine] | None = Field(default=None, max_length=MAX_LINES)
    roi: Roi | None = None
    marking_types: list[MarkingsFileType] = Field(default=[], max_length=200)
    marks: list[MarkingsFileMark] = Field(default=[], max_length=50000)


class MarkingsImportIn(BaseModel):
    mode: Literal["append", "replace"]
    data: MarkingsFile


class MarkingsImportOut(BaseModel):
    imported: int
    skipped: int
    created_types: list[str]
    people: int = 0  # pictures of people restored from the file


class PersonStatsOut(BaseModel):
    """How often the computer's first pick was right, from the pictures saved in a project."""
    total: int
    auto: int  # the computer was sure and nobody changed it
    confirmed: int  # a person chose the computer's first pick
    corrected: int  # a person chose someone else
    first_pick_right: float | None  # (auto + confirmed) / total, None with no pictures yet
    matched: int = 0  # OUT people a person matched with an IN person
    match_first_right: float | None = None  # how often that was the computer's first suggestion


class SakshiIO(BaseModel):
    """What Sakshi counted, one number per marking type id (leave a type out for "not entered")."""
    counts: dict[int, Annotated[int, Field(ge=0)]] = {}
    # read-only: results saved before markings were configurable
    legacy: dict[str, int] | None = None


EvalInt = Annotated[int, Field(ge=0, le=1_000_000)]


class EvaluationIn(BaseModel):
    """Numbers only you can know (blank = not entered). tp: system counts that were real visitors."""
    tp: EvalInt | None = None
    gender_assigned: EvalInt | None = None
    real_male_in_tp: EvalInt | None = None
    real_female_in_tp: EvalInt | None = None
    correct_male: EvalInt | None = None
    correct_female: EvalInt | None = None
    type_tp: dict[int, EvalInt] = {}  # TP per marking type id (a marking left out = not entered)


class MarkingEval(BaseModel):
    id: int
    label: str
    direction: str | None
    archived: bool
    metrics: dict


class EvaluationOut(BaseModel):
    inputs: EvaluationIn
    tp_source: str = "manual"
    metrics: dict
    types: list[MarkingEval] = []
    problems: list[str] = []  # the saved numbers no longer add up (e.g. marks were changed afterwards)


class SettingsOut(BaseModel):
    reaction_delay_s: float
    sound_enabled: bool
    slow_after_jump: bool
    key_bindings: dict[str, str]


class SettingsIn(BaseModel):
    reaction_delay_s: float = Field(ge=0, le=3)
    sound_enabled: bool
    slow_after_jump: bool
    key_bindings: dict


# ---- Storage & Cleanup ----

class StorageProjectOut(BaseModel):
    id: int
    name: str
    videos: int  # videos whose files are still on disk
    bytes: int  # what those files take
    cleanup_days: int | None = None


class StorageSummaryOut(BaseModel):
    total_bytes: int  # the disk the data folder is on
    used_bytes: int
    free_bytes: int
    min_free_bytes: int  # recording stops below this
    low: bool  # free space is getting close to that limit
    user_videos_bytes: int  # the video files of this user's projects
    other_bytes: int  # everything else on the disk (other users, models, the database, the system)
    projects: list[StorageProjectOut]


class StorageVideoOut(BaseModel):
    id: int
    name: str
    project_id: int
    project_name: str
    source: str
    status: str
    recorded_at: datetime
    disk_bytes: int
    mark_total: int
    sakshi_entered: bool
    has_people: bool
    tags: list[str]  # no_marks | no_result | has_people: what would be lost for good-looking reasons if the file went (the file itself is only the video)


class StorageVideosOut(BaseModel):
    items: list[StorageVideoOut]
    total: int
    page: int
    page_size: int
    total_bytes: int  # the size of all videos matching the filters, not only this page


class RemoveFilesIn(BaseModel):
    video_ids: list[int] = Field(min_length=1, max_length=500)


class RemoveFilesOut(BaseModel):
    freed_bytes: int
    removed: list[int]
    skipped: list[dict]  # {id, reason}


class CleanPreviewOut(BaseModel):
    days: int | None
    items: list[StorageVideoOut]
    total_bytes: int
