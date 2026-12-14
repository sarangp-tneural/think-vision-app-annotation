"""The reviewer clicked a person: which box is it? The detector's smallest box containing the click (the person in front, as with a
pin); when the detector sees nobody there, a person-shaped box standing on the click's height."""
from .detect import Detector
from .geometry import Box, Point, area, contains

DEFAULT_H = 0.18  # a guessed person is this fraction of the frame height tall, 0.4 as wide, centred on the click


def default_box(click: Point, width: int, height: int) -> Box:
    h = DEFAULT_H * height
    w = 0.4 * h
    x1, y1 = min(max(click[0] - w / 2, 0.0), width - w), min(max(click[1] - h / 2, 0.0), height - h)
    return (x1, y1, x1 + w, y1 + h)


def box_at_click(detector: Detector, frame, click: Point) -> Box:
    hits = [b for b in detector(frame) if contains(b, click)]
    if hits:
        return min(hits, key=area)
    return default_box(click, frame.shape[1], frame.shape[0])


def drawn_box(a: Point, b: Point) -> Box:
    """The box the reviewer dragged out, from any two opposite corners."""
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1]))
