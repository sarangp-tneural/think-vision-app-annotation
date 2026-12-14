"""Make a person-detection model the server uses (one time per model). Needs ultralytics, which the app does not: run it in a
separate environment, then copy the .onnx file to data/models/ on the server (docs/DEPLOY.md).

  python -m venv /tmp/yolo && /tmp/yolo/bin/pip install ultralytics onnx
  /tmp/yolo/bin/python scripts/export_person_model.py yolo26s            # writes data/models/yolo26s-960.onnx
  /tmp/yolo/bin/python scripts/export_person_model.py yolo11n --imgsz 640

Names the app offers: yolo26s, yolo26m, yolo11n, yolo11s. The size is part of the file name (name-imgsz.onnx): a model is
exported for one input size. The legacy head is exported (end2end=False) so every model has the same output layout
(boxes + class scores, NMS done by the app), which keeps the confidence and overlap thresholds adjustable."""
import argparse
import shutil
from pathlib import Path

from ultralytics import YOLO

ap = argparse.ArgumentParser()
ap.add_argument("name", nargs="?", default="yolo26s", help="yolo26s | yolo26m | yolo11n | yolo11s")
ap.add_argument("--imgsz", type=int, default=960, help="input size (multiple of 32): bigger finds smaller, farther people but is slower")
args = ap.parse_args()

out = Path(__file__).resolve().parent.parent / "data" / "models"
out.mkdir(parents=True, exist_ok=True)
exported = YOLO(f"{args.name}.pt").export(format="onnx", imgsz=args.imgsz, simplify=False, dynamic=False, end2end=False)
dest = out / f"{args.name}-{args.imgsz}.onnx"
shutil.move(exported, dest)
print(f"wrote {dest}")
