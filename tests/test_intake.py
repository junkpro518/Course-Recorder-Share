from datetime import datetime, timedelta

from course_recorder.config import TZ
from course_recorder.intake import parse_notes, plan_sync
from course_recorder.store import Course

NOW = datetime(2026, 10, 15, 12, 0, tzinfo=TZ)
H = timedelta(hours=1)


def item(id_="e1", title="دورة البرمجة", at=NOW + 5 * H, notes="https://zoom.us/j/123456789?pwd=x",
         category="الدورات", all_day=False):
    return {"id": id_, "title": title, "at": at.isoformat(), "occurrence_date": at.date().isoformat(),
            "notes": notes, "all_day": all_day, "time": None if all_day else at.strftime("%H:%M"),
            "category": {"name": category, "emoji": "🎥"} if category else None}


def synced(it, **kw):
    at = datetime.fromisoformat(it["at"])
    base = dict(id="c1", name=it["title"], start=at, end=None, link="L", source="reminder",
                reminder_event_id=it["id"], occurrence_date=it["occurrence_date"])
    base.update(kw)
    return Course(**base)


def test_parse_notes_link_and_end():
    link, end = parse_notes("الرابط: https://us06web.zoom.us/j/111222333?pwd=ab). النهاية 22:30",
                            datetime(2026, 10, 16, 20, 0, tzinfo=TZ))
    assert link == "https://us06web.zoom.us/j/111222333?pwd=ab"
    assert end == datetime(2026, 10, 16, 22, 30, tzinfo=TZ)


def test_parse_notes_end_after_midnight_and_english():
    _, end = parse_notes("end 00:30", datetime(2026, 10, 16, 22, 0, tzinfo=TZ))
    assert end == datetime(2026, 10, 17, 0, 30, tzinfo=TZ)


def test_parse_notes_empty():
    assert parse_notes(None, NOW) == ("", None)


def test_new_item_in_category_is_added():
    actions = plan_sync([item()], [], NOW)
    assert [a["kind"] for a in actions] == ["add"]
    c = actions[0]["course"]
    assert c.name == "دورة البرمجة" and c.link.startswith("https://zoom.us") and c.source == "reminder"


def test_other_category_ignored_and_window():
    assert plan_sync([item(category="عمل")], [], NOW) == []
    assert plan_sync([item(at=NOW + 8 * 24 * H)], [], NOW) == []


def test_all_day_asks_for_time():
    assert [a["kind"] for a in plan_sync([item(all_day=True)], [], NOW)] == ["needs_time"]


def test_missing_link_still_added():
    c = plan_sync([item(notes=None)], [], NOW)[0]["course"]
    assert c.link == ""


def test_already_synced_is_not_duplicated():
    it = item()
    assert plan_sync([it], [synced(it, link=it["notes"])], NOW) == []


def test_time_change_reschedules():
    it = item()
    old = synced(item(at=NOW + 4 * H), link=it["notes"])
    kinds = [a["kind"] for a in plan_sync([it], [old], NOW)]
    assert kinds == ["reschedule"]


def test_link_change_updates():
    it = item(notes="https://zoom.us/j/999888777")
    actions = plan_sync([it], [synced(it, link="https://zoom.us/j/123456789?pwd=x")], NOW)
    assert actions == [{"kind": "link", "course_id": "c1", "link": "https://zoom.us/j/999888777"}]


def test_disappeared_before_start_is_cancelled():
    old = synced(item())
    assert [a["kind"] for a in plan_sync([], [old], NOW)] == ["cancel"]


def test_disappeared_after_start_or_active_is_kept():
    gone = synced(item(at=NOW - H))
    active = synced(item(), status="recording")
    detached = synced(item(), detached=True)
    assert plan_sync([], [gone, active, detached], NOW) == []


def test_overlap_goes_to_the_other_recorder_then_refused():
    existing = Course(id="x", name="ثانية", start=NOW + 5 * H, end=NOW + 7 * H, link="L")
    actions = plan_sync([item()], [existing], NOW)
    assert [a["kind"] for a in actions] == ["add"] and actions[0]["with_name"] == "ثانية"
    assert actions[0]["course"].recorder != existing.recorder  # feature 003 FR-002
    other = Course(id="y", name="ثالثة", start=NOW + 5 * H, end=NOW + 7 * H, link="L",
                   recorder="server" if existing.recorder == "mac" else "mac")
    assert [a["kind"] for a in plan_sync([item()], [existing, other], NOW)] == ["overlap"]


def test_only_meeting_links_are_taken():
    notes = "انضم للجروب https://t.me/abc ونزّل من https://files.example/x"
    assert parse_notes(notes, NOW)[0] == ""
    notes += " والرابط https://us02web.zoom.us/j/123456789?pwd=z"
    assert parse_notes(notes, NOW)[0] == "https://us02web.zoom.us/j/123456789?pwd=z"
    assert parse_notes("https://teams.microsoft.com/l/meetup-join/xyz", NOW)[0].startswith("https://teams")


YT = "https://youtu.be/dQw4w9WgXcQ"


def test_youtube_link_in_the_notes_is_kept_apart_from_the_meeting_link():
    from course_recorder.intake import parse_youtube_notes
    notes = f"النهاية 21:30\nhttps://zoom.us/j/123456789?pwd=x\n{YT}"
    assert parse_notes(notes, NOW + 5 * H)[0].startswith("https://zoom.us/")
    assert parse_youtube_notes(notes) == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    assert parse_youtube_notes("https://zoom.us/j/123456789") == "" and parse_youtube_notes(None) == ""


def test_new_item_carries_its_youtube_link_and_a_later_one_is_added():
    first = plan_sync([item(notes=f"https://zoom.us/j/123456789?pwd=x {YT}")], [], NOW)
    assert first[0]["course"].youtube == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    it = item(notes=f"https://zoom.us/j/123456789?pwd=x {YT}")
    later = plan_sync([it], [synced(it, link="https://zoom.us/j/123456789?pwd=x")], NOW)
    assert later == [{"kind": "youtube", "course_id": "c1", "youtube": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"}]
