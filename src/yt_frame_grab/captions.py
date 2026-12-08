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

    The requested ``language`` drives both the yt-dlp subtitle request
    (``--sub-langs "<lang>.*,<lang>"``: auto-generated variants first, then the
    manually-authored exact-language track) and which track file is picked
    from what came back, so ``--lang es`` actually requests Spanish instead of
    silently falling back to English.

    Returns ``(cues, language)`` where the second value is the track actually
    used, so callers can report it. Raises :class:`LadderExhausted` when every
    client in the ladder is refused, and :class:`CaptionsUnavailable` when the
    video simply has no caption track in that language.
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
        f"{language}.*,{language}",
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
            vtt = _find_vtt(Path(tmp), language)
            if vtt is not None:
                text = vtt.read_text(encoding="utf-8", errors="replace")
                return parse_cues(text), _language_from_name(vtt.name, language)

            last_error = stderr + stdout
            if looks_blocked(last_error) or returncode != 0:
                continue  # refused or blocked: try the next client down the ladder
            # Ran cleanly but wrote no subtitles: the video has none.
            raise CaptionsUnavailable(
                f"no {language!r} caption track was found for {video}. "
                "Try a different --lang, or check the video has captions."
            )

    raise LadderExhausted(short_detail(last_error))


def _find_vtt(directory: Path, language: str) -> Path | None:
    """Pick the best caption file a ladder rung produced, if any.

    Only tracks in the requested language are eligible, so ``--lang es`` can
    never come back with an English track. Within the requested language the
    manually-authored original (``sub.<lang>-orig.vtt``) wins over the
    auto-generated one (``sub.<lang>.vtt``), and regional variants of the
    language (``es-419`` for ``es``) are accepted as a last resort.
    """
    candidates = sorted(directory.glob("*.vtt"))
    if not candidates:
        return None

    def _matches(path: Path) -> bool:
        track = _language_from_name(path.name)
        return track == language or track.startswith(f"{language}-")

    matching = [path for path in candidates if _matches(path)]
    if not matching:
        return None
    for preferred in (f"{language}-orig", language):
        for path in matching:
            if _language_from_name(path.name) == preferred:
                return path
    return matching[0]


def _language_from_name(name: str, default: str = "en") -> str:
    """The language part of a caption filename (``sub.es-orig.vtt`` -> ``es-orig``)."""
    parts = Path(name).name.split(".")
    # sub.en.vtt / sub.en-orig.vtt -> the stem before the extension
    if len(parts) >= 3:
        return parts[-2]
    return default
