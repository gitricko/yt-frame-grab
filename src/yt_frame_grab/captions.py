"""Fetching the caption track through ``yt-dlp``.

This module owns no VTT grammar (that is :mod:`yt_frame_grab.times`); it only
builds a yt-dlp invocation, drives the client fallback ladder, and reads the
resulting ``.vtt`` file from disk.
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Final

from .times import Cue, parse_cues
from .tools import YT_DLP_LADDER
from .youtube import LadderExhausted, looks_blocked, run_ladder_rung, short_detail

__all__: Final = [
    "CaptionsUnavailable",
    "LadderExhausted",
    "fetch_captions",
]


class CaptionsUnavailable(RuntimeError):
    """The caption track could not be retrieved for this video."""


def fetch_captions(
    video: str,
    yt_dlp: str,
    language: str = "en",
) -> tuple[list[Cue], str]:
    """Download the caption track for ``video`` and return its parsed cues.

    Returns ``(cues, language)`` where ``language`` is the track actually used
    (``en`` or ``en-orig``), so callers can report it. Raises
    :class:`LadderExhausted` when every client in the ladder is refused, and
    :class:`CaptionsUnavailable` when the video simply has no caption track.
    """
    base = [
        yt_dlp,
        "--no-playlist",
        "--quiet",
        "--no-progress",
        "--skip-download",
        "--write-subs",
        "--write-auto-subs",
        "--sub-langs",
        "en.*,en",
        "--sub-format",
        "vtt",
    ]

    with tempfile.TemporaryDirectory(prefix="yt-frame-grab-") as tmp:
        out_template = str(Path(tmp) / "sub.%(ext)s")
        last_error = ""
        for client in YT_DLP_LADDER:
            returncode, stdout, stderr = run_ladder_rung(
                [*base, "-o", out_template], client, video
            )
            vtt = _find_vtt(Path(tmp))
            if vtt is not None:
                text = vtt.read_text(encoding="utf-8", errors="replace")
                return parse_cues(text), _language_from_name(vtt.name)

            last_error = stderr + stdout
            if looks_blocked(last_error) or returncode != 0:
                continue  # refused or blocked: try the next client down the ladder
            # Ran cleanly but wrote no subtitles: the video has none.
            raise CaptionsUnavailable(
                f"no {language!r} caption track was found for {video}. "
                "Try --list-cues with a different --lang, or check the "
                "video has captions."
            )

    raise LadderExhausted(short_detail(last_error))


def _find_vtt(directory: Path) -> Path | None:
    """Pick the best caption file a ladder rung produced, if any."""
    candidates = sorted(directory.glob("*.vtt"))
    if not candidates:
        return None
    # Prefer the human-authored track over the auto-generated one.
    for preferred in ("en", "en-US"):
        for path in candidates:
            if path.name.endswith(f".{preferred}.vtt"):
                return path
    return candidates[0]


def _language_from_name(name: str) -> str:
    parts = name.split(".")
    # sub.en.vtt / sub.en-orig.vtt -> the stem before the extension
    if len(parts) >= 3:
        return parts[-2]
    return "en"
