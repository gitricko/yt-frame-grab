"""Binary resolution and the client fallback ladder - all offline."""

from __future__ import annotations

import pytest

from yt_frame_grab.tools import (
    YT_DLP_LADDER,
    MissingBinary,
    resolve_binary,
    yt_dlp_base_args,
)


def test_base_args_pin_the_mobile_tv_clients():
    args = yt_dlp_base_args()
    assert args[:1] == ["--js-runtimes"]
    assert "node" in args
    joined = " ".join(args)
    assert "player_client=android,ios,tv" in joined


@pytest.mark.parametrize(
    "platform", ["darwin", "linux", "win32", "freebsd", "aix", "emscripten", "cygwin"]
)
def test_missing_binary_message_names_an_install_command(platform):
    for binary in ("ffmpeg", "yt-dlp"):
        message = str(MissingBinary(binary, platform))
        assert binary in message
        assert "not found on your PATH" in message
        # Every known platform must give a real command, not a shrug.
        if platform in ("darwin", "linux", "win32"):
            assert "install" in message
        else:
            assert "Install it for your platform" in message


def test_missing_binary_message_is_single_line():
    message = str(MissingBinary("ffmpeg", "linux"))
    assert len(message.splitlines()) == 1


def test_resolve_binary_finds_a_real_tool():
    import shutil

    for name in ("sh", "ls"):
        assert resolve_binary(name) == shutil.which(name)


def test_resolve_binary_raises_for_a_missing_one():
    with pytest.raises(MissingBinary):
        resolve_binary("definitely-not-a-real-binary-xyz")


def test_ladder_order_is_exactly_as_specified():
    # First rung is the mobile/TV trio; the last is yt-dlp's own default.
    assert YT_DLP_LADDER[0] == "android,ios,tv"
    assert YT_DLP_LADDER[1] == "tv_simply,web_safari"
    assert YT_DLP_LADDER[-1] == ""


def test_ladder_is_exhausted_only_after_all_rungs(monkeypatch, tmp_path):
    """A client refused for every rung must walk the whole ladder before failing."""
    import yt_frame_grab.frames as frames_mod
    import yt_frame_grab.youtube as youtube_mod

    clients: list[str] = []

    def fake_rung(base, client, video):
        clients.append(client)
        return 1, "", "ERROR: unable to download video data: HTTP Error 429"

    monkeypatch.setattr(frames_mod, "run_ladder_rung", fake_rung)

    with pytest.raises(youtube_mod.LadderExhausted):
        frames_mod.download_video("somevideo", "yt-dlp", tmp_path)

    # Every rung ran, in order, and nothing was skipped.
    assert clients == list(YT_DLP_LADDER)


def test_ladder_stops_at_first_success(monkeypatch, tmp_path):
    """Once a rung delivers the video, later rungs must not run."""
    import yt_frame_grab.frames as frames_mod

    video = tmp_path / "video.mp4"
    video.write_bytes(b"not really a video")
    clients: list[str] = []

    def fake_rung(base, client, url):
        clients.append(client)
        return 0, "", ""

    monkeypatch.setattr(frames_mod, "run_ladder_rung", fake_rung)
    assert frames_mod.download_video("somevideo", "yt-dlp", tmp_path) == video
    assert clients == [YT_DLP_LADDER[0]]


def test_ladder_rung_pins_exactly_one_client():
    """A rung with a client pins it; the default rung pins nothing at all."""
    import yt_frame_grab.youtube as youtube_mod

    recorded: list[list[str]] = []

    def fake_run_quiet(args):
        recorded.append(args)

        class Result:
            returncode = 1
            stdout = ""
            stderr = ""

        return Result()

    original = youtube_mod.run_quiet
    youtube_mod.run_quiet = fake_run_quiet  # type: ignore[assignment]
    try:
        youtube_mod.run_ladder_rung(["yt-dlp"], "android,ios,tv", "vid")
        youtube_mod.run_ladder_rung(["yt-dlp"], "", "vid")
    finally:
        youtube_mod.run_quiet = original  # type: ignore[assignment]

    pinned, default = recorded
    assert pinned.count("youtube:player_client=android,ios,tv") == 1
    assert "--extractor-args" in pinned
    # The last rung means "yt-dlp's own default", so nothing may be pinned.
    assert "--extractor-args" not in default
    assert "player_client" not in " ".join(default)


def test_short_detail_prefers_error_over_warning():
    """An incidental warning must not be reported as the cause."""
    from yt_frame_grab.youtube import short_detail

    blob = (
        "WARNING: Your yt-dlp version is older than 90 days!\n"
        "ERROR: unable to download video data: HTTP Error 429\n"
    )
    assert short_detail(blob).startswith("ERROR: unable to download")
    assert short_detail("WARNING: only a warning here\n").startswith("WARNING:")
    assert short_detail("") == ""
