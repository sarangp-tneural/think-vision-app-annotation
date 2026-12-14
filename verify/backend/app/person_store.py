"""Files and rows for "the person behind a mark". The temporary candidates live in the video's folder (and go with it); a CHOSEN
person becomes a PersonCrop row plus a JPEG under data/people/{project_id}/, which only an explicit delete (or the project) removes."""
import base64
import binascii
import json
import shutil
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import settings
from .models import Mark, PersonCrop, Video
from .storage import candidates_dir, people_dir
from .vision import reid
from .vision.pipeline import Found, norm_box

CANDIDATES = "candidates.json"


def clock_of(started_at: datetime | None, time_s: float) -> datetime | None:
    """The real time of a moment `time_s` seconds into a video that really started at `started_at` (None when that is not known)."""
    return started_at + timedelta(seconds=time_s) if started_at is not None else None


def refresh_clock(db: Session, video: Video) -> None:
    """The video's recorded-at changed: every picture of it gets its real time again (cleared when the video has none)."""
    for c in db.scalars(select(PersonCrop).where(PersonCrop.video_id == video.id)):
        c.clock_at = clock_of(video.started_at, c.time_s)


def write_candidates(video_id: int, mark_id: int, found: Found) -> dict:
    """Save what the detector found for one mark (replacing any earlier result) and return it."""
    d = candidates_dir(video_id, mark_id)
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True, exist_ok=True)
    w, h = found.width, found.height
    items = []
    for i, (c, jpg) in enumerate(zip(found.candidates, found.crops), start=1):
        (d / f"rank_{i}.jpg").write_bytes(jpg)
        items.append({"rank": i, "reason": c.reason, "t": round(c.t, 3),
                      "dist_px": None if c.dist_px == float("inf") else round(c.dist_px, 1),
                      "box": norm_box(c.box, w, h),
                      "track": [[round(t, 3), *norm_box(b, w, h)] for t, b in c.boxes]})
    data = {"mark_id": mark_id, "video_id": video_id, "confident": found.confident, "candidates": items}
    tmp = d / (CANDIDATES + ".tmp")
    tmp.write_text(json.dumps(data))
    tmp.replace(d / CANDIDATES)
    return data


def read_candidates(video_id: int, mark_id: int) -> dict | None:
    try:
        return json.loads((candidates_dir(video_id, mark_id) / CANDIDATES).read_text())
    except (OSError, ValueError):
        return None


def candidate_image(video_id: int, mark_id: int, rank: int) -> Path:
    return candidates_dir(video_id, mark_id) / f"rank_{rank}.jpg"


def dismiss_candidates(video_id: int, mark_id: int) -> None:
    """"None of these": forget the candidates of a mark (a chosen person is not touched)."""
    shutil.rmtree(candidates_dir(video_id, mark_id), ignore_errors=True)


def crop_for_mark(db: Session, mark_id: int) -> PersonCrop | None:
    return db.scalar(select(PersonCrop).where(PersonCrop.mark_id == mark_id))


def choose(db: Session, mark: Mark, project_id: int, video_name: str, marking_label: str | None, rank: int, source: str,
           overridden: bool | None = None) -> PersonCrop:
    """Keep candidate `rank` as THE person for this mark (replacing an earlier choice). Raises LookupError if there is no such
    candidate or its picture is gone."""
    data = read_candidates(mark.video_id, mark.id)
    cand = next((c for c in (data or {}).get("candidates", []) if c["rank"] == rank), None)
    src = candidate_image(mark.video_id, mark.id, rank)
    if cand is None or not src.is_file():
        raise LookupError("no such candidate")
    crop = crop_for_mark(db, mark.id)
    old_file = crop.file if crop else None
    if crop is None:
        crop = PersonCrop(project_id=project_id, mark_id=mark.id, file="")
        db.add(crop)
    crop.video_id, crop.video_name, crop.time_s = mark.video_id, video_name, mark.time_s
    crop.direction, crop.marking_label = mark.direction, marking_label
    crop.box, crop.track = cand["box"], cand["track"]
    crop.source = source
    crop.overridden = (source == "reviewer" and rank != 1) if overridden is None else overridden
    crop.embedding = None  # a new picture: its appearance vector is computed again when needed
    video = db.get(Video, mark.video_id)
    crop.clock_at = clock_of(video.started_at if video else None, mark.time_s)
    db.flush()  # the id names the file
    dest = people_dir(project_id) / f"{crop.id}.jpg"
    shutil.copyfile(src, dest)
    crop.file = str(dest)
    if old_file and old_file != crop.file:
        Path(old_file).unlink(missing_ok=True)
    db.commit()
    return crop


def delete_crop(db: Session, crop: PersonCrop) -> None:
    f = crop.file
    for o in db.scalars(select(PersonCrop).where(PersonCrop.matched_crop_id == crop.id)):  # their match is gone: not checked any more
        o.matched_crop_id = o.match_source = o.match_rank = None
    db.delete(crop)
    db.commit()
    if f:
        Path(f).unlink(missing_ok=True)


def export_person(crop: PersonCrop | None, matched: PersonCrop | None = None) -> dict | None:
    """What a markings file keeps about a mark's person (the picture is embedded), or None when there is no picture to keep.
    `matched` is the IN picture a person confirmed for this OUT picture; it is named by its time."""
    if crop is None or not crop.file or not Path(crop.file).is_file():
        return None
    d = {"box": crop.box, "track": crop.track, "source": crop.source, "overridden": crop.overridden,
         "image": base64.b64encode(Path(crop.file).read_bytes()).decode("ascii")}
    if crop.match_source:
        d.update(match_source=crop.match_source, match_rank=crop.match_rank,
                 match_in_time_s=matched.time_s if matched is not None else None)
    return d


MAX_IMAGE_BYTES = 300_000


def restore_person(db: Session, project_id: int, mark: Mark, video_name: str, marking_label: str | None, p) -> PersonCrop | None:
    """Bring a person's picture back from a markings file (p is a MarkingsFilePerson). Returns None if the picture is not a usable JPEG.
    The mark must already have its id (flush first)."""
    try:
        raw = base64.b64decode(p.image, validate=True)
    except (binascii.Error, ValueError):
        return None
    if not raw.startswith(b"\xff\xd8") or len(raw) > MAX_IMAGE_BYTES:
        return None
    crop = PersonCrop(project_id=project_id, video_id=mark.video_id, mark_id=mark.id, video_name=video_name, time_s=mark.time_s,
                      direction=mark.direction, marking_label=marking_label, box=list(p.box), track=[list(r) for r in p.track],
                      source=p.source, overridden=p.overridden, file="",
                      clock_at=clock_of(getattr(db.get(Video, mark.video_id), "started_at", None), mark.time_s))
    if p.match_source == "none" or (p.match_source == "reviewer" and p.match_in_time_s is not None):
        crop.match_source, crop.match_rank = p.match_source, p.match_rank  # the link itself is made by link_restored_matches
    db.add(crop)
    db.flush()
    dest = people_dir(project_id) / f"{crop.id}.jpg"
    dest.write_bytes(raw)
    crop.file = str(dest)
    return crop


def link_restored_matches(restored: list[tuple[PersonCrop, object]]) -> None:
    """After a markings file brought pictures back: connect each OUT picture to its IN picture (named by time in the file).
    restored = (crop, MarkingsFilePerson) pairs. An IN picture that did not come back leaves the OUT as 'not checked'."""
    ins = [c for c, _ in restored if c.direction == "in"]
    for crop, p in restored:
        if p.match_source != "reviewer" or p.match_in_time_s is None:
            continue
        target = next((i for i in ins if abs(i.time_s - p.match_in_time_s) < 1e-6 and i.video_id == crop.video_id), None)
        if target is None:
            crop.match_source = crop.match_rank = None
        else:
            crop.matched_crop_id = target.id


def stats(db: Session, project_id: int) -> dict:
    mrows = [r for r in db.scalars(select(PersonCrop.match_rank).where(PersonCrop.project_id == project_id,
                                                                    PersonCrop.match_source == "reviewer"))]
    rows = db.execute(select(PersonCrop.source, PersonCrop.overridden).where(PersonCrop.project_id == project_id)).all()
    auto = sum(1 for s, o in rows if s == "auto" and not o)
    confirmed = sum(1 for s, o in rows if s == "reviewer" and not o)
    corrected = sum(1 for s, o in rows if o)
    total = len(rows)
    return {"total": total, "auto": auto, "confirmed": confirmed, "corrected": corrected,
            "first_pick_right": round((auto + confirmed) / total, 4) if total else None,
            "matched": len(mrows),
            "match_first_right": round(sum(1 for r in mrows if r == 1) / len(mrows), 4) if mrows else None}


# ---- re-identification: which earlier IN person is this OUT person? ----

_reid = None


def reid_available() -> bool:
    return (settings.data_dir / "models" / settings.reid_model).is_file()


def get_reid():
    """The re-ID model, loaded once per process."""
    global _reid
    if _reid is None:
        _reid = reid.OnnxReid(settings.data_dir / "models" / settings.reid_model, threads=settings.reid_threads)
    return _reid


def ensure_features(db: Session, crops: list[PersonCrop]) -> None:
    """Compute (and keep) the appearance vector of every picture that has none yet."""
    import cv2

    todo, imgs = [], []
    for c in crops:
        if c.embedding is None and c.file:
            img = cv2.imread(c.file)
            if img is not None:
                todo.append(c)
                imgs.append(img)
    if not todo:
        return
    for c, f in zip(todo, get_reid().features(imgs)):
        c.embedding = f
    db.commit()


def gender_of(label: str | None) -> str | None:
    """"male" or "female" from a marking label such as "Female OUT"; None when the label says nothing (e.g. "IN (gender unknown)")."""
    first = (label or "").strip().lower().split(" ")[0]
    return first if first in ("male", "female") else None


def suggest_ins(db: Session, out: PersonCrop, n: int = 3) -> list[dict]:
    """The n earlier IN pictures that look most like this OUT picture, best first: [{id, score, time_s, taken, video_id, video_name,
    clock_at}] (taken = the OUT picture that already claimed that IN, if any).
    A video on its own: the IN pictures of the same video, earlier in the video. A video in a counting session: the IN pictures of
    every camera of the session (an entrance camera, say), earlier in REAL time (both pictures need a real time for that; a picture
    of another camera without one cannot be compared and is left out)."""
    from . import sessions

    if out.video_id is None:
        return []
    scope = sessions.scope_video_ids(db, out.video_id)
    group = list(db.scalars(select(PersonCrop).where(PersonCrop.video_id.in_(scope), PersonCrop.direction.in_(("in", "out")))))
    cross = len(scope) > 1
    if cross and out.clock_at is not None:
        out_when = out.clock_at.timestamp()
        ins = [c for c in group if c.direction == "in" and c.clock_at is not None and c.clock_at.timestamp() < out_when]
    else:  # one video, or the OUT has no real time: only pictures of its own video can be ordered (by video time)
        out_when = out.time_s
        ins = [c for c in group if c.direction == "in" and c.video_id == out.video_id and c.time_s < out.time_s]
    g = gender_of(out.marking_label)
    if g:  # a woman's OUT is never offered a man's IN (an IN whose gender was not marked stays possible)
        ins = [c for c in ins if gender_of(c.marking_label) in (None, g)]
    if not ins:
        return []
    ensure_features(db, [out, *ins])
    if out.embedding is None:
        return []
    claimed = {c.matched_crop_id: c.id for c in group if c.matched_crop_id and c.id != out.id}
    when = (lambda c: c.clock_at.timestamp()) if (cross and out.clock_at is not None) else (lambda c: c.time_s)
    ranked = reid.rank_ins(out.embedding, out_when,
                           [{"id": c.id, "time_s": c.time_s, "at": when(c), "feat": c.embedding, "taken": claimed.get(c.id)} for c in ins],
                           settings.reid_colour_weight, n)
    by_id = {c.id: c for c in ins}
    for r in ranked:
        c = by_id[r["id"]]
        r.update(video_id=c.video_id, video_name=c.video_name, clock_at=c.clock_at)
    return ranked


def set_match(db: Session, out: PersonCrop, target: PersonCrop | None, rank: int | None) -> None:
    """A person confirmed which IN picture this OUT picture is (target), or that there is none (target None)."""
    out.matched_crop_id = target.id if target else None
    out.match_source = "reviewer" if target else "none"
    out.match_rank = rank if target else None
    db.commit()


def clear_match(db: Session, out: PersonCrop) -> None:
    out.matched_crop_id = out.match_source = out.match_rank = None
    db.commit()

