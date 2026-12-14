"""Replay every mark that has a known right person and report how well person identification does. Uses the real app code
(app.vision), the app database and the playable copies, so what it measures is what runs in production.

  cd backend && uv run python ../scripts/eval_person.py                       # the settings in config.py
  cd backend && uv run python ../scripts/eval_person.py --model yolo26s-960.onnx --imgsz 960 --conf 0.2 --json /tmp/a.json
  options: --video ID (repeat) --fps --before --after --threads --max-n 50 --truth crops|pins|both

The right person comes from (1) a saved person picture for the mark (its box track), else (2) the reviewer's pin (📍).
A saved picture the computer chose by itself ("auto") is the computer agreeing with itself, so rows are labelled by where the
answer came from and totals are shown for each kind. Caution: a saved picture only exists when the reviewer found the person among
the candidates shown, so "crop" rows are biased towards success (marks where the person was missed, and "None of these", have no
picture). Pins are the unbiased kind: use them to judge detection, and add pins to missed marks to make the numbers honest. Reported, per kind and in total:
  detected   the right person was seen by the detector at all
  top1/top3  the right person is first / among the first 3 candidates
  anywhere   the right person is somewhere in the ranked list
  confident  marks the computer would save by itself, and how many of those were right
"""
import argparse
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from sqlalchemy import select  # noqa: E402

from app.config import settings  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.models import Mark, PersonCrop, Video  # noqa: E402
from app.vision.detect import OnnxPersonDetector  # noqa: E402
from app.vision.evalutil import rank_of, right_track, summarise, truth_from_track  # noqa: E402
from app.vision.frames import probe_size, read_window  # noqa: E402
from app.vision.pick import rank_candidates  # noqa: E402
from app.vision.pipeline import track_window  # noqa: E402


def cases(video_ids: list[int], kinds: str):
    """[(video, mark, truth track or None, pin or None, kind)] for every mark with an answer."""
    out = []
    with SessionLocal() as db:
        q = select(Video).where(Video.lines.is_not(None), Video.playback_path.is_not(None), Video.video_removed_at.is_(None))
        if video_ids:
            q = q.where(Video.id.in_(video_ids))
        for v in db.scalars(q):
            if not v.lines or not Path(v.playback_path).exists():
                continue
            crops = {c.mark_id: c for c in db.scalars(select(PersonCrop).where(PersonCrop.video_id == v.id))}
            for m in db.scalars(select(Mark).where(Mark.video_id == v.id).order_by(Mark.time_s)):
                c = crops.get(m.id)
                pin = (m.x, m.y) if m.x is not None and m.y is not None else None
                if c is not None and c.track and kinds in ("crops", "both"):
                    out.append((v, m, c.track, None, f"crop-{c.source}"))
                elif pin and kinds in ("pins", "both"):
                    out.append((v, m, None, pin, "pin"))
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", type=int, action="append", default=[])
    ap.add_argument("--model", default=settings.person_model)
    ap.add_argument("--imgsz", type=int, default=None, help="default: the model's own input size")
    ap.add_argument("--conf", type=float, default=settings.person_conf)
    ap.add_argument("--fps", type=float, default=settings.person_fps)
    ap.add_argument("--before", type=float, default=settings.person_before_s)
    ap.add_argument("--after", type=float, default=settings.person_after_s)
    ap.add_argument("--threads", type=int, default=settings.person_threads)
    ap.add_argument("--tracker", choices=["iou", "byte"], default=settings.person_tracker)
    ap.add_argument("--relink", action="store_true", default=settings.person_relink, help="with --tracker byte: join broken pieces of a person by appearance")
    ap.add_argument("--joint", action="store_true", help="decide marks that are close in time together (one person is not the answer for two)")
    ap.add_argument("--truth", choices=["crops", "pins", "both"], default="both")
    ap.add_argument("--max-n", type=int, default=50, help="how many candidates to rank (to see 'anywhere')")
    ap.add_argument("--json", help="write every row and the totals here")
    args = ap.parse_args()

    todo = cases(args.video, args.truth)
    if not todo:
        sys.exit("No marks with a saved person or a pin on videos that still have their playable copy.")
    from app.vision.catalog import model_file
    det = OnnxPersonDetector(model_file(settings.data_dir / "models", args.model, args.imgsz or settings.person_imgsz), conf=args.conf, size=args.imgsz, threads=args.threads)
    print(f"{len(todo)} marks | model {args.model} imgsz {args.imgsz} conf {args.conf} fps {args.fps} window -{args.before}/+{args.after}s")

    features = None
    if args.relink:
        from app.vision.reid import OnnxReid
        features = OnnxReid(settings.data_dir / "models" / settings.reid_model, settings.reid_threads).features
    rows = []

    def record(v, m, track, pin, kind, samples, cands, confident, secs, w, h):
        truth = truth_from_track(track, w, h) if track else None
        pin_px = (pin[0] * w, pin[1] * h) if pin else None
        right = right_track(samples, m.time_s, truth, pin_px)
        rank = rank_of(right, [c.track for c in cands])
        rows.append(dict(video=v.id, mark=m.id, t=m.time_s, direction=m.direction, kind=kind, people=len({tid for _, d in samples for tid, _ in d}),
                         right_seen=right is not None, rank=rank, confident=bool(cands) and confident, seconds=secs))
        print(f"  video {v.id} mark {m.id} {m.time_s:7.1f}s {m.direction or '-':3} {kind:13} people {rows[-1]['people']:2} "
              f"right {'seen' if right is not None else 'NOT SEEN':8} rank {rank if rank else '-'} {'confident' if rows[-1]['confident'] else ''}")

    def size(v):
        return (v.playback_width, v.playback_height) if v.playback_width and v.playback_height else probe_size(Path(v.playback_path))

    if args.joint:  # marks within one window of each other are decided together (the pin is NOT given: it is the answer here)
        from app.vision.pipeline import identify_group
        by_video: dict[int, list] = defaultdict(list)
        for c in todo:
            by_video[c[0].id].append(c)
        for items in by_video.values():
            items.sort(key=lambda c: c[1].time_s)
            groups_, cur = [], [items[0]]
            for c in items[1:]:
                if c[1].time_s - cur[-1][1].time_s <= args.before + args.after:
                    cur.append(c)
                else:
                    groups_.append(cur)
                    cur = [c]
            groups_.append(cur)
            for grp in groups_:
                v = grp[0][0]
                w, h = size(v)
                ln = v.lines[0]
                t0 = time.time()
                found = identify_group(Path(v.playback_path), w, h, [dict(id=m.id, t=m.time_s, direction=m.direction, pin=None) for _, m, *_ in grp],
                                       (ln["x1"], ln["y1"], ln["x2"], ln["y2"]), ln.get("in_side"), det, args.fps, args.before, args.after,
                                       args.max_n, args.tracker, features)
                secs = (time.time() - t0) / len(grp)
                for v_, m, track, pin, kind in grp:
                    f = found[m.id]
                    record(v_, m, track, pin, kind, f.samples or [], f.candidates, f.confident, secs, w, h)
    else:
        for v, m, track, pin, kind in todo:
            w, h = size(v)
            ln = v.lines[0]
            p1, p2 = (ln["x1"] * w, ln["y1"] * h), (ln["x2"] * w, ln["y2"] * h)
            t0 = time.time()
            frames = read_window(Path(v.playback_path), m.time_s - args.before, m.time_s + args.after, args.fps, w, h)
            samples = track_window(frames, det, args.tracker, features, settings.reid_colour_weight)
            # no pin is given to the ranking: the pin is the answer here, so it must not help
            cands, confident = rank_candidates(samples, p1, p2, ln.get("in_side"), m.direction, m.time_s, None, args.max_n)
            record(v, m, track, pin, kind, samples, cands, confident, time.time() - t0, w, h)

    groups: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        groups[r["kind"]].append(r)
    totals = {"all": summarise(rows), **{k: summarise(v) for k, v in sorted(groups.items())}}
    print()
    for k, s in totals.items():
        n = s["marks"]
        pct = lambda x: f"{x}/{n}" + (f" ({round(100 * x / n)}%)" if n else "")  # noqa: E731
        print(f"{k:13} marks {n:3} | detected {pct(s['detected'])} | top1 {pct(s['top1'])} | top3 {pct(s['top3'])} | anywhere {pct(s['anywhere'])} "
              f"| confident {s['confident']} (right {s['confident_right']}) | {s['seconds_per_mark']} s/mark")
    if args.json:
        Path(args.json).write_text(json.dumps({"args": vars(args), "totals": totals, "rows": rows}, indent=1))
        print(f"wrote {args.json}")


if __name__ == "__main__":
    main()
