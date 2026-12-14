"""One mark in, ranked candidates (with their crops) out. No database and no files here: the worker does the I/O."""
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .crops import crop_jpeg
from .detect import Detector
from .frames import read_window
from .geometry import Box
from .pick import Candidate, Sample, assign_marks, rank_candidates
from .bytetrack import ByteTracker
from .relink import relink
from .tracker import IouTracker


@dataclass
class Found:
    candidates: list[Candidate]
    confident: bool
    crops: list[bytes]  # one JPEG per candidate, same order
    width: int
    height: int
    samples: list[Sample] | None = None  # who was seen in each frame (set by identify_group; the evaluation script reads it)


def track_window(frames: list[tuple[float, np.ndarray]], detector: Detector, tracker: str = "iou", features=None,
                 colour_weight: float = 0.3) -> list[Sample]:
    """Detect people in every frame and give each a track id. tracker "byte" uses the Kalman/two-pass tracker (it needs scores:
    a detector without a `scored` method gets score 1); `features` (OnnxReid.features) also joins broken pieces of one person."""
    if tracker == "byte":
        scored = getattr(detector, "scored", None) or (lambda f: [(b, 1.0) for b in detector(f)])
        bt = ByteTracker()
        samples = [(t, bt.update(scored(f))) for t, f in frames]
        return relink(samples, frames, features, colour_weight) if features is not None else samples
    it = IouTracker()
    return [(t, it.update(detector(f))) for t, f in frames]


def identify(playback: Path, width: int, height: int, t: float, line: tuple[float, float, float, float], in_side: str | None,
             direction: str | None, pin: tuple[float, float] | None, detector: Detector, fps: float = 8.0, before: float = 1.5,
             after: float = 0.5, max_n: int = 3, frames: list[tuple[float, np.ndarray]] | None = None, tracker: str = "iou", features=None) -> Found:
    """line = (x1, y1, x2, y2) and pin = (x, y), both normalised 0..1. `frames` can be given (tests) instead of reading the video."""
    if frames is None:
        frames = read_window(playback, t - before, t + after, fps, width, height)
    samples = track_window(frames, detector, tracker, features)
    p1, p2 = (line[0] * width, line[1] * height), (line[2] * width, line[3] * height)
    pin_px = (pin[0] * width, pin[1] * height) if pin else None
    cands, confident = rank_candidates(samples, p1, p2, in_side, direction, t, pin_px, max_n)
    crops = []
    for c in cands:
        frame = min(frames, key=lambda tf: abs(tf[0] - c.t))[1]
        crops.append(crop_jpeg(frame, c.box))
    return Found(cands, confident, crops, width, height)


def norm_box(box: Box, width: int, height: int) -> list[float]:
    return [round(box[0] / width, 4), round(box[1] / height, 4), round(box[2] / width, 4), round(box[3] / height, 4)]


def identify_group(playback: Path, width: int, height: int, marks: list[dict], line: tuple[float, float, float, float],
                   in_side: str | None, detector: Detector, fps: float = 8.0, before: float = 1.5, after: float = 0.5, max_n: int = 3,
                   tracker: str = "iou", features=None, frames: list[tuple[float, np.ndarray]] | None = None) -> dict[int, Found]:
    """Several marks close together in time, decided together: one pass over the union of their windows (so a person keeps ONE id
    across all of them), each mark ranked on its own window, then no person is given to two marks that count the same way.
    marks: [{id, t, direction, pin}] (pin normalised or None). -> {mark id: Found}."""
    if frames is None:
        frames = read_window(playback, min(m["t"] for m in marks) - before, max(m["t"] for m in marks) + after, fps, width, height)
    samples = track_window(frames, detector, tracker, features)
    p1, p2 = (line[0] * width, line[1] * height), (line[2] * width, line[3] * height)
    ranked, confs = [], []
    for m in marks:
        own = [(t, d) for t, d in samples if m["t"] - before <= t <= m["t"] + after]
        pin = (m["pin"][0] * width, m["pin"][1] * height) if m.get("pin") else None
        c, conf = rank_candidates(own, p1, p2, in_side, m["direction"], m["t"], pin, max(max_n, 5))
        ranked.append(c)
        confs.append(conf)
    final = assign_marks(ranked, [m["direction"] for m in marks])
    out = {}
    for m, orig, cands, conf in zip(marks, ranked, final, confs):
        cands = cands[:max_n]
        crops = [crop_jpeg(min(frames, key=lambda tf: abs(tf[0] - c.t))[1], c.box) for c in cands]
        out[m["id"]] = Found(cands, bool(cands) and conf and cands[0].track == orig[0].track, crops, width, height,
                         [(t, d) for t, d in samples if m["t"] - before <= t <= m["t"] + after])
    return out
