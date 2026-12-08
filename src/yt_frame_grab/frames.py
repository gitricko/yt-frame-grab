"""Downloading the video through ``yt-dlp`` and extracting frames with ``ffmpeg``.

No download or extraction logic is implemented here: this module only builds
the argument vectors for the two external tools and interprets their results.
"""

from __future__ import annotations

import os
import shutil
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

    The in-flight file is uniquely named (pid + monotonic counter), so two
    concurrent grabs of the same moment into the same directory cannot
    overwrite each other's partial file.

    Never overwriting is the default and the only behaviour: if ``out_path``
    already exists, :class:`VideoUnavailable` is raised and the existing frame
    is left untouched. There is no flag that turns that off, so no caller -
    and no code path - can silently replace a frame that is already there.
    """
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if out_path.exists():
        raise VideoUnavailable(
            f"{out_path} already exists from an earlier grab; refusing to "
            "overwrite it - pick a different --out directory or delete the file"
        )
    tmp_path = _fresh_partial(out_path)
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
        # Publish atomically once the frame is known good, so a failed probe
        # never leaves a half-written or zero-byte file behind. The publish
        # itself refuses to replace an existing frame, so the no-overwrite
        # rule holds even when two different videos grab the same moment
        # into the same directory at the same time.
        _publish_without_overwrite(tmp_path, out_path)
    finally:
        tmp_path.unlink(missing_ok=True)

    return Frame(path=out_path, seconds=seconds, width=width, height=height)


# A per-process counter so the partial filename is unique per extraction, even
# for repeated grabs of the same moment inside one process.
_PARTIAL_COUNTER = 0


def _fresh_partial(out_path: Path) -> Path:
    global _PARTIAL_COUNTER
    _PARTIAL_COUNTER += 1
    return out_path.with_name(
        f".{out_path.name}.{os.getpid()}.{_PARTIAL_COUNTER:06d}.partial{out_path.suffix}"
    )


def _publish_without_overwrite(tmp_path: Path, out_path: Path) -> None:
    """Move ``tmp_path`` to ``out_path`` without ever replacing an existing file.

    ``Path.replace`` overwrites silently, and a plain "does it exist?" check
    races with another grab that publishes the same moment at the same time.
    Creating a hard link is atomic and fails when the destination already
    exists, so the no-overwrite rule holds even for concurrent runs. The link
    is removed again straight away, leaving only the published frame behind.

    Filesystems without hard-link support take the fallback below, which
    reserves the destination with an exclusive create (``O_CREAT | O_EXCL``)
    and writes the frame into that reservation. The exclusive create is what
    makes the collision impossible rather than merely unlikely: if the
    destination exists, the create fails and nothing is touched.
    """
    try:
        os.link(tmp_path, out_path)
    except FileExistsError as exc:
        raise _already_exists(out_path) from exc
    except OSError:
        _publish_by_exclusive_create(tmp_path, out_path)


def _publish_by_exclusive_create(tmp_path: Path, out_path: Path) -> None:
    """Publish ``tmp_path`` onto ``out_path`` when hard links are unavailable.

    The destination is reserved with ``O_CREAT | O_EXCL``, which fails
    outright if the file is already there - so a collision can never destroy
    an existing frame, and a concurrent writer's file is never touched.

    The frame's bytes are then written into that reservation. Should the write
    fail, the reservation is removed again - but only if the path still
    refers to the very file this call created, so a failure here can never
    delete another writer's frame.
    """
    try:
        fd = os.open(out_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    except FileExistsError as exc:
        raise _already_exists(out_path) from exc

    try:
        owned = os.fstat(fd)
        with open(tmp_path, "rb") as source, os.fdopen(fd, "wb") as dest:
            shutil.copyfileobj(source, dest)
            dest.flush()
            os.fsync(dest.fileno())
    except BaseException:
        # The publish did not finish. Remove the reservation, but only if it
        # is still the file this call created - another writer may have taken
        # the name over in the meantime, and its frame must not be deleted.
        _unlink_if_ours(out_path, owned)
        raise


def _unlink_if_ours(path: Path, owned: os.stat_result) -> None:
    """Remove ``path`` only if it is still the file described by ``owned``."""
    try:
        current = path.stat()
    except OSError:
        return
    if (current.st_dev, current.st_ino) != (owned.st_dev, owned.st_ino):
        return
    path.unlink(missing_ok=True)


def _already_exists(out_path: Path) -> VideoUnavailable:
    """The error every refusal to overwrite a frame reports."""
    return VideoUnavailable(
        f"{out_path} already exists from an earlier grab; refusing to "
        "overwrite it - pick a different --out directory or delete the file"
    )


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
