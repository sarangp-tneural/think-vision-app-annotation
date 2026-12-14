import shutil

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import case, delete, func, select
from sqlalchemy.orm import Session

from .. import control, liveness, worker
from ..config import settings
from ..db import get_db
from ..deps import current_user, get_project
from ..dashboard import evaluation_rows
from ..marking_defaults import seed_defaults
from ..metrics import rollup, rollup_markings
from ..models import Camera, Mark, MarkingType, PersonCrop, Project, SakshiResult, User, Video
from ..schemas import ProjectIn, ProjectOut, ProjectPatch
from ..sql import sakshi_has_value

router = APIRouter(prefix="/projects", tags=["projects"])


def with_summary(db: Session, projects: list[Project]) -> list[ProjectOut]:
    """ProjectOut with totals for the project cards: four grouped queries, however many projects there are."""
    outs = [ProjectOut.model_validate(p) for p in projects]
    if not outs:
        return outs
    by_id = {o.id: o for o in outs}
    ids = list(by_id)
    last: dict[int, list] = {i: [by_id[i].created_at] for i in ids}

    for pid, n, rec, conn, proc, failed, dur, newest in db.execute(
        select(Video.project_id, func.count(),
               func.count(case((Video.status == "recording", 1))), func.count(case((Video.status == "connecting", 1))),
               func.count(case((Video.status == "processing", 1))),
               func.count(case((Video.status == "failed", 1))), func.coalesce(func.sum(Video.duration_s), 0.0), func.max(Video.created_at))
        .where(Video.project_id.in_(ids)).group_by(Video.project_id)
    ):
        o = by_id[pid]
        o.video_count, o.recording_count, o.connecting_count = n, rec, conn
        o.processing_count, o.failed_count, o.total_duration_s = proc, failed, float(dur)
        last[pid].append(newest)

    for pid, n in db.execute(select(Camera.project_id, func.count()).where(Camera.project_id.in_(ids)).group_by(Camera.project_id)):
        by_id[pid].camera_count = n

    for pid, direction, n, newest in db.execute(
        select(Video.project_id, Mark.direction, func.count(), func.max(Mark.created_at))
        .join(Video, Video.id == Mark.video_id).where(Video.project_id.in_(ids)).group_by(Video.project_id, Mark.direction)
    ):
        o = by_id[pid]
        o.mark_total += n
        if direction == "in":
            o.mark_in += n
        elif direction == "out":
            o.mark_out += n
        last[pid].append(newest)

    for pid, n in db.execute(
        select(Video.project_id, func.count(Video.id)).join(SakshiResult, SakshiResult.video_id == Video.id)
        .where(Video.project_id.in_(ids), sakshi_has_value()).group_by(Video.project_id)
    ):
        by_id[pid].compared_count = n

    for pid, times in last.items():
        by_id[pid].last_activity_at = max(t for t in times if t is not None)
    return outs


@router.get("", response_model=list[ProjectOut])
def list_projects(db: Session = Depends(get_db), user: User = Depends(current_user)):
    """The user's projects with their totals, most recently active first."""
    projects = list(db.scalars(select(Project).where(Project.owner_id == user.id)).all())
    outs = with_summary(db, projects)
    return sorted(outs, key=lambda o: (o.last_activity_at, o.id), reverse=True)


@router.post("", response_model=ProjectOut, status_code=201)
def create_project(body: ProjectIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    p = Project(name=body.name.strip(), owner_id=user.id)
    db.add(p)
    db.flush()
    seed_defaults(db, p.id)
    db.commit()
    return with_summary(db, [p])[0]


@router.patch("/{project_id}", response_model=ProjectOut)
def patch_project(project_id: int, body: ProjectPatch, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Change project settings. Turning still moments off only hides the buttons; results already found are kept.
    keep_format only affects videos whose playable copy is made from now on."""
    p = get_project(db, user, project_id)
    if body.still_moments is not None:
        p.still_moments = body.still_moments
    if body.keep_format is not None:
        p.keep_format = body.keep_format
    if body.identify_people is not None:
        p.identify_people = body.identify_people
    if body.bounce_s is not None:
        p.bounce_s = body.bounce_s
    if body.cleanup_days is not None:
        p.cleanup_days = body.cleanup_days or None
    if body.person_model is not None:
        p.person_model = body.person_model or None
    db.commit()
    return with_summary(db, [p])[0]


@router.get("/{project_id}/evaluation")
def project_evaluation(project_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Accuracy report of every video of the project, and the totals (counts summed, then divided)."""
    get_project(db, user, project_id)
    rows = evaluation_rows(db, [project_id])
    types = list(db.scalars(select(MarkingType).where(MarkingType.project_id == project_id)
                            .order_by(MarkingType.archived, MarkingType.sort_order, MarkingType.id)))
    per_type: dict[int, list[dict]] = {t.id: [] for t in types}
    for r in rows:
        for t in r["types"]:
            per_type[t["id"]].append({"actual": t["actual"], "system": t["system"], "tp": t["tp"]})
    by_marking = [{"id": t.id, "label": t.label, "direction": t.direction, "archived": t.archived,
                   "metrics": rollup_markings(per_type[t.id])}
                  for t in types if per_type[t.id] and (not t.archived or any(x["actual"] for x in per_type[t.id]))]
    return {"videos": [{"id": r["id"], "name": r["name"], "created_at": r["created_at"], "tp_source": r["tp_source"],
                        "metrics": r["metrics"]} for r in rows],
            "total": rollup(rows), "types": by_marking}


@router.delete("/{project_id}", status_code=204)
def delete_project(project_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Remove a project with its videos, marks, results and cameras. Refused while something is still recording."""
    delete_project_row(db, get_project(db, user, project_id))


def delete_project_row(db: Session, p: Project) -> None:
    """The deletion itself: 409 while a recording of the project is really running."""
    videos = list(db.scalars(select(Video).where(Video.project_id == p.id)).all())
    active = [v.id for v in videos if v.status in ("connecting", "recording")]
    if active:
        live = liveness.live_among(active, worker.celery)
        if live is None or live:
            raise HTTPException(409, "Cannot delete while a recording is running. Stop it first.")
        for vid in active:
            control.clear_stop(vid)
    ids = [v.id for v in videos]
    if ids:
        db.execute(delete(SakshiResult).where(SakshiResult.video_id.in_(ids)))
        db.execute(delete(Mark).where(Mark.video_id.in_(ids)))
        db.execute(delete(Video).where(Video.id.in_(ids)))
    db.execute(delete(PersonCrop).where(PersonCrop.project_id == p.id))  # the only thing that deletes people pictures with their project
    db.execute(delete(Camera).where(Camera.project_id == p.id))
    db.execute(delete(MarkingType).where(MarkingType.project_id == p.id))
    db.delete(p)
    db.commit()
    for vid in ids:
        shutil.rmtree(settings.data_dir / "videos" / str(vid), ignore_errors=True)
    shutil.rmtree(settings.data_dir / "people" / str(p.id), ignore_errors=True)
