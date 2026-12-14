"""Who did this mark? Ranks the people seen around a mark by how likely they are to be the one, using the virtual line.

Lessons from the Stage 1 spike (docs/PERSON_IDENTIFICATION.md section 9):
- a clean "this person's feet crossed the line in the mark's direction" is right when it exists, but it often does not (marks are
  made at the door, not at the line, and recordings can be corrupt), so
- the people NEAREST to the line around the mark time are the fallback, and the right one was always among the nearest 3.
A person the reviewer already pinned (the mark's x,y) always comes first."""
from dataclasses import dataclass, field

from .geometry import Box, Point, along, area, contains, dist_to_segment, foot, line_length, side

# one detection frame: (time in seconds, [(track id, box in pixels), ...])
Sample = tuple[float, list[tuple[int, Box]]]


@dataclass
class Candidate:
    track: int
    reason: str  # "pin" | "crossing" | "nearest"
    t: float  # the moment that best shows this person (the crossing, or when they were closest to the line)
    dist_px: float  # how close their feet got to the line in the window
    box: Box  # their box at t, pixels
    boxes: list[tuple[float, Box]] = field(default_factory=list)  # their box in every frame of the window


def find_crossings(samples: list[Sample], p1: Point, p2: Point, in_side: str, margin: float = 20.0, tol: float = 0.05) -> list[dict]:
    """[{track, t, dir}] one per crossing. A crossing needs the feet clearly (> margin px) on one side, then clearly on the other,
    beside the line itself (not past its ends): this ignores people standing still whose feet jitter over the line."""
    length = line_length(p1, p2) or 1.0
    clear: dict[int, int] = {}
    out = []
    inside_positive = in_side == "right"
    for t, dets in samples:
        for tid, box in dets:
            f = foot(box)
            sd = side(p1, p2, f) / length
            if abs(sd) < margin:
                continue
            now = 1 if sd > 0 else -1
            was = clear.get(tid)
            clear[tid] = now
            if was is not None and was != now and -tol <= along(p1, p2, f) <= 1 + tol:
                out.append({"track": tid, "t": t, "dir": "in" if (now > 0) == inside_positive else "out"})
    return out


def nearest_ranking(samples: list[Sample], t: float, p1: Point, p2: Point, half: float = 1.0) -> list[tuple[int, float, float]]:
    """People ranked by how close their feet get to the line within t±half seconds: [(track, closest px, time of that)]."""
    best: dict[int, tuple[float, float]] = {}
    for st, dets in samples:
        if abs(st - t) <= half:
            for tid, box in dets:
                d = dist_to_segment(foot(box), p1, p2)
                if tid not in best or d < best[tid][0]:
                    best[tid] = (d, st)
    return sorted(((tid, d, st) for tid, (d, st) in best.items()), key=lambda r: r[1])


def pinned_track(samples: list[Sample], t: float, pin: Point | None) -> int | None:
    """Which tracked person is under the reviewer's pin at time t? Of the boxes containing it, the one whose centre is nearest the pin:
    a person standing behind another sits mostly inside the front box, and the smallest-box rule would always give the front one."""
    if not samples or pin is None:
        return None
    near = min(samples, key=lambda s: abs(s[0] - t))
    hits = [(tid, b) for tid, b in near[1] if contains(b, pin)]
    def off(b: Box) -> float:  # distance to the box centre, in box widths/heights so big and small boxes compare fairly
        return (((pin[0] - (b[0] + b[2]) / 2) / max(1.0, b[2] - b[0])) ** 2 + ((pin[1] - (b[1] + b[3]) / 2) / max(1.0, b[3] - b[1])) ** 2)
    return min(hits, key=lambda h: (off(h[1]), area(h[1])))[0] if hits else None


def _candidate(samples: list[Sample], track: int, reason: str, at: float, dist: float) -> Candidate:
    boxes = [(t, b) for t, dets in samples for tid, b in dets if tid == track]
    box = min(boxes, key=lambda tb: abs(tb[0] - at))[1]
    return Candidate(track, reason, at, dist, box, boxes)


def rank_candidates(samples: list[Sample], p1: Point, p2: Point, in_side: str | None, direction: str | None, t: float,
                    pin: Point | None = None, max_n: int = 3, near_window: float = 1.0, margin: float = 20.0,
                    tol: float = 0.05) -> tuple[list[Candidate], bool]:
    """(up to max_n candidates, best first; confident). Confident means exactly one person crossed the line in the mark's
    direction and the reviewer's pin (if any) is that same person: safe to save without asking."""
    dists = {tid: (d, st) for tid, d, st in nearest_ranking(samples, t, p1, p2, near_window)}
    crossings = find_crossings(samples, p1, p2, in_side, margin, tol) if in_side else []
    crossing = [c for c in crossings if direction is None or c["dir"] == direction]
    cross_tracks = list(dict.fromkeys(c["track"] for c in sorted(crossing, key=lambda c: abs(c["t"] - t))))
    pinned = pinned_track(samples, t, pin)

    order: list[tuple[int, str]] = []
    if pinned is not None:
        order.append((pinned, "pin"))
    order += [(tid, "crossing") for tid in cross_tracks]
    order += [(tid, "nearest") for tid, _, _ in nearest_ranking(samples, t, p1, p2, near_window)]
    seen: set[int] = set()
    out: list[Candidate] = []
    for tid, reason in order:
        if tid in seen:
            continue
        seen.add(tid)
        at = next((c["t"] for c in crossing if c["track"] == tid), None)
        if at is None:
            at = dists[tid][1] if tid in dists else t
        d = dists[tid][0] if tid in dists else float("inf")
        out.append(_candidate(samples, tid, reason, at, d))
        if len(out) == max_n:
            break
    confident = len(cross_tracks) == 1 and (pinned is None or pinned == cross_tracks[0])
    return out, confident


def assign_marks(per_mark: list[list[Candidate]], directions: list[str | None]) -> list[list[Candidate]]:
    """Marks close together in time are different people: one person cannot be the answer for two marks that count the same way.
    `per_mark[i]` is mark i's candidates, best first, all from ONE shared tracking of the union of their windows (so track ids mean
    the same person in every list). Marks that go the same way compete for people (best total rank wins, by the Hungarian
    method); the person a mark is given is moved to the front of its list, the rest keep their order. A pinned first pick stays.
    Nothing is removed: the reviewer still sees the alternatives."""
    from scipy.optimize import linear_sum_assignment

    out = [list(c) for c in per_mark]
    for d in {d for d in directions}:
        idx = [i for i, x in enumerate(directions) if x == d and per_mark[i]]
        if len(idx) < 2:
            continue
        tracks = sorted({c.track for i in idx for c in per_mark[i]})
        miss = 10.0 * len(tracks)  # a person who is not among a mark's candidates is a very poor answer for it
        cost = [[next((float(r) + min(c.dist_px, 1e4) / 1e5 for r, c in enumerate(per_mark[i]) if c.track == tr), miss) for tr in tracks] for i in idx]
        # more marks than people: some marks get a dummy column and keep their own order
        rows, cols = linear_sum_assignment(cost)
        for r, c in zip(rows, cols):
            i, tr = idx[r], tracks[c]
            first = per_mark[i][0]
            if first.reason == "pin" or first.track == tr or all(x.track != tr for x in per_mark[i]):
                continue
            out[i] = [x for x in per_mark[i] if x.track == tr] + [x for x in per_mark[i] if x.track != tr]
    return out
