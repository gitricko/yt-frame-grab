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


def test_extract_frame_refuses_an_existing_destination(local_video, tmp_path):
    """Two grabs of the same moment into the same dir must not clobber each other."""
    out = tmp_path / frame_filename(5, "png")
    extract_frame(local_video, 5.0, out, ffmpeg=_ffmpeg())
    first = out.read_bytes()

    with pytest.raises(VideoUnavailable):
        extract_frame(local_video, 5.0, out, ffmpeg=_ffmpeg(), refuse_existing=True)

    # The published frame is exactly the one written by the first grab.
    assert out.read_bytes() == first


def test_extract_frame_default_still_republishes(local_video, tmp_path):
    """Without the refusal flag, re-grabbing the same moment rewrites the file."""
    out = tmp_path / frame_filename(5, "png")
    extract_frame(local_video, 5.0, out, ffmpeg=_ffmpeg())
    first = out.read_bytes()
    extract_frame(local_video, 5.0, out, ffmpeg=_ffmpeg())
    assert out.read_bytes() == first


def test_publishing_refuses_to_replace_an_existing_frame(tmp_path):
    """The publish step itself must never clobber an existing destination."""
    from yt_frame_grab.frames import _publish_without_overwrite

    out = tmp_path / "f000m05s.png"
    out.write_bytes(b"the earlier frame")
    partial = tmp_path / ".f000m05s.png.partial"
    partial.write_bytes(b"the new frame")

    with pytest.raises(VideoUnavailable):
        _publish_without_overwrite(partial, out)

    assert out.read_bytes() == b"the earlier frame"
    assert partial.exists(), "the partial must survive so the caller can clean it up"


def test_publishing_moves_the_frame_into_place(tmp_path):
    """A free destination receives the frame and the partial is left behind."""
    from yt_frame_grab.frames import _publish_without_overwrite

    out = tmp_path / "f000m05s.png"
    partial = tmp_path / ".f000m05s.png.partial"
    partial.write_bytes(b"the new frame")

    _publish_without_overwrite(partial, out)

    assert out.read_bytes() == b"the new frame"


def test_partial_files_are_unique_per_extraction(tmp_path):
    """Concurrent grabs must not share one in-flight file."""
    from yt_frame_grab.frames import _fresh_partial

    out = tmp_path / "f000m05s.png"
    seen: set[str] = set()
    for _ in range(50):
        name = _fresh_partial(out).name
        assert name not in seen  # no two extractions ever collide
        seen.add(name)
        assert name.startswith(".")  # hidden from naive ls of the out dir
        assert _fresh_partial(out).parent == out.parent
