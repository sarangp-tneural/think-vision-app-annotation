"""The picking logic with synthetic people: no model, no video."""
from app.vision.geometry import contains, dist_to_segment, iou, side
from app.vision.pick import find_crossings, nearest_ranking, pinned_track, rank_candidates
from app.vision.tracker import IouTracker

P1, P2 = (0.0, 50.0), (100.0, 50.0)  # a horizontal line; "right" of p1->p2 on screen is DOWN (y larger)


def person(x, foot_y, h=20, w=10):
    return (x - w / 2, foot_y - h, x + w / 2, foot_y)


def walk(tid, x, ys, t0=0.0, dt=0.125):
    """One person's samples: feet at (x, y) for each y."""
    return [(t0 + i * dt, [(tid, person(x, y))]) for i, y in enumerate(ys)]


def merge(*walks):
    by_t: dict[float, list] = {}
    for w in walks:
        for t, dets in w:
            by_t.setdefault(t, []).extend(dets)
    return sorted(by_t.items())


def test_geometry():
    assert side(P1, P2, (5, 80)) > 0 > side(P1, P2, (5, 20))
    assert abs(dist_to_segment((5, 90), P1, P2) - 40) < 1e-9 and abs(dist_to_segment((130, 50), P1, P2) - 30) < 1e-9
    assert iou((0, 0, 10, 10), (0, 0, 10, 10)) == 1 and iou((0, 0, 10, 10), (20, 20, 30, 30)) == 0
    assert contains((0, 0, 10, 10), (5, 5)) and not contains((0, 0, 10, 10), (11, 5))


def test_crossing_direction_follows_in_side():
    down = walk(1, 50, [20, 40, 60, 80])           # top -> bottom
    assert [c["dir"] for c in find_crossings(down, P1, P2, "right", 5)] == ["in"]
    assert [c["dir"] for c in find_crossings(down, P1, P2, "left", 5)] == ["out"]
    up = walk(1, 50, [80, 60, 40, 20])
    assert [c["dir"] for c in find_crossings(up, P1, P2, "right", 5)] == ["out"]


def test_jitter_and_line_ends_are_not_crossings():
    assert find_crossings(walk(1, 50, [48, 52, 49, 51]), P1, P2, "right", 5) == []   # feet jitter on the line
    assert find_crossings(walk(1, 150, [20, 40, 60, 80]), P1, P2, "right", 5) == []  # walks past the line's end
    assert len(find_crossings(walk(1, 50, [20, 80, 20]), P1, P2, "right", 5)) == 2   # in, then back out


def test_one_crossing_in_the_marks_direction_is_confident():
    s = merge(walk(1, 30, [20, 40, 60, 80]), walk(2, 70, [90, 90, 90, 90]))       # 1 walks in; 2 stands inside
    cands, confident = rank_candidates(s, P1, P2, "right", "in", 0.3, margin=5)
    assert confident and [c.track for c in cands][0] == 1 and cands[0].reason == "crossing"
    assert [c.reason for c in cands] == ["crossing", "nearest"] and cands[1].track == 2


def test_two_crossings_are_not_confident_and_both_are_offered():
    s = merge(walk(1, 30, [20, 40, 60, 80]), walk(2, 70, [20, 40, 60, 80]))
    cands, confident = rank_candidates(s, P1, P2, "right", "in", 0.3, margin=5)
    assert not confident and sorted(c.track for c in cands) == [1, 2]


def test_wrong_direction_falls_back_to_nearest():
    s = merge(walk(1, 30, [80, 60, 40, 20]))                                      # walks OUT, the mark says IN
    cands, confident = rank_candidates(s, P1, P2, "right", "in", 0.3, margin=5)
    assert not confident and [c.reason for c in cands] == ["nearest"]


def test_no_in_side_means_nearest_only_and_never_confident():
    s = merge(walk(1, 30, [20, 40, 60, 80]))
    cands, confident = rank_candidates(s, P1, P2, None, "in", 0.3, margin=5)
    assert not confident and [c.reason for c in cands] == ["nearest"]


def test_pin_goes_first_and_blocks_confidence_when_it_disagrees():
    s = merge(walk(1, 30, [20, 40, 60, 80]), walk(2, 70, [90, 90, 90, 90]))
    pin_on_2 = (70.0, 80.0)                                                       # inside person 2's box
    cands, confident = rank_candidates(s, P1, P2, "right", "in", 0.3, pin=pin_on_2, margin=5)
    assert cands[0].track == 2 and cands[0].reason == "pin" and not confident
    pin_on_1 = (30.0, 70.0)
    cands, confident = rank_candidates(s, P1, P2, "right", "in", 0.3, pin=pin_on_1, margin=5)
    assert cands[0].track == 1 and confident


def test_pinned_track_prefers_the_box_centred_on_the_click():
    s = [(0.0, [(1, (0, 0, 100, 100)), (2, (40, 40, 60, 60))])]
    assert pinned_track(s, 0.0, (50, 50)) == 2 and pinned_track(s, 0.0, (5, 5)) == 1 and pinned_track(s, 0.0, (500, 5)) is None
    assert pinned_track([], 0.0, (1, 1)) is None and pinned_track(s, 0.0, None) is None


def test_nearest_ranking_and_cap():
    s = merge(*[walk(i, 10 * i, [50 + 10 * i] * 3) for i in range(1, 6)])
    r = nearest_ranking(s, 0.1, P1, P2)
    assert [tid for tid, _, _ in r] == [1, 2, 3, 4, 5]
    cands, _ = rank_candidates(s, P1, P2, "right", "in", 0.1, max_n=3)
    assert [c.track for c in cands] == [1, 2, 3]
    assert len(cands[0].boxes) == 3 and cands[0].box == cands[0].boxes[0][1]


def test_window_limits_who_counts_as_near():
    s = merge(walk(1, 30, [50] * 3, t0=0.0), walk(2, 70, [50] * 3, t0=10.0))
    assert [tid for tid, _, _ in nearest_ranking(s, 0.1, P1, P2, half=1.0)] == [1]


def test_tracker_keeps_ids_and_starts_new_ones():
    tr = IouTracker(iou_min=0.3, max_age=2)
    a = tr.update([(0, 0, 10, 10), (50, 50, 60, 60)])
    b = tr.update([(1, 0, 11, 10), (51, 50, 61, 60), (200, 200, 210, 210)])
    assert [i for i, _ in b][:2] == [i for i, _ in a] and b[2][0] not in (a[0][0], a[1][0])
    for _ in range(3):  # person 2 disappears for longer than max_age
        tr.update([(1, 0, 11, 10)])
    c = tr.update([(1, 0, 11, 10), (51, 50, 61, 60)])
    assert c[0][0] == a[0][0] and c[1][0] not in (a[1][0], a[0][0])
    assert tr.update([]) == []


def test_two_marks_do_not_both_get_the_same_person():
    from app.vision.pick import Candidate, assign_marks

    def c(track, dist=10.0):
        return Candidate(track, "nearest", 0.0, dist, (0, 0, 1, 1))

    # both marks think person 1 is the best answer; mark B has person 2 as its next best, so A keeps 1 (it is nearer) and B gets 2
    a, b = [c(1, 5), c(2, 40)], [c(1, 30), c(2, 35)]
    ra, rb = assign_marks([a, b], ["in", "in"])
    assert [x.track for x in ra] == [1, 2] and [x.track for x in rb] == [2, 1]
    # an IN and an OUT may be the same person
    ra, rb = assign_marks([a, b], ["in", "out"])
    assert [x.track for x in ra] == [1, 2] and [x.track for x in rb] == [1, 2]
    # a mark with nobody and a single mark are left alone; nobody is ever dropped
    assert assign_marks([[], a], ["in", "in"]) == [[], a] and assign_marks([a], ["in"]) == [a]
    ra, rb = assign_marks([[c(1)], [c(1), c(2)]], ["in", "in"])
    assert [x.track for x in ra] == [1] and sorted(x.track for x in rb) == [1, 2]


def test_pinned_track_picks_the_person_behind_when_the_click_is_on_their_side():
    # person 2 stands in front, covering the right part of person 1's box; a click on person 1's visible left side is person 1
    s = [(0.0, [(1, (0, 0, 100, 200)), (2, (50, 40, 110, 200))])]
    assert pinned_track(s, 0.0, (55, 60)) == 1 and pinned_track(s, 0.0, (85, 120)) == 2


def test_drawn_box_is_ordered_from_any_two_corners():
    from app.vision.pick_at import drawn_box
    assert drawn_box((50, 80), (10, 20)) == (10, 20, 50, 80)
