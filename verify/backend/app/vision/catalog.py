"""Which person-detection models exist and where their files are. A project picks one by name (Project.person_model); the file is
data/models/{name}-{size}.onnx (made by scripts/export_person_model.py), or an older plain data/models/{name}.onnx."""
from pathlib import Path

CHOICES = ["yolo26s", "yolo26m", "yolo11n", "yolo11s"]
HINT = "Make the file with scripts/export_person_model.py (docs/DEPLOY.md)."


def model_file(models_dir: Path, name: str, size: int) -> Path:
    """The file for a model name ("yolo26s") or an explicit file name ("yolo11n.onnx"); the sized file wins over the plain one."""
    if name.endswith(".onnx"):
        return models_dir / name
    sized = models_dir / f"{name}-{size}.onnx"
    return sized if sized.is_file() else models_dir / f"{name}.onnx"


def available(models_dir: Path, size: int) -> list[dict]:
    """[{name, available}] for every choice, so the settings can show which are installed."""
    return [{"name": n, "available": model_file(models_dir, n, size).is_file()} for n in CHOICES]
