"""Turn Reminder-bot occurrences into course actions (feature 002). Pure: no I/O."""

import re
from datetime import datetime, timedelta
from urllib.parse import urlparse

from . import config as cfg
from .links import parse_youtube
from .schedule import overlaps, pick_recorder
from .store import Course, new_id

_URL = re.compile(r"https?://[^\s<>\"']+")
_MEETING_HOST = re.compile(r"(^|\.)(zoom\.us|teams\.microsoft\.com|teams\.live\.com|meet\.google\.com|"
                           r"webex\.com)$")
_END = re.compile(r"(?:النهاية|end)\s*[:：]?\s*(\d{1,2}):(\d{2})", re.I)
_PRE_ACTIVE = ("scheduled", "checking", "ready", "failed")
_INACTIVE = ("saved", "cancelled", "failed")


def parse_notes(notes: str | None, start: datetime) -> tuple[str, datetime | None]:
    """First URL in the notes, and an end time written as «النهاية 22:00» / "end 22:00"."""
    if not notes:
        return "", None
    # Only meeting links count: notes often also hold group-chat or course-site links.
    link = next((u for u in (m.rstrip(").,،؛;!؟?»") for m in _URL.findall(notes))
                 if _MEETING_HOST.search(urlparse(u).hostname or "")), "")
    end = None
    if e := _END.search(notes):
        end = start.replace(hour=int(e.group(1)), minute=int(e.group(2)), second=0, microsecond=0)
        if end <= start:
            end += timedelta(days=1)
    return link, end


def parse_youtube_notes(notes: str | None) -> str:
    """The first YouTube link in the notes, in its plain watch form (FR-015); "" when there is none."""
    return next((y for y in (parse_youtube(m.rstrip(").,،؛;!؟?»")) for m in _URL.findall(notes or "")) if y), "")


def plan_sync(items: list[dict], courses: list[Course], now: datetime) -> list[dict]:
    """Compare upcoming reminder occurrences with known courses and say what to do."""
    actions = []
    wanted = []
    for it in items:
        if (it.get("category") or {}).get("name") != cfg.COURSES_CATEGORY:
            continue
        key = (it["id"], it["occurrence_date"])
        if it.get("all_day") or not it.get("time"):
            actions.append({"kind": "needs_time", "key": key, "name": it["title"]})
            continue
        at = datetime.fromisoformat(it["at"])
        if not now <= at <= now + cfg.SYNC_WINDOW:
            continue
        wanted.append((key, it, at))

    synced = {(c.reminder_event_id, c.occurrence_date): c for c in courses if c.source == "reminder"}
    present = {key for key, _, _ in wanted}
    consumed = set()

    for key, it, at in wanted:
        link, end = parse_notes(it.get("notes"), at)
        youtube = parse_youtube_notes(it.get("notes"))
        existing = synced.get(key)
        if existing is None:
            # A one-off reminder whose time moved to another day keeps its event id.
            existing = next((c for k, c in synced.items() if k[0] == key[0] and k not in present
                             and k not in consumed and c.status in _PRE_ACTIVE and not c.detached
                             and c.start > now), None)
            if existing is not None:
                consumed.add((existing.reminder_event_id, existing.occurrence_date))
        if existing is not None:
            if existing.detached or existing.status == "cancelled" or existing.status not in _PRE_ACTIVE:
                continue
            if existing.start != at or existing.end != end or existing.occurrence_date != key[1]:
                actions.append({"kind": "reschedule", "course_id": existing.id, "start": at,
                                "end": end, "occurrence_date": key[1]})
            if link and link != existing.link:
                actions.append({"kind": "link", "course_id": existing.id, "link": link})
            if youtube and youtube != existing.youtube:
                actions.append({"kind": "youtube", "course_id": existing.id, "youtube": youtube})
            continue
        course = Course(id=new_id(), name=it["title"][:80].strip() or "دورة", start=at, end=end,
                        link=link, youtube=youtube, source="reminder", reminder_event_id=key[0],
                        occurrence_date=key[1])
        clash = next((c for c in courses if c.status not in _INACTIVE and overlaps(course, c)), None)
        recorder = pick_recorder(course, courses)
        if recorder is None:
            actions.append({"kind": "overlap", "key": key, "name": course.name, "with_name": clash.name})
        else:
            course.recorder = recorder
            actions.append({"kind": "add", "course": course, "with_name": clash.name if clash else None})
            courses = courses + [course]

    for key, c in synced.items():
        if (key not in present and key not in consumed and not c.detached
                and c.status in _PRE_ACTIVE and c.start > now):
            actions.append({"kind": "cancel", "course_id": c.id})
    return actions
