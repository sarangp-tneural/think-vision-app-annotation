"""Stage 1 spike: can YOLO + a virtual line tell who caused an IN/OUT? Offline, by eye. Never imported by the app.
Runs in the separate spike environment (data/rnd/venv), not the app's.

Step 1 (app env): uv run --project backend python scripts/spike_export.py 158
Step 2 (spike env), from the repo root:
  data/rnd/venv/bin/python scripts/spike_person.py --selftest
  data/rnd/venv/bin/python scripts/spike_person.py --video 158 --preview
  data/rnd/venv/bin/python scripts/spike_person.py --video 158 --mode marks --in-side right
  data/rnd/venv/bin/python scripts/spike_person.py --video 158 --mode scan --in-side right
  add --model yolo11s.pt, --fps 8, --device cpu --threads 4 (server-like timing), --line x1,y1,x2,y2 (0..1, to use
  a line the video does not have), --tag name (to keep several runs side by side).
Pictures go to data/rnd/spike/out_<id>[_tag]/: all people boxed, the chosen one green, other candidates numbered yellow,
the line with an arrow toward the IN side, and a banner "confident" / "unsure (n)" / "no one found".

Geometry (pixel space, y down): side s = (x2-x1)*(py-y1) - (y2-y1)*(px-x1). s>0 is the RIGHT of the arrow p1->p2 as you
see it on screen. --in-side right means s>0 is inside, so going from s<=0 to s>0 is IN."""
import argparse
import json
import math
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("OPENCV_FFMPEG_LOGLEVEL", "-8")  # the source recording has a few corrupt blocks; do not spam
ROOT = Path(__file__).resolve().parent.parent
SPIKE = ROOT / "data" / "rnd" / "spike"
MODELS = ROOT / "data" / "rnd" / "models"


# ---------- pure geometry / picking (no cv2, no model: unit-testable) ----------
def side(p1, p2, pt):
    return (p2[0] - p1[0]) * (pt[1] - p1[1]) - (p2[1] - p1[1]) * (pt[0] - p1[0])


def dist_to_segment(pt, p1, p2):
    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
    n = dx * dx + dy * dy
    u = 0.0 if n == 0 else max(0.0, min(1.0, ((pt[0] - p1[0]) * dx + (pt[1] - p1[1]) * dy) / n))
    return math.hypot(pt[0] - (p1[0] + u * dx), pt[1] - (p1[1] + u * dy))


def foot(box):
    return ((box[0] + box[2]) / 2, box[3])  # bottom-centre


def along(p1, p2, pt):
    """Where pt projects onto the line: 0 at p1, 1 at p2 (outside 0..1 means beside the line's ends)."""
    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
    return ((pt[0] - p1[0]) * dx + (pt[1] - p1[1]) * dy) / ((dx * dx + dy * dy) or 1)


def find_crossings(samples, p1, p2, in_side, margin=20.0, tol=0.05):
    """samples: [(t, fi, [(track_id, box), ...]), ...]  ->  [{track, t, fi, dir}] (one per crossing).
    A crossing needs the foot to be clearly (more than `margin` pixels) on one side, then clearly on the other, and to be
    beside the line itself (not past its ends): this ignores people standing still whose feet jitter over the line."""
    length = math.hypot(p2[0] - p1[0], p2[1] - p1[1]) or 1.0
    clear = {}  # track -> last clearly-held side (+1 / -1)
    out = []
    inside_positive = in_side == "right"
    for t, fi, dets in samples:
        for tid, box in dets:
            f = foot(box)
            sd = side(p1, p2, f) / length  # signed distance in pixels
            if abs(sd) < margin:
                continue
            now = 1 if sd > 0 else -1
            was = clear.get(tid)
            clear[tid] = now
            if was is not None and was != now and -tol <= along(p1, p2, f) <= 1 + tol:
                out.append({"track": tid, "t": t, "fi": fi, "dir": "in" if (now > 0) == inside_positive else "out"})
    return out


def group_candidates(events, direction=None, gap=1.0):
    """Group crossings of the same direction that are within `gap` seconds: a group of one is confident, more is unsure."""
    evs = sorted((e for e in events if direction is None or e["dir"] == direction), key=lambda e: e["t"])
    groups = []
    for e in evs:
        if groups and groups[-1][0]["dir"] == e["dir"] and e["t"] - groups[-1][-1]["t"] <= gap:
            groups[-1].append(e)
        else:
            groups.append([e])
    return groups


def pinned_track(samples, t, pin_px):
    """Which tracked person is under the reviewer's pin at time t? (box containing the pin, else None)"""
    if not samples or pin_px is None:
        return None
    near = min(samples, key=lambda x: abs(x[0] - t))
    hits = [(tid, b) for tid, b in near[2] if b[0] <= pin_px[0] <= b[2] and b[1] <= pin_px[1] <= b[3]]
    if not hits:
        return None
    return min(hits, key=lambda h: (h[1][2] - h[1][0]) * (h[1][3] - h[1][1]))[0]  # the smallest box (front person) wins


def nearest_ranking(samples, t, p1, p2, half=1.0):
    """People ranked by how close their feet get to the line within t±half seconds (closest first): [(track, min_px)]."""
    best = {}
    for st, _, dets in samples:
        if abs(st - t) <= half:
            for tid, b in dets:
                d = dist_to_segment(foot(b), p1, p2)
                best[tid] = min(d, best.get(tid, 1e9))
    return sorted(best.items(), key=lambda kv: kv[1])


def selftest():
    p1, p2 = (0.0, 5.0), (10.0, 5.0)  # horizontal line, "right" of p1->p2 on screen is DOWN (y larger)
    assert side(p1, p2, (5, 8)) > 0 and side(p1, p2, (5, 2)) < 0
    assert abs(dist_to_segment((5, 9), p1, p2) - 4) < 1e-9 and abs(dist_to_segment((13, 5), p1, p2) - 3) < 1e-9
    L = lambda pts: [(i * 0.1, i, [(1, (x - 1, y - 10, x + 1, y))]) for i, (x, y) in enumerate(pts)]  # foot = (x, y)
    assert [e["dir"] for e in find_crossings(L([(5, 20), (5, 40), (5, 60), (5, 80)]), (0, 50), (100, 50), "right", 5)] == ["in"]
    assert [e["dir"] for e in find_crossings(L([(5, 80), (5, 60), (5, 40), (5, 20)]), (0, 50), (100, 50), "right", 5)] == ["out"]
    assert find_crossings(L([(5, 48), (5, 52), (5, 49), (5, 51)]), (0, 50), (100, 50), "right", 5) == []  # jitter on the line
    assert find_crossings(L([(150, 20), (150, 80)]), (0, 50), (100, 50), "right", 5) == []                  # beside the line's end
    assert len(find_crossings(L([(5, 20), (5, 80), (5, 20)]), (0, 50), (100, 50), "right", 5)) == 2         # in then back out
    ev = [{"track": 1, "t": 1.0, "fi": 0, "dir": "in"}, {"track": 2, "t": 1.4, "fi": 0, "dir": "in"}, {"track": 3, "t": 9.0, "fi": 0, "dir": "in"}]
    assert [len(g) for g in group_candidates(ev)] == [2, 1] and [len(g) for g in group_candidates(ev, "out")] == []
    print("selftest ok")


# ---------- video + model (needs cv2 / ultralytics) ----------
def load_input(vid):
    p = SPIKE / f"input_{vid}.json"
    if not p.exists():
        sys.exit(f"{p} not found. Run: uv run --project backend python scripts/spike_export.py {vid}")
    return json.loads(p.read_text())


def run_window(cv2, model, cap, start, end, fps, args):
    """Detect + track people in [start, end] seconds, ~fps samples a second. Returns [(t, frame_index, [(track_id, box)])]."""
    src_fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, int(start * src_fps)))
    model.predictor = None  # fresh tracker for every window
    step = max(1, round(src_fps / fps))  # take every step-th source frame (all of them when the source is not faster)
    samples, first = [], None
    while True:
        fi = int(cap.get(cv2.CAP_PROP_POS_FRAMES))
        ok, frame = cap.read()
        if not ok:
            break
        t = fi / src_fps
        if t > end:
            break
        first = fi if first is None else first
        if (fi - first) % step:
            continue
        r = model.track(frame, persist=True, classes=[0], conf=args.conf, imgsz=args.imgsz, tracker="bytetrack.yaml",
                        verbose=False, device=args.device)[0]
        dets = []
        if r.boxes is not None and r.boxes.id is not None:
            for tid, xyxy in zip(r.boxes.id.int().tolist(), r.boxes.xyxy.tolist()):
                dets.append((tid, tuple(xyxy)))
        samples.append((t, fi, dets))
    return samples


def draw_case(cv2, cap, samples, t, line_px, in_side, group, banner, out_path):
    """One picture at time t: all people thin grey, candidates numbered (first = green when confident)."""
    near = min(samples, key=lambda s: abs(s[0] - t))
    cap.set(cv2.CAP_PROP_POS_FRAMES, near[1])
    ok, img = cap.read()
    if not ok:
        return False
    (x1, y1), (x2, y2) = line_px
    cv2.line(img, (int(x1), int(y1)), (int(x2), int(y2)), (0, 204, 255), 2)
    draw_arrow(cv2, img, line_px, in_side)
    cand = {e["track"]: i + 1 for i, e in enumerate(group)}
    for tid, b in near[2]:
        b = [int(v) for v in b]
        if tid in cand:
            colour = (0, 200, 0) if (len(group) == 1) else (0, 220, 255)
            cv2.rectangle(img, (b[0], b[1]), (b[2], b[3]), colour, 3)
            cv2.putText(img, str(cand[tid]), (b[0] + 4, b[1] + 28), cv2.FONT_HERSHEY_SIMPLEX, 1.0, colour, 3)
            cv2.circle(img, (int((b[0] + b[2]) / 2), b[3]), 5, colour, -1)
        else:
            cv2.rectangle(img, (b[0], b[1]), (b[2], b[3]), (150, 150, 150), 1)
    cv2.rectangle(img, (0, 0), (img.shape[1], 34), (0, 0, 0), -1)
    cv2.putText(img, banner, (10, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
    cv2.imwrite(str(out_path), img)
    return True


def draw_arrow(cv2, img, line_px, in_side):
    (x1, y1), (x2, y2) = line_px
    dx, dy = x2 - x1, y2 - y1
    n = math.hypot(dx, dy) or 1
    sign = 1 if in_side == "right" else -1
    nx, ny = sign * -dy / n, sign * dx / n  # direction in which side() grows = the "right"/inside direction
    mx, my = (x1 + x2) / 2, (y1 + y2) / 2
    cv2.arrowedLine(img, (int(mx), int(my)), (int(mx + nx * 70), int(my + ny * 70)), (0, 204, 255), 3, tipLength=0.3)
    cv2.putText(img, "IN", (int(mx + nx * 80), int(my + ny * 80)), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 204, 255), 2)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--video", type=int)
    ap.add_argument("--mode", choices=["marks", "scan"], default="marks")
    ap.add_argument("--in-side", choices=["left", "right"], default="right")
    ap.add_argument("--preview", action="store_true", help="only write a picture of the line with its IN arrow")
    ap.add_argument("--model", default="yolo11n.pt")
    ap.add_argument("--fps", type=float, default=8.0)
    ap.add_argument("--conf", type=float, default=0.3)
    ap.add_argument("--imgsz", type=int, default=640)
    ap.add_argument("--device", default=None, help="cpu, 0, ... (default: GPU if there is one)")
    ap.add_argument("--threads", type=int, default=0)
    ap.add_argument("--before", type=float, default=1.5)
    ap.add_argument("--after", type=float, default=0.5)
    ap.add_argument("--line", help="x1,y1,x2,y2 in 0..1, instead of the video's own line")
    ap.add_argument("--margin", type=float, default=20.0, help="pixels the foot must be clear of the line on each side")
    ap.add_argument("--tol", type=float, default=0.05, help="how far past the line's ends (fraction of its length) still counts")
    ap.add_argument("--debug", action="store_true")
    ap.add_argument("--max-cases", type=int, default=80)
    ap.add_argument("--tag", default="")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    if not args.video:
        ap.error("--video is required")

    import cv2
    data = load_input(args.video)
    cap = cv2.VideoCapture(data["path"])
    W, H = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    if args.line:
        a = [float(v) for v in args.line.split(",")]
    elif data["lines"]:
        ln = data["lines"][0]
        a = [ln["x1"], ln["y1"], ln["x2"], ln["y2"]]
    else:
        sys.exit("This video has no line. Pass --line x1,y1,x2,y2 (0..1).")
    line_px = ((a[0] * W, a[1] * H), (a[2] * W, a[3] * H))
    out = SPIKE / f"out_{args.video}{('_' + args.tag) if args.tag else ''}"
    out.mkdir(parents=True, exist_ok=True)

    if args.preview:
        cap.set(cv2.CAP_PROP_POS_FRAMES, int((data["marks"][0]["time_s"] if data["marks"] else 5) * (cap.get(cv2.CAP_PROP_FPS) or 25)))
        ok, img = cap.read()
        (x1, y1), (x2, y2) = line_px
        cv2.line(img, (int(x1), int(y1)), (int(x2), int(y2)), (0, 204, 255), 2)
        cv2.putText(img, "p1", (int(x1), int(y1) - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 204, 255), 2)
        cv2.putText(img, "p2", (int(x2), int(y2) - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 204, 255), 2)
        draw_arrow(cv2, img, line_px, args.in_side)
        p = out / f"preview_{args.in_side}.jpg"
        cv2.imwrite(str(p), img)
        print(f"wrote {p}  (arrow = the side counted as IN when --in-side {args.in_side})")
        return

    import torch
    from ultralytics import YOLO
    if args.threads:
        torch.set_num_threads(args.threads)
    MODELS.mkdir(parents=True, exist_ok=True)
    os.chdir(MODELS)  # ultralytics downloads weights into the current folder
    model = YOLO(args.model)
    dev = args.device or ("cuda:0" if torch.cuda.is_available() else "cpu")
    args.device = dev
    print(f"video {args.video} {W}x{H} model {args.model} device {dev} fps {args.fps} in-side {args.in_side}")

    conf = unsure = none = frames = 0
    from collections import Counter
    scored = Counter()
    t0 = time.time()
    if args.mode == "marks":
        for m in data["marks"][: args.max_cases]:
            t = m["time_s"]
            s = run_window(cv2, model, cap, max(0, t - args.before), t + args.after, args.fps, args)
            frames += len(s)
            events = find_crossings(s, *line_px, args.in_side, args.margin, args.tol)
            if args.debug:
                print("   crossings in window:", [(e["track"], round(e["t"], 1), e["dir"]) for e in events], "| tracks seen:", sorted({tid for _, _, d in s for tid, _ in d}))
            groups = group_candidates(events, m["direction"])
            pin = pinned_track(s, t, (m["x"] * W, m["y"] * H) if m.get("x") is not None else None)
            rank = nearest_ranking(s, t, *line_px)
            ranked = [tid for tid, _ in rank]
            if pin is not None:
                scored["pin_found"] += 1
                scored["nearest_top1"] += bool(ranked) and ranked[0] == pin
                scored["nearest_top3"] += pin in ranked[:3]
            if not groups:
                none += 1
                scored["none"] += 1
                banner = f"mark {m['id']} t={t:.1f}s {m['direction']}: no one crossed the line in that direction (pinned person {'#%s' % pin if pin else 'not detected'})"
                ok = bool(s) and draw_case(cv2, cap, s, t, line_px, args.in_side, [], banner, out / f"mark_{m['id']}_none.jpg")
                print(banner, "(no frames)" if not s else "")
                continue
            g = min(groups, key=lambda g: abs(g[0]["t"] - t))
            kind = "confident" if len(g) == 1 else f"unsure ({len(g)} people)"
            conf, unsure = conf + (len(g) == 1), unsure + (len(g) > 1)
            tracks = [e["track"] for e in g]
            verdict = "no pin" if pin is None else ("RIGHT" if tracks[0] == pin and len(g) == 1 else "right person among the candidates" if pin in tracks else "WRONG person")
            scored[("conf_" if len(g) == 1 else "unsure_") + ("right" if verdict.startswith(("RIGHT", "right")) else "wrong" if verdict == "WRONG person" else "nopin")] += 1
            banner = f"mark {m['id']} t={t:.1f}s {m['direction']}: {kind}; {verdict}"
            draw_case(cv2, cap, s, g[0]["t"], line_px, args.in_side, g, banner, out / f"mark_{m['id']}_{'ok' if len(g) == 1 else 'unsure'}.jpg")
            print(banner)
    else:
        s = run_window(cv2, model, cap, 0, data["duration_s"] or 1e9, args.fps, args)
        frames = len(s)
        events = find_crossings(s, *line_px, args.in_side, args.margin, args.tol)
        groups = group_candidates(events)
        print(f"{len(events)} crossings in {len(groups)} groups")
        for g in groups[: args.max_cases]:
            kind = "confident" if len(g) == 1 else f"unsure ({len(g)} people)"
            conf, unsure = conf + (len(g) == 1), unsure + (len(g) > 1)
            banner = f"t={g[0]['t']:.1f}s {g[0]['dir'].upper()}: {kind}"
            draw_case(cv2, cap, s, g[0]["t"], line_px, args.in_side, g, banner, out / f"scan_{g[0]['t']:07.2f}_{g[0]['dir']}_{'ok' if len(g) == 1 else 'unsure'}.jpg")
    if args.mode == "marks":
        print("scored against your pins:", dict(scored))
    dt = time.time() - t0
    print(f"\nsummary: confident {conf}, unsure {unsure}, nobody found {none}; {frames} frames in {dt:.1f}s = "
          f"{1000 * dt / max(frames, 1):.0f} ms/frame on {dev}; pictures in {out}")


if __name__ == "__main__":
    main()
