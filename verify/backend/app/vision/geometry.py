"""Line geometry in PIXEL space (the frame is not square, so never use raw normalised numbers for distances).
Screen coordinates: y points down. side() > 0 is the RIGHT of the arrow p1->p2 as you see it on screen."""
import math

Point = tuple[float, float]
Box = tuple[float, float, float, float]  # x1, y1, x2, y2


def side(p1: Point, p2: Point, pt: Point) -> float:
    return (p2[0] - p1[0]) * (pt[1] - p1[1]) - (p2[1] - p1[1]) * (pt[0] - p1[0])


def line_length(p1: Point, p2: Point) -> float:
    return math.hypot(p2[0] - p1[0], p2[1] - p1[1])


def along(p1: Point, p2: Point, pt: Point) -> float:
    """Where pt projects onto the line: 0 at p1, 1 at p2 (outside 0..1 means beside the line's ends)."""
    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
    return ((pt[0] - p1[0]) * dx + (pt[1] - p1[1]) * dy) / ((dx * dx + dy * dy) or 1.0)


def dist_to_segment(pt: Point, p1: Point, p2: Point) -> float:
    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
    n = dx * dx + dy * dy
    u = 0.0 if n == 0 else max(0.0, min(1.0, ((pt[0] - p1[0]) * dx + (pt[1] - p1[1]) * dy) / n))
    return math.hypot(pt[0] - (p1[0] + u * dx), pt[1] - (p1[1] + u * dy))


def foot(box: Box) -> Point:
    """Where the person stands: bottom-centre of the box."""
    return ((box[0] + box[2]) / 2, box[3])


def iou(a: Box, b: Box) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def contains(box: Box, pt: Point) -> bool:
    return box[0] <= pt[0] <= box[2] and box[1] <= pt[1] <= box[3]


def area(box: Box) -> float:
    return max(0.0, box[2] - box[0]) * max(0.0, box[3] - box[1])
