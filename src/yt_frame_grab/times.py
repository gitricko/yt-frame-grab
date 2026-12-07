"""Timestamp parsing, formatting, and frame-file naming.

All timestamps in this module are plain floating-point seconds so that the
rest of the package never has to care about ``H:MM:SS`` vs ``MM:SS`` vs
``SS`` vs microseconds-precision VTT stamps.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Final

__all__: Final = [
    "Cue",
    "parse_timestamp",
    "format_timestamp",
    "frame_filename",
    "millisecond_key",
    "parse_cues",
    "find_cues",
]

# Three accepted shapes: "90", "90.5", "1:30", "1:30.5", "2:05:11", "2:05:11.25".
# Only the final component of a colon-separated stamp may carry a fraction.
_CLOCK_OR_BARE = re.compile(r"^(?:\d+:)?(?:\d+:)?\d+(?:\.\d+)?$")


@dataclass(frozen=True)
class Cue:
    """One caption entry: a start time, an end time, and its text."""

    start: float
    end: float
    text: str


def parse_timestamp(value: str) -> float:
    """Parse ``90``, ``1:30``, ``148:12``, or ``2:05:11`` into seconds.

    Accepts a decimal part too (``1:30.5``) so VTT-style stamps round-trip.
    Raises ``ValueError`` with a short, actionable message on anything else.
    """
    text = value.strip()
    if not text:
        raise ValueError("empty timestamp")

    if not _CLOCK_OR_BARE.match(text):
        raise ValueError(
            f"{value!r} is not a timestamp; use seconds (90), M:SS (1:30), "
            "or H:MM:SS (2:05:11)"
        )

    parts = text.split(":")
    if len(parts) > 3:
        raise ValueError(f"{value!r} has too many ':' separators")

    total = 0.0
    for index, part in enumerate(parts):
        is_last = index == len(parts) - 1
        _check_component(part, value, allow_fraction=is_last)
        total = total * 60 + float(part)

    if total < 0:
        raise ValueError(f"{value!r} is negative")

    return total


def _check_component(part: str, value: str, *, allow_fraction: bool) -> None:
    """Validate one colon-separated component of a timestamp string."""
    candidate = part
    if allow_fraction and "." in candidate:
        whole = candidate.split(".")[0]
        fraction = candidate.split(".")[1]
        if not whole.isdigit() or not fraction.isdigit():
            raise ValueError(f"{value!r} has a non-numeric component {part!r}")
        return
    if not candidate.isdigit():
        raise ValueError(f"{value!r} has a non-numeric component {part!r}")


def format_timestamp(seconds: float) -> str:
    """Render seconds back as ``M:SS`` or ``H:MM:SS`` (or ``SS`` under a minute)."""
    if seconds < 0:
        raise ValueError("cannot format a negative timestamp")

    whole = int(seconds)
    hours, rest = divmod(whole, 3600)
    minutes, secs = divmod(rest, 60)

    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    if minutes:
        return f"{minutes}:{secs:02d}"
    return f"{secs}"


def millisecond_key(seconds: float) -> int:
    """Whole-millisecond version of ``seconds`` - the filename's precision.

    :func:`frame_filename` rounds to milliseconds, so two timestamps sharing a
    key write the same file.

    Two timestamps with the same key write the same frame file, so repeat
    detection must compare keys rather than the raw seconds.
    """
    if seconds < 0:
        raise ValueError("cannot key a negative timestamp")
    # Decimal() avoids the float representation error (1.999 * 1000 == 1998.999...)
    # that would otherwise misround the spill into the next second.
    return int(Decimal(str(seconds)).scaleb(3).to_integral_value(ROUND_HALF_UP))


def frame_filename(seconds: float, extension: str) -> str:
    """Build a timestamp-encoded, sortable frame filename.

    ``f148m12s.png`` for 2:28:12, ``f5s.png`` for a bare 5 seconds. The minute
    field is zero-padded to three digits and the second field to two, so the
    names sort in chronological order for any video length. Sub-second frames
    append milliseconds (``f12s500.png``), so two grabs inside the same second
    never collide and never silently overwrite.
    """
    if seconds < 0:
        raise ValueError("cannot name a frame for a negative timestamp")

    ext = extension.lower().lstrip(".")

    total_millis = millisecond_key(seconds)
    whole, millis = divmod(total_millis, 1000)
    minutes, secs = divmod(whole, 60)
    # The millisecond field is only appended when non-zero, keeping the common
    # case at the documented shape (f148m12s.png) while still giving every
    # sub-second grab its own filename.
    stem = f"f{minutes:03d}m{secs:02d}s"
    if millis:
        stem += f"{millis:03d}"
    return f"{stem}.{ext}"


def parse_cues(vtt_text: str) -> list[Cue]:
    """Parse a WebVTT caption track into a list of :class:`Cue`.

    Deliberately dependency-free: enough grammar to strip cue settings, VTT
    inline tags (``<c>``, ``<00:01:00.000>``), and speaker/language headers.
    """
    cues: list[Cue] = []
    for block in re.split(r"\n\s*\n", vtt_text.replace("\r\n", "\n")):
        lines = [line for line in block.split("\n") if line.strip()]
        if not lines:
            continue

        # A cue may open with an optional numeric/settings identifier line;
        # the timing line is the one that carries the " --> " arrow.
        start_index = next((i for i, line in enumerate(lines) if "-->" in line), None)
        if start_index is None:
            continue  # header block (WEBVTT / Kind: / Language: / note)

        raw_timing = lines[start_index]
        text_lines = lines[start_index + 1 :]
        start, end = _parse_cue_timing(raw_timing)
        text = " ".join(_clean_cue_text(line) for line in text_lines).strip()
        if not text:
            continue
        cues.append(Cue(start=start, end=end, text=text))

    cues.sort(key=lambda cue: cue.start)
    return cues


def _parse_cue_timing(line: str) -> tuple[float, float]:
    timing = line.split("-->")
    if len(timing) != 2:
        raise ValueError(f"malformed cue timing line: {line!r}")

    left = timing[0].strip().split()
    right = timing[1].strip().split()
    if not left or not right:
        raise ValueError(f"malformed cue timing line: {line!r}")
    return _parse_vtt_clock(left[0]), _parse_vtt_clock(right[0])


def _parse_vtt_clock(stamp: str) -> float:
    """Parse ``HH:MM:SS.mmm`` / ``MM:SS.mmm`` into seconds."""
    parts = stamp.split(":")
    if len(parts) > 3:
        raise ValueError(f"malformed VTT timestamp: {stamp!r}")

    total = 0.0
    for index, part in enumerate(parts):
        is_last = index == len(parts) - 1
        candidate = part.split(".")[0] if is_last else part
        if not candidate.isdigit() or (is_last and not part.replace(".", "").isdigit()):
            raise ValueError(f"malformed VTT timestamp: {stamp!r}")
        total = total * 60 + float(part)
    return total


def _clean_cue_text(line: str) -> str:
    """Strip VTT inline tags and their timestamps from a caption line.

    Tags are stripped first, then character references are decoded, in that
    order: decoding ``&lt;`` into a real ``<`` before stripping would leave
    it looking like an inline tag. A tag that ends mid-word (``Hell<c>o</c>``)
    must not glue the halves together, so each tag becomes a space and is
    then collapsed - the resulting text stays searchable as ordinary words.
    """
    text = re.sub(r"<[^>]*>", " ", line)
    text = _decode_vtt_entities(text)
    return " ".join(text.split())


# Character references in VTT cue text follow the HTML5 named-reference set
# plus numeric references. ``html.unescape`` knows the named set already; the
# regex below keeps unknown or malformed references exactly as written, which
# plain ``html.unescape`` would not guarantee.
_ENTITY = re.compile(r"&([A-Za-z][A-Za-z0-9]*|#[0-9]+|#[xX][0-9a-fA-F]+);")


def _decode_vtt_entities(text: str) -> str:
    """Decode VTT character references in a single pass.

    One pass matters: ``&#38;`` is the escaped form of the characters
    ``&`` ``#`` ``3`` ``8`` ``;`` - decoding entities twice (or named first,
    then numeric) would turn it into a bare ``&`` and lose the reference.
    """

    def _replace(match: re.Match[str]) -> str:
        entity = match.group(1)
        if entity.startswith("#"):
            digits = entity[1:]
            if digits.startswith(("x", "X")):
                codepoint = int(digits[1:], 16)
            else:
                codepoint = int(digits, 10)
            if 0 < codepoint <= 0x10FFFF:
                return chr(codepoint)
            return match.group(0)
        decoded = html.unescape(match.group(0))
        # ``html.unescape`` leaves unknown references alone, but it also
        # resolves references without the trailing semicolon; only the
        # well-formed ``&name;`` form is a VTT character reference.
        return decoded if decoded != match.group(0) else match.group(0)

    return _ENTITY.sub(_replace, text)


def find_cues(cues: list[Cue], needle: str) -> list[Cue]:
    """Return every cue whose text contains ``needle``, in cue order.

    Plain case-insensitive substring match, which is all v1 promises.
    """
    lowered = needle.strip().lower()
    if not lowered:
        return []
    return [cue for cue in cues if lowered in cue.text.lower()]
