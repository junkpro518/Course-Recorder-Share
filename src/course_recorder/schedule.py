"""When each step of a course is due (data-model "Fire times", FR-016, FR-018)."""

from datetime import datetime, timedelta

from . import config as cfg
from .store import Course

# A course without an end is assumed to occupy this long when checking overlaps.
NO_END_BLOCK = timedelta(hours=3)
_ONE_SHOT = ("check", "open", "record")
_FINISHED = ("stopping", "saved", "cancelled")


def timing(c: Course) -> dict[str, timedelta]:
    """Ask/health cadence; dry runs compress them to 2 minutes so they can be watched live."""
    if c.dry_run:
        two = timedelta(minutes=2)
        return {"first_ask": two, "ask_every": two, "health_every": two}
    return {"first_ask": cfg.FIRST_ASK_AFTER, "ask_every": cfg.ASK_EVERY,
            "health_every": cfg.HEALTH_EVERY}


def fire_times(c: Course) -> dict[str, datetime]:
    times = {
        "check": c.start - cfg.CHECK_BEFORE,
        "open": c.start - cfg.OPEN_BEFORE,
        "record": c.start - cfg.RECORD_BEFORE,
    }
    if c.end is None:
        times["ask"] = c.start + timing(c)["first_ask"]
    return times


def due_steps(c: Course, now: datetime) -> list[str]:
    """Steps to run now, in order. Missed one-shot steps are caught up (FR-016)."""
    if c.status in _FINISHED:
        return []
    times = fire_times(c)
    due = [s for s in _ONE_SHOT if s not in c.steps and times[s] <= now]
    if not c.link:  # feature 002: a synced course may still be waiting for its link
        due = [s for s in due if s == "check"]
        if now <= c.start + cfg.LINK_ACCEPT_AFTER_START:
            for name, before in (("link_ask_60", cfg.LINK_ASKS[0]), ("link_ask_25", cfg.LINK_ASKS[1]),
                                 ("link_missing", cfg.LINK_MISSING_ALERT)):
                if name not in c.steps and c.start - before <= now:
                    due.append(name)
        elif "link_expired" not in c.steps:
            due.append("link_expired")
    retry = c.steps.get("check_retry_at")
    if "check" in due and retry and now < datetime.fromisoformat(retry):
        due.remove("check")  # failed check waits for its 2-minute retry (FR-003)
    if c.status == "recording":
        if c.next_health_at is not None and c.next_health_at <= now:
            due.append("health")
        first_ask = times["ask"] if c.end is None else c.end  # FR-008 / FR-026a
        if (c.next_ask_at or first_ask) <= now:
            due.append("ask")
    return due


def short_margin(start: datetime, now: datetime) -> bool:
    """True when a course is added with less than the 20-minute check margin (FR-018)."""
    return start - now < cfg.CHECK_BEFORE


def _span(c: Course) -> tuple[datetime, datetime]:
    return c.start - cfg.CHECK_BEFORE, c.end or c.start + NO_END_BLOCK


def overlaps(a: Course, b: Course) -> bool:
    a0, a1 = _span(a)
    b0, b1 = _span(b)
    return a0 < b1 and b0 < a1


def pick_recorder(course: Course, others: list[Course], preferred: str | None = None) -> str | None:
    """The preferred recorder unless that machine already has an overlapping course, else the
    other one; None when both are taken (feature 003 FR-002, FR-011)."""
    first = preferred or cfg.DEFAULT_RECORDER
    busy = {o.recorder for o in others if o.id != course.id and o.status not in _FINISHED + ("failed",)
            and overlaps(course, o)}
    for r in (first, "mac" if first == "server" else "server"):
        if r not in busy:
            return r
    return None
