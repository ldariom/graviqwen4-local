"""Central backend configuration and local binary resolution."""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[2]
PROFILE_PATH = REPO_ROOT / "config" / "llama_profile.json"
LOCAL_PROFILE_PATH = REPO_ROOT / "config" / "llama_profile.local.json"


def resolve_profile_path() -> Path:
    """Active profile: machine-local (untracked) if present, otherwise the reference profile."""
    return LOCAL_PROFILE_PATH if LOCAL_PROFILE_PATH.exists() else PROFILE_PATH


def load_llama_profile(profile_path: Path | None = None) -> dict[str, Any]:
    """Read the calibrated llama-server profile if present on disk."""
    profile_path = profile_path or resolve_profile_path()
    if not profile_path.exists():
        return {}
    try:
        return json.loads(profile_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def resolve_rg_binary() -> str | None:
    """Locate ripgrep (rg.exe) in PATH or the user WinGet packages."""
    found = shutil.which("rg")
    if found:
        return found

    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        links_rg = Path(local_app_data) / "Microsoft" / "WinGet" / "Links" / "rg.exe"
        if links_rg.exists():
            return str(links_rg)
        pkg_root = Path(local_app_data) / "Microsoft" / "WinGet" / "Packages"
        if pkg_root.exists():
            for match in pkg_root.glob("BurntSushi.ripgrep*"):
                for exe in match.rglob("rg.exe"):
                    return str(exe)
    return None


def resolve_ffmpeg_binary() -> str | None:
    """Localiza ffmpeg.exe en PATH o en WinGet Links."""
    found = shutil.which("ffmpeg")
    if found:
        return found
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        links_ff = Path(local_app_data) / "Microsoft" / "WinGet" / "Links" / "ffmpeg.exe"
        if links_ff.exists():
            return str(links_ff)
    return None


@dataclass(frozen=True)
class Settings:
    """Backend operational parameters."""

    repo_root: Path
    llama_base_url: str
    db_path: Path
    uploads_dir: Path
    ctx_size: int
    compaction_threshold: float
    max_iterations: int
    default_image_max_px: int
    default_video_max_frames: int
    command_timeout_s: int
    profile: dict[str, Any]
    max_output_tokens: int = 8192

    @classmethod
    def load(cls) -> Settings:
        profile = load_llama_profile()
        host = profile.get("host", "127.0.0.1")
        port = profile.get("port", 8080)
        default_url = f"http://{host}:{port}"

        db_env = os.environ.get("QWEN4_DB_PATH")
        uploads_env = os.environ.get("QWEN4_UPLOADS_DIR")
        return cls(
            repo_root=REPO_ROOT,
            llama_base_url=os.environ.get("QWEN4_LLAMA_URL", default_url).rstrip("/"),
            db_path=Path(db_env) if db_env else (REPO_ROOT / "data" / "qwen4_agent.sqlite"),
            uploads_dir=Path(uploads_env) if uploads_env else (REPO_ROOT / "data" / "uploads"),
            ctx_size=int(os.environ.get("QWEN4_CTX_SIZE", profile.get("ctx_size", 32768))),
            compaction_threshold=float(os.environ.get("QWEN4_COMPACTION_THRESHOLD", "0.75")),
            max_iterations=int(os.environ.get("QWEN4_MAX_ITERATIONS", "30")),
            default_image_max_px=int(os.environ.get("QWEN4_IMAGE_MAX_PX", "1280")),
            default_video_max_frames=int(os.environ.get("QWEN4_VIDEO_MAX_FRAMES", "12")),
            command_timeout_s=int(os.environ.get("QWEN4_COMMAND_TIMEOUT_S", "60")),
            profile=profile,
            max_output_tokens=int(os.environ.get("QWEN4_MAX_OUTPUT_TOKENS", "8192")),
        )
