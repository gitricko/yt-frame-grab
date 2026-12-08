"""Timestamp parsing and formatting - no external tools, no network."""

from __future__ import annotations

import pytest

from yt_frame_grab import (
    format_timestamp,
    frame_filename,
    parse_timestamp,
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("90", 90.0),
        ("0", 0.0),
        ("1:30", 90.0),
        ("148:12", 8892.0),
        ("2:05:11", 7511.0),
        ("1:30.5", 90.5),
        (" 90 ", 90.0),
    ],
)
def test_parse_timestamp_accepts_the_documented_forms(text, expected):
    assert parse_timestamp(text) == expected


@pytest.mark.parametrize(
    "bad", ["", "abc", "1:2:3:4", "1:", ":30", "1.2.3", "-5", "1:x"]
)
def test_parse_timestamp_rejects_junk(bad):
    with pytest.raises(ValueError):
        parse_timestamp(bad)


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [
        (0.0, "0"),
        (90.0, "1:30"),
        (8892.0, "2:28:12"),
        (7511.0, "2:05:11"),
        (5.0, "5"),
    ],
)
def test_format_timestamp_round_trips(seconds, expected):
    assert format_timestamp(seconds) == expected
    assert parse_timestamp(expected) == pytest.approx(seconds, abs=0.001)


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [
        # The spec's example: 148 minutes 12 seconds.
        (8892.0, "f148m12s.png"),
        (300.0, "f005m00s.png"),
        (90.0, "f001m30s.png"),
        (45.0, "f000m45s.png"),
        (0.0, "f000m00s.png"),
        (12.5, "f000m12s500.png"),
        # A long course video: the hour rollover must stay inside the minute field.
        (7511.0, "f125m11s.png"),
    ],
)
def test_frame_filename_encodes_the_timestamp(seconds, expected):
    assert frame_filename(seconds, "png") == expected


def test_frame_filename_honours_the_format():
    assert frame_filename(90.0, "jpg") == "f001m30s.jpg"
    assert frame_filename(90.0, "PNG") == "f001m30s.png"
    assert frame_filename(90.0, ".png") == "f001m30s.png"


def test_frame_filename_millisecond_rollover_stays_valid():
    # A whole 999 ms stays put; only a spill past 999 rolls into the next second.
    assert frame_filename(1.999, "png") == "f000m01s999.png"
    assert frame_filename(1.9999, "png") == "f000m02s.png"
    assert frame_filename(0.9999, "png") == "f000m01s.png"
    # A sub-half-millisecond rounds back down rather than emitting "f000m00s000".
    assert frame_filename(0.0004, "png") == "f000m00s.png"
    # No millisecond field ever exceeds three digits.
    assert frame_filename(59.9999, "png") == "f001m00s.png"


def test_frame_names_sort_in_chronological_order():
    names = [frame_filename(t, "png") for t in (5.0, 60.0, 90.0, 3600.0, 8892.0)]
    assert names == [
        "f000m05s.png",
        "f001m00s.png",
        "f001m30s.png",
        "f060m00s.png",
        "f148m12s.png",
    ]
    assert sorted(names) == names


def test_frame_names_are_unique_per_millisecond():
    seen = {frame_filename(t / 1000, "png") for t in range(0, 120_000)}
    # Every whole millisecond of a two-minute span gets its own filename.
    assert len(seen) == 120_000
