"""Local multimodal preprocessing: image resizing (Pillow) and video frames (ffmpeg)."""

from __future__ import annotations

import base64
import io
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from PIL import Image

from .config import resolve_ffmpeg_binary


def process_image(
    image_bytes: bytes,
    *,
    max_px: int = 1280,
    keep_original: bool = False,
) -> dict[str, Any]:
    """Resize an image while preserving aspect ratio and return its base64 data URL."""
    with Image.open(io.BytesIO(image_bytes)) as im:
        orig_w, orig_h = im.size
        work = im.copy()

    if not keep_original and max(orig_w, orig_h) > max_px:
        work.thumbnail((max_px, max_px), Image.Resampling.LANCZOS)

    out_w, out_h = work.size
    buf = io.BytesIO()
    if work.mode in ("RGBA", "LA", "P"):
        work.save(buf, format="PNG", optimize=True)
        mime = "image/png"
    else:
        if work.mode != "RGB":
            work = work.convert("RGB")
        work.save(buf, format="JPEG", quality=88, optimize=True)
        mime = "image/jpeg"

    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return {
        "label": "image",
        "original_width": orig_w,
        "original_height": orig_h,
        "width": out_w,
        "height": out_h,
        "resized": (out_w != orig_w or out_h != orig_h),
        "mime": mime,
        "data_url": f"data:{mime};base64,{b64}",
    }


def process_video(
    video_path: Path,
    *,
    fps: float = 1.0,
    max_frames: int = 12,
    max_px: int = 1280,
) -> list[dict[str, Any]]:
    """Extract key video frames with ffmpeg and encode them as base64 JPEG."""
    ffmpeg_bin = resolve_ffmpeg_binary()
    if not ffmpeg_bin:
        raise RuntimeError("ffmpeg is not available on the system to process videos.")

    safe_fps = max(0.2, min(fps, 5.0))
    safe_max_frames = max(1, min(max_frames, 16))

    with tempfile.TemporaryDirectory(prefix="qwen4_frames_") as tmp_dir:
        out_pattern = str(Path(tmp_dir) / "frame_%04d.jpg")
        vf_filter = f"fps={safe_fps},scale='min({max_px},iw)':-2"
        proc = subprocess.run(
            [
                ffmpeg_bin,
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                str(video_path),
                "-vf",
                vf_filter,
                "-q:v",
                "3",
                out_pattern,
            ],
            capture_output=True,
            text=True,
            timeout=120,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"ffmpeg fallo extrayendo fotogramas: {proc.stderr.strip()}")

        all_frames = sorted(Path(tmp_dir).glob("frame_*.jpg"))
        if not all_frames:
            raise RuntimeError("No frames were extracted from the provided video.")

        if len(all_frames) > safe_max_frames:
            step = (len(all_frames) - 1) / float(safe_max_frames - 1) if safe_max_frames > 1 else 0
            selected = [all_frames[round(i * step)] for i in range(safe_max_frames)]
        else:
            selected = all_frames

        encoded: list[dict[str, Any]] = []
        for idx, frame_file in enumerate(selected):
            raw = frame_file.read_bytes()
            with Image.open(io.BytesIO(raw)) as fim:
                fw, fh = fim.size
            # Estimar marca de tiempo aproximada segun indice original
            orig_idx = all_frames.index(frame_file)
            ts_sec = round(orig_idx / safe_fps, 2)
            b64 = base64.b64encode(raw).decode("ascii")
            encoded.append(
                {
                    "index": idx,
                    "timestamp_s": ts_sec,
                    "label": f"t={ts_sec:.1f}s",
                    "width": fw,
                    "height": fh,
                    "mime": "image/jpeg",
                    "data_url": f"data:image/jpeg;base64,{b64}",
                }
            )
        return encoded
