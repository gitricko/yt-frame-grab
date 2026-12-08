"""VTT parsing and cue search - reads fixture text, never the network."""

from __future__ import annotations

from yt_frame_grab import find_cues, parse_cues

SAMPLE_VTT = """\
WEBVTT
Kind: captions
Language: en

00:00:00.000 --> 00:00:01.670 align:start position:0%
In this video, I'll be doing a full

00:00:01.670 --> 00:00:01.680 align:start position:0%
In this video, I'll be doing a full

00:00:36.000 --> 00:00:40.000 align:start position:0%
Let's open the chart at 2:05:11 into the lesson

1
00:01:30.500 --> 00:01:35.000 align:start position:0%
support and resistance is the whole game
"""


def test_parse_cues_reads_timing_and_text():
    cues = parse_cues(SAMPLE_VTT)
    assert len(cues) == 4
    assert cues[0].start == 0.0
    assert cues[-1].text == "support and resistance is the whole game"


def test_parse_cues_strips_inline_tags_and_settings():
    tagged = (
        "WEBVTT\n\n"
        "00:00:01.000 --> 00:00:04.000 align:start position:0%\n"
        "Hello<00:00:01.500><c>there</c> friend\n"
    )
    cues = parse_cues(tagged)
    # Tags are stripped but the two spoken halves are kept as separate words.
    assert cues[0].text == "Hello there friend"
    assert cues[0].start == 1.0
    assert (cues[0].start, cues[0].end) == (1.0, 4.0)


def test_parse_cues_drops_the_header_block():
    cues = parse_cues("WEBVTT\nKind: captions\nLanguage: en\n")
    assert cues == []


def test_parse_cues_sorts_by_start_time():
    unsorted = (
        "WEBVTT\n\n"
        "00:00:10.000 --> 00:00:11.000\n"
        "later\n\n"
        "00:00:05.000 --> 00:00:06.000\n"
        "earlier\n"
    )
    cues = parse_cues(unsorted)
    assert [c.text for c in cues] == ["earlier", "later"]


def test_parse_cues_handles_crlf_files():
    crlf = SAMPLE_VTT.replace("\n", "\r\n")
    assert len(parse_cues(crlf)) == 4


def test_parse_cues_skips_cues_with_no_text():
    blank = "WEBVTT\n\n00:00:01.000 --> 00:00:02.000 align:start position:0%\n \n"
    assert parse_cues(blank) == []


def test_find_cues_is_a_case_insensitive_substring_match():
    cues = parse_cues(SAMPLE_VTT)
    matches = find_cues(cues, "Support and Resistance")
    assert len(matches) == 1
    assert matches[0].start == 90.5


def test_find_cues_reports_every_match():
    cues = parse_cues(SAMPLE_VTT)
    assert [c.start for c in find_cues(cues, "this video")] == [0.0, 1.67]
    assert find_cues(cues, "zzzz") == []
    assert find_cues(cues, "   ") == []


def _cue_of(body: str):
    """The text a one-line cue parses to, or None if it produced no cue."""
    cues = parse_cues(
        "WEBVTT\n\n00:00:01.000 --> 00:00:04.000 align:start position:0%\n"
        + body
        + "\n"
    )
    return cues[0].text if cues else None


def test_escaped_caption_text_is_decoded_for_searching():
    """"Tom & Jerry" is what the viewer reads, so it must be matchable.

    Fails before the fix: the escape survives into the cue text, so searching
    the plain phrase finds nothing and listing prints the escape.
    """
    assert _cue_of("Tom & Jerry is the whole game") == "Tom & Jerry is the whole game"

    matches = find_cues(
        parse_cues(SAMPLE_VTT.replace("game", "game & more")), "game & more"
    )
    assert len(matches) == 1

    # Tag stripping happens first, so decoding cannot manufacture an inline tag.
    assert _cue_of("caf&eacute; & tea") == "caf\u00e9 & tea"
    assert _cue_of("say " + chr(34) + "hi" + chr(34)) == 'say "hi"'


def test_numeric_character_references_are_decoded_in_one_pass():
    # Decimal and hexadecimal references resolve to the same code point.
    assert _cue_of("&#38;") == "&"
    assert _cue_of("&#x26;") == "&"
    assert _cue_of("&#X26;") == "&"
    assert _cue_of("see &#x26; here") == "see & here"
    assert _cue_of("&#128512;") == "\U0001f600"
    assert _cue_of("&#x1F600;") == "\U0001f600"
    # Unknown and out-of-range references are left exactly as written.
    assert _cue_of("&unknownref;") == "&unknownref;"
    assert _cue_of("&#99999999;") == "&#99999999;"
    assert _cue_of("&#xZZ;") == "&#xZZ;"
    # A cue carrying another reference's literal text decodes only the outer
    # one, never twice, so the escape the uploader wrote stays readable.
    assert _cue_of("&amp;#38;") == "&#38;"


def test_decoding_never_creates_an_inline_tag():
    # ``<`` and ``>`` only appear after tags are stripped, so decoded angle
    # brackets stay in the searchable text instead of being removed with them.
    assert _cue_of("a < b") == "a < b"
    assert _cue_of("6 < 7") == "6 < 7"
