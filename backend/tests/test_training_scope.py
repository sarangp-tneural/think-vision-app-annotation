"""Training is detection-only: polygons/ellipses reduce to a box, polylines/points are not used."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import _inprocess  # noqa: E402

server = _inprocess.server
CLS = {"dog": 0, "cat": 1}


def test_box_is_kept():
    line, outcome = server._yolo_box_for({"type": "bbox", "label": "dog", "x": .1, "y": .2, "w": .2, "h": .4}, CLS)
    assert outcome == "box" and line == "0 0.200000 0.400000 0.200000 0.400000"


def test_polygon_and_ellipse_reduce_to_their_bounding_box():
    poly, o1 = server._yolo_box_for({"type": "polygon", "label": "cat", "points": [[.1, .1], [.5, .1], [.3, .5]]}, CLS)
    ell, o2 = server._yolo_box_for({"type": "ellipse", "label": "dog", "x": .5, "y": .5, "rx": .1, "ry": .2}, CLS)
    assert o1 == o2 == "reduced"
    assert poly == "1 0.300000 0.300000 0.400000 0.400000"
    assert ell == "0 0.500000 0.500000 0.200000 0.400000"


def test_polyline_point_unknown_label_and_degenerate_are_skipped():
    for a in ({"type": "polyline", "label": "dog", "points": [[0, 0], [1, 1]]},
              {"type": "point", "label": "dog", "x": .5, "y": .5},
              {"type": "bbox", "label": "bird", "x": .1, "y": .1, "w": .2, "h": .2},
              {"type": "bbox", "label": "dog", "x": .1, "y": .1, "w": 0, "h": .2}):
        assert server._yolo_box_for(a, CLS) == (None, "skipped")


def test_split_dataset_helper_matches():
    a = {"type": "polygon", "label": "cat", "points": [[.1, .1], [.5, .1], [.3, .5]]}
    assert server._yolo_label_line(a, CLS) == server._yolo_box_for(a, CLS)[0]
