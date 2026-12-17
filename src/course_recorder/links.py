"""Zoom link parsing and the two ways of opening a meeting (research R3); Webex detection (004)."""

import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlparse

_ZOOM_HOST = re.compile(r"^(?:[a-z0-9-]+\.)*zoom\.us$")
_WEBEX_HOST = re.compile(r"^(?:[a-z0-9-]+\.)*webex\.com$")
_YOUTUBE_HOST = re.compile(r"^(?:www\.|m\.)?(?:youtube\.com|youtu\.be)$")
_YOUTUBE_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
_MEETING_PATH = re.compile(r"^/(?:j|w|wc/join|wc)/(\d{9,12})(?:/.*)?$")  # w: webinar (FR-032)


@dataclass(frozen=True)
class ZoomLink:
    meeting_id: str
    pwd: str
    tk: str = ""  # webinar registration token (FR-032)


def parse_zoom(url: str) -> ZoomLink | None:
    """Return the meeting id and passcode of a Zoom meeting link, or None for anything else."""
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not _ZOOM_HOST.match(parsed.hostname or ""):
        return None
    match = _MEETING_PATH.match(parsed.path)
    if not match:
        return None
    query = parse_qs(parsed.query)
    return ZoomLink(match.group(1), query.get("pwd", [""])[0], query.get("tk", [""])[0])


def _secrets(z: ZoomLink) -> list[str]:
    return [f"{k}={v}" for k, v in (("pwd", z.pwd), ("tk", z.tk)) if v]


def to_zoommtg(z: ZoomLink) -> str:
    """Desktop-app link; opens Zoom directly without the browser prompt."""
    return "&".join([f"zoommtg://zoom.us/join?action=join&confno={z.meeting_id}", *_secrets(z)])


def to_webclient(z: ZoomLink) -> str:
    """Browser web-client link, used for the private-window rejoin."""
    url = f"https://app.zoom.us/wc/join/{z.meeting_id}"
    return url + ("?" + "&".join(_secrets(z)) if _secrets(z) else "")


def parse_youtube(url: str) -> str | None:
    """The plain watch link of a YouTube video or live stream, or None for anything else (FR-015).
    Only the video id is kept: tracking and time parameters are dropped."""
    parsed = urlparse(url.strip())
    host = parsed.hostname or ""
    if parsed.scheme not in ("http", "https") or not _YOUTUBE_HOST.match(host):
        return None
    if host == "youtu.be":
        vid = parsed.path.strip("/")
    elif parsed.path == "/watch":
        vid = parse_qs(parsed.query).get("v", [""])[0]
    elif re.match(r"^/(?:@[^/]+|channel/[^/]+)/live/?$", parsed.path):
        return "https://www.youtube.com" + parsed.path.rstrip("/")  # a channel's current live stream
    else:
        match = re.match(r"^/(?:live|embed)/([^/?]+)", parsed.path)
        vid = match.group(1) if match else ""
    return f"https://www.youtube.com/watch?v={vid}" if _YOUTUBE_ID.match(vid) else None


def service(url: str) -> str | None:
    """"zoom" or "webex" for a meeting link, None for anything else (feature 004)."""
    if parse_zoom(url):
        return "zoom"
    parsed = urlparse(url.strip())
    if parsed.scheme in ("http", "https") and _WEBEX_HOST.match(parsed.hostname or ""):
        return "webex"
    return None
