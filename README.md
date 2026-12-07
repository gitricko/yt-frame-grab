# yt-frame-grab

Grab the exact frame a YouTube video shows at a moment you name - by hand
(``--at 1:30``) or by the video's own words (``--cue "mean reversion"``).
That makes it easy to line up course and tutorial videos against your own
charts, frame by frame, instead of eyeballing one screenshot at a time.

`yt-frame-grab` is a thin, deliberately small wrapper over two tools that do
all the real work:

- **`yt-dlp`** fetches the video and its caption track
- **`ffmpeg`** cuts the frame out at the exact timestamp

Nothing is reimplemented. Install the package and two system binaries, and
you get predictable filenames that sort in the order the moments happened.

## Install

The Python package:

```sh
pip install yt-frame-grab
```

(Developing from a clone: `pip install -e .`.) The package is pure Python and
ships a `yt-frame-grab` console script.

The two system binaries, per platform:

| Platform   | ffmpeg                                  | yt-dlp                                     |
|------------|-----------------------------------------|--------------------------------------------|
| macOS      | `brew install ffmpeg`                   | `brew install yt-dlp`                      |
| Linux      | `sudo apt install ffmpeg` (Fedora: `dnf install ffmpeg`) | `sudo apt install yt-dlp` (or `python3 -m pip install -U yt-dlp`) |
| Windows    | `winget install Gyan.FFmpeg`            | `winget install yt-dlp.yt-dlp`             |

Both must be on your `PATH`. The tool checks at start and tells you exactly
which one is missing, with the install command for your platform - it never
silently skips a dependency.

## Usage

```
yt-frame-grab VIDEO [--at TIME ...] [--cue TEXT] [--list-cues] [--out DIR] [--format png|jpg]
```

`VIDEO` is a YouTube URL or a bare video id. At least one of `--at`, `--cue`,
or `--list-cues` is required.

- **`--at TIME`** - grab a frame at an absolute timestamp. `90`, `1:30`,
  `148:12`, and `2:05:11` are all valid. Repeat the flag (`--at 90 --at 1:30`)
  or pass a comma list (`--at 90,1:30`).
- **`--cue TEXT`** - grab a frame at every caption that contains `TEXT`
  (case-insensitive substring). Every match is reported with its timestamp
  before the frames are pulled. This is the mode that started this tool:
  "the part where the lecturer says *mean reversion*" is a better bookmark
  than a guess at a number.
- **`--list-cues`** - print the whole caption index (one line per cue) and
  exit without downloading the video, so you can see what is available first.
  `--at` and `--cue` pick the frames to grab, so they cannot be combined
  with `--list-cues`; the tool says so instead of guessing.
- **`--out DIR`** - where frames are written (default: current directory;
  created if missing).
- **`--format png|jpg`** - output image type (default: `png`).
- **`--lang LANG`** - caption language (default: `en`). The track is
  requested in that language, and a track in a different language is never
  used in its place.

### Worked example

Say a course video explains *mean reversion* in several places and you want
the frames to compare against your own chart.

```sh
# 1. See what the video actually says, without pulling the video yet:
$ yt-frame-grab gJLKVsIqiTE --list-cues | head
caption track: en  (10906 cues)
       1  In this video, I'll be doing a full
       1  In this video, I'll be doing a full master course on how to build you...
       3  master course on how to build your own
       3  master course on how to build your own trading bot with Claude. And b...

# 2. Grab every moment it mentions mean reversion:
$ yt-frame-grab gJLKVsIqiTE --cue "mean reversion" --out frames
24 cue(s) matched:
   30:07  new high, a lot of day trading rules like mean reversion, um fair val...
   30:10  like mean reversion, um fair value gaps,
   ...
frames/f030m07s230.png  (640x360)
frames/f030m10s380.png  (640x360)
...
wrote 24 frame(s) to frames
note: frames are 640x360 (<= 360p); the YouTube client paths this tool uses cap the video there. Returning the full-resolution frame needs a PO token or signed-in cookies - see the Known limitations section of the README.

# 3. Or name the moments yourself - the comma list and the hour format both work:
$ yt-frame-grab gJLKVsIqiTE --at 90,1:30,2:05:11 --out frames
frames/f001m30s.png  (640x360)
frames/f125m11s.png  (640x360)
wrote 2 frame(s) to frames
```

## Output naming

Every frame's filename encodes its timestamp so a directory of frames sorts
in the same order the moments happened in the video, and two grabs of the
same moment can never overwrite each other:

- minute field, 3 digits + second field, 2 digits: `f148m12s.png` is 2:28:12
- whole seconds: `f001m30s.png` is 90s
- sub-second: the milliseconds are appended, `f030m07s230.png` is 30:07.230
- the `--format` flag picks the extension (`f030m07s230.jpg`)

Filenames are written through a per-extraction `.partial` file and moved into
place only once the frame is verified, so an interrupted run never leaves a
half image in the output directory and two runs grabbing the same moment
never share an in-flight file.

If the same moment is requested twice (`--at 90,1:30` are both 90 seconds),
one frame is written and the repeat is noted on stderr rather than hidden.
Two requests that round to the same millisecond (`--at 1.0001,1.0002`) count
as the same moment, because the filename cannot tell them apart.

If the destination file already exists - because you grabbed the same moment
from another video, or ran the tool twice into the same directory - the tool
refuses to replace it and says so. Delete the old file or choose another
`--out` directory; nothing is ever overwritten silently.

## How it stays out of the way of YouTube's bot checks

The default YouTube client is frequently blocked by bot checks, so the tool
always asks yt-dlp for the mobile/TV clients
(`--js-runtimes node --extractor-args "youtube:player_client=android,ios,tv"`)
and only falls back - `tv_simply,web_safari`, then yt-dlp's own default -
after an earlier rung fails. When the whole ladder is refused it stops and
says why in one line (bot check or rate limit, retry later or use cookies)
instead of dumping yt-dlp's traceback.

## Known limitations

- **Frames come out 360p, and that is expected, not a bug.** The client paths
  that still serve downloads cap the video at 360p, so the tool prints a
  one-line note whenever a frame is at or below that size. If the frame size
  surprises you, that note is where the answer is. Beating 360p requires a
  YouTube PO token or signed-in cookies, which is explicitly out of scope for
  this tool.
- **One video at a time.** No playlists, no batch crawling, no frame
  differencing against a reference image, and no caching of the downloaded
  video. The video is downloaded on each run.
- **Captions must exist.** `--cue` searches the caption track the video
  actually has. If a video has no captions in the chosen language, the tool
  says so rather than guessing.
