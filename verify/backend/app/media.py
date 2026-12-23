import json
import logging
import subprocess
from pathlib import Path

from .config import settings

log = logging.getLogger(__name__)


# Frame-by-frame stepping seeks to arbitrary frames. The browser has to decode from the previous keyframe every time,
# so a playback copy with a keyframe every few seconds freezes while the arrow key is held (worst going backwards).
# Keep a keyframe at least this often; a 1 s keyframe interval costs only a few percent in file size.
MAX_KEYFRAME_GAP_S = 1.5
KEYFRAME_SAMPLE_PACKETS = 600
# The playable copy is at most 1280 px wide (never enlarged; the original keeps its full size). A big saving in conversion time.
PLAYBACK_SCALE = "scale=w='min(1280,iw)':h=-2"
# The same limit when the frames stay on an NVIDIA GPU from decoding to encoding (copying them back to scale loses the speed)
GPU_PLAYBACK_SCALE = "scale_cuda=w='min(1280,iw)':h=-2:format=yuv420p"


def max_keyframe_gap(packets: list[tuple[float, bool]]) -> float | None:
    """Longest time between two keyframes in a sample of (pts_time, is_keyframe) packets.
    One keyframe in the whole sample means the gap is at least as long as the sample; none at all means unknown."""
    pts = sorted(t for t, _ in packets)
    keys = sorted(t for t, k in packets if k)
    if not keys:
        return None
    if len(keys) == 1:
        span = pts[-1] - keys[0] if pts else 0.0
        return span if span > 0 else 0.0
    return max(b - a for a, b in zip(keys, keys[1:]))


def probe_keyframe_gap(path: Path) -> float | None:
    """Longest keyframe gap within the first packets of the file (cheap: reads only the packet headers)."""
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0", "-read_intervals", f"%+#{KEYFRAME_SAMPLE_PACKETS}",
             "-show_entries", "packet=pts_time,flags", "-of", "csv=p=0", str(path)],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60, check=True,
        ).stdout
    except (subprocess.SubprocessError, OSError):
        return None
    packets: list[tuple[float, bool]] = []
    for line in out.splitlines():
        t, _, flags = line.partition(",")
        try:
            packets.append((float(t), "K" in flags))
        except ValueError:
            continue
    return max_keyframe_gap(packets) if packets else None


def _fps(stream: dict) -> float | None:
    try:
        n, d = stream.get("avg_frame_rate", "0/1").split("/")
        return (float(n) / float(d) if float(d) else 0.0) or None
    except ValueError:
        return None


def probe_stream(path: Path) -> dict | None:
    """{vcodec, width, height, fps} of a finished file, or None if it cannot be read (a missing detail never fails a video)."""
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-select_streams", "v:0", str(path)],
                             stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60, check=True).stdout
        v = json.loads(out)["streams"][0]
    except (subprocess.SubprocessError, OSError, ValueError, KeyError, IndexError):
        return None
    return {"vcodec": v.get("codec_name"), "width": v.get("width"), "height": v.get("height"), "fps": _fps(v)}


def _rotation(stream: dict) -> int:
    """Degrees the player must turn the picture (phones record sideways and only note it in the file). 0 = none."""
    return next((int(d["rotation"]) % 360 for d in stream.get("side_data_list", []) if "rotation" in d), 0)


def probe(path: Path) -> dict:
    """Return {duration_s, fps, vcodec, width, height, container, max_keyframe_gap_s, rotation} via ffprobe."""
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
        stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60, check=True,
    ).stdout
    data = json.loads(out)
    v = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), None)
    if not v:
        raise ValueError("No video stream found")
    dur = data.get("format", {}).get("duration") or v.get("duration")
    return {
        "duration_s": float(dur) if dur else None,
        "fps": _fps(v),
        "vcodec": v.get("codec_name"),
        "width": v.get("width"),
        "height": v.get("height"),
        "container": data.get("format", {}).get("format_name", ""),
        "rotation": _rotation(v),
        "acodec": next((st.get("codec_name") for st in data.get("streams", []) if st.get("codec_type") == "audio"), None),
        "max_keyframe_gap_s": probe_keyframe_gap(path),
    }


def keeps_format(src: Path, info: dict) -> bool:
    """Can this file be copied into a playable MP4 as it is? H.264 or HEVC video in an MP4."""
    return info.get("vcodec") in ("h264", "hevc") and "mp4" in info.get("container", "") and src.suffix.lower() == ".mp4"


def is_small(info: dict) -> bool:
    """Known to be at most 1280x720 (either way up). Unknown size counts as not small."""
    w, h = info.get("width"), info.get("height")
    return bool(w and h and max(w, h) <= 1280 and min(w, h) <= 720)


def build_playback_cmd(src: Path, dest: Path, info: dict, gpu: bool = False) -> list[str]:
    """ffmpeg command for the browser-playable copy (H.264 + AAC, faststart). The original is never touched.
    With info["keep_format"] set (the project setting) H.264 / HEVC MP4 files are always copied as they are.
    Otherwise a plain remux is used when the source is already H.264 in MP4 *and* either has frequent keyframes or is small
    (at most 1280x720: re-encoding such a video only makes it bigger and slower to make, while stepping through it is
    cheap to decode anyway). Anything else is re-encoded with a keyframe about every second so frame stepping stays smooth.
    `gpu` changes only how that re-encode is done (NVIDIA decode, scale and encode); copies are the same either way."""
    if info.get("keep_format") and keeps_format(src, info):
        # the project wants exactly what the stream gave: the video is copied, never re-encoded. HEVC gets the hvc1 tag Safari needs.
        # Only the sound is converted (cheap), because some cameras send sound an MP4 cannot hold as it is.
        tag = ["-tag:v", "hvc1"] if info.get("vcodec") == "hevc" else []
        return ["ffmpeg", "-y", "-nostdin", "-i", str(src), "-c:v", "copy", *tag, "-c:a", "aac", "-movflags", "+faststart", str(dest)]
    gap = info.get("max_keyframe_gap_s")
    frequent_keyframes = gap is not None and gap <= MAX_KEYFRAME_GAP_S
    remux_ok = (info.get("vcodec") == "h264" and "mp4" in info.get("container", "") and src.suffix.lower() == ".mp4"
                and (frequent_keyframes or is_small(info)))
    if remux_ok:
        return ["ffmpeg", "-y", "-nostdin", "-i", str(src), "-c", "copy", "-movflags", "+faststart", str(dest)]
    gop = str(max(1, round(info.get("fps") or 25)))
    if gpu:
        return ["ffmpeg", "-y", "-nostdin", "-hwaccel", "cuda", "-hwaccel_output_format", "cuda", "-i", str(src),
                "-vf", GPU_PLAYBACK_SCALE, "-c:v", "h264_nvenc", "-preset", "p4", "-rc", "vbr", "-cq", "32", "-b:v", "0",
                "-g", gop, "-no-scenecut", "1", "-forced-idr", "1", "-c:a", "aac", "-movflags", "+faststart", str(dest)]
    return ["ffmpeg", "-y", "-nostdin", "-i", str(src), "-c:v", "libx264", "-preset", "veryfast", "-crf", "26",
            "-vf", PLAYBACK_SCALE, "-pix_fmt", "yuv420p", "-g", gop, "-keyint_min", gop, "-sc_threshold", "0",
            "-c:a", "aac", "-movflags", "+faststart", str(dest)]


def is_web_ready_mp4(path: Path) -> bool:
    """A plain (not fragmented) MP4 whose index (moov) comes before the picture data (mdat), so a browser can play and seek it
    straight away. Reads only the top-level box headers. Recordings (fragmented MP4) and "moov at the end" files are not."""
    try:
        with path.open("rb") as f:
            seen_moov = False
            while True:
                head = f.read(8)
                if len(head) < 8:
                    return False
                size, kind = int.from_bytes(head[:4], "big"), head[4:8]
                if kind == b"moof":
                    return False
                if kind == b"moov":
                    seen_moov = True
                elif kind == b"mdat":
                    return seen_moov
                header = 8
                if size == 1:
                    size, header = int.from_bytes(f.read(8), "big"), 16
                if size < header:  # 0 = "to the end of the file", anything else is broken
                    return False
                f.seek(size - header, 1)
    except OSError:
        return False


def can_use_original(src: Path, info: dict) -> bool:
    """True when the playable copy would be the original byte for byte in effect (nothing converted, nothing re-tagged), so the
    original can be played directly and no second file is needed."""
    if info.get("vcodec") != "h264" or info.get("acodec") not in (None, "aac"):
        return False
    if not keeps_format(src, info):
        return False
    if not info.get("keep_format"):
        gap = info.get("max_keyframe_gap_s")
        if not ((gap is not None and gap <= MAX_KEYFRAME_GAP_S) or is_small(info)):
            return False
    return is_web_ready_mp4(src)


def playback_timeout_s(duration_s: float | None) -> float:
    """How long the playable copy may take: generous (even at half real-time speed) but never unbounded."""
    return 600 + 2 * max(0.0, duration_s or 0.0)


def quick_copy_cmd(src: Path, dest: Path) -> list[str]:
    return ["ffmpeg", "-y", "-nostdin", "-i", str(src), "-c", "copy", "-movflags", "+faststart", str(dest)]


def make_playback(src: Path, dest: Path, info: dict, run=subprocess.run) -> str:
    """Create the playable copy. Returns how: "ready" (as planned) or "copied" (the conversion was too slow, so a quick copy
    was made instead: watchable, but frame stepping may be slower). Never reads the terminal and never hangs.
    A re-encode is tried on the GPU first; any failure there (no GPU, out of GPU memory, a format it cannot decode) falls
    back to the CPU. Rotated videos always use the CPU: the GPU filters would silently leave them unrotated."""
    cmd = build_playback_cmd(src, dest, info)
    if settings.video_encoder == "auto" and "libx264" in cmd and not info.get("rotation"):
        try:
            r = run(build_playback_cmd(src, dest, info, gpu=True), stdin=subprocess.DEVNULL, capture_output=True, text=True,
                    timeout=playback_timeout_s(info.get("duration_s")))
            if r.returncode == 0:
                return "ready"
            log.warning("GPU conversion of %s failed, using the CPU: %s", src, (r.stderr or "")[-300:])
        except subprocess.TimeoutExpired:
            log.warning("GPU conversion of %s took too long, using the CPU", src)
    try:
        r = run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=playback_timeout_s(info.get("duration_s")))
    except subprocess.TimeoutExpired:
        r = run(quick_copy_cmd(src, dest), stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=600)
        if r.returncode != 0:
            raise RuntimeError("The conversion took too long and a quick copy was not possible: " + (r.stderr or "")[-300:])
        return "copied"
    if r.returncode != 0:
        raise RuntimeError(r.stderr[-500:])
    return "ready"
