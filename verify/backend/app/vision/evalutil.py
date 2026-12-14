"""Scoring for scripts/eval_person.py: given what the computer saw around a mark and who the reviewer said it was, was the right
person found, and how high was it ranked? Pure functions (no model, no database), so they are unit-tested."""
from .geometry import Box, iou
from .pick import Sample, pinned_track

Truth = list[tuple[float, Box]]  # the right person's box (pixels) at some times


def truth_from_track(track: list[list[float]], width: int, height: int) -> Truth:
    """A saved person's track ([[t, x1, y1, x2, y2], ...] normalised 0..1) in pixels."""
    return [(r[0], (r[1] * width, r[2] * height, r[3] * width, r[4] * height)) for r in track]


def _truth_at(truth: Truth, t: float, tol: float) -> Box | None:
    if not truth:
        return None
    st, box = min(truth, key=lambda tb: abs(tb[0] - t))
    return box if abs(st - t) <= tol else None


def match_track(samples: list[Sample], truth: Truth, min_iou: float = 0.3, tol: float = 0.2) -> int | None:
    """Which tracked person is the right one? The track whose boxes overlap the saved boxes best, on average, at the moments
    both exist; None when nobody overlaps enough (the right person was not detected at all)."""
    scores: dict[int, list[float]] = {}
    for t, dets in samples:
        tb = _truth_at(truth, t, tol)
        if tb is None:
            continue
        for tid, b in dets:
            scores.setdefault(tid, []).append(iou(b, tb))
    best = max(((sum(v) / len(v), tid) for tid, v in scores.items() if v), default=None)
    return best[1] if best and best[0] >= min_iou else None


def right_track(samples: list[Sample], t: float, truth: Truth | None, pin: tuple[float, float] | None) -> int | None:
    """The right person's track id: from a saved person's boxes if there are some, else from the reviewer's pin."""
    if truth:
        return match_track(samples, truth)
    return pinned_track(samples, t, pin)


def rank_of(track: int | None, ranked: list[int]) -> int | None:
    """1-based place of `track` in the computer's list, None when it is absent."""
    return ranked.index(track) + 1 if track is not None and track in ranked else None


def summarise(rows: list[dict]) -> dict:
    """rows: {right_seen, rank, confident, seconds, ...}. Counts and rates over the marks that have an answer."""
    n = len(rows)
    seen = sum(1 for r in rows if r["right_seen"])
    top1 = sum(1 for r in rows if r["rank"] == 1)
    top3 = sum(1 for r in rows if r["rank"] is not None and r["rank"] <= 3)
    anywhere = sum(1 for r in rows if r["rank"] is not None)
    conf = [r for r in rows if r["confident"]]
    return {
        "marks": n, "detected": seen, "top1": top1, "top3": top3, "anywhere": anywhere,
        "confident": len(conf), "confident_right": sum(1 for r in conf if r["rank"] == 1),
        "seconds_per_mark": round(sum(r["seconds"] for r in rows) / n, 2) if n else None,
    }
