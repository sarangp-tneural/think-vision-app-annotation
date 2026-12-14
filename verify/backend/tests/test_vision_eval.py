"""Scoring helpers for the offline replay (scripts/eval_person.py)."""
from app.vision.evalutil import match_track, rank_of, right_track, summarise, truth_from_track


def samples():
    # two people over 3 frames: 1 on the left, 2 on the right
    return [(t, [(1, (10, 10, 30, 60)), (2, (100, 10, 120, 60))]) for t in (0.0, 0.125, 0.25)]


def test_truth_from_track_is_in_pixels():
    assert truth_from_track([[1.0, 0.1, 0.2, 0.3, 0.4]], 200, 100) == [(1.0, (20.0, 20.0, 60.0, 40.0))]


def test_match_track_finds_the_overlapping_person_or_none():
    s = samples()
    assert match_track(s, [(0.0, (11, 10, 31, 60)), (0.25, (12, 10, 32, 60))]) == 1
    assert match_track(s, [(0.125, (101, 12, 121, 62))]) == 2
    assert match_track(s, [(0.0, (300, 300, 340, 400))]) is None  # nobody there: the right person was not detected
    assert match_track(s, [(5.0, (10, 10, 30, 60))]) is None  # a different moment than any frame


def test_right_track_prefers_the_saved_boxes_over_the_pin():
    s = samples()
    assert right_track(s, 0.0, [(0.0, (10, 10, 30, 60))], (110, 30)) == 1
    assert right_track(s, 0.0, None, (110, 30)) == 2
    assert right_track(s, 0.0, None, None) is None


def test_rank_of_and_summary():
    assert rank_of(2, [5, 2, 9]) == 2 and rank_of(7, [5, 2]) is None and rank_of(None, [5]) is None
    rows = [dict(right_seen=True, rank=1, confident=True, seconds=1.0), dict(right_seen=True, rank=3, confident=False, seconds=3.0),
            dict(right_seen=False, rank=None, confident=False, seconds=2.0)]
    s = summarise(rows)
    assert (s["marks"], s["detected"], s["top1"], s["top3"], s["anywhere"], s["confident"], s["confident_right"]) == (3, 2, 1, 2, 2, 1, 1)
    assert s["seconds_per_mark"] == 2.0 and summarise([])["seconds_per_mark"] is None
