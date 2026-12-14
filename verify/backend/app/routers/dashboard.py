from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import dashboard as dash
from ..db import get_db
from ..deps import current_user, get_project
from ..models import Mark, Project, User

router = APIRouter(prefix="/dashboard", tags=["dashboard"])
MAX_VIDEOS = 500


def _project_ids(db: Session, user: User, project_id: int | None) -> list[int]:
    if project_id is not None:
        return [get_project(db, user, project_id).id]  # 404 when it is not the user's
    return list(db.scalars(select(Project.id).where(Project.owner_id == user.id).order_by(Project.id)))


@router.get("")
def get_dashboard(project_id: int | None = None, days: int = Query(30, ge=0, le=3650),
                  group: Literal["project", "camera"] = "project",
                  db: Session = Depends(get_db), user: User = Depends(current_user)):
    """One payload for the dashboard. days=0 means all time. Only the user's own projects are ever included."""
    pids = _project_ids(db, user, project_id)
    since = datetime.now(timezone.utc) - timedelta(days=days) if days else None
    rows = dash.evaluation_rows(db, pids, since)
    groups = dash.group_rows(rows, group)
    markings = dash.marking_totals(rows)
    ids = [r["id"] for r in rows]
    marks_per_day: list[dict] = []
    if ids:
        marks_per_day = [{"date": str(d), "marks": n} for d, n in db.execute(
            select(func.date(Mark.created_at), func.count()).where(Mark.video_id.in_(ids)).group_by(func.date(Mark.created_at)).order_by(func.date(Mark.created_at)))]
    status_counts: dict[str, int] = {}
    for r in rows:
        status_counts[r["status"]] = status_counts.get(r["status"], 0) + 1
    projects = [{"id": p.id, "name": p.name} for p in db.scalars(select(Project).where(Project.owner_id == user.id).order_by(func.lower(Project.name)))]
    shown = rows[:MAX_VIDEOS]
    return {
        "filters": {"project_id": project_id, "days": days, "group": group},
        "projects": projects,
        "cards": dash.cards(rows),
        "findings": dash.findings(rows, groups, markings),
        "groups": groups,
        "markings": markings,
        "trend": dash.trend(rows),
        "activity": {"marks_per_day": marks_per_day, "videos_per_day": [{"date": t["date"], "videos": t["videos"]} for t in dash.trend(rows)],
                     "funnel": dash.funnel(rows)},
        "status_counts": status_counts,
        "videos": [{k: v for k, v in r.items() if k not in ("types",)} for r in shown],
        "truncated": len(rows) > MAX_VIDEOS,
    }
