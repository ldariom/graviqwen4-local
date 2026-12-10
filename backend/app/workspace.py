"""Confined single-workspace management: path validation, tree, Git, and rules."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any


IGNORED_DIRS = {
    ".git",
    "node_modules",
    ".venv",
    "venv",
    "__pycache__",
    "dist",
    "build",
    "target",
    ".next",
    ".qwen4",
    ".pytest_cache",
    ".mypy_cache",
}


class WorkspaceSecurityError(ValueError):
    """Error raised when an operation tries to leave the project root."""


def resolve_safe_path(root: Path, rel_or_subpath: str) -> Path:
    """Validate that a relative path or subpath stays strictly confined to `root`."""
    raw = (rel_or_subpath or ".").strip()
    candidate = Path(raw)
    if candidate.is_absolute():
        # Allow absolute paths only when they already point strictly inside root
        resolved_root = root.resolve()
        resolved_cand = candidate.resolve()
        if not resolved_cand.is_relative_to(resolved_root):
            raise WorkspaceSecurityError(f"Access denied outside the project: {raw}")
        return resolved_cand

    resolved_root = root.resolve()
    # Check both normalized and resolved paths (symlinks / junctions)
    joined = Path(os.path.normpath(str(resolved_root / candidate)))
    if not joined.is_relative_to(resolved_root):
        raise WorkspaceSecurityError(f"Path traversal detectado: {raw}")

    resolved_target = joined.resolve()
    if not resolved_target.is_relative_to(resolved_root):
        raise WorkspaceSecurityError(f"Symlink outside the project detected: {raw}")
    return resolved_target


def get_file_tree(root: Path, max_depth: int = 4, max_entries: int = 400) -> list[dict[str, Any]]:
    """Return a lightweight file and folder tree, filtering noisy directories."""
    resolved_root = root.resolve()
    entries: list[dict[str, Any]] = []

    def walk(current: Path, depth: int) -> None:
        if depth > max_depth or len(entries) >= max_entries:
            return
        try:
            children = sorted(current.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        except OSError:
            return
        for child in children:
            if len(entries) >= max_entries:
                return
            if child.name in IGNORED_DIRS:
                continue
            rel = child.relative_to(resolved_root).as_posix()
            is_dir = child.is_dir()
            entries.append(
                {
                    "path": rel,
                    "name": child.name,
                    "is_dir": is_dir,
                    "depth": depth,
                    "size": None if is_dir else child.stat().st_size,
                }
            )
            if is_dir:
                walk(child, depth + 1)

    walk(resolved_root, 0)
    return entries


def read_project_rules(root: Path, max_chars: int = 6000) -> str:
    """Read the active project AGENTS.md, if present, for the system prefix."""
    agents_file = root / "AGENTS.md"
    if not agents_file.exists() or not agents_file.is_file():
        return ""
    try:
        text = agents_file.read_text(encoding="utf-8", errors="replace").strip()
        if len(text) > max_chars:
            text = text[:max_chars] + "\n...[AGENTS.md truncado]"
        return text
    except OSError:
        return ""


def git_status_summary(root: Path) -> dict[str, Any]:
    """Lightweight Git status summary for the active project."""
    try:
        check = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "--is-inside-work-tree"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if check.returncode != 0 or check.stdout.strip() != "true":
            return {"is_git_repo": False, "branch": None, "dirty_count": 0}

        branch_proc = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "--abbrev-ref", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        status_proc = subprocess.run(
            ["git", "-C", str(root), "status", "--porcelain"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        dirty_lines = [line for line in status_proc.stdout.splitlines() if line.strip()]
        return {
            "is_git_repo": True,
            "branch": branch_proc.stdout.strip() or "HEAD",
            "dirty_count": len(dirty_lines),
        }
    except (OSError, subprocess.SubprocessError):
        return {"is_git_repo": False, "branch": None, "dirty_count": 0}
