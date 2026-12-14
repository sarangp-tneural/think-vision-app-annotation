"""Spike: can a re-ID model tell which earlier IN person an OUT person is, from the saved photos?

  backend/.venv/bin/python scripts/spike_reid.py                      # similarity table of all saved photos of a video
  backend/.venv/bin/python scripts/spike_reid.py --pairs pairs.json   # score against your answers

pairs.json = {"<OUT crop id>": <IN crop id>, ...}  (the ids are shown in the table; the same person going out and in).
The model is OSNet x0.25 trained on MSMT17 (MIT): data/rnd/models/osnet_x0_25_msmt17.onnx (huggingface anriha/osnet_x0_25_msmt17).
It reports top-1 / top-3 for model only, colour only and the blend, so we can pick the blend weight before building anything."""
import argparse
import json
import os
from pathlib import Path

import cv2
import numpy as np
import onnxruntime as ort
from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parent.parent
BATCH = 16  # this exported model has a fixed batch of 16
MEAN, STD = np.array([0.485, 0.456, 0.406], np.float32), np.array([0.229, 0.224, 0.225], np.float32)


def prep(img):
    rgb = cv2.cvtColor(cv2.resize(img, (128, 256), interpolation=cv2.INTER_LINEAR), cv2.COLOR_BGR2RGB)
    return ((rgb.astype(np.float32) / 255 - MEAN) / STD).transpose(2, 0, 1)


def embed(sess, imgs):
    out = []
    for i in range(0, len(imgs), BATCH):
        chunk = [prep(x) for x in imgs[i:i + BATCH]]
        n = len(chunk)
        chunk += [chunk[-1]] * (BATCH - n)
        out.append(sess.run(None, {"input": np.stack(chunk)})[0][:n])
    e = np.concatenate(out)
    return e / np.linalg.norm(e, axis=1, keepdims=True)


def colour(img):
    """Upper-body and lower-body HSV histograms (hue + saturation), robust to front/back view."""
    h = cv2.cvtColor(cv2.resize(img, (64, 128)), cv2.COLOR_BGR2HSV)
    parts = [h[int(128 * .15):int(128 * .5)], h[int(128 * .5):int(128 * .9)]]
    vec = []
    for p in parts:
        p = p[:, 8:-8]  # drop the edges, mostly background
        hist = cv2.calcHist([p], [0, 1], None, [12, 4], [0, 180, 0, 256]).flatten()
        vec.append(hist / max(hist.sum(), 1e-6))
    v = np.concatenate(vec)
    return v / max(np.linalg.norm(v), 1e-6)


def rank(score, outs, ins, answers):
    """score[o][i]; returns top1, top3, n (only OUT with an answer and an earlier IN)."""
    t1 = t3 = n = 0
    for o, ans in answers.items():
        order = sorted(ins, key=lambda i: -score[o][i])
        n += 1
        t1 += order[0] == ans
        t3 += ans in order[:3]
    return t1, t3, n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", type=int)
    ap.add_argument("--pairs")
    ap.add_argument("--model", default=str(ROOT / "data/rnd/models/osnet_x0_25_msmt17.onnx"))
    a = ap.parse_args()
    url = os.environ.get("DATABASE_URL") or dict(l.split("=", 1) for l in (ROOT / ".env").read_text().splitlines() if "=" in l)["DATABASE_URL"]
    with create_engine(url).connect() as db:
        rows = db.execute(text("select id,video_id,time_s,direction,file from person_crops order by video_id,time_s")).all()
    if a.video:
        rows = [r for r in rows if r.video_id == a.video]
    imgs = {r.id: cv2.imread(r.file) for r in rows}
    ids = [r.id for r in rows if imgs[r.id] is not None]
    sess = ort.InferenceSession(a.model, providers=["CPUExecutionProvider"], sess_options=ort.SessionOptions())
    emb = dict(zip(ids, embed(sess, [imgs[i] for i in ids])))
    col = {i: colour(imgs[i]) for i in ids}
    info = {r.id: r for r in rows}
    print("crops:", [(i, info[i].direction, round(info[i].time_s, 1)) for i in ids])
    outs = [i for i in ids if info[i].direction == "out"]
    ins = [i for i in ids if info[i].direction == "in"]
    for o in outs:
        print(f"OUT {o} @{info[o].time_s:.1f}:", "  ".join(
            f"IN {i} model={float(emb[o] @ emb[i]):.2f} colour={float(col[o] @ col[i]):.2f}" for i in ins if info[i].time_s < info[o].time_s))
    if not a.pairs:
        return
    answers = {int(k): v for k, v in json.loads(Path(a.pairs).read_text()).items()}
    for w in (0.0, 0.2, 0.35, 0.5, 1.0):
        score = {o: {i: (1 - w) * float(emb[o] @ emb[i]) + w * float(col[o] @ col[i]) for i in ins if info[i].time_s < info[o].time_s} for o in outs}
        ans = {o: v for o, v in answers.items() if o in score and v in score[o]}
        cand = {o: list(score[o]) for o in ans}
        t1 = t3 = 0
        for o, v in ans.items():
            order = sorted(cand[o], key=lambda i: -score[o][i])
            t1 += order[0] == v
            t3 += v in order[:3]
        print(f"colour weight {w:.2f}: top-1 {t1}/{len(ans)}  top-3 {t3}/{len(ans)}  (avg {sum(len(c) for c in cand.values()) / max(len(cand), 1):.1f} candidates)")


main()
