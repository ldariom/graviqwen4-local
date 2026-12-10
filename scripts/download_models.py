"""Parallel resumable HTTP Range downloader for Qwen4-35B-A3B-GGUF on Windows."""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import httpx

MODELS_DIR = Path(r"C:\models\qwen4")
HF_BASE_URL = "https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF/resolve/main"
CHUNK_SIZE = 32 * 1024 * 1024  # 32 MiB
MAX_WORKERS = 4
MAX_RETRIES = 12

MMPROJ_NAME = "mmproj-F16.gguf"
MMPROJ_BYTES = 899_283_200

DEFAULT_VARIANT = "UD-IQ3_XXS"
# Exact byte counts of each quantization shard (shard 1 = core, shard 2 = PLE table).
VARIANT_SHARD_BYTES: dict[str, tuple[int, int]] = {
    "UD-IQ3_XXS": (17_214_963_808, 11_520_258_240),
    "UD-IQ4_XS": (20_516_282_464, 11_520_258_240),
}


def files_for_variant(variant: str) -> list[tuple[str, str, int]]:
    """Return (relative local path, HF URL, exact byte count) for the mmproj and variant shards."""
    files = [(MMPROJ_NAME, f"{HF_BASE_URL}/{MMPROJ_NAME}", MMPROJ_BYTES)]
    for idx, expected_bytes in enumerate(VARIANT_SHARD_BYTES[variant], start=1):
        name = f"Qwen4-35B-A3B-{variant}-{idx:05d}-of-00002.gguf"
        files.append((f"{variant}\\{name}", f"{HF_BASE_URL}/{variant}/{name}", expected_bytes))
    return files


class SignedUrlResolver:
    """Keep the signed HF CDN URL and refresh it thread-safely."""

    def __init__(self, hf_url: str) -> None:
        self.hf_url = hf_url
        self._lock = threading.Lock()
        self._resolved_url: str | None = None
        self._resolved_at = 0.0

    def get(self, force_refresh: bool = False) -> str:
        with self._lock:
            now = time.monotonic()
            if not force_refresh and self._resolved_url and (now - self._resolved_at) < 1800:
                return self._resolved_url
            with httpx.Client(http2=False, follow_redirects=False, timeout=20.0) as client:
                resp = client.head(self.hf_url)
                if resp.status_code in (301, 302, 303, 307, 308) and "location" in resp.headers:
                    self._resolved_url = resp.headers["location"]
                else:
                    self._resolved_url = str(resp.url)
                self._resolved_at = now
                return self._resolved_url


def download_file(rel_path: str, hf_url: str, expected_bytes: int) -> None:
    dest = MODELS_DIR / rel_path
    dest.parent.mkdir(parents=True, exist_ok=True)

    if dest.exists() and dest.stat().st_size == expected_bytes:
        print(f"SKIP (exact size verified, {expected_bytes / (1024**3):.2f} GB): {dest}", flush=True)
        return

    part_path = Path(f"{dest}.part")
    chunks_path = Path(f"{dest}.chunks.json")
    total_chunks = (expected_bytes + CHUNK_SIZE - 1) // CHUNK_SIZE

    completed: set[int] = set()
    if chunks_path.exists() and part_path.exists():
        try:
            state = json.loads(chunks_path.read_text(encoding="utf-8"))
            if state.get("expected_bytes") == expected_bytes and state.get("chunk_size") == CHUNK_SIZE:
                completed = set(int(i) for i in state.get("completed", []))
        except (OSError, ValueError):
            completed = set()
    elif part_path.exists() and not chunks_path.exists():
        # Reuse complete 32 MiB blocks previously downloaded by curl
        existing_size = part_path.stat().st_size
        full_chunks = min(total_chunks - 1, existing_size // CHUNK_SIZE)
        if full_chunks > 0:
            completed = set(range(full_chunks))
            print(f"SEED: Reusing {full_chunks} complete chunks ({full_chunks * 32} MiB) from {part_path.name}", flush=True)

    # Preallocate destination .part file
    mode = "r+b" if part_path.exists() else "wb"
    with part_path.open(mode) as f:
        f.truncate(expected_bytes)

    pending = [i for i in range(total_chunks) if i not in completed]
    if not pending:
        if chunks_path.exists():
            chunks_path.unlink()
        if dest.exists():
            dest.unlink()
        part_path.rename(dest)
        print(f"DONE: {dest}", flush=True)
        return

    print(
        f"DOWNLOADING: {rel_path} ({expected_bytes / (1024**3):.2f} GB, "
        f"{len(pending)}/{total_chunks} chunks pending, {MAX_WORKERS} threads)...",
        flush=True,
    )

    resolver = SignedUrlResolver(hf_url)
    file_lock = threading.Lock()
    state_lock = threading.Lock()
    bytes_downloaded_now = 0
    t_start = time.monotonic()

    def save_state() -> None:
        chunks_path.write_text(
            json.dumps(
                {
                    "expected_bytes": expected_bytes,
                    "chunk_size": CHUNK_SIZE,
                    "completed": sorted(completed),
                }
            ),
            encoding="utf-8",
        )

    save_state()

    def fetch_chunk(idx: int) -> int:
        start = idx * CHUNK_SIZE
        end = min(expected_bytes - 1, start + CHUNK_SIZE - 1)
        expected_len = end - start + 1
        force_refresh = False

        for attempt in range(1, MAX_RETRIES + 1):
            url = resolver.get(force_refresh=force_refresh)
            force_refresh = False
            try:
                with httpx.Client(
                    http2=False,
                    follow_redirects=True,
                    timeout=httpx.Timeout(20.0, read=35.0),
                ) as client:
                    with client.stream(
                        "GET",
                        url,
                        headers={"Range": f"bytes={start}-{end}"},
                    ) as resp:
                        if resp.status_code in (403, 410):
                            force_refresh = True
                            raise RuntimeError(f"HTTP {resp.status_code} (expired URL)")
                        if resp.status_code == 429:
                            force_refresh = True
                            raise RuntimeError("HTTP 429 Too Many Requests")
                        if resp.status_code not in (200, 206):
                            raise RuntimeError(f"Unexpected HTTP status {resp.status_code}")

                        buf = bytearray()
                        for piece in resp.iter_bytes(chunk_size=1024 * 1024):
                            buf.extend(piece)

                        if resp.status_code == 200 and len(buf) != expected_len:
                            raise RuntimeError(f"Server ignored Range (len={len(buf)})")
                        if len(buf) != expected_len:
                            raise RuntimeError(f"Chunk {idx} incomplete: {len(buf)} != {expected_len}")

                with file_lock:
                    with part_path.open("r+b") as f:
                        f.seek(start)
                        f.write(buf)

                return idx
            except Exception as exc:
                if attempt == MAX_RETRIES:
                    raise RuntimeError(f"Chunk {idx} failed permanently after {MAX_RETRIES} attempts: {exc}") from exc
                wait_s = min(20.0, 1.2 * (1.5 ** min(attempt, 6)))
                if "429" in str(exc):
                    wait_s = min(30.0, 3.0 * attempt)
                time.sleep(wait_s)
        raise RuntimeError(f"Chunk {idx} failed")

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        futures = {pool.submit(fetch_chunk, idx): idx for idx in pending}
        done_now = 0
        for fut in as_completed(futures):
            idx = fut.result()
            start = idx * CHUNK_SIZE
            end = min(expected_bytes - 1, start + CHUNK_SIZE - 1)
            chunk_len = end - start + 1
            with state_lock:
                completed.add(idx)
                done_now += 1
                bytes_downloaded_now += chunk_len
                if done_now % 5 == 0 or len(completed) == total_chunks:
                    save_state()
                    elapsed = max(0.1, time.monotonic() - t_start)
                    speed_mbs = (bytes_downloaded_now / (1024**2)) / elapsed
                    pct = (len(completed) / total_chunks) * 100.0
                    print(
                        f"  [{rel_path}] {len(completed)}/{total_chunks} chunks ({pct:.1f} %) - {speed_mbs:.1f} MB/s",
                        flush=True,
                    )

    actual_size = part_path.stat().st_size
    if actual_size != expected_bytes or len(completed) != total_chunks:
        raise RuntimeError(f"Verification failed for {part_path}: size={actual_size}, chunks={len(completed)}/{total_chunks}")

    if chunks_path.exists():
        chunks_path.unlink()
    if dest.exists():
        dest.unlink()
    part_path.rename(dest)
    total_s = time.monotonic() - t_start
    print(f"DONE: {dest} ({actual_size} bytes in {total_s:.1f} s)", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--variant",
        choices=sorted(VARIANT_SHARD_BYTES),
        default=DEFAULT_VARIANT,
        help=f"GGUF quantization to download with mmproj (default {DEFAULT_VARIANT}).",
    )
    args = parser.parse_args()

    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    for rel_path, hf_url, expected_bytes in files_for_variant(args.variant):
        download_file(rel_path, hf_url, expected_bytes)
    print("=== All GGUF files downloaded and verified ===", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
