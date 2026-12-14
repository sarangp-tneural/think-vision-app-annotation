import logging
from datetime import timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..db import get_db
from .. import key_registry as kr, person_store, sessions
from ..deps import current_user, get_mark, get_video
from ..models import Mark, MarkingType, PersonCrop, Project, User, UserSettings
from ..schemas import MarkIn, MarkOut, MarkPatch, MarkingsImportIn, MarkingsImportOut, PointIn

router = APIRouter(tags=["marks"])
log = logging.getLogger(__name__)


def _usable_type(db: Session, project_id: int, type_id: int) -> MarkingType:
    t = db.get(MarkingType, type_id)
    if not t or t.project_id != project_id:
        raise HTTPException(422, "Unknown marking for this project")
    if t.archived:
        raise HTTPException(422, "This marking was removed")
    return t


@router.get("/videos/{video_id}/marks", response_model=list[MarkOut])
def list_marks(video_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    get_video(db, user, video_id)
    marks = db.scalars(select(Mark).where(Mark.video_id == video_id).order_by(Mark.time_s, Mark.id)).all()
    crops = dict(db.execute(select(PersonCrop.mark_id, PersonCrop.id).where(PersonCrop.video_id == video_id,
                                                                            PersonCrop.mark_id.is_not(None))).all())
    return [MarkOut.model_validate(m).model_copy(update={"person_crop_id": crops.get(m.id)}) for m in marks]


@router.post("/videos/{video_id}/marks", response_model=MarkOut, status_code=201)
def create_mark(video_id: int, body: MarkIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    v = get_video(db, user, video_id)
    if v.video_removed_at is not None:
        raise HTTPException(409, "The video file was deleted, so new marks cannot be added")
    if v.duration_s is not None and body.time_s > v.duration_s + 1:
        raise HTTPException(422, "time_s is beyond the end of the video")
    t = _usable_type(db, v.project_id, body.marking_type_id)
    m = Mark(video_id=video_id, created_by=user.id, time_s=body.time_s, marking_type_id=t.id, direction=t.direction)
    db.add(m)
    db.commit()
    _maybe_identify(db, v, m)
    return m


def _maybe_identify(db: Session, v, m: Mark) -> None:
    """If the project asks for it, start looking for the person behind this mark. Never gets in the way of marking."""
    try:
        p = db.get(Project, v.project_id)
        if p and p.identify_people:
            from .people import check_can_identify, start_identify

            check_can_identify(p, v)  # no line / video not ready: simply nothing to do
            if not sessions.role_allows(sessions.role_of(db, v.id), m.direction):
                return  # a counting session: this camera's role says this mark is not about someone this camera sees
            start_identify(m.id)
    except Exception as e:  # noqa: BLE001
        log.debug("not identifying the person for mark %s: %s", m.id, e)


@router.patch("/marks/{mark_id}", response_model=MarkOut)
def patch_mark(mark_id: int, body: MarkPatch, db: Session = Depends(get_db), user: User = Depends(current_user)):
    m = get_mark(db, user, mark_id)
    for k, val in body.model_dump(exclude_unset=True).items():
        if val is None:
            raise HTTPException(422, f"{k} cannot be null")
        if k == "marking_type_id":
            t = _usable_type(db, get_video(db, user, m.video_id).project_id, val)
            m.marking_type_id, m.direction = t.id, t.direction
        else:
            setattr(m, k, val)
    db.commit()
    return m


@router.put("/marks/{mark_id}/point", response_model=MarkOut)
def set_point(mark_id: int, body: PointIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Where on the picture this mark happened (normalised 0..1). Replaces any earlier point."""
    m = get_mark(db, user, mark_id)
    m.x, m.y = body.x, body.y
    db.commit()
    return m


@router.delete("/marks/{mark_id}/point", response_model=MarkOut)
def clear_point(mark_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    m = get_mark(db, user, mark_id)
    m.x = m.y = None
    db.commit()
    return m


@router.delete("/marks/{mark_id}", status_code=204)
def delete_mark(mark_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    db.delete(get_mark(db, user, mark_id))
    db.commit()


@router.delete("/videos/{video_id}/marks/last", response_model=MarkOut)
def undo_last(video_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Undo = delete the most recently *created* mark (not the latest by time), atomically."""
    get_video(db, user, video_id)
    m = db.scalar(select(Mark).where(Mark.video_id == video_id).order_by(Mark.id.desc()).limit(1)
                  .with_for_update())
    if not m:
        raise HTTPException(404, "Nothing to undo")
    out = MarkOut.model_validate(m)
    db.delete(m)
    db.commit()
    return out


def _free_key(db: Session, user: User, project_id: int, wanted: str | None) -> str:
    """The wanted key if it is allowed and unused, else the first free letter/digit."""
    taken = {t.key_code for t in db.scalars(select(MarkingType).where(
        MarkingType.project_id == project_id, MarkingType.archived.is_(False)))}
    s = db.get(UserSettings, user.id)
    taken |= set(kr.merge_with_defaults(s.key_bindings if s else None).values())
    if wanted and kr.is_allowed_key(wanted) and wanted not in taken:
        return wanted
    for code in [f"Key{c}" for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"] + [f"Digit{d}" for d in range(10)]:
        if code not in taken:
            return code
    raise HTTPException(422, "No free keys left for the new markings")


@router.post("/videos/{video_id}/marks/import", response_model=MarkingsImportOut)
def import_marks(video_id: int, body: MarkingsImportIn, db: Session = Depends(get_db),
                 user: User = Depends(current_user)):
    """Import a markings file. Markings are matched to this project's by label (new ones are created); marks past the
    end of the video are skipped. 'replace' first clears this video's marks and takes the file's lines / focus area."""
    v = get_video(db, user, video_id)
    if v.video_removed_at is not None:
        raise HTTPException(409, "The video file was deleted, so marks cannot be imported")
    data = body.data
    all_types = list(db.scalars(select(MarkingType).where(MarkingType.project_id == v.project_id)
                                .order_by(MarkingType.archived, MarkingType.sort_order, MarkingType.id)))
    by_label = {}
    for t in all_types:  # active types win over archived ones with the same label
        by_label.setdefault(t.label.strip().lower(), t)
    defs = {d.label.strip().lower(): d for d in data.marking_types}
    last = db.scalar(select(func.max(MarkingType.sort_order)).where(MarkingType.project_id == v.project_id))
    order = (last if last is not None else -1) + 1
    created: list[str] = []
    types: dict[str, MarkingType] = {}
    for m in data.marks:
        key = m.label.strip().lower()
        if key in types:
            continue
        t = by_label.get(key)
        if t is None:
            d = defs.get(key)
            t = MarkingType(project_id=v.project_id, label=m.label.strip(), direction=d.direction if d else None,
                            key_code=_free_key(db, user, v.project_id, d.key_code if d else None),
                            color=d.color if d else None, sort_order=order)
            order += 1
            db.add(t)
            db.flush()
            created.append(t.label)
            by_label[key] = t
        elif t.archived:
            t.key_code = _free_key(db, user, v.project_id, t.key_code)
            t.archived = False
            db.flush()
        types[key] = t
    if body.mode == "replace":
        db.execute(delete(Mark).where(Mark.video_id == video_id))
        if data.lines is not None:
            v.lines = [ln.model_dump(exclude_none=True) for ln in data.lines]
        v.roi = data.roi.model_dump() if data.roi else None
    imported = skipped = 0
    with_people: list = []
    for m in data.marks:
        if v.duration_s is not None and m.time_s > v.duration_s + 1:
            skipped += 1
            continue
        t = types[m.label.strip().lower()]
        ca = m.created_at
        if ca is not None and ca.tzinfo is None:
            ca = ca.replace(tzinfo=timezone.utc)
        mk = Mark(video_id=video_id, created_by=user.id, time_s=m.time_s, marking_type_id=t.id,
                  direction=t.direction, x=m.x, y=m.y)
        if ca is not None:
            mk.created_at = ca
        db.add(mk)
        imported += 1
        if m.person:
            with_people.append((mk, m, t.label))
    people = 0
    if with_people:
        db.flush()  # the marks need their ids
        restored = []
        for mk, m, label in with_people:
            crop = person_store.restore_person(db, v.project_id, mk, v.name, label, m.person)
            if crop:
                people += 1
                restored.append((crop, m.person))
        db.flush()
        person_store.link_restored_matches(restored)
    db.commit()
    return MarkingsImportOut(imported=imported, skipped=skipped, created_types=created, people=people)
