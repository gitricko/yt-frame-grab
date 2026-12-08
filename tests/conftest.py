"""Shared offline fixtures: a tiny local video generated with ffmpeg.

Tests never touch YouTube. The only external tool involved is a local ``ffmpeg``
that synthesises a test clip; tests that need it are skipped when ffmpeg is not
installed. The clip is deliberately long enough to cover every timestamp the
extraction tests reach (up to 120s), yet still finite so that a seek far past
the end (9999s) keeps failing loudly - see test_frames.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

# Must cover the largest valid extraction the tests use (120s, from
# test_cli's 2:00). testsrc is cheap to encode, so a 150-second clip is
# negligible while keeping 9999s far past the end.
VIDEO_SECONDS = 150


def _require_ffmpeg() -> str:
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        pytest.skip("ffmpeg not on PATH; cannot build the local test clip")
    return ffmpeg


@pytest.fixture(scope="session")
def local_video(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A 320x180 MP4 test clip, 150s long, that animates frame-to-frame.

    Built from ffmpeg's ``testsrc`` lavfi source, which is self-animating (the
    on-screen counter and patterns change every frame) so two different seeks
    never yield identical bytes. No external filters are needed, so this works
    on any ffmpeg build that can encode H.264 - including CI images that lack
    the optional ``drawtext`` filter.
    """
    ffmpeg = _require_ffmpeg()
    path = tmp_path_factory.mktemp("video") / "clip.mp4"
    args = [
        ffmpeg,
        "-v",
        "error",
        "-f",
        "lavfi",
        "-i",
        f"testsrc=size=320x180:rate=10:duration={VIDEO_SECONDS}",
        "-pix_fmt",
        "yuv420p",
        "-y",
        str(path),
    ]
    result = subprocess.run(args, capture_output=True, text=True, check=False)
    if result.returncode != 0 or not path.exists():
        pytest.skip(f"could not build the test clip: {result.stderr[:200]}")
    return path
