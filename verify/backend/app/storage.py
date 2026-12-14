import shutil
from pathlib import Path

from fastapi import HTTPException, UploadFile

from .config import settings

ALLOWED_EXT = {".mp4", ".avi", ".mov", ".mkv"}
CHUNK = 1024 * 1024


def video_dir(video_id: int) -> Path:
    d = settings.data_dir / "videos" / str(video_id)
    d.mkdir(parents=True, exist_ok=True)
    return d


def video_path(video_id: int) -> Path:
    """The folder of a video's files, WITHOUT creating it (video_dir creates it)."""
    return settings.data_dir / "videos" / str(video_id)


def people_dir(project_id: int) -> Path:
    """Where a project's saved people pictures live. Outside the videos' folders on purpose: they outlive the video."""
    d = settings.data_dir / "people" / str(project_id)
    d.mkdir(parents=True, exist_ok=True)
    return d


def people_path(project_id: int) -> Path:
    return settings.data_dir / "people" / str(project_id)


def candidates_dir(video_id: int, mark_id: int) -> Path:
    """The temporary candidates for one mark; removed with the video."""
    return settings.data_dir / "videos" / str(video_id) / "people" / str(mark_id)


def dir_size(path: Path) -> int:
    """Total size in bytes of the files under `path`; 0 if it does not exist."""
    try:
        return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())
    except OSError:
        return 0


def free_bytes(path: Path | None = None) -> int:
    p = path or settings.data_dir
    p.mkdir(parents=True, exist_ok=True)
    return shutil.disk_usage(p).free


def remove_video_files(db, v) -> int:
    """Delete only a video's FILES (original and playable copy); the row, marks, Sakshi result and people stay. Returns the bytes freed.
    The files go first: if that fails the database is left untouched, so a retry can finish. Raises OSError."""
    from .models import now

    folder = video_path(v.id)
    freed = dir_size(folder)
    if folder.exists():
        shutil.rmtree(folder)
    v.file_path = v.playback_path = None
    v.video_removed_at = now()
    db.commit()
    return freed


def ensure_disk_space(needed: int) -> None:
    if free_bytes() < needed + settings.min_free_disk_bytes:
        raise HTTPException(507, "Not enough free disk space")


def check_upload_name(filename: str) -> str:
    ext = Path(filename or "").suffix.lower()
    if ext not in ALLOWED_EXT:
        raise HTTPException(415, "Only MP4, AVI, MOV and MKV files are allowed")
    return ext


async def save_upload(file: UploadFile, dest: Path) -> int:
    """Stream to disk in chunks, enforcing the size limit. Removes the partial file on failure."""
    size = 0
    try:
        with dest.open("wb") as out:
            while chunk := await file.read(CHUNK):
                size += len(chunk)
                if size > settings.max_upload_bytes:
                    raise HTTPException(413, "File too large")
                out.write(chunk)
    except BaseException:
        dest.unlink(missing_ok=True)
        raise
    if size == 0:
        dest.unlink(missing_ok=True)
        raise HTTPException(400, "Empty file")
    return size
