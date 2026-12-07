"""Shared plumbing for talking to YouTube through ``yt-dlp``.

Holds the one authoritative copy of the client fallback ladder and the
"was this a bot check?" heuristic, so the caption and video paths cannot drift
apart.
"""

from __future__ import annotations

from typing import Final

from .tools import run_quiet, yt_dlp_base_args

__all__: Final = [
    "LadderExhausted",
    "RATE_LIMIT_MARKERS",
    "run_ladder_rung",
    "looks_blocked",
    "short_detail",
    "last_rung_args",
]

# How yt-dlp reports a bot check / rate limit. Matching any of these means the
# rung was refused by YouTube rather than by the video itself, so the next rung
# on the ladder is worth trying.
RATE_LIMIT_MARKERS: Final[tuple[str, ...]] = (
    "429",
    "too many requests",
    "sign in to confirm",
    "not a bot",
    "confirm you're not a bot",
    "captcha",
    "403 forbidden",
    "requested format is not available",
    "unable to download video",
)


class LadderExhausted(RuntimeError):
    """Every rung of the client ladder failed; message names the likely cause."""

    def __init__(self, detail: str = "") -> None:
        extra = f" ({detail})" if detail else ""
        super().__init__(
            "yt-dlp could not reach YouTube from this network. This usually means "
            "a bot check or a rate limit is blocking the request, not a problem "
            f"with the video or with this tool{extra}. Try again in a few minutes, "
            "or supply a signed-in browser cookie (yt-dlp --cookies-from-browser "
            "chrome, or --cookies cookies.txt)."
        )


def looks_blocked(blob: str) -> bool:
    """True when yt-dlp's output reads like a bot check or rate limit."""
    lowered = blob.lower()
    return any(marker in lowered for marker in RATE_LIMIT_MARKERS)


def short_detail(blob: str) -> str:
    """Pull the most relevant line out of yt-dlp's output for an error message.

    ``ERROR`` lines win over ``WARNING`` ones because warnings include
    incidental chatter (an out-of-date yt-dlp) that would otherwise be
    reported as the cause.
    """
    first_warning = ""
    for line in blob.splitlines():
        line = line.strip()
        if line.startswith("ERROR"):
            return line[:160]
        if not first_warning and line.startswith("WARNING"):
            first_warning = line[:160]
    return first_warning


def last_rung_args(client: str) -> list[str]:
    """Argument tail for the ladder's last rung: no client is pinned."""
    return ["--js-runtimes", "node"]


def run_ladder_rung(base: list[str], client: str, video: str) -> tuple[int, str, str]:
    """Run one rung of the ladder and return ``(returncode, stdout, stderr)``.

    ``base`` is the command prefix built by the caller (including its output
    template or flags); the client pin and the video URL are appended here.
    """
    if client:
        # A pinned client replaces the mobile/TV trio in yt_dlp_base_args(), so
        # exactly one player_client is ever passed to yt-dlp.
        tail = yt_dlp_base_args()
        tail[tail.index("--extractor-args") + 1] = f"youtube:player_client={client}"
    else:
        # The last rung means \"yt-dlp's own default\", so nothing is pinned.
        tail = last_rung_args(client)

    result = run_quiet([*base, *tail, video])
    return result.returncode, result.stdout or "", result.stderr or ""
