"""CLI behaviour, with yt-dlp stubbed out so nothing ever reaches YouTube."""

from __future__ import annotations

import shutil
import subprocess

import pytest
from click.testing import CliRunner

from yt_frame_grab.cli import main

STUBBED_VTT = """\
WEBVTT
Kind: captions
Language: en

00:00:10.000 --> 00:00:14.000 align:start position:0%
support and resistance is the whole game

00:01:30.000 --> 00:01:35.000 align:start position:0%
we put the vwap line right here
"""

_UNAVAILABLE = object()


@pytest.fixture
def runner():
    return CliRunner()


@pytest.fixture
def fake_yt_dlp(tmp_path, monkeypatch):
    """Put a no-op yt-dlp on PATH so binary resolution succeeds without YouTube.

    The real system ``ffmpeg`` is linked into the same directory, because locally
    extracting frames against the stubbed download still needs it.
    """
    bindir = tmp_path / "bin"
    bindir.mkdir()
    stub = bindir / "yt-dlp"
    stub.write_text("#!/bin/sh\nexit 0\n")
    stub.chmod(0o755)

    real_ffmpeg = shutil.which("ffmpeg")
    if real_ffmpeg:
        link = bindir / "ffmpeg"
        link.symlink_to(real_ffmpeg)

    monkeypatch.setenv("PATH", str(bindir))
    return stub


@pytest.fixture
def stub_captions(monkeypatch):
    """Make fetch_captions return the fixture track instead of calling yt-dlp."""
    from yt_frame_grab import parse_cues

    monkeypatch.setattr(
        "yt_frame_grab.cli.fetch_captions",
        lambda video, yt_dlp, language="en": (parse_cues(STUBBED_VTT), "en"),
    )


@pytest.fixture
def stub_download(tmp_path, monkeypatch):
    """Point download_video at a local 150-second clip built with ffmpeg.

    The clip must cover every timestamp the tests extract (up to 120s, from the
    2:00 case), matching the session fixture in conftest.py.
    """
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        pytest.skip("ffmpeg not on PATH")

    video = tmp_path / "clip.mp4"
    subprocess.run(
        [
            ffmpeg,
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=320x180:rate=10:duration=150",
            "-pix_fmt",
            "yuv420p",
            "-y",
            str(video),
        ],
        check=True,
        capture_output=True,
    )
    monkeypatch.setattr("yt_frame_grab.cli.download_video", lambda *a, **k: video)
    return video


def test_list_cues_prints_the_index_without_extracting(
    runner, fake_yt_dlp, stub_captions
):
    result = runner.invoke(main, ["gJLKVsIqiTE", "--list-cues"])
    assert result.exit_code == 0, result.output
    assert "we put the vwap line right here" in result.output
    assert "1:30" in result.output


def test_cue_match_reports_every_match(
    runner, fake_yt_dlp, stub_captions, stub_download, tmp_path
):
    result = runner.invoke(
        main, ["gJLKVsIqiTE", "--cue", "the", "--out", str(tmp_path)]
    )
    assert result.exit_code == 0, result.output
    assert "2 cue(s) matched" in result.output
    assert (tmp_path / "f000m10s.png").exists()
    assert (tmp_path / "f001m30s.png").exists()


def test_at_accepts_repeated_and_comma_separated_values(
    runner, fake_yt_dlp, stub_download, tmp_path
):
    result = runner.invoke(
        main,
        ["dQw4w9WgXcQ", "--at", "30", "--at", "1:30,2:00", "--out", str(tmp_path)],
    )
    assert result.exit_code == 0, result.output
    assert (tmp_path / "f000m30s.png").exists()
    assert (tmp_path / "f001m30s.png").exists()
    assert (tmp_path / "f002m00s.png").exists()
    # Names must collide-proof: three frames, three distinct files.
    assert len(list(tmp_path.glob("*.png"))) == 3


def test_format_jpg_writes_jpg(runner, fake_yt_dlp, stub_download, tmp_path):
    result = runner.invoke(
        main, ["dQw4w9WgXcQ", "--at", "30", "--out", str(tmp_path), "--format", "jpg"]
    )
    assert result.exit_code == 0, result.output
    assert (tmp_path / "f000m30s.jpg").exists()


def test_duplicate_moments_are_reported_not_hidden(
    runner, fake_yt_dlp, stub_download, tmp_path
):
    """90 and 1:30 are the same instant: one frame, with the repeat named."""
    result = runner.invoke(
        main, ["dQw4w9WgXcQ", "--at", "90", "--at", "1:30", "--out", str(tmp_path)]
    )
    assert result.exit_code == 0, result.output
    assert "already requested" in result.output
    assert len(list(tmp_path.glob("*.png"))) == 1


def test_at_rejects_a_nonsense_timestamp(runner, fake_yt_dlp, stub_download):
    result = runner.invoke(main, ["dQw4w9WgXcQ", "--at", "not-a-time"])
    assert result.exit_code != 0
    assert "not a timestamp" in result.output


def test_no_target_at_all_is_an_error(runner, fake_yt_dlp):
    result = runner.invoke(main, ["dQw4w9WgXcQ"])
    assert result.exit_code != 0
    assert "nothing to do" in result.output


def test_missing_yt_dlp_names_the_install_command(runner, tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    result = runner.invoke(main, ["dQw4w9WgXcQ", "--at", "10"])
    assert result.exit_code != 0
    assert "yt-dlp" in result.output
    assert "not found on your PATH" in result.output
    assert "install" in result.output


def test_missing_ffmpeg_names_the_install_command(runner, tmp_path, monkeypatch):
    bindir = tmp_path / "onlyytdlp"
    bindir.mkdir()
    stub = bindir / "yt-dlp"
    stub.write_text("#!/bin/sh\nexit 0\n")
    stub.chmod(0o755)
    monkeypatch.setenv("PATH", str(bindir))
    result = runner.invoke(main, ["dQw4w9WgXcQ", "--at", "10"])
    assert result.exit_code != 0
    assert "ffmpeg" in result.output
    assert "not found on your PATH" in result.output
