"""Joining broken pieces of one person's track. When someone walks behind a pillar or another person, the tracker may give them a
new id on the other side; for ranking that looks like two people, and one of them may push the right person out of the top 3.
Two pieces are joined when they never appear in the same frame, one ends shortly before the other starts, they are close in the
picture, and they LOOK alike (re-ID model + clothing colour, app/vision/reid.py)."""
from typing import Callable

import numpy as np

from .crops import padded
from .geometry import Box, area
from .pick import Sample
from .reid import similarity

Features = Callable[[list[np.ndarray]], list[bytes]]  # photos in, one packed appearance vector each out (OnnxReid.features)


def _pieces(samples: list[Sample]) -> dict[int, list[tuple[int, float, Box]]]:
    """track id -> [(frame index, time, box)] in time order."""
    out: dict[int, list[tuple[int, float, Box]]] = {}
    for i, (t, dets) in enumerate(samples):
        for tid, b in dets:
            out.setdefault(tid, []).append((i, t, b))
    return out


def _photo(frame: np.ndarray, box: Box) -> np.ndarray:
    x1, y1, x2, y2 = padded(box, frame.shape[1], frame.shape[0], 0.0)
    return frame[y1:y2, x1:x2]


def relink(samples: list[Sample], frames: list[tuple[float, np.ndarray]], features: Features, colour_weight: float = 0.3,
           min_sim: float = 0.6, max_gap_s: float = 1.2, max_move: float = 3.0) -> list[Sample]:
    """The same samples with the ids of joined pieces made equal (the older piece's id wins). `max_move` is how far a person may
    have travelled during the gap, in box heights per second."""
    pieces = _pieces(samples)
    if len(pieces) < 2 or len(frames) != len(samples):
        return samples
    ids = sorted(pieces, key=lambda k: pieces[k][0][1])
    best = {k: max(pieces[k], key=lambda r: area(r[2])) for k in ids}  # each piece's clearest view
    feats = dict(zip(ids, features([_photo(frames[best[k][0]][1], best[k][2]) for k in ids])))
    parent = {k: k for k in ids}

    def root(k: int) -> int:
        while parent[k] != k:
            k = parent[k]
        return k

    def frames_of(r: int) -> set[int]:
        return {i for k in ids if root(k) == r for i, _, _ in pieces[k]}

    cand = []
    for a in ids:
        for b in ids:
            if a == b or pieces[a][-1][1] >= pieces[b][0][1]:  # a must END before b STARTS
                continue
            (_, ta, ba), (_, tb, bb) = pieces[a][-1], pieces[b][0]
            gap = tb - ta
            h = max(ba[3] - ba[1], bb[3] - bb[1], 1.0)
            move = float(np.hypot((ba[0] + ba[2]) / 2 - (bb[0] + bb[2]) / 2, (ba[3] - bb[3])))
            if gap > max_gap_s or move > max_move * h * max(gap, 0.25):
                continue
            s = similarity(feats[a], feats[b], colour_weight)
            if s >= min_sim:
                cand.append((s, a, b))
    for _, a, b in sorted(cand, reverse=True):
        ra, rb = root(a), root(b)
        if ra != rb and not (frames_of(ra) & frames_of(rb)):  # one person is never in a frame twice
            parent[rb if pieces[rb][0][1] >= pieces[ra][0][1] else ra] = ra if pieces[rb][0][1] >= pieces[ra][0][1] else rb
    return [(t, [(root(tid), b) for tid, b in dets]) for t, dets in samples]
