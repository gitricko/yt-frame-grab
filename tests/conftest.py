"""Shared offline fixtures: a tiny local video generated with ffmpeg.

Tests never touch YouTube. The only external tool involved is a local ``ffmpeg``
that synthesises a 4-second test clip; tests that need it are skipped when
ffmpeg is not installed.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

VIDEO_SECONDS = 4


def _require_ffmpeg() -> str:
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        pytest.skip("ffmpeg not on PATH; cannot build the local test clip")
    return ffmpeg


@pytest.fixture(scope="session")
def local_video(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A 4-second 320x180 MP4 with a visible frame number burned into each frame."""
    ffmpeg = _require_ffmpeg()
    path = tmp_path_factory.mktemp("video") / "clip.mp4"
    # drawtext stamps the frame count, so an extracted frame proves the seek time.
    args = [
        ffmpeg,
        "-v",
        "error",
        "-f",
        "lavfi",
        "-i",
        f"testsrc=size=320x180:rate=10:duration={VIDEO_SECONDS}",
        "-vf",
        "drawtext=text='%{eif\\:t\\:d}':fontsize=40:fontcolor=white:x=20:y=20",
        "-pix_fmt",
        "yuv420p",
        "-y",
        str(path),
    ]
    result = subprocess.run(args, capture_output=True, text=True, check=False)
    if result.returncode != 0 or not path.exists():
        pytest.skip(f"could not build the test clip: {result.stderr[:200]}")
    return path
