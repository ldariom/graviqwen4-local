"""Active llama-server profile resolution (reference versus machine-local profile)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app import config


def test_local_profile_takes_precedence_over_reference(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    reference = tmp_path / "llama_profile.json"
    local = tmp_path / "llama_profile.local.json"
    reference.write_text(json.dumps({"ctx_size": 32768, "n_cpu_moe": 28}), encoding="utf-8")
    monkeypatch.setattr(config, "PROFILE_PATH", reference)
    monkeypatch.setattr(config, "LOCAL_PROFILE_PATH", local)
    monkeypatch.delenv("QWEN4_CTX_SIZE", raising=False)

    assert config.resolve_profile_path() == reference
    assert config.Settings.load().ctx_size == 32768

    local.write_text(json.dumps({"ctx_size": 65536, "n_cpu_moe": 0}), encoding="utf-8")
    assert config.resolve_profile_path() == local
    settings = config.Settings.load()
    assert settings.ctx_size == 65536
    assert settings.profile["n_cpu_moe"] == 0
