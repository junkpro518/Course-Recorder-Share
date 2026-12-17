"""The Course record and its JSON store (data-model.md)."""

import fcntl
import json
import os
from contextlib import contextmanager
import re
import secrets
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

STATUSES = (
    "scheduled", "checking", "ready", "opening", "recording",
    "stopping", "saved", "failed", "cancelled",
)
ACTIVE = ("opening", "recording", "stopping")

# Allowed status changes; see data-model "Status transitions".
_ALLOWED = {
    "scheduled": {"checking", "opening", "cancelled", "failed"},
    "checking": {"checking", "ready", "opening", "failed", "cancelled"},
    "ready": {"checking", "opening", "cancelled", "failed"},
    "failed": {"checking", "ready", "opening", "stopping", "cancelled"},
    "opening": {"recording", "failed"},
    "recording": {"stopping", "failed"},
    "stopping": {"saved", "failed"},
    "saved": set(),
    "cancelled": set(),
}

_DATETIME_FIELDS = ("start", "end", "next_ask_at", "next_health_at", "lost_since", "server_silent_since")


@dataclass
class Course:
    id: str
    name: str
    start: datetime
    end: datetime | None
    link: str = field(repr=False)  # never logged or sent to Telegram
    dry_run: bool = False
    status: str = "scheduled"
    steps: dict = field(default_factory=dict)
    next_ask_at: datetime | None = None
    next_health_at: datetime | None = None
    recording: dict | None = None
    joined_via: str = "zoom"  # zoom | browser
    late_notified: bool = False
    admitted: bool = False  # has been seen inside the meeting at least once
    lost_since: datetime | None = None  # first moment the Mac was seen outside the meeting
    silent_checks: int = 0  # consecutive health checks with no meeting audio
    reminder_event_id: str | None = None
    source: str = "claude"  # claude | reminder (feature 002)
    occurrence_date: str | None = None  # with reminder_event_id: identity of a synced course
    link_ask_ids: list = field(default_factory=list)  # Telegram ids of "send the link" messages
    detached: bool = False  # restored by the user after a cancel; sync leaves it alone
    recorder: str = "mac"  # server (HelpServer) | mac — feature 003; never switches back
    server_silent_since: datetime | None = None  # first failed HelpServer watch while recording
    youtube: str = field(default="", repr=False)  # the same course live on YouTube (FR-015); never logged
    via_youtube: bool = False  # HelpServer left Zoom for the YouTube stream

    def __post_init__(self):
        if not 1 <= len(self.name) <= 80:
            raise ValueError("name must be 1–80 characters")
        if self.end is not None and self.end <= self.start:
            raise ValueError("end must be after start")
        if self.status not in STATUSES:
            raise ValueError(f"unknown status {self.status}")
        if self.source not in ("claude", "reminder"):
            raise ValueError(f"unknown source {self.source}")
        if not self.link and self.source != "reminder":
            raise ValueError("link required")
        if self.recorder not in ("server", "mac"):
            raise ValueError(f"unknown recorder {self.recorder}")
        if self.joined_via not in ("zoom", "browser"):
            raise ValueError(f"unknown joined_via {self.joined_via}")

    def to_dict(self) -> dict:
        d = asdict(self)
        for k in _DATETIME_FIELDS:
            if d[k] is not None:
                d[k] = d[k].isoformat()
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Course":
        d = dict(d)
        for k in _DATETIME_FIELDS:
            if d.get(k):
                d[k] = datetime.fromisoformat(d[k])
        return cls(**d)


def transition(course: Course, new: str) -> None:
    if new not in _ALLOWED[course.status]:
        raise ValueError(f"cannot go from {course.status} to {new}")
    course.status = new


def new_id() -> str:
    return secrets.token_hex(4)


def safe_name(name: str) -> str:
    """Make a course name usable as a file name (keeps Arabic)."""
    cleaned = re.sub(r"[/\\:\x00-\x1f]+", "-", name).strip(" -.")
    return cleaned[:80] or "course"


def unique_name(base: str, ext: str, taken: set[str]) -> str:
    candidate, n = f"{base}{ext}", 2
    while candidate in taken:
        candidate, n = f"{base}_{n}{ext}", n + 1
    return candidate


class Store:
    def __init__(self, path: Path):
        self.path = path

    def all(self) -> list[Course]:
        if not self.path.exists():
            return []
        return [Course.from_dict(d) for d in json.loads(self.path.read_text())["courses"]]

    def get(self, course_id: str) -> Course | None:
        return next((c for c in self.all() if c.id == course_id), None)

    def save_all(self, courses: list[Course]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"courses": [c.to_dict() for c in courses]},
                                  ensure_ascii=False, indent=1))
        os.chmod(tmp, 0o600)  # holds meeting links
        os.replace(tmp, self.path)

    @contextmanager
    def _lock(self):
        """The daemon and the CLI both write; serialise read-modify-write."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path.with_suffix(".lock"), "w") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            yield

    def add(self, course: Course) -> None:
        with self._lock():
            self.save_all(self.all() + [course])

    def put(self, course: Course, restore: bool = False) -> None:
        """Save one course. A cancel made meanwhile is never overwritten, unless this save is the
        user's explicit restore."""
        with self._lock():
            courses = self.all()
            for i, c in enumerate(courses):
                if c.id == course.id:
                    if not restore and c.status == "cancelled" and course.status in ("scheduled", "checking", "ready", "failed"):
                        course.status = "cancelled"
                    courses[i] = course
            self.save_all(courses)
