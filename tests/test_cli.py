"""CLI behaviour, with yt-dlp stubbed out so nothing ever reaches YouTube."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner

from yt_frame_grab import parse_cues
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


def test_cli_refuses_to_overwrite_existing_frames(
    runner, fake_yt_dlp, stub_download, tmp_path
):
    """A second run into the same --out dir must not silently replace earlier frames."""
    first = runner.invoke(main, ["vid", "--at", "30", "--out", str(tmp_path)])
    assert first.exit_code == 0, first.output
    target = tmp_path / "f000m30s.png"
    assert target.exists()
    kept = target.read_bytes()

    second = runner.invoke(main, ["vid", "--at", "30", "--out", str(tmp_path)])
    assert second.exit_code != 0
    assert "already exists" in second.output
    assert target.read_bytes() == kept  # the first frame survived untouched


def test_captions_are_requested_in_the_chosen_language(
    runner, fake_yt_dlp, monkeypatch, tmp_path
):
    """--lang must drive the subtitle request, not be silently overridden to en.

    We stub the ladder runner, capture the argument vector it is given, and
    prove that a Spanish --lang produces a Spanish subtitle request and a
    Spanish track pick - never the hard-coded "en.*,en".
    """
    import yt_frame_grab.captions as captions_mod
    import yt_frame_grab.cli as cli_mod

    captured: list[list[str]] = []

    def fake_run_ladder_rung(base, client, video):
        args = [*base, client, video]
        captured.append(args)
        # Mimic yt-dlp writing the requested-language track into -o's dir.
        out_dir = Path(base[base.index("-o") + 1]).parent
        lang = args[args.index("--sub-langs") + 1]
        stem = lang.replace(".", ".").split(",")[0].split(".")[0]
        (out_dir / f"sub.{stem}.vtt").write_text(
            "WEBVTT\n\n00:00:01.000 --> 00:00:04.000\nPues aquí está\n"
        )
        return 0, "", ""

    monkeypatch.setattr(captions_mod, "run_ladder_rung", fake_run_ladder_rung)
    monkeypatch.setattr(cli_mod, "download_video", lambda *a, **k: None)

    result = runner.invoke(main, ["vid", "--list-cues", "--lang", "es"])
    assert result.exit_code == 0, result.output
    assert "Pues aquí está" in result.output

    # Every ladder rung that ran must have requested the Spanish track and
    # never leaked the hard-coded English request.
    assert captured, "the caption ladder was never run"
    for args in captured:
        assert "en.*,en" not in args, "English subtitle request leaked through"
        assert "es.*,es" in args, "the --lang es request was not honoured"


def test_english_track_is_not_used_for_another_language(
    runner, fake_yt_dlp, monkeypatch
):
    """--lang es must not silently fall back to an English track."""
    import yt_frame_grab.captions as captions_mod

    def fake_run_ladder_rung(base, client, video):
        out_dir = Path(base[base.index("-o") + 1]).parent
        (out_dir / "sub.en.vtt").write_text(
            "WEBVTT\n\n00:00:01.000 --> 00:00:04.000\nEnglish text\n"
        )
        return 0, "", ""

    monkeypatch.setattr(captions_mod, "run_ladder_rung", fake_run_ladder_rung)
    result = runner.invoke(main, ["vid", "--list-cues", "--lang", "es"])
    assert result.exit_code != 0
    assert "no 'es' caption track" in result.output
    assert "English text" not in result.output


def test_regional_variant_of_the_requested_language_is_used(
    runner, fake_yt_dlp, monkeypatch
):
    """A regional track (``es-419``) still satisfies ``--lang es``."""
    import yt_frame_grab.captions as captions_mod

    def fake_run_ladder_rung(base, client, video):
        out_dir = Path(base[base.index("-o") + 1]).parent
        (out_dir / "sub.es-419.vtt").write_text(
            "WEBVTT\n\n00:00:01.000 --> 00:00:04.000\nPues aquí está\n"
        )
        return 0, "", ""

    monkeypatch.setattr(captions_mod, "run_ladder_rung", fake_run_ladder_rung)
    result = runner.invoke(main, ["vid", "--list-cues", "--lang", "es"])
    assert result.exit_code == 0, result.output
    assert "Pues aquí está" in result.output


def test_default_language_still_requests_english(runner, fake_yt_dlp, monkeypatch):
    """Without --lang, the request stays English exactly as before."""
    import yt_frame_grab.captions as captions_mod

    captured: list[list[str]] = []

    def fake_run_ladder_rung(base, client, video):
        args = [*base, client, video]
        captured.append(args)
        out_dir = Path(base[base.index("-o") + 1]).parent
        (out_dir / "sub.en.vtt").write_text(
            "WEBVTT\n\n00:00:01.000 --> 00:00:04.000\nHello\n"
        )
        return 0, "", ""

    monkeypatch.setattr(captions_mod, "run_ladder_rung", fake_run_ladder_rung)
    result = runner.invoke(main, ["vid", "--list-cues"])
    assert result.exit_code == 0, result.output
    assert captured and "en.*,en" in captured[0]


def test_conflicting_at_and_list_cues_are_rejected(runner, fake_yt_dlp, monkeypatch):
    """--at together with --list-cues must fail before anything is downloaded."""
    import yt_frame_grab.cli as cli_mod

    downloaded: list[str] = []

    def fake_download(video, yt_dlp, dest):
        downloaded.append(video)

    monkeypatch.setattr(cli_mod, "download_video", fake_download)
    result = runner.invoke(main, ["vid", "--at", "90", "--list-cues"])
    assert result.exit_code != 0
    assert "conflicting flags" in result.output
    assert downloaded == [], "nothing may be downloaded for a rejected combination"


def test_conflicting_at_and_cue_are_rejected(runner, fake_yt_dlp, monkeypatch):
    """--at together with --cue must fail before anything is downloaded."""
    import yt_frame_grab.cli as cli_mod

    downloaded: list[str] = []
    fetched: list[str] = []

    def fake_download(video, yt_dlp, dest):
        downloaded.append(video)

    def fake_fetch(video, yt_dlp, language="en"):
        fetched.append(video)
        return [], language

    monkeypatch.setattr(cli_mod, "download_video", fake_download)
    monkeypatch.setattr(cli_mod, "fetch_captions", fake_fetch)
    result = runner.invoke(main, ["vid", "--at", "90", "--cue", "the"])
    assert result.exit_code != 0
    assert "conflicting flags" in result.output
    assert downloaded == []
    assert fetched == [], "the cue search must not run when --at is present"


def test_conflicting_cue_and_list_cues_are_rejected(runner, fake_yt_dlp, monkeypatch):
    """--cue with --list-cues must fail instead of silently ignoring the search."""
    import yt_frame_grab.cli as cli_mod

    fetched: list[str] = []

    def fake_fetch(video, yt_dlp, language="en"):
        fetched.append(video)
        return parse_cues(STUBBED_VTT), language

    monkeypatch.setattr(cli_mod, "fetch_captions", fake_fetch)
    result = runner.invoke(main, ["vid", "--cue", "mean reversion", "--list-cues"])
    assert result.exit_code != 0
    assert "conflicting flags" in result.output
    assert fetched == [], ("the caption track must not be fetched "
        "for a rejected combination")


def test_millisecond_precision_dedups_rounded_targets(
    runner, fake_yt_dlp, stub_download, tmp_path, monkeypatch
):
    """Targets that round to the same millisecond must be reported as repeats."""
    result = runner.invoke(
        main, ["vid", "--at", "1.0001,1.0002", "--out", str(tmp_path)]
    )
    assert result.exit_code == 0, result.output
    assert "already requested" in result.output
    # Two targets round to the same millisecond, so only one frame exists.
    assert len(list(tmp_path.glob("f000m01s*.png"))) == 1


def test_list_cues_passes_the_language_through(runner, fake_yt_dlp, monkeypatch):
    """The --lang value must reach fetch_captions."""
    import yt_frame_grab.cli as cli_mod

    seen: list[str] = []

    def fake_fetch(video, yt_dlp, language="en"):
        seen.append(language)
        return parse_cues(STUBBED_VTT), language

    monkeypatch.setattr(cli_mod, "fetch_captions", fake_fetch)
    result = runner.invoke(main, ["vid", "--list-cues", "--lang", "fr"])
    assert result.exit_code == 0, result.output
    assert seen == ["fr"]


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
