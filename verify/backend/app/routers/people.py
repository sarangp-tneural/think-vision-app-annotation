"""The person behind a mark: ask for it, see the candidates, choose one, and look after the saved pictures."""
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import control, person_store, sessions, visits, worker
from ..config import settings
from ..db import get_db
from ..deps import current_user, get_mark, get_person_crop, get_project, get_video, media_user
from ..models import Mark, MarkingType, PersonCrop, Project, User, Video
from ..schemas import (VisitsOut, MatchIn, PersonCandidateOut, PersonChoiceIn, PersonClickIn, PersonCropOut, PersonStateOut, PersonStatsOut,
                       ReidSuggestionOut, ReidSuggestionsOut, VideoPeopleOut)

router = APIRouter(tags=["people"])


@router.get("/person-models")
def person_models(user: User = Depends(current_user)) -> dict:
    """The detectors a project can choose from, which are installed on this server, and the server's default."""
    from ..vision.catalog import available

    default = settings.person_model.removesuffix(".onnx")
    return {"models": available(settings.data_dir / "models", settings.person_imgsz), "default": default}


def check_can_identify(project: Project, v: Video) -> None:
    if not project.identify_people:
        raise HTTPException(409, "Identifying people is turned off for this project")
    if v.video_removed_at is not None:
        raise HTTPException(410, "The video file was deleted")
    if v.status not in ("ready", "partial") or not v.playback_path or not Path(v.playback_path).exists():
        raise HTTPException(409, "Video is not ready")
    if not v.lines:
        raise HTTPException(409, "Draw a line on the video first (Lines)")


def check_role(db: Session, m: Mark) -> None:
    """In a counting session each person is looked for on one camera only: IN marks on the IN door camera, OUT marks on the OUT door one."""
    role = sessions.role_of(db, m.video_id)
    if not sessions.role_allows(role, m.direction):
        raise HTTPException(409, f"This mark is identified on the {'OUT' if role == 'in' else 'IN'} door camera, not this one")


def start_identify(mark_id: int) -> None:
    control.person_start(mark_id)
    worker.enqueue(worker.detect_person, mark_id)


def state_of(db: Session, m: Mark) -> PersonStateOut:
    data = person_store.read_candidates(m.video_id, m.id)
    crop = person_store.crop_for_mark(db, m.id)
    out = PersonStateOut(state="none")
    if data:
        out.confident = data.get("confident")
        out.candidates = [PersonCandidateOut.model_validate(c) for c in data.get("candidates", [])]
    if control.person_running(m.id):
        out.state = "running"
    elif crop:
        out.state, out.person = "chosen", PersonCropOut.model_validate(crop)
    elif data and data.get("candidates"):
        out.state = "needs_choice"
    elif control.person_failed(m.id):
        out.state = "failed"
    return out


@router.get("/videos/{video_id}/people", response_model=VideoPeopleOut)
def video_people(video_id: int, scope: str = "video", db: Session = Depends(get_db), user: User = Depends(current_user)):
    """scope=session: also the other cameras of this video's counting session (each person is found on the camera of its own door,
    so a screen with several cameras needs all of them). Default: this video only."""
    get_video(db, user, video_id)
    ids = sessions.scope_video_ids(db, video_id) if scope == "session" else [video_id]
    crops: list[PersonCrop] = []
    needs: list[int] = []
    empty: list[int] = []
    running_all: list[int] = []
    for vid in ids:
        crops += db.scalars(select(PersonCrop).where(PersonCrop.video_id == vid).order_by(PersonCrop.time_s, PersonCrop.id)).all()
        role = sessions.role_of(db, vid)  # in a counting session a camera only reviews the marks of its own door
        mark_ids = [mid for mid, d in db.execute(select(Mark.id, Mark.direction).where(Mark.video_id == vid).order_by(Mark.time_s)).all()
                    if sessions.role_allows(role, d)]
        running = control.persons_running(mark_ids)
        saved = {c.mark_id for c in crops if c.video_id == vid}
        running_all += [m for m in mark_ids if m in running]
        for mid in mark_ids:
            if mid in running or mid in saved:
                continue
            data = person_store.read_candidates(vid, mid)
            if data and data.get("candidates"):
                needs.append(mid)
            elif data:
                empty.append(mid)
    return VideoPeopleOut(crops=[PersonCropOut.model_validate(c) for c in crops], needs_choice=needs,
                          running=running_all, searched_empty=empty, reid=person_store.reid_available())


BATCH_TTL_S = 6 * 3600  # a long queue of marks must not lose its place because the flags expired
MAX_BATCH = 2000


@router.post("/videos/{video_id}/people/detect-all", status_code=202)
def detect_all(video_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    """Look for the person behind every mark of this video that has none yet (not already saved, waiting for a choice, or being
    looked at). They go through the vision worker one after another; Cancel stops the rest."""
    v = get_video(db, user, video_id)
    check_can_identify(get_project(db, user, v.project_id), v)
    role = sessions.role_of(db, video_id)  # a counting session's camera role: only the marks it can see are identified
    mark_ids = [mid for mid, d in db.execute(select(Mark.id, Mark.direction).where(Mark.video_id == video_id).order_by(Mark.time_s)).all()
                if sessions.role_allows(role, d)]
    saved = set(db.scalars(select(PersonCrop.mark_id).where(PersonCrop.video_id == video_id, PersonCrop.mark_id.is_not(None))).all())
    running = control.persons_running(mark_ids)
    todo = [m for m in mark_ids if m not in saved and m not in running and not person_store.read_candidates(video_id, m)][:MAX_BATCH]
    for mid in todo:
        control.person_start(mid, BATCH_TTL_S)
        worker.enqueue(worker.detect_person, mid)
    return {"queued": len(todo)}


@router.post("/videos/{video_id}/people/cancel", status_code=204)
def cancel_all(video_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Stop looking: marks still waiting in the queue are skipped (the one being looked at finishes)."""
    get_video(db, user, video_id)
    for mid in db.scalars(select(Mark.id).where(Mark.video_id == video_id)).all():
        control.person_clear(mid)


@router.get("/videos/{video_id}/visits", response_model=VisitsOut)
def video_visits(video_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """How long the matched people stayed (real time) and the bounce rate, from this video's IN/OUT pictures."""
    v = get_video(db, user, video_id)
    crops = list(db.scalars(select(PersonCrop).where(PersonCrop.video_id == video_id)))
    bounce_s = get_project(db, user, v.project_id).bounce_s
    return VisitsOut(**visits.build_visits(crops, bounce_s), started_at=v.started_at)


@router.get("/projects/{project_id}/people-stats", response_model=PersonStatsOut)
def people_stats(project_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    get_project(db, user, project_id)
    return person_store.stats(db, project_id)


@router.post("/marks/{mark_id}/person/detect", status_code=202, response_model=PersonStateOut)
def detect(mark_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    m = get_mark(db, user, mark_id)
    v = get_video(db, user, m.video_id)
    check_can_identify(get_project(db, user, v.project_id), v)
    check_role(db, m)
    if not control.person_running(m.id):
        start_identify(m.id)
    return PersonStateOut(state="running")


@router.get("/marks/{mark_id}/person", response_model=PersonStateOut)
def person(mark_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    return state_of(db, get_mark(db, user, mark_id))


@router.put("/marks/{mark_id}/person", response_model=PersonStateOut)
def choose(mark_id: int, body: PersonChoiceIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Keep one of the candidates as the person behind this mark (replaces an earlier choice)."""
    m = get_mark(db, user, mark_id)
    v = get_video(db, user, m.video_id)
    label = db.get(MarkingType, m.marking_type_id).label if m.marking_type_id else None
    try:
        person_store.choose(db, m, v.project_id, v.name, label, body.rank, "reviewer")
    except LookupError:
        raise HTTPException(404, "No such candidate (it may have been replaced or removed with the video)")
    return state_of(db, m)


@router.put("/marks/{mark_id}/person/manual", status_code=202, response_model=PersonStateOut)
def choose_by_click(mark_id: int, body: PersonClickIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """The reviewer clicked the person on the picture (when none of the suggestions was right): the box under the click is saved
    as the person behind this mark, replacing an earlier choice."""
    m = get_mark(db, user, mark_id)
    v = get_video(db, user, m.video_id)
    check_can_identify(get_project(db, user, v.project_id), v)
    check_role(db, m)
    if control.person_running(m.id):
        raise HTTPException(409, "Still looking; try again in a moment")
    control.person_start(m.id)
    worker.pick_person_at.delay(m.id, body.x, body.y, body.t, body.x2, body.y2)
    return PersonStateOut(state="running")


@router.delete("/marks/{mark_id}/person", status_code=204)
def clear(mark_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Forget the chosen person (the candidates stay, so another can be chosen)."""
    m = get_mark(db, user, mark_id)
    crop = person_store.crop_for_mark(db, m.id)
    if crop:
        person_store.delete_crop(db, crop)


@router.delete("/marks/{mark_id}/person/candidates", status_code=204)
def dismiss(mark_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """The reviewer said "none of these": the candidates go away, so the mark stops asking to be reviewed."""
    m = get_mark(db, user, mark_id)
    if control.person_running(m.id):
        raise HTTPException(409, "Still looking; try again in a moment")
    person_store.dismiss_candidates(m.video_id, m.id)


@router.get("/marks/{mark_id}/person/candidates/{rank}.jpg")
def candidate_image(mark_id: int, rank: int, db: Session = Depends(get_db), user: User = Depends(media_user)):
    m = get_mark(db, user, mark_id)
    f = person_store.candidate_image(m.video_id, m.id, rank)
    if not f.is_file():
        raise HTTPException(404, "No such picture")
    return FileResponse(f, media_type="image/jpeg")


@router.get("/person-crops/{crop_id}/image")
def crop_image(crop_id: int, db: Session = Depends(get_db), user: User = Depends(media_user)):
    c = get_person_crop(db, user, crop_id)
    if not c.file or not Path(c.file).is_file():
        raise HTTPException(404, "The picture file is missing")
    return FileResponse(c.file, media_type="image/jpeg")


@router.get("/projects/{project_id}/person-crops", response_model=list[PersonCropOut])
def list_crops(project_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Every saved person picture of the project, including those whose video was deleted."""
    get_project(db, user, project_id)
    return db.scalars(select(PersonCrop).where(PersonCrop.project_id == project_id)
                      .order_by(PersonCrop.video_id, PersonCrop.time_s, PersonCrop.id)).all()


@router.delete("/person-crops/{crop_id}", status_code=204)
def delete_crop(crop_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    person_store.delete_crop(db, get_person_crop(db, user, crop_id))


@router.delete("/videos/{video_id}/person-crops", status_code=204)
def delete_video_crops(video_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Delete the saved people pictures of one video (the video, its marks and the candidates are not touched)."""
    get_video(db, user, video_id)
    for c in db.scalars(select(PersonCrop).where(PersonCrop.video_id == video_id)).all():
        person_store.delete_crop(db, c)


# ---- which earlier IN person is this OUT person? (re-identification; a person always confirms) ----

def _out_crop(db: Session, user: User, crop_id: int) -> PersonCrop:
    c = get_person_crop(db, user, crop_id)
    if c.direction != "out":
        raise HTTPException(409, "Only OUT people can be matched with an earlier IN person")
    return c


@router.get("/person-crops/{crop_id}/suggestions", response_model=ReidSuggestionsOut)
def suggestions(crop_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    c = _out_crop(db, user, crop_id)
    out = ReidSuggestionsOut(available=person_store.reid_available(), matched_crop_id=c.matched_crop_id, match_source=c.match_source)
    if out.available:
        out.suggestions = [ReidSuggestionOut(crop_id=r["id"], score=r["score"], time_s=r["time_s"], taken_by=r["taken"], video_id=r["video_id"],
                                             video_name=r["video_name"], clock_at=r["clock_at"])
                           for r in person_store.suggest_ins(db, c)]
    return out


@router.put("/person-crops/{crop_id}/match", response_model=PersonCropOut)
def set_match(crop_id: int, body: MatchIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    c = _out_crop(db, user, crop_id)
    target = None
    if body.in_crop_id is not None:
        target = db.get(PersonCrop, body.in_crop_id)
        if (not target or target.project_id != c.project_id or not sessions.same_scope(db, c.video_id, target.video_id)
                or target.direction != "in" or target.id == c.id):
            raise HTTPException(422, "That is not an IN picture of the same video or counting session")
    person_store.set_match(db, c, target, body.rank)
    return PersonCropOut.model_validate(c)


@router.delete("/person-crops/{crop_id}/match", status_code=204)
def clear_match(crop_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    person_store.clear_match(db, _out_crop(db, user, crop_id))
