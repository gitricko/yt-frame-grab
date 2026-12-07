"""Downloading the video through ``yt-dlp`` and extracting frames with ``ffmpeg``.

No download or extraction logic is implemented here: this module only builds
the argument vectors for the two external tools and interprets their results.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Final

from .tools import YT_DLP_LADDER, run_quiet
from .youtube import LadderExhausted, looks_blocked, run_ladder_rung, short_detail

__all__: Final = [
    "RESOLUTION_CEILING",
    "Frame",
    "LadderExhausted",
    "VideoUnavailable",
    "download_video",
    "extract_frame",
    "probe_size",
]

# The mobile/TV clients that still serve formats on YouTube cap the video at
# 360p (640x360). Anything at or below this height gets the ceiling note, so
# nobody mistakes it for a bug. Beating it needs a PO token or signed-in
# cookies, which is explicitly out of scope for v1.
RESOLUTION_CEILING: Final[int] = 360


class VideoUnavailable(RuntimeError):
    """yt-dlp ran but could not deliver a video stream for this URL."""


@dataclass(frozen=True)
class Frame:
    """One extracted image file together with the resolution it was taken at."""

    path: Path
    seconds: float
    width: int
    height: int


def download_video(video: str, yt_dlp: str, dest_dir: Path) -> Path:
    """Download ``video`` to ``dest_dir`` and return the local file path.

    Walks the client ladder, preferring the mobile/TV clients that are not
    blocked by bot checks. Raises :class:`LadderExhausted` only after the last
    rung fails.
    """
    dest_dir.mkdir(parents=True, exist_ok=True)
    out_template = str(dest_dir / "video.%(ext)s")
    last_error = ""

    base = [
        yt_dlp,
        "--no-playlist",
        "--quiet",
        "--no-progress",
        "-o",
        out_template,
        # Format 18 is the 360p MP4 that every accessible client still serves.
        # Falling back to "best" keeps the tool working where 18 is refused, but
        # that same fallback is what caps us at 360p in practice.
        "-f",
        "18/best[height<=360]/best",
    ]

    for client in YT_DLP_LADDER:
        returncode, stdout, stderr = run_ladder_rung(base, client, video)
        local = _find_video(dest_dir, "video.")
        if local is not None:
            return local

        last_error = stderr + stdout
        if looks_blocked(last_error) or returncode != 0:
            continue

    raise LadderExhausted(short_detail(last_error))


def _find_video(directory: Path, stem: str) -> Path | None:
    for suffix in (".mp4", ".mkv", ".webm", ".mov"):
        candidate = directory / f"{stem.rstrip('.')}{suffix}"
        if candidate.exists():
            return candidate
    return None


def extract_frame(
    video: Path,
    seconds: float,
    out_path: Path,
    ffmpeg: str,
) -> Frame:
    """Extract the frame at ``seconds`` into ``out_path`` and return its metadata.

    ``-ss`` goes before ``-i`` so ffmpeg seeks by keyframe/duration rather than
    decoding the whole file, which is what makes exact-timestamp grabs cheap.
    """
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_path.with_suffix(f".partial{out_path.suffix}")
    args = [
        ffmpeg,
        "-v",
        "error",
        "-nostdin",
        "-ss",
        _ffmpeg_time(seconds),
        "-i",
        str(video),
        "-frames:v",
        "1",
        "-y",
        str(tmp_path),
    ]
    try:
        result = run_quiet(args)
        if result.returncode != 0 or not tmp_path.exists():
            detail = (result.stderr or "").strip().splitlines()
            raise VideoUnavailable(
                f"ffmpeg could not extract the frame at {seconds:g}s from {video.name}"
                + (f": {detail[-1][:160]}" if detail else "")
            )

        width, height = probe_size(frame=tmp_path, ffmpeg=ffmpeg)
        # Publish atomically only once the frame is known good, so a failed
        # probe never leaves a half-written or zero-byte file behind.
        tmp_path.replace(out_path)
    finally:
        tmp_path.unlink(missing_ok=True)

    return Frame(path=out_path, seconds=seconds, width=width, height=height)


def _ffmpeg_time(seconds: float) -> str:
    """Format seconds for ffmpeg's ``-ss``: plain seconds with millisecond precision."""
    return f"{seconds:.3f}".rstrip("0").rstrip(".") or "0"


def probe_size(frame: Path, ffmpeg: str) -> tuple[int, int]:
    """Read a frame's pixel dimensions with ffmpeg and return ``(width, height)``.

    Uses ``ffmpeg -i`` rather than a separate ``ffprobe`` dependency, so the
    package only ever needs ``ffmpeg`` on PATH. The output must be decoded to a
    null muxer at default verbosity, because ``-v error`` (and even
    ``-v info``) suppresses the ``Stream`` header that carries the resolution.
    """
    result = run_quiet([ffmpeg, "-i", str(frame), "-frames:v", "1", "-f", "null", "-"])
    width = height = 0
    for line in (result.stderr or "").splitlines():
        if "Video:" not in line:
            continue
        dimensions = _first_dimension(line)
        if dimensions is not None:
            width, height = dimensions
            break
    if not width:
        raise VideoUnavailable(f"could not read the dimensions of {frame.name}")
    return width, height


def _first_dimension(line: str) -> tuple[int, int] | None:
    """Pull the ``WxH`` pair out of an ffmpeg stream line, if it has one."""
    for token in line.replace(",", " ").split():
        parts = token.lower().split("x")
        if len(parts) == 2 and all(part.isdigit() for part in parts):
            return int(parts[0]), int(parts[1])
    return None
