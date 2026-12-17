import json
from datetime import datetime

import pytest

from course_recorder.config import TZ
from course_recorder.store import Course, Store, new_id, safe_name, transition, unique_name

S = datetime(2026, 10, 20, 18, 0, tzinfo=TZ)


def test_round_trip(tmp_path):
    store = Store(tmp_path / "courses.json")
    c = Course(id=new_id(), name="مقدمة في البرمجة", start=S, end=None, link="https://zoom.us/j/1")
    store.add(c)
    loaded = Store(tmp_path / "courses.json").get(c.id)
    assert loaded == c
    assert loaded.start.tzinfo is not None


def test_save_is_atomic_and_valid_json(tmp_path):
    path = tmp_path / "courses.json"
    store = Store(path)
    store.add(Course(id="a", name="x", start=S, end=None, link="l"))
    assert json.loads(path.read_text())["courses"][0]["id"] == "a"
    assert not list(tmp_path.glob("*.tmp"))


def test_end_must_be_after_start():
    with pytest.raises(ValueError):
        Course(id="a", name="x", start=S, end=S, link="l")


def test_name_length():
    with pytest.raises(ValueError):
        Course(id="a", name="", start=S, end=None, link="l")
    with pytest.raises(ValueError):
        Course(id="a", name="x" * 81, start=S, end=None, link="l")


def test_new_id_is_8_hex():
    i = new_id()
    assert len(i) == 8 and int(i, 16) >= 0


def test_safe_name():
    assert safe_name("دورة/الذكاء\x00الاصطناعي ") == "دورة-الذكاء-الاصطناعي"


def test_unique_name():
    assert unique_name("دورة_2026-10-20", ".mp4", set()) == "دورة_2026-10-20.mp4"
    taken = {"دورة_2026-10-20.mp4", "دورة_2026-10-20_2.mp4"}
    assert unique_name("دورة_2026-10-20", ".mp4", taken) == "دورة_2026-10-20_3.mp4"


def test_transitions():
    c = Course(id="a", name="x", start=S, end=None, link="l")
    transition(c, "checking")
    transition(c, "ready")
    transition(c, "opening")
    transition(c, "recording")
    with pytest.raises(ValueError):
        transition(c, "cancelled")  # only before recording
    transition(c, "stopping")
    transition(c, "saved")


def test_failed_check_can_still_open():
    c = Course(id="a", name="x", start=S, end=None, link="l")
    transition(c, "checking")
    transition(c, "failed")
    transition(c, "opening")


def test_link_not_in_repr():
    c = Course(id="a", name="x", start=S, end=None, link="https://zoom.us/j/1?pwd=secret")
    assert "secret" not in repr(c)


def test_youtube_fields_default_off_and_survive_a_round_trip():
    from datetime import datetime
    from course_recorder.config import TZ
    c = Course(id="y1", name="دورة", start=datetime(2026, 11, 20, 20, 0, tzinfo=TZ), end=None, link="L")
    assert c.youtube == "" and c.via_youtube is False
    c.youtube, c.via_youtube = "https://www.youtube.com/watch?v=dQw4w9WgXcQ", True
    back = Course.from_dict(c.to_dict())
    assert back.youtube == c.youtube and back.via_youtube is True
    assert "dQw4w9WgXcQ" not in repr(c)  # like the meeting link, never printed
