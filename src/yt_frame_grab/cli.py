"""The ``yt-frame-grab`` command-line interface."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Final

import click

from .captions import CaptionsUnavailable, fetch_captions
from .frames import (
    RESOLUTION_CEILING,
    LadderExhausted,
    VideoUnavailable,
    download_video,
    extract_frame,
)
from .times import (
    find_cues,
    format_timestamp,
    frame_filename,
    millisecond_key,
    parse_timestamp,
)
from .tools import MissingBinary, resolve_binary

__all__: Final = ["main", "grab"]

PROG: Final = "yt-frame-grab"


def _split_at_values(values: tuple[str, ...]) -> list[str]:
    """Flatten the ``--at`` values into one list of timestamp strings.

    Joins both shapes the help text promises - a repeated flag
    (``--at 90 --at 1:30``) and a comma-separated list (``--at 90,1:30``) - into
    one ordered list.
    """
    flat: list[str] = []
    for value in values:
        for part in value.split(","):
            part = part.strip()
            if part:
                flat.append(part)
    return flat


@click.command(
    context_settings={"help_option_names": ["-h", "--help"]},
    help=(
        "Extract exact frames from a YouTube video at timestamps you name by hand\n"
        "(--at) or by words the video itself says (--cue).\n\n"
        "VIDEO is a YouTube URL or a bare video id."
    ),
    epilog=(
        "examples:\n"
        f"  {PROG} 'https://youtu.be/dQw4w9WgXcQ' --at 90,1:30,2:05:11\n"
        f"  {PROG} dQw4w9WgXcQ --cue 'support and resistance' --out frames/\n"
        f"  {PROG} dQw4w9WgXcQ --list-cues\n"
    ),
)
@click.argument("video")
@click.option(
    "--at",
    "at",
    multiple=True,
    metavar="TIME",
    help=(
        "Timestamp to grab: 90, 1:30, 148:12, 2:05:11. Repeat the flag "
        "(--at 90 --at 1:30) or pass a comma-separated list (--at 90,1:30)."
    ),
)
@click.option(
    "--cue",
    "cue",
    metavar="TEXT",
    help="Grab a frame at every caption containing TEXT (case-insensitive substring).",
)
@click.option(
    "--out",
    "out_dir",
    type=click.Path(file_okay=False, path_type=Path),
    default=Path("."),
    show_default=True,
    metavar="DIR",
    help="Directory to write frames into (created if missing).",
)
@click.option(
    "--format",
    "image_format",
    type=click.Choice(["png", "jpg"], case_sensitive=False),
    default="png",
    show_default=True,
    help="Output image format.",
)
@click.option(
    "--list-cues",
    "list_cues",
    is_flag=True,
    help="Print the caption index and exit without extracting anything.",
)
@click.option(
    "--lang", "lang", default="en", show_default=True, help="Caption language."
)
@click.version_option(package_name="yt-frame-grab")
def grab(
    video: str,
    at: tuple[str, ...],
    cue: str,
    out_dir: Path,
    image_format: str,
    list_cues: bool,
    lang: str,
) -> None:
    """Extract frames from a YouTube video at named moments."""
    at_values = _split_at_values(at)

    if not at_values and not cue and not list_cues:
        # Nothing was asked for; say so before touching any external tool.
        raise click.ClickException(
            "nothing to do: pass at least one --at TIME, a --cue TEXT, or --list-cues"
        )

    # --at and the caption modes conflict: --list-cues only lists and never
    # extracts, and --cue resolves its own targets from the track. Rejecting
    # the combination before any download is the explicit handling.
    if at_values and list_cues:
        raise click.ClickException(
            "conflicting flags: --list-cues prints the caption index and never "
            "extracts frames; drop --at or drop --list-cues"
        )
    if at_values and cue:
        raise click.ClickException(
            "conflicting flags: --cue resolves its own timestamps from the "
            f"captions ({cue!r}); drop --at or drop --cue"
        )
    if cue and list_cues:
        # --list-cues prints the whole index; --cue searches it and extracts
        # frames. Silently ignoring the search text would look like a search
        # that found nothing, so the combination is refused instead.
        raise click.ClickException(
            f"conflicting flags: --list-cues prints every caption and never "
            f"searches ({cue!r}); drop --cue or drop --list-cues"
        )

    try:
        yt_dlp = resolve_binary("yt-dlp")
    except MissingBinary as exc:
        raise click.ClickException(str(exc)) from exc

    # --list-cues only reads the caption track, so ffmpeg is not needed for it;
    # it is resolved later, once frames are actually being extracted.
    ffmpeg = "" if list_cues else _require_ffmpeg()

    # A cue search (or --list-cues) needs the caption track, so fetch it first.
    # Conflicts between --at and the caption modes are rejected above, so no
    # caption request can be silently disabled by --at.
    need_captions = bool(cue) or list_cues
    if need_captions:
        try:
            cues, used_lang = fetch_captions(video, yt_dlp, lang)
        except CaptionsUnavailable as exc:
            raise click.ClickException(str(exc)) from exc
        except LadderExhausted as exc:
            raise click.ClickException(str(exc)) from exc

        if list_cues:
            _print_cues(cues, used_lang)
            return

        matches = find_cues(cues, cue)
        if not matches:
            click.echo(
                f"no captions matching {cue!r} were found; "
                "run --list-cues to see what the track does say",
                err=True,
            )
            sys.exit(1)
        _print_matches(matches)
        targets: list[float] = [m.start for m in matches]
    else:
        targets = _parse_targets(at_values)
    targets, repeats = _deduplicate(targets)
    for stamp in repeats:
        click.echo(
            f"note: {format_timestamp(stamp)} names a moment already requested; "
            "one frame is written for it",
            err=True,
        )

    if not targets:
        raise click.ClickException("no frame targets were resolved")

    if not ffmpeg:
        # Only reachable when --list-cues found nothing to grab.
        ffmpeg = _require_ffmpeg()

    _grab_all(
        video=video,
        yt_dlp=yt_dlp,
        ffmpeg=ffmpeg,
        seconds=targets,
        out_dir=out_dir,
        image_format=image_format,
    )


def _require_ffmpeg() -> str:
    """Resolve ffmpeg now that frames are actually being extracted."""
    try:
        return resolve_binary("ffmpeg")
    except MissingBinary as exc:
        raise click.ClickException(str(exc)) from exc


def _parse_targets(values: list[str]) -> list[float]:
    """Turn the ``--at`` strings into seconds, reporting malformed input clearly.

    Order is preserved so frames sort on disk the same way they were requested.
    """
    seconds: list[float] = []
    for value in values:
        try:
            seconds.append(parse_timestamp(value))
        except ValueError as exc:
            raise click.ClickException(str(exc)) from exc
    return seconds


def _deduplicate(seconds: list[float]) -> tuple[list[float], list[float]]:
    """Split ``seconds`` into unique moments and repeated ones.

    ``--at 90 --at 1:30`` names the same instant twice. Grabbing it twice would
    silently rewrite one file, so the repeat is surfaced instead of hidden.

    Comparison happens at millisecond precision - the finest resolution a frame
    filename can distinguish - so ``--at 1.0001,1.0002`` (which would both
    write f000m01s.png) is reported as a repeat rather than two targets that
    collide.
    """
    seen: set[int] = set()
    unique: list[float] = []
    repeated: list[float] = []
    for stamp in seconds:
        key = millisecond_key(stamp)
        (repeated if key in seen else unique).append(stamp)
        seen.add(key)
    return unique, repeated


def _print_cues(cues: list, used_lang: str) -> None:
    """Print the caption index: one timestamp plus text per line."""
    if not cues:
        click.echo(f"caption track {used_lang!r} is empty")
        return
    click.echo(f"caption track: {used_lang}  ({len(cues)} cues)")
    for cue in cues:
        text = cue.text if len(cue.text) <= 72 else f"{cue.text[:69]}..."
        click.echo(f"{format_timestamp(cue.start):>8}  {text}")


def _print_matches(matches: list) -> None:
    click.echo(f"{len(matches)} cue(s) matched:")
    for cue in matches:
        text = cue.text if len(cue.text) <= 72 else f"{cue.text[:69]}..."
        click.echo(f"{format_timestamp(cue.start):>8}  {text}")


def _grab_all(
    *,
    video: str,
    yt_dlp: str,
    ffmpeg: str,
    seconds: list[float],
    out_dir: Path,
    image_format: str,
) -> None:
    """Download the video once, then extract every requested frame from it.

    Every extraction refuses an existing destination file, which keeps the
    no-silent-overwrite promise even when two different videos grab the same
    moment into the same directory.
    """
    from tempfile import TemporaryDirectory

    with TemporaryDirectory(prefix="yt-frame-grab-") as scratch:
        work = Path(scratch)
        try:
            video_path = download_video(video, yt_dlp, work)
        except LadderExhausted as exc:
            # Every client rung was refused: short cause + how to recover, no
            # yt-dlp traceback dumped on the user.
            raise click.ClickException(str(exc)) from exc
        except VideoUnavailable as exc:
            raise click.ClickException(str(exc)) from exc

        seen_notes: set[tuple[int, int]] = set()
        for stamp in seconds:
            name = frame_filename(stamp, image_format)
            out_path = out_dir / name
            try:
                frame = extract_frame(
                    video_path, stamp, out_path, ffmpeg, refuse_existing=True
                )
            except VideoUnavailable as exc:
                raise click.ClickException(str(exc)) from exc
            key = (frame.width, frame.height)
            if key not in seen_notes:
                seen_notes.add(key)
                if note := _resolution_note(*key):
                    click.echo(note, err=True)
            click.echo(f"{out_path}  ({frame.width}x{frame.height})")
    _print_done(out_dir, len(seconds))


def _resolution_note(width: int, height: int) -> str | None:
    """The one-line note that explains a 360p frame is expected, not a bug."""
    if height <= RESOLUTION_CEILING:
        return (
            f"note: frames are {width}x{height} (<= {RESOLUTION_CEILING}p); the "
            "YouTube client paths this tool uses cap the video there. Returning the "
            "full-resolution frame needs a PO token or signed-in cookies - see the "
            "Known limitations section of the README."
        )
    return None


def _print_done(out_dir: Path, count: int) -> None:
    click.echo(f"wrote {count} frame(s) to {out_dir}")


main = grab
