import csv
import io
import json
import time
import zipfile
from pathlib import Path

from typing import Literal

from fastapi import APIRouter, Depends, Response
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import current_user, get_video, media_user
from .. import person_store
from ..models import Mark, MarkingType, PersonCrop, User
from .videos import pick_video_file
from .sakshi import _evaluation, comparison_for

router = APIRouter(tags=["export"])


def _rows(db: Session, video_id: int):
    marks = db.scalars(select(Mark).where(Mark.video_id == video_id).order_by(Mark.time_s, Mark.id)).all()
    labels = {t.id: t.label for t in db.scalars(select(MarkingType).where(MarkingType.id.in_(
        {m.marking_type_id for m in marks if m.marking_type_id is not None})))} if marks else {}
    mark_rows = [[m.id, round(m.time_s, 3), labels.get(m.marking_type_id, ""), m.direction or "",
                  "" if m.x is None else round(m.x, 4), "" if m.y is None else round(m.y, 4),
                  m.created_at.isoformat()] for m in marks]
    cmp = comparison_for(db, video_id)
    cmp_rows = []
    for k, c in [("in", cmp["in"]), ("out", cmp["out"]), ("total", cmp["total"])] + [(t["label"], t) for t in cmp["types"]]:
        cmp_rows.append([k, c["manual"], "" if c["sakshi"] is None else c["sakshi"],
                         "" if c["diff"] is None else c["diff"],
                         "" if c["percent"] is None else c["percent"], c["status"]])
    return mark_rows, cmp_rows, _eval_rows(db, video_id), _type_eval_rows(db, video_id)


EVAL_HEAD = ["metric", "value"]
EVAL_LABELS = [("actual", "actual (manual)"), ("system", "system (Sakshi)"), ("tp", "TP"), ("fp", "FP"), ("fn", "FN"),
               ("over_under", "over(+)/under(-) count"), ("precision", "precision %"), ("recall", "recall %"),
               ("gender_accuracy", "gender accuracy overall %"), ("male_accuracy", "male accuracy %"),
               ("female_accuracy", "female accuracy %"), ("gender_coverage", "gender coverage %")]


def _eval_rows(db: Session, video_id: int):
    m = _evaluation(db, video_id).metrics
    return [[label, "" if m[k] is None else m[k]] for k, label in EVAL_LABELS]


TYPE_HEAD = ["marking", "actual", "system", "tp", "fp", "fn", "over_under", "precision %", "recall %"]


def _type_eval_rows(db: Session, video_id: int):
    return [[t.label] + ["" if t.metrics[k] is None else t.metrics[k]
                         for k in ("actual", "system", "tp", "fp", "fn", "over_under", "precision", "recall")]
            for t in _evaluation(db, video_id).types]


MARK_HEAD = ["id", "time_s", "marking", "direction", "x", "y", "created_at"]
CMP_HEAD = ["metric", "manual", "sakshi", "difference", "difference_percent", "status"]


def _safe(cell):
    """Neutralise spreadsheet formula injection."""
    return "'" + cell if isinstance(cell, str) and cell[:1] in "=+-@\t\r" else cell


@router.get("/videos/{video_id}/export.csv")
def export_csv(video_id: int, db: Session = Depends(get_db), user: User = Depends(media_user)):
    get_video(db, user, video_id)
    marks, cmp, ev, tev = _rows(db, video_id)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["# comparison"])
    w.writerow(CMP_HEAD)
    w.writerows(cmp)
    w.writerow([])
    w.writerow(["# evaluation"])
    w.writerow(EVAL_HEAD)
    w.writerows(ev)
    w.writerow([])
    w.writerow(["# evaluation by marking"])
    w.writerow(TYPE_HEAD)
    w.writerows(tev)
    w.writerow([])
    w.writerow(["# marks"])
    w.writerow(MARK_HEAD)
    w.writerows(marks)
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="video-{video_id}.csv"'})


def _markings_json(db: Session, v) -> str:
    marks = db.scalars(select(Mark).where(Mark.video_id == v.id).order_by(Mark.time_s, Mark.id)).all()
    used = {m.marking_type_id for m in marks if m.marking_type_id is not None}
    types = [t for t in db.scalars(select(MarkingType).where(MarkingType.project_id == v.project_id)
                                   .order_by(MarkingType.sort_order, MarkingType.id)) if not t.archived or t.id in used]
    by_id = {t.id: t.label for t in types}
    crops = {c.mark_id: c for c in db.scalars(select(PersonCrop).where(PersonCrop.video_id == v.id, PersonCrop.mark_id.is_not(None)))}

    by_crop_id = {c.id: c for c in crops.values()}

    def mark_json(m):
        d = {"time_s": m.time_s, "label": by_id[m.marking_type_id], "x": m.x, "y": m.y, "created_at": m.created_at.isoformat()}
        c = crops.get(m.id)
        person = person_store.export_person(c, by_crop_id.get(c.matched_crop_id) if c else None)
        if person:
            d["person"] = person  # the picture of who it was travels with the mark
        return d

    body = {
        "version": 1,
        "video": {"name": v.name, "duration_s": v.duration_s},
        "lines": v.lines or [],
        "roi": v.roi,
        "marking_types": [{"label": t.label, "direction": t.direction, "key_code": t.key_code, "color": t.color}
                          for t in types],
        "marks": [mark_json(m) for m in marks if m.marking_type_id in by_id],
    }
    return json.dumps(body, indent=1)


@router.get("/videos/{video_id}/markings.json")
def export_markings(video_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Lossless markings file: marking types (by label), marks, and this video's lines / focus area. Re-importable."""
    v = get_video(db, user, video_id)
    return Response(_markings_json(db, v), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="markings-video-{video_id}.json"'})


class _Sink(io.RawIOBase):
    """A write-only stream that hands the bytes to whoever is iterating (so a zip can be streamed, not built in memory)."""

    def __init__(self):
        self.chunks: list[bytes] = []
        self.pos = 0

    def writable(self):
        return True

    def write(self, b):
        self.chunks.append(bytes(b))
        self.pos += len(b)
        return len(b)

    def tell(self):
        return self.pos

    def drain(self):
        out, self.chunks = self.chunks, []
        return b"".join(out)


def _zip_stream(path: Path, name: str, markings: str):
    sink = _Sink()
    with zipfile.ZipFile(sink, "w", zipfile.ZIP_STORED) as zf:  # the video is already compressed
        zf.writestr("markings.json", markings)
        yield sink.drain()
        # a bare name would stamp the entry 1980-01-01: give it the file's real modified time instead
        info = zipfile.ZipInfo(name, date_time=time.localtime(max(path.stat().st_mtime, 315532800))[:6])
        info.compress_type = zipfile.ZIP_STORED
        with zf.open(info, "w", force_zip64=True) as dst, open(path, "rb") as src:
            while chunk := src.read(1024 * 1024):
                dst.write(chunk)
                yield sink.drain()
    yield sink.drain()


@router.get("/videos/{video_id}/bundle.zip")
def export_bundle(video_id: int, kind: Literal["original", "playback"] = "original",
                  db: Session = Depends(get_db), user: User = Depends(media_user)):
    """The video file and its markings file together in one zip (streamed, so big videos are fine)."""
    v = get_video(db, user, video_id)
    path, name = pick_video_file(v, kind)
    markings = _markings_json(db, v)
    return StreamingResponse(_zip_stream(path, name, markings), media_type="application/zip",
                             headers={"Content-Disposition": f'attachment; filename="video-{video_id}-with-markings.zip"'})


@router.get("/videos/{video_id}/export.xlsx")
def export_xlsx(video_id: int, db: Session = Depends(get_db), user: User = Depends(media_user)):
    get_video(db, user, video_id)
    marks, cmp, ev, tev = _rows(db, video_id)
    wb = Workbook()
    ws = wb.active
    ws.title = "Comparison"
    ws.append(CMP_HEAD)
    for r in cmp:
        ws.append([_safe(c) for c in r])
    ws3 = wb.create_sheet("Evaluation")
    ws3.append(EVAL_HEAD)
    for r in ev:
        ws3.append([_safe(c) for c in r])
    ws4 = wb.create_sheet("Evaluation by marking")
    ws4.append(TYPE_HEAD)
    for r in tev:
        ws4.append([_safe(c) for c in r])
    ws2 = wb.create_sheet("Marks")
    ws2.append(MARK_HEAD)
    for r in marks:
        ws2.append([_safe(c) for c in r])
    buf = io.BytesIO()
    wb.save(buf)
    return Response(buf.getvalue(),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="video-{video_id}.xlsx"'})
