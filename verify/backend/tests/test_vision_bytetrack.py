"""ByteTrack-style tracking and re-linking with synthetic people (needs scipy, no model)."""
import numpy as np

from app.vision.bytetrack import ByteTracker
from app.vision.relink import relink


def person(x, y, h=100, w=40):
    return (x - w / 2, y - h, x + w / 2, y)


def run(frames, **kw):
    tr = ByteTracker(**kw)
    return [tr.update(f) for f in frames]


def test_one_person_keeps_one_id_while_walking_fast():
    frames = [[(person(100 + 24 * i, 300), 0.9)] for i in range(8)]  # 60% of its width per frame: plain overlap (0.3) loses it
    assert {tid for out in run(frames) for tid, _ in out} == {1}
    from app.vision.tracker import IouTracker
    old = IouTracker()
    assert len({tid for f in frames for tid, _ in old.update([b for b, _ in f])}) > 1


def test_a_weak_detection_continues_the_track_instead_of_starting_another():
    frames = [[(person(100, 300), 0.9)], [(person(104, 300), 0.3)], [(person(108, 300), 0.9)]]
    outs = run(frames)
    assert {tid for out in outs for tid, _ in out} == {1} and all(len(o) == 1 for o in outs)


def test_a_missing_frame_is_bridged_and_two_people_stay_two():
    a, b = lambda i: person(100 + 5 * i, 300), lambda i: person(400 - 5 * i, 300)  # noqa: E731
    frames = [[(a(0), 0.9), (b(0), 0.9)], [(b(1), 0.9)], [(a(2), 0.9), (b(2), 0.9)]]  # person a is missed in frame 1
    outs = run(frames)
    assert {tid for tid, _ in outs[0]} == {1, 2} and {tid for tid, _ in outs[2]} == {1, 2}
    assert dict(outs[0])[1] == a(0) and dict(outs[2])[1] == a(2)


def test_very_weak_unmatched_detection_is_not_a_person():
    assert run([[(person(100, 300), 0.1)]]) == [[]]
    assert len(run([[(person(100, 300), 0.3)]])[0]) == 1  # between new_min and high: allowed to start


def test_relink_joins_a_person_seen_again_and_not_a_different_one():
    red = np.zeros((200, 200, 3), np.uint8)
    frames = [(i / 8, red.copy()) for i in range(6)]
    # track 1 walks and vanishes after frame 1; track 2 appears at frame 3 at about the same place (the same person);
    # track 3 is another person in frames 0-5 and must stay apart
    samples = [(t, [] ) for t, _ in frames]
    for i in range(0, 2):
        samples[i][1].append((1, person(60 + 4 * i, 150)))
    for i in range(3, 6):
        samples[i][1].append((2, person(60 + 4 * i, 150)))
    for i in range(6):
        samples[i][1].append((3, person(160, 190, h=60, w=20)))
    same = lambda photos: [np.concatenate([np.ones(512) / 512 ** 0.5, np.ones(96) / 96 ** 0.5]).astype(np.float32).tobytes() for _ in photos]  # noqa: E731  every photo looks alike
    out = relink(samples, frames, same, min_sim=0.5)
    ids = {tid for _, d in out for tid, _ in d}
    assert 2 not in ids and 1 in ids  # 2 became 1 (older id wins)
    both = [d for _, d in out if len(d) == 2]
    assert len({tid for d in both for tid, _ in d}) == 2  # nobody is in a frame twice
    assert relink(samples, frames, same, min_sim=2.0) == samples  # nothing looks alike enough: unchanged
