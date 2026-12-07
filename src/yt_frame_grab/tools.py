"""Locating and invoking the external ``yt-dlp`` and ``ffmpeg`` binaries.

Both dependencies must already be installed on the user's system; this package
never vendors, downloads, or builds them. Missing binaries produce a short,
actionable error naming the install command for the user's platform - never a
traceback, and never a silent skip.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from typing import Final

__all__: Final = [
    "MissingBinary",
    "ToolFailure",
    "resolve_binary",
    "yt_dlp_base_args",
    "YT_DLP_LADDER",
]

_INSTALL_HELP: Final[dict[str, dict[str, str]]] = {
    "darwin": {
        "ffmpeg": "brew install ffmpeg",
        "yt-dlp": "brew install yt-dlp",
    },
    "linux": {
        "ffmpeg": "sudo apt install ffmpeg (or dnf install ffmpeg on Fedora)",
        "yt-dlp": "sudo apt install yt-dlp (or: python3 -m pip install -U yt-dlp)",
    },
    "win32": {
        "ffmpeg": "winget install Gyan.FFmpeg",
        "yt-dlp": "winget install yt-dlp.yt-dlp",
    },
}

# Platforms named in the short error message; keys match sys.platform values.
_PLATFORM_LABEL: Final[dict[str, str]] = {
    "darwin": "macOS",
    "linux": "Linux",
    "win32": "Windows",
}


# Future option (deliberately not in v1): automatically download a static
# ffmpeg build on first run when resolve_binary() fails, so the package needs
# zero system prerequisites. Keeping the wheels pure Python - no compiled or
# vendored binaries - is why that stays out for now; the install commands in
# _INSTALL_HELP are the v1 answer instead.
class MissingBinary(RuntimeError):
    """A required system binary (``yt-dlp`` or ``ffmpeg``) is not on PATH."""

    def __init__(self, name: str, platform: str | None = None) -> None:
        platform = platform or sys.platform
        hint = _INSTALL_HELP.get(platform, {}).get(name)
        label = _PLATFORM_LABEL.get(platform, platform)
        if hint:
            message = (
                f"{name} is required but was not found on your PATH. "
                f"On {label}, install it with: {hint}"
            )
        else:
            message = (
                f"{name} is required but was not found on your PATH. "
                f"Install it for your platform and make sure it is on PATH."
            )
        super().__init__(message)


class ToolFailure(RuntimeError):
    """A binary ran but failed in a way worth reporting without a traceback."""


def resolve_binary(name: str) -> str:
    """Return the absolute path to a required binary or raise :class:`MissingBinary`."""
    found = shutil.which(name)
    if found is None:
        raise MissingBinary(name)
    return found


# Client fallback ladder, in order. The first rung is the mobile/TV client
# trio that works past YouTube's bot checks; the later rungs are progressively
# weaker fallbacks and are only tried once the earlier ones have failed.
YT_DLP_LADDER: Final[tuple[str, ...]] = (
    "android,ios,tv",
    "tv_simply,web_safari",
    "",  # empty means: yt-dlp's own default client selection
)


def yt_dlp_base_args() -> list[str]:
    """The always-on flags that keep yt-dlp away from the blocked default client.

    ``--js-runtimes node`` lets yt-dlp evaluate the player JS challenge with the
    local Node runtime instead of failing on a missing interpreter, and the
    ``player_client`` extractor-arg pins the mobile/TV clients that still serve
    downloads here.
    """
    return [
        "--js-runtimes",
        "node",
        "--extractor-args",
        "youtube:player_client=android,ios,tv",
    ]


def run_quiet(args: list[str]) -> subprocess.CompletedProcess[str]:
    """Run a subprocess with output captured, so callers decide what to show."""
    return subprocess.run(  # noqa: S603 - fixed argv list, no shell
        args,
        capture_output=True,
        text=True,
        check=False,
    )
