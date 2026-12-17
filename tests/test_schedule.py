from datetime import datetime, timedelta

from course_recorder.config import TZ
from course_recorder.schedule import due_steps, fire_times, overlaps, short_margin
from course_recorder.store import Course

S = datetime(2026, 10, 20, 18, 0, tzinfo=TZ)
M = timedelta(minutes=1)


def course(**kw):
    base = dict(id="c1", name="دورة", start=S, end=S + 120 * M, link="https://zoom.us/j/1")
    base.update(kw)
    return Course(**base)


def test_fire_times_with_end():
    t = fire_times(course())
    assert t == {"check": S - 20 * M, "open": S - 10 * M, "record": S - 5 * M}


def test_fire_times_without_end_adds_first_ask():
    t = fire_times(course(end=None))
    assert t["ask"] == S + 60 * M


def test_nothing_due_early():
    assert due_steps(course(), S - 21 * M) == []


def test_steps_become_due_in_order():
    c = course()
    assert due_steps(c, S - 20 * M) == ["check"]
    c.steps["check"] = {"done_at": (S - 20 * M).isoformat(), "ok": True}
    assert due_steps(c, S - 10 * M) == ["open"]


def test_catch_up_runs_missed_steps_together():
    # Scheduler was down from S-25 to S-2: check, open and record all run now (FR-016).
    assert due_steps(course(), S - 2 * M) == ["check", "open", "record"]


def test_open_and_record_never_skipped_after_failed_check():
    c = course(status="failed")
    c.steps["check"] = {"done_at": (S - 20 * M).isoformat(), "ok": False}
    assert due_steps(c, S - 10 * M) == ["open"]


def test_finished_courses_have_nothing_due():
    for status in ("saved", "cancelled", "stopping"):
        assert due_steps(course(status=status), S + 10 * M) == []


def test_ask_only_without_end_and_while_recording():
    c = course(end=None, status="recording")
    for s in ("check", "open", "record"):
        c.steps[s] = {"done_at": S.isoformat(), "ok": True}
    assert "ask" not in due_steps(c, S + 59 * M)
    assert "ask" in due_steps(c, S + 60 * M)
    c.next_ask_at = S + 70 * M
    assert "ask" not in due_steps(c, S + 65 * M)
    assert "ask" in due_steps(c, S + 70 * M)
    with_end = course(status="recording")
    assert "ask" not in due_steps(with_end, S + 90 * M)


def test_health_due_while_recording():
    c = course(status="recording", next_health_at=S + 5 * M)
    for s in ("check", "open", "record"):
        c.steps[s] = {"done_at": S.isoformat(), "ok": True}
    assert due_steps(c, S + 4 * M) == []
    assert due_steps(c, S + 5 * M) == ["health"]


def test_short_margin():
    assert short_margin(S, S - 19 * M)
    assert not short_margin(S, S - 21 * M)


def test_overlap():
    a = course(id="a")
    assert overlaps(a, course(id="b", start=S + 60 * M, end=S + 90 * M))
    assert not overlaps(a, course(id="b", start=S + 180 * M, end=S + 240 * M))
    # A course without an end blocks 3 hours.
    assert overlaps(course(id="a", end=None), course(id="b", start=S + 170 * M, end=S + 200 * M))


def test_failed_check_waits_for_retry():
    c = course()
    c.steps["check_retry_at"] = (S - 18 * M).isoformat()
    assert "check" not in due_steps(c, S - 19 * M)
    assert "check" in due_steps(c, S - 18 * M)


def test_dry_run_compresses_ask():
    c = course(end=None, dry_run=True)
    assert fire_times(c)["ask"] == S + 2 * M


def test_missing_link_holds_open_and_asks():
    c = course(link="", source="reminder")
    assert due_steps(c, S - 61 * M) == []
    assert due_steps(c, S - 60 * M) == ["link_ask_60"]
    c.steps["link_ask_60"] = {}
    assert due_steps(c, S - 20 * M) == ["check", "link_ask_25"]
    c.steps.update({"check": {}, "link_ask_25": {}})
    assert due_steps(c, S - 10 * M) == ["link_missing"]
    c.steps["link_missing"] = {}
    assert due_steps(c, S + 5 * M) == []
    assert due_steps(c, S + 11 * M) == ["link_expired"]


def test_late_link_catches_up_open_and_record():
    c = course(link="", source="reminder")
    c.steps.update({"check": {}, "link_ask_60": {}, "link_ask_25": {}, "link_missing": {}})
    c.link = "https://zoom.us/j/123456789"
    assert due_steps(c, S + 3 * M) == ["open", "record"]
