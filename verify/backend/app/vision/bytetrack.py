"""ByteTrack-style tracking: keeps a person's id from frame to frame even when a detection is weak or missing for a moment.

Two ideas make it better than matching boxes by overlap alone (tracker.py):
- a Kalman filter predicts where each person will be next frame, so a person who moves fast or is briefly missed is still found;
- association runs twice: strong detections first, then the weak ones (partly hidden people) against the tracks still unmatched,
  so a weak box continues a track instead of being thrown away or starting a second id.
Small and self-contained (numpy + scipy); no torch. The window is a couple of seconds, so there is no track confirmation delay:
any reasonably strong unmatched detection starts a person."""
import numpy as np
from scipy.optimize import linear_sum_assignment

from .geometry import Box

Det = tuple[Box, float]  # box in pixels, detector score


def _xyah(b: Box) -> np.ndarray:
    w, h = max(b[2] - b[0], 1e-3), max(b[3] - b[1], 1e-3)
    return np.array([(b[0] + b[2]) / 2, (b[1] + b[3]) / 2, w / h, h])


def _box(x: np.ndarray) -> Box:
    h = max(float(x[3]), 1e-3)
    w = float(x[2]) * h
    return (float(x[0]) - w / 2, float(x[1]) - h / 2, float(x[0]) + w / 2, float(x[1]) + h / 2)


def _iou_matrix(a: list[Box], b: list[Box]) -> np.ndarray:
    m = np.zeros((len(a), len(b)))
    if not a or not b:
        return m
    A, B = np.array(a, float), np.array(b, float)
    ix = np.clip(np.minimum(A[:, None, 2], B[None, :, 2]) - np.maximum(A[:, None, 0], B[None, :, 0]), 0, None)
    iy = np.clip(np.minimum(A[:, None, 3], B[None, :, 3]) - np.maximum(A[:, None, 1], B[None, :, 1]), 0, None)
    inter = ix * iy
    area_a = (A[:, 2] - A[:, 0]) * (A[:, 3] - A[:, 1])
    area_b = (B[:, 2] - B[:, 0]) * (B[:, 3] - B[:, 1])
    return inter / np.maximum(area_a[:, None] + area_b[None, :] - inter, 1e-9)


def _match(tracks: list["_Track"], boxes: list[Box], min_iou: float) -> tuple[list[tuple[int, int]], list[int], list[int]]:
    """Best one-to-one pairing by overlap with where each track is predicted to be. -> (pairs (track, box), unmatched tracks, unmatched boxes)."""
    if not tracks or not boxes:
        return [], list(range(len(tracks))), list(range(len(boxes)))
    iou = _iou_matrix([t.predicted() for t in tracks], boxes)
    rows, cols = linear_sum_assignment(1.0 - iou)
    pairs = [(r, c) for r, c in zip(rows, cols) if iou[r, c] >= min_iou]
    done_r, done_c = {r for r, _ in pairs}, {c for _, c in pairs}
    return pairs, [i for i in range(len(tracks)) if i not in done_r], [j for j in range(len(boxes)) if j not in done_c]


class _Track:
    """One person: the box state [cx, cy, aspect, height] plus its speed, with a constant-velocity Kalman filter."""

    def __init__(self, tid: int, box: Box):
        self.id, self.missed = tid, 0
        self.x = np.concatenate([_xyah(box), np.zeros(4)])
        h = self.x[3]
        self.P = np.diag([h * 0.1, h * 0.1, 1e-2, h * 0.1, h * 1.0, h * 1.0, 1e-3, h * 1.0]) ** 2
        self.F = np.eye(8)
        self.F[:4, 4:] = np.eye(4)
        self.H = np.eye(4, 8)

    def _noise(self) -> tuple[np.ndarray, np.ndarray]:
        h = self.x[3]
        q = np.diag([h / 20, h / 20, 1e-2, h / 20, h / 160, h / 160, 1e-5, h / 160]) ** 2
        r = np.diag([h / 20, h / 20, 1e-1, h / 20]) ** 2
        return q, r

    def predict(self) -> None:
        q, _ = self._noise()
        self.x = self.F @ self.x
        self.P = self.F @ self.P @ self.F.T + q

    def predicted(self) -> Box:
        return _box(self.x[:4])

    def update(self, box: Box) -> None:
        _, r = self._noise()
        s = self.H @ self.P @ self.H.T + r
        k = self.P @ self.H.T @ np.linalg.inv(s)
        self.x = self.x + k @ (_xyah(box) - self.H @ self.x)
        self.P = (np.eye(8) - k @ self.H) @ self.P
        self.missed = 0


class ByteTracker:
    def __init__(self, high: float = 0.4, new_min: float = 0.25, iou_first: float = 0.2, iou_second: float = 0.4, max_age: int = 4):
        """high: detections at or above this are matched first; new_min: the weakest detection that may START a person;
        iou_first / iou_second: the least overlap with the predicted box for a match in each pass; max_age: frames a person may
        be missing before they are forgotten."""
        self.high, self.new_min, self.iou_first, self.iou_second, self.max_age = high, new_min, iou_first, iou_second, max_age
        self._tracks: list[_Track] = []
        self._next = 1

    def update(self, dets: list[Det]) -> list[tuple[int, Box]]:
        """One frame of (box, score) in; (track id, box) out for every detection that was given a person. A weak detection that
        matches nobody is dropped (not a new person)."""
        for t in self._tracks:
            t.predict()
        strong = [d for d in dets if d[1] >= self.high]
        weak = [d for d in dets if d[1] < self.high]
        out: list[tuple[int, Box]] = []
        pairs, lost, free = _match(self._tracks, [b for b, _ in strong], self.iou_first)
        for ti, di in pairs:
            self._tracks[ti].update(strong[di][0])
            out.append((self._tracks[ti].id, strong[di][0]))
        rest = [self._tracks[i] for i in lost]
        pairs2, still_lost, _ = _match(rest, [b for b, _ in weak], self.iou_second)
        for ti, di in pairs2:
            rest[ti].update(weak[di][0])
            out.append((rest[ti].id, weak[di][0]))
        for i in still_lost:
            rest[i].missed += 1
        for di in free:  # strong detections nobody claimed start new people; the ones just under `high` may too
            self._start(strong[di], out)
        for b, s in weak:
            if s >= self.new_min and not any(b is o for _, o in out) and not self._overlaps_known(b, out):
                self._start((b, s), out)
        self._tracks = [t for t in self._tracks if t.missed <= self.max_age]
        return out

    def _start(self, det: Det, out: list[tuple[int, Box]]) -> None:
        t = _Track(self._next, det[0])
        self._next += 1
        self._tracks.append(t)
        out.append((t.id, det[0]))

    @staticmethod
    def _overlaps_known(b: Box, out: list[tuple[int, Box]]) -> bool:
        """A weak box that mostly sits on a person already found this frame is a duplicate, not another person."""
        return bool(out) and float(_iou_matrix([b], [o for _, o in out]).max()) > 0.5
