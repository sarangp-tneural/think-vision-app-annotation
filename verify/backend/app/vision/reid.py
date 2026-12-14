"""Re-identification: does this OUT person look like that earlier IN person? Pure logic plus the ONNX model; no database here.

A photo becomes one vector: an "appearance fingerprint" from a re-ID model (OSNet, trained on pedestrians, so it works on people
seen from behind) followed by clothing-colour histograms (upper and lower body, steady whether the person faces the camera or not).
Two photos are compared by a blend of both. It only SUGGESTS: a person always confirms."""
from pathlib import Path

import cv2
import numpy as np

EMB = 512  # the model's output size
HIST = 2 * 12 * 4  # upper + lower body, 12 hues x 4 saturations each
SIZE = (128, 256)  # width, height the model expects
MEAN = np.array([0.485, 0.456, 0.406], np.float32)
STD = np.array([0.229, 0.224, 0.225], np.float32)


def prep(img: np.ndarray) -> np.ndarray:
    """BGR photo -> CHW float, resized and normalised for the model."""
    rgb = cv2.cvtColor(cv2.resize(img, SIZE, interpolation=cv2.INTER_LINEAR), cv2.COLOR_BGR2RGB)
    return ((rgb.astype(np.float32) / 255 - MEAN) / STD).transpose(2, 0, 1)


def colour(img: np.ndarray) -> np.ndarray:
    """Upper- and lower-body hue/saturation histograms, unit length. The picture edges are mostly background, so they are dropped."""
    h = cv2.cvtColor(cv2.resize(img, (64, 128)), cv2.COLOR_BGR2HSV)
    vec = []
    for part in (h[19:64], h[64:115]):
        hist = cv2.calcHist([part[:, 8:-8]], [0, 1], None, [12, 4], [0, 180, 0, 256]).flatten()
        vec.append(hist / max(float(hist.sum()), 1e-6))
    v = np.concatenate(vec).astype(np.float32)
    return v / max(float(np.linalg.norm(v)), 1e-6)


class OnnxReid:
    """The re-ID model on the CPU. Some exports have a fixed batch size (the shipped one has 16): short batches are padded."""

    def __init__(self, path: Path, threads: int = 1):
        import onnxruntime as ort

        opts = ort.SessionOptions()
        opts.intra_op_num_threads = threads
        self.sess = ort.InferenceSession(str(path), sess_options=opts, providers=["CPUExecutionProvider"])
        inp = self.sess.get_inputs()[0]
        self.input = inp.name
        self.batch = inp.shape[0] if isinstance(inp.shape[0], int) else 0  # 0 = any size

    def embed(self, imgs: list[np.ndarray]) -> np.ndarray:
        """-> (n, 512), each row unit length."""
        if not imgs:
            return np.zeros((0, EMB), np.float32)
        x = [prep(i) for i in imgs]
        step = self.batch or len(x)
        out = []
        for i in range(0, len(x), step):
            chunk = x[i:i + step]
            n = len(chunk)
            if self.batch:
                chunk = chunk + [chunk[-1]] * (self.batch - n)
            out.append(self.sess.run(None, {self.input: np.stack(chunk)})[0][:n])
        e = np.concatenate(out).astype(np.float32)
        return e / np.maximum(np.linalg.norm(e, axis=1, keepdims=True), 1e-6)

    def features(self, imgs: list[np.ndarray]) -> list[bytes]:
        """One packed vector per photo (what the database keeps)."""
        return [pack(e, colour(i)) for e, i in zip(self.embed(imgs), imgs)]


def pack(emb: np.ndarray, col: np.ndarray) -> bytes:
    return np.concatenate([emb, col]).astype(np.float32).tobytes()


def unpack(raw: bytes) -> tuple[np.ndarray, np.ndarray] | None:
    if len(raw) % 4:
        return None
    v = np.frombuffer(raw, np.float32)
    return (v[:EMB], v[EMB:]) if v.size == EMB + HIST else None


def similarity(a: bytes, b: bytes, colour_weight: float) -> float:
    """0..1-ish: the blend of "looks the same to the model" and "wears the same colours"."""
    ua, ub = unpack(a), unpack(b)
    if ua is None or ub is None:
        return 0.0
    return float((1 - colour_weight) * (ua[0] @ ub[0]) + colour_weight * (ua[1] @ ub[1]))


ALREADY_MATCHED_PENALTY = 0.1  # one person goes in once: an IN already claimed by another OUT is less likely, but never hidden


def rank_ins(out_feat: bytes, out_time: float, ins: list[dict], colour_weight: float, n: int = 3) -> list[dict]:
    """ins: dicts with id, time_s, feat (bytes or None), taken (the OUT that already claimed it, or None), and optionally `at`: the
    moment to compare with `out_time` when it is not time_s (real time, for pictures of different cameras).
    Only IN people seen BEFORE the OUT can be them. Returns the best n as {id, score, time_s, taken}, best first."""
    scored = []
    for c in ins:
        when = c.get("at", c["time_s"])
        if c["feat"] is None or when >= out_time:
            continue
        s = similarity(out_feat, c["feat"], colour_weight) - (ALREADY_MATCHED_PENALTY if c["taken"] else 0.0)
        scored.append({"id": c["id"], "score": round(s, 4), "time_s": c["time_s"], "taken": c["taken"], "_when": when})
    scored.sort(key=lambda r: (-r["score"], -r["_when"]))  # a tie: the more recent IN
    for r in scored:
        del r["_when"]
    return scored[:n]
