import shutil
import subprocess

import numpy as np
import pytest

from app.vision.crops import crop_jpeg, padded
from app.vision.detect import decode, letterbox
from app.vision.frames import probe_size, read_window
from app.vision.pipeline import identify, norm_box


def raw(rows, classes=80, n=200):
    """A YOLO-style output (1, 4+classes, n): rows = [(cx, cy, w, h, person_score)] in letterboxed pixels."""
    o = np.zeros((1, 4 + classes, n), np.float32)
    for i, (cx, cy, w, h, s) in enumerate(rows):
        o[0, :4, i] = (cx, cy, w, h)
        o[0, 4, i] = s
    return o


def test_letterbox_scales_and_pads():
    x, r, px, py = letterbox(np.zeros((360, 640, 3), np.uint8), 640)
    assert x.shape == (1, 3, 640, 640) and r == 1.0 and (px, py) == (0.0, 140.0)
    assert x.dtype == np.float32 and 0 <= x.min() and x.max() <= 1


def test_decode_maps_boxes_back_to_the_frame_and_drops_weak_and_duplicate_ones():
    # frame 640x360 letterboxed at scale 1 with 140 px padding above: a person at frame (100..200, 50..250)
    out = raw([(150, 140 + 150, 100, 200, 0.9), (151, 140 + 151, 100, 200, 0.8), (400, 400, 50, 50, 0.1)])
    boxes = decode(out, 0.3, 0.5, 1.0, 0.0, 140.0, 640, 360)
    assert len(boxes) == 1  # the duplicate is suppressed, the weak one dropped
    assert [round(v) for v in boxes[0]] == [100, 50, 200, 250]
    assert decode(raw([]), 0.3, 0.5, 1.0, 0.0, 0.0, 640, 360) == []


def test_decode_clips_to_the_frame_and_accepts_the_transposed_layout():
    out = raw([(10, 10, 100, 100, 0.9)])  # sticks out past the top-left corner
    box = decode(out, 0.3, 0.5, 1.0, 0.0, 0.0, 640, 360)[0]
    assert box[0] == 0 and box[1] == 0
    assert decode(out.transpose(0, 2, 1), 0.3, 0.5, 1.0, 0.0, 0.0, 640, 360)[0] == box


def test_crop_is_a_small_jpeg_around_the_box():
    frame = np.zeros((360, 640, 3), np.uint8)
    frame[50:250, 100:200] = (0, 200, 0)
    jpg = crop_jpeg(frame, (100, 50, 200, 250), max_side=100)
    assert jpg[:2] == b"\xff\xd8" and len(jpg) < 20_000
    import cv2
    img = cv2.imdecode(np.frombuffer(jpg, np.uint8), cv2.IMREAD_COLOR)
    assert max(img.shape[:2]) <= 100
    assert padded((0, 0, 10, 10), 640, 360) == (0, 0, 12, 12) and padded((630, 350, 640, 360), 640, 360)[2:] == (640, 360)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is needed")
def test_read_window_returns_frames_at_the_requested_rate(tmp_path):
    clip = tmp_path / "c.mp4"
    subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=160x90:rate=10:duration=6",
                    "-pix_fmt", "yuv420p", str(clip)], check=True)
    fr = read_window(clip, 1.0, 3.0, 4, 160, 90)
    assert probe_size(clip) == (160, 90)
    assert len(fr) in (8, 9) and fr[0][0] == 1.0 and fr[1][0] == 1.25 and fr[0][1].shape == (90, 160, 3)
    assert read_window(clip, -5.0, 0.5, 4, 160, 90)[0][0] == 0.0  # a window before the start begins at 0
    assert read_window(clip, 3.0, 3.0, 4, 160, 90) == []


def test_identify_with_a_stub_detector_ranks_the_person_who_walks_in():
    W, H = 200, 100
    line = (0.0, 0.5, 1.0, 0.5)

    def detector_for(frames):
        calls = iter(range(len(frames)))
        def det(frame):
            i = next(calls)
            return [(40, 10 + i * 8, 60, 30 + i * 8)]  # one person walking down, feet from y=30 to ~100: crosses y=50
        return det

    frames = [(1.0 + i * 0.125, np.full((H, W, 3), 90, np.uint8)) for i in range(10)]
    found = identify(None, W, H, 1.5, line, "right", "in", None, detector_for(frames), frames=frames)
    assert found.confident and len(found.candidates) == 1 and found.candidates[0].reason == "crossing"
    assert found.crops[0][:2] == b"\xff\xd8" and norm_box((50, 25, 100, 50), 200, 100) == [0.25, 0.25, 0.5, 0.5]
    # same walk but the mark says OUT, or the line has no IN side: not confident, still offers the person
    assert not identify(None, W, H, 1.5, line, "right", "out", None, detector_for(frames), frames=frames).confident
    assert not identify(None, W, H, 1.5, line, None, "in", None, detector_for(frames), frames=frames).confident
