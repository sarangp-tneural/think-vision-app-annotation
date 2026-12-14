"""Cutting a person out of a frame as a small JPEG."""
import numpy as np

from .geometry import Box


def padded(box: Box, w: int, h: int, pad: float = 0.12) -> tuple[int, int, int, int]:
    bw, bh = box[2] - box[0], box[3] - box[1]
    x1, y1 = max(0, int(box[0] - bw * pad)), max(0, int(box[1] - bh * pad))
    x2, y2 = min(w, int(box[2] + bw * pad) + 1), min(h, int(box[3] + bh * pad) + 1)
    return x1, y1, max(x1 + 1, x2), max(y1 + 1, y2)


def crop_jpeg(frame: np.ndarray, box: Box, max_side: int = 320, quality: int = 85) -> bytes:
    import cv2

    h, w = frame.shape[:2]
    x1, y1, x2, y2 = padded(box, w, h)
    img = frame[y1:y2, x1:x2]
    s = max_side / max(img.shape[:2])
    if s < 1:
        img = cv2.resize(img, (max(1, round(img.shape[1] * s)), max(1, round(img.shape[0] * s))), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise RuntimeError("could not encode the crop")
    return buf.tobytes()
