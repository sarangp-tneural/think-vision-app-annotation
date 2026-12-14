"""Frames of a short window of the playable copy, via ffmpeg (low priority, like the still-moments analysis)."""
import shutil
import subprocess
from pathlib import Path

import numpy as np


def probe_size(path: Path) -> tuple[int, int]:
    """(width, height) of the first video stream, for playable copies whose size was never stored."""
    p = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0:s=x",
                        str(path)], capture_output=True, text=True, timeout=30)
    try:
        w, h = p.stdout.strip().split("x")
        return int(w), int(h)
    except ValueError:
        raise RuntimeError(f"ffprobe could not read the size of {path}") from None


def window_cmd(path: Path, start: float, length: float, fps: float) -> list[str]:
    low = ["nice", "-n", "10"] if shutil.which("nice") else []
    return [*low, "ffmpeg", "-nostdin", "-loglevel", "error", "-ss", f"{start:.3f}", "-i", str(path), "-t", f"{length:.3f}",
            "-vf", f"fps={fps}", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"]


def read_window(path: Path, start: float, end: float, fps: float, width: int, height: int,
                timeout_s: float = 120.0) -> list[tuple[float, np.ndarray]]:
    """[(time in seconds, BGR frame)] for [start, end] at `fps` frames a second. A window is a couple of seconds, so it is
    simply held in memory."""
    start = max(0.0, start)
    if end <= start:
        return []
    size = width * height * 3
    p = subprocess.run(window_cmd(path, start, end - start, fps), stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout_s)
    if p.returncode != 0 and not p.stdout:
        raise RuntimeError(f"ffmpeg could not read {path}: {p.stderr.decode(errors='replace')[-300:]}")
    n = len(p.stdout) // size
    return [(start + i / fps, np.frombuffer(p.stdout, np.uint8, size, i * size).reshape(height, width, 3)) for i in range(n)]
