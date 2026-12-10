"""Multimodal pipeline tests (Pillow 4K-to-1280px resizing and ffmpeg extraction)."""

from __future__ import annotations

import base64
import io
import subprocess
from pathlib import Path

from PIL import Image

from app.config import resolve_ffmpeg_binary
from app.multimodal import process_image, process_video


def test_process_image_resizes_4k_and_preserves_original_when_requested() -> None:
    img = Image.new("RGB", (3840, 2160), (20, 40, 80))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    raw = buf.getvalue()

    resized = process_image(raw, max_px=1280, keep_original=False)
    assert resized["original_width"] == 3840
    assert resized["original_height"] == 2160
    assert resized["width"] == 1280
    assert resized["height"] == 720
    assert resized["resized"] is True
    assert resized["data_url"].startswith("data:image/jpeg;base64,")

    b64_part = resized["data_url"].split(",", 1)[1]
    with Image.open(io.BytesIO(base64.b64decode(b64_part))) as decoded:
        assert decoded.size == (1280, 720)

    original = process_image(raw, max_px=1280, keep_original=True)
    assert original["width"] == 3840
    assert original["height"] == 2160
    assert original["resized"] is False


def test_process_video_extracts_frames_with_ffmpeg(tmp_path: Path) -> None:
    ffmpeg_bin = resolve_ffmpeg_binary()
    assert ffmpeg_bin is not None, "ffmpeg debe estar instalado"

    video_path = tmp_path / "sample.mp4"
    proc = subprocess.run(
        [
            ffmpeg_bin,
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc=duration=3:size=640x360:rate=10",
            "-pix_fmt",
            "yuv420p",
            str(video_path),
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, proc.stderr

    frames = process_video(video_path, fps=1.0, max_frames=8, max_px=1280)
    assert 2 <= len(frames) <= 8
    assert frames[0]["label"].startswith("t=")
    assert frames[0]["data_url"].startswith("data:image/jpeg;base64,")
    assert frames[0]["width"] == 640
    assert frames[0]["height"] == 360
