"""Extract exact frames from a YouTube video at captions you name."""

from __future__ import annotations

from typing import Final

from .times import (
    Cue,
    find_cues,
    format_timestamp,
    frame_filename,
    millisecond_key,
    parse_cues,
    parse_timestamp,
)

__all__: Final = [
    "Cue",
    "find_cues",
    "format_timestamp",
    "frame_filename",
    "millisecond_key",
    "parse_cues",
    "parse_timestamp",
]

__version__ = "0.1.0"
