"""Frame extraction against the local test clip - offline, ffmpeg only."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from yt_frame_grab.frames import VideoUnavailable, extract_frame, probe_size
from yt_frame_grab.times import frame_filename, parse_timestamp


def _ffmpeg() -> str:
    found = shutil.which("ffmpeg")
    if found is None:
        pytest.skip("ffmpeg not on PATH")
    return found


def _is_png(path: Path) -> bool:
    """PNG magic-number check, so these assertions need no image decoder."""
    return path.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"


def test_extract_frame_writes_png_with_the_right_size(local_video, tmp_path):
    out = tmp_path / frame_filename(parse_timestamp("1:30"), "png")
    frame = extract_frame(local_video, 1.30, out, ffmpeg=_ffmpeg())

    assert out.exists()
    assert _is_png(out)
    assert (frame.width, frame.height) == (320, 180)
    assert frame.seconds == pytest.approx(1.30)


def test_extract_frame_targets_the_requested_moment(local_video, tmp_path):
    """Seek accuracy: a frame grabbed at t must differ from one at t+2s."""
    early = tmp_path / frame_filename(1, "png")
    late = tmp_path / frame_filename(3, "png")
    extract_frame(local_video, 1.0, early, ffmpeg=_ffmpeg())
    extract_frame(local_video, 3.0, late, ffmpeg=_ffmpeg())

    # A moving, colour-varying testsrc never produces identical frames.
    assert early.read_bytes() != late.read_bytes()


def test_extract_frame_does_not_silently_overwrite(local_video, tmp_path):
    """Two different timestamps must not share a filename."""
    first = tmp_path / frame_filename(60, "png")
    second = tmp_path / frame_filename(90, "png")
    extract_frame(local_video, 60, first, ffmpeg=_ffmpeg())
    extract_frame(local_video, 90, second, ffmpeg=_ffmpeg())

    assert first != second
    assert len(list(tmp_path.iterdir())) == 2


def test_extract_frame_supports_jpg_naming(local_video, tmp_path):
    out = tmp_path / frame_filename(3, "jpg")
    extract_frame(local_video, 3.0, out, ffmpeg=_ffmpeg())
    assert out.exists()
    assert out.stat().st_size > 0


def test_extract_frame_past_the_end_fails_loudly(local_video, tmp_path):
    out = tmp_path / frame_filename(9999, "png")
    with pytest.raises(VideoUnavailable):
        extract_frame(local_video, 9999.0, out, ffmpeg=_ffmpeg())
    assert not out.exists()


def test_probe_size_reads_dimensions(local_video, tmp_path):
    out = tmp_path / "probe.png"
    extract_frame(local_video, 1.0, out, ffmpeg=_ffmpeg())
    assert probe_size(frame=out, ffmpeg=_ffmpeg()) == (320, 180)
