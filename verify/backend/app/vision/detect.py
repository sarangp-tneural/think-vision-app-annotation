"""People detection with a YOLO11 model exported to ONNX (run on the CPU with onnxruntime; no torch needed on the server).
The model file is made once by scripts/export_person_model.py (see docs/DEPLOY.md)."""
from pathlib import Path
from typing import Protocol

import numpy as np

from .geometry import Box


class Detector(Protocol):
    def __call__(self, frame: np.ndarray) -> list[Box]:  # BGR frame in, person boxes (pixels) out
        ...


def letterbox(frame: np.ndarray, size: int) -> tuple[np.ndarray, float, float, float]:
    """Scale the frame to fit a size x size square, centred on grey. Returns (CHW float RGB 0..1 batch, scale, pad_x, pad_y)."""
    import cv2

    h, w = frame.shape[:2]
    r = min(size / h, size / w)
    nw, nh = round(w * r), round(h * r)
    img = cv2.resize(frame, (nw, nh), interpolation=cv2.INTER_LINEAR)
    px, py = (size - nw) / 2, (size - nh) / 2
    canvas = np.full((size, size, 3), 114, np.uint8)
    canvas[int(py):int(py) + nh, int(px):int(px) + nw] = img
    x = canvas[:, :, ::-1].transpose(2, 0, 1)[None].astype(np.float32) / 255.0
    return np.ascontiguousarray(x), r, float(int(px)), float(int(py))


def decode_scored(output: np.ndarray, conf: float, iou: float, r: float, px: float, py: float, w: int, h: int) -> list[tuple[Box, float]]:
    """YOLO11 raw output (1, 4+classes, N) -> person boxes in frame pixels. Class 0 is "person"."""
    import cv2

    o = output[0]
    if o.ndim == 2 and o.shape[1] == 6 and o.shape[0] != 6:  # an end-to-end export: rows of [x1, y1, x2, y2, score, class], NMS already done
        o = o[(o[:, 5] == 0) & (o[:, 4] >= conf)]
        xs, ys = np.clip((o[:, [0, 2]] - px) / r, 0, w), np.clip((o[:, [1, 3]] - py) / r, 0, h)
        return [((float(x[0]), float(y[0]), float(x[1]), float(y[1])), float(sc)) for x, y, sc in zip(xs, ys, o[:, 4])]
    if o.shape[0] < o.shape[1]:  # (4+classes, N) -> (N, 4+classes)
        o = o.T
    scores = o[:, 4]  # person is class 0
    keep = scores >= conf
    o, scores = o[keep], scores[keep]
    if len(o) == 0:
        return []
    cx, cy, bw, bh = o[:, 0], o[:, 1], o[:, 2], o[:, 3]
    x1 = (cx - bw / 2 - px) / r
    y1 = (cy - bh / 2 - py) / r
    x2 = (cx + bw / 2 - px) / r
    y2 = (cy + bh / 2 - py) / r
    boxes = np.stack([np.clip(x1, 0, w), np.clip(y1, 0, h), np.clip(x2, 0, w), np.clip(y2, 0, h)], axis=1)
    xywh = [[float(b[0]), float(b[1]), float(b[2] - b[0]), float(b[3] - b[1])] for b in boxes]
    idx = cv2.dnn.NMSBoxes(xywh, [float(s) for s in scores], conf, iou)
    return [(tuple(float(v) for v in boxes[i]), float(scores[i])) for i in np.array(idx).reshape(-1)]  # type: ignore[misc]


def decode(output: np.ndarray, conf: float, iou: float, r: float, px: float, py: float, w: int, h: int) -> list[Box]:
    """decode_scored without the scores."""
    return [b for b, _ in decode_scored(output, conf, iou, r, px, py, w, h)]


class OnnxPersonDetector:
    def __init__(self, model: Path, conf: float = 0.3, iou: float = 0.5, size: int | None = None, threads: int = 0):
        import onnxruntime as ort

        if not Path(model).is_file():
            raise FileNotFoundError(f"person detection model not found: {model} (see docs/DEPLOY.md, scripts/export_person_model.py)")
        opts = ort.SessionOptions()
        if threads:
            opts.intra_op_num_threads = threads
        self.session = ort.InferenceSession(str(model), sess_options=opts, providers=["CPUExecutionProvider"])
        self.input = self.session.get_inputs()[0].name
        shape = self.session.get_inputs()[0].shape  # (1, 3, H, W): a model is exported for one size, so use that one
        native = shape[2] if len(shape) == 4 and isinstance(shape[2], int) else 640
        self.conf, self.iou, self.size = conf, iou, size or native

    def scored(self, frame: np.ndarray) -> list[tuple[Box, float]]:
        h, w = frame.shape[:2]
        x, r, px, py = letterbox(frame, self.size)
        out = self.session.run(None, {self.input: x})[0]
        return decode_scored(out, self.conf, self.iou, r, px, py, w, h)

    def __call__(self, frame: np.ndarray) -> list[Box]:
        return [b for b, _ in self.scored(frame)]
