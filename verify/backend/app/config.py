from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    database_url: str = "postgresql+psycopg://sakshi:sakshi@localhost:5442/sakshi"
    redis_url: str = "redis://localhost:6390/0"
    # Encrypts saved camera links. Generate once and never change it. Logins are NOT signed with it any more:
    # people sign in to ThinkVision, and this module trusts ThinkVision's tokens (below).
    secret_key: str = "dev-secret-change-me-please-0123456789"
    # ThinkVision's JWT_SECRET (HS256). Empty = every token is refused, so a missing setting fails closed.
    thinkvision_jwt_secret: str = ""
    # Where this server reaches the ThinkVision API; asked once per new person for their email (GET /api/auth/me)
    thinkvision_api_url: str = "http://127.0.0.1:8000"
    data_dir: Path = ROOT / "data"
    max_upload_bytes: int = 4 * 1024**3
    max_rtsp_minutes: int = 120
    min_free_disk_bytes: int = 2 * 1024**3
    # approx. bytes needed per recorded minute, used by the disk guard
    rtsp_bytes_per_minute: int = 60 * 1024**2
    # once recording, no new data for this long ends it (kept as partial)
    rtsp_stall_s: int = 45
    # attempting to connect: keep trying for this long, a new try every `retry` s, each try given up on after `try` s without video
    rtsp_attempt_window_s: int = 300
    rtsp_attempt_retry_s: int = 10
    rtsp_attempt_try_s: int = 25
    rtsp_min_footage_bytes: int = 16 * 1024  # a file this big holds real video (not just the header), so the camera is "connected"
    rtsp_io_timeout_s: int = 10  # ffmpeg's own socket timeout, so a dead camera fails fast instead of hanging
    # every recording and preview goes through a local mediamtx relay (it handles camera logins ffmpeg cannot)
    rtsp_relay: bool = True
    rtsp_relay_api: str = "http://127.0.0.1:9997"
    rtsp_relay_host: str = "127.0.0.1"
    rtsp_relay_port: int = 8554
    # snapshot links (http address returning the latest JPEG): fetched as fast as the server answers, but never faster than this
    snapshot_min_interval_s: float = 0.1
    snapshot_fail_s: int = 15  # the server failing this long in a row ends the picture feed
    snapshot_timeout_s: int = 3
    snapshot_max_bytes: int = 5_000_000
    # finding the person behind a mark (app/vision): the ONNX model file lives in data_dir/models/ (scripts/export_person_model.py)
    person_model: str = "yolo26s"  # a name from vision/catalog.py (file data/models/yolo26s-960.onnx), or an exact file name
    person_conf: float = 0.2  # low on purpose: an extra box costs the reviewer a glance, a missed person costs the mark
    person_imgsz: int = 960  # the input size the model files were exported for (scripts/export_person_model.py --imgsz)
    person_fps: float = 8.0
    person_tracker: str = "byte"  # "byte" (Kalman + two-pass, vision/bytetrack.py) or "iou" (the old overlap-only tracker)
    person_relink: bool = False  # join broken pieces of a person by appearance (needs the re-ID model; no gain seen in the replay yet)
    person_before_s: float = 1.5  # look this long before the mark (the mark is made after the person already passed)
    person_after_s: float = 0.5
    person_max_candidates: int = 3
    person_threads: int = 2  # CPU threads for detection: the server also records and converts
    # matching an OUT person with an earlier IN person (app/vision/reid.py): another ONNX file in data_dir/models/
    reid_model: str = "osnet_x0_25_msmt17.onnx"
    reid_colour_weight: float = 0.3  # how much clothing colour counts next to the model (0..1)
    reid_threads: int = 1
    # "auto": convert videos on an NVIDIA GPU when that works, else on the CPU. "cpu": never try the GPU.
    video_encoder: Literal["auto", "cpu"] = "auto"
    cors_origins: list[str] = ["http://localhost:5173"]
    celery_eager: bool = False  # tests run tasks inline


settings = Settings()
