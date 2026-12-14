"""A small tracker: keeps a person's id from frame to frame by overlap (IoU), greedily, best matches first.
Enough for ranking people around a mark (a few people, ~8 frames a second); not a full ByteTrack."""
from .geometry import Box, iou


class IouTracker:
    def __init__(self, iou_min: float = 0.3, max_age: int = 3):
        self.iou_min, self.max_age = iou_min, max_age
        self._tracks: dict[int, Box] = {}  # id -> last box
        self._missed: dict[int, int] = {}  # id -> frames in a row without a match
        self._next = 1

    def update(self, boxes: list[Box]) -> list[tuple[int, Box]]:
        """One frame of detections in, the same boxes out with a track id each (a new id for a person not seen before)."""
        pairs = sorted(((iou(b, tb), ti, bi) for bi, b in enumerate(boxes) for ti, tb in self._tracks.items()), reverse=True)
        ids: dict[int, int] = {}  # box index -> track id
        taken: set[int] = set()
        for score, ti, bi in pairs:
            if score < self.iou_min:
                break
            if bi in ids or ti in taken:
                continue
            ids[bi] = ti
            taken.add(ti)
        for bi in range(len(boxes)):
            if bi not in ids:
                ids[bi] = self._next
                self._next += 1
        for bi, ti in ids.items():
            self._tracks[ti] = boxes[bi]
            self._missed[ti] = 0
        for ti in list(self._tracks):
            if ti not in ids.values():
                self._missed[ti] = self._missed.get(ti, 0) + 1
                if self._missed[ti] > self.max_age:
                    del self._tracks[ti], self._missed[ti]
        return [(ids[bi], boxes[bi]) for bi in range(len(boxes))]
