import json
import re
from pathlib import Path

import pytest

from course_recorder import webvideo as wv


def raw(**kw):
    base = {"state": "playing", "title": "", "duration": 100.0, "current": 10.0, "sid": 7}
    return json.dumps({**base, **kw})


def fake_eval(monkeypatch, value):
    monkeypatch.setattr(wv, "_eval", lambda js, target, **k: value)


# --- probe result handling -------------------------------------------------------------------

@pytest.mark.parametrize("state", ["playing", "paused", "ended", "signin", "none"])
def test_probe_returns_each_state(monkeypatch, state):
    fake_eval(monkeypatch, raw(state=state, title="Lesson 1"))
    p = wv.probe("helper")
    assert p["state"] == state and p["title"] == "Lesson 1" and p["duration"] == 100.0


def test_probe_gone_browser_is_error(monkeypatch):
    fake_eval(monkeypatch, "gone")
    assert wv.probe("mac")["state"] == "error"


def test_probe_garbage_is_error(monkeypatch):
    fake_eval(monkeypatch, "not json")
    assert wv.probe("mac")["state"] == "error"


def test_probe_network_failure_is_error(monkeypatch):
    def boom(js, target, **k):
        raise OSError("tunnel")
    monkeypatch.setattr(wv, "_eval", boom)
    assert wv.probe("mac")["state"] == "error"


# --- title cleaning ---------------------------------------------------------------------------

@pytest.mark.parametrize("raw_title,clean", [
    ("Lesson 3 - Intro to Python | Academy", "Lesson 3 - Intro to Python"),
    ("الدرس الثالث | أكاديمية", "الدرس الثالث"),
    ("Just a title", "Just a title"),
    ("  spaced   out  ", "spaced out"),
    ("", ""),
    ("Part 1 – Basics — Site", "Part 1 – Basics"),
])
def test_clean_title(raw_title, clean):
    assert wv.clean_title(raw_title) == clean


# --- end detection ----------------------------------------------------------------------------

def test_end_by_ended_flag():
    assert wv.video_ended({"state": "ended", "duration": 100, "current": 100, "sid": 1}, 1)


def test_end_by_time_near_duration():
    assert wv.video_ended({"state": "playing", "duration": 100, "current": 99.6, "sid": 1}, 1)
    assert not wv.video_ended({"state": "playing", "duration": 100, "current": 90, "sid": 1}, 1)


def test_end_by_source_change():
    assert wv.video_ended({"state": "playing", "duration": 50, "current": 1, "sid": 2}, 1)


def test_no_end_when_duration_unknown_and_same_source():
    assert not wv.video_ended({"state": "playing", "duration": 0, "current": 500, "sid": 1}, 1)


def test_safety_limit_past_duration():
    assert wv.over_limit(duration=100, elapsed=100 + 60.1)
    assert not wv.over_limit(duration=100, elapsed=150)
    assert wv.over_limit(duration=3600, elapsed=3600 + 180.1)  # 5 % wins over 60 s
    assert not wv.over_limit(duration=3600, elapsed=3600 + 170)
    assert not wv.over_limit(duration=0, elapsed=99999)  # unknown length: only the stall rule


# --- stall ------------------------------------------------------------------------------------

def test_stall_after_90_seconds_without_progress():
    pr = wv.Progress()
    assert pr.update(10.0, 0) == "ok"
    assert pr.update(10.0, 60) == "ok"
    assert pr.update(10.0, 90) == "stalled"


def test_progress_resets_the_stall_clock():
    pr = wv.Progress()
    pr.update(10.0, 0)
    pr.update(11.0, 80)
    assert pr.update(11.0, 160) == "ok"
    assert pr.update(11.0, 171) == "stalled"


# --- pause → one play press -------------------------------------------------------------------

def test_paused_gets_one_play_press_only(monkeypatch):
    pressed = []
    monkeypatch.setattr(wv, "_eval", lambda js, target, **k: pressed.append(js) or "ok")
    pr = wv.Progress()
    assert wv.press_play_once("helper", pr) is True
    assert wv.press_play_once("helper", pr) is False
    assert len(pressed) == 1


# --- privacy: no address out, nothing typed into a page (FR-010, FR-014) ----------------------

SRC = Path(wv.__file__).read_text()


def test_script_never_returns_the_media_address():
    # the probe reports a hash of the source, never `currentSrc` itself
    probe_js = wv._VIDEO_JS
    assert "hash(" in probe_js
    assert not re.search(r"sid\s*:\s*(v\.)?(currentSrc|src)\b", probe_js)
    assert "location.href" not in probe_js


def test_nothing_is_ever_typed_into_a_page():
    assert "insertText" not in SRC
    assert not re.search(r"\.value\s*=", SRC)
    assert not re.search(r"dispatchKeyEvent[^\n]*\"key\":\s*\"[^f]\"", SRC)  # only the «f» key


def test_no_logging_of_addresses():
    for m in re.finditer(r"log\.\w+\(([^)]*)\)", SRC):
        assert "url" not in m.group(1).lower() and "page" not in m.group(1).lower()


# --- Mac window capture (T029) ----------------------------------------------------------------

from course_recorder import obs  # noqa: E402

WINDOWS = [
    {"name": "[zoom.us] Zoom Meeting", "value": 1},
    {"name": "[Google Chrome] Gmail - Inbox", "value": 2},
    {"name": "[Google Chrome] الدرس الثالث - Chrome", "value": 3},
    {"name": "[Finder] Downloads", "value": 4},
]


def test_web_window_matches_the_video_title():
    assert obs.pick_web_window(WINDOWS, "الدرس الثالث")["value"] == 3


def test_web_window_never_picks_a_meeting_window():
    assert obs.pick_web_window([WINDOWS[0], WINDOWS[3]], "x") is None
    assert obs.pick_web_window(WINDOWS, "")["value"] == 2  # first Chrome window, not Zoom


def test_web_window_unknown_title_falls_back_to_chrome():
    assert obs.pick_web_window(WINDOWS, "لا يوجد")["value"] == 2


# --- find_next (T015): the page decides how it moves ---------------------------------------------

def next_env(monkeypatch, probes, answer):
    """probes: what `probe` returns one by one; answer: what the page script replies."""
    sent = []
    monkeypatch.setattr(wv, "probe", lambda target: probes.pop(0) if len(probes) > 1 else probes[0])
    monkeypatch.setattr(wv, "_eval", lambda js, target, *a, **k: sent.append(js) or answer)
    monkeypatch.setattr(wv.time, "sleep", lambda s: None)
    monkeypatch.setattr(wv.cfg, "WEB_AUTOPLAY_WAIT", 0.05)
    return sent


def vp(sid, state="playing"):
    return {"state": state, "title": "", "duration": 100.0, "current": 1.0, "sid": sid}


def test_autoplay_already_moved_needs_no_click(monkeypatch):
    sent = next_env(monkeypatch, [vp(8)], "none")
    assert wv.find_next("helper", set(), last_sid=7) == "autoplay"
    assert sent == []


def test_a_next_button_or_list_item_is_used(monkeypatch):
    for how in ("button", "list"):
        sent = next_env(monkeypatch, [vp(7, "ended")], how)
        assert wv.find_next("helper", {"https://x.example/1"}, last_sid=7) == how
        assert "https://x.example/1" in sent[0]  # the recorded pages go to the page's own script only


def test_no_control_waits_for_autoplay_then_gives_up(monkeypatch):
    next_env(monkeypatch, [vp(7, "ended")], "none")
    assert wv.find_next("helper", set(), last_sid=7) is None


def test_no_control_but_the_page_moves_by_itself(monkeypatch):
    next_env(monkeypatch, [vp(7, "ended"), vp(7, "ended"), vp(9)], "none")
    monkeypatch.setattr(wv.cfg, "WEB_AUTOPLAY_WAIT", 5)
    assert wv.find_next("helper", set(), last_sid=7) == "autoplay"


def test_the_next_script_only_clicks_and_stays_on_the_same_site():
    js = wv._NEXT_JS
    assert "origin" in js and "same(" in js  # same-site only (spec: no other site)
    assert "insertText" not in js and not re.search(r"\.value\s*=", js)
    assert "التالي" in js and "next" in js and "rel~=next" in js


def test_fullscreen_brings_the_window_to_the_front_first(monkeypatch):
    calls = []
    state = {"fs": False}
    monkeypatch.setattr(wv, "_cdp", lambda t, m, p: calls.append(m) or {})
    monkeypatch.setattr(wv.time, "sleep", lambda s: None)

    evals = []

    def fake_eval(js, target, *a, **k):
        evals.append(js)
        if "requestFullscreen" in js:
            state["fs"] = True
            return "ok"
        return state["fs"]
    monkeypatch.setattr(wv, "_eval", fake_eval)
    assert wv.fullscreen("helper") is True
    assert calls[0] == "Page.bringToFront"
    assert any("::-webkit-media-controls" in c for c in evals)  # the player's own bar is hidden too


def test_the_mac_never_goes_full_screen_the_video_fills_its_own_window(monkeypatch):
    calls, js = [], []
    monkeypatch.setattr(wv, "_cdp", lambda t, m, p: calls.append(m) or {"windowId": 1})
    monkeypatch.setattr(wv, "_eval", lambda code, t, *a, **k: js.append(code) or "ok")
    monkeypatch.setattr(wv.time, "sleep", lambda s: None)
    assert wv.fullscreen("mac") is True
    assert "Page.bringToFront" not in calls and "Input.dispatchKeyEvent" not in calls
    assert "Browser.setWindowBounds" in calls
    assert all("requestFullscreen" not in c for c in js) and "__cr_theater" in js[0]


def test_mac_chrome_opens_on_the_web_profile(monkeypatch):
    ran = []
    monkeypatch.setattr(wv.mac, "run", lambda cmd, *a, **k: ran.append(cmd) or "")
    wv._launch_mac()
    assert "--user-data-dir" in ran[0] and "about:blank" in ran[0]


def test_crop_is_the_browsers_own_bars_in_pixels(monkeypatch):
    monkeypatch.setattr(wv, "_eval", lambda js, t, *a, **k: "[2, 88]")
    assert wv.crop_top_px("mac") == 176
    monkeypatch.setattr(wv, "_eval", lambda js, t, *a, **k: "gone")
    assert wv.crop_top_px("mac") == 0


def test_obs_crop_is_set_only_for_a_single_window(monkeypatch):
    sets = []

    class C:
        def get_video_settings(self):
            return type("V", (), {"base_width": 1920, "base_height": 1080})()

        def get_scene_item_id(self, scene, src):
            return type("I", (), {"scene_item_id": 1})()

        def set_scene_item_transform(self, scene, item, t):
            sets.append(t)

        def set_input_settings(self, *a):
            pass
    monkeypatch.setattr(obs, "windows", lambda c: WINDOWS)
    obs.select_web_window(C(), "الدرس الثالث", 176)
    assert sets[-1]["cropTop"] == 176
    monkeypatch.setattr(obs, "windows", lambda c: [])
    obs.select_web_window(C(), "x", 176)  # no window found → whole application, nothing cut
    assert sets[-1]["cropTop"] == 0


# --- feature 008: the program cards ------------------------------------------------------------

def test_list_programs_returns_only_the_pages_list(monkeypatch):
    monkeypatch.setattr(wv, "_eval", lambda js, target, *a, **k: '["https://x.example/p/1", "https://x.example/p/2"]')
    assert wv.list_programs("helper", wait=0) == ["https://x.example/p/1", "https://x.example/p/2"]


def test_list_programs_survives_a_dead_or_odd_page(monkeypatch):
    for bad in ("gone", "error", "not json", "{}", '[1, null]'):
        monkeypatch.setattr(wv, "_eval", lambda js, target, *a, _b=bad, **k: _b)
        assert wv.list_programs("helper", wait=0) == []


def test_the_probe_carries_a_program_field_and_never_an_address(monkeypatch):
    monkeypatch.setattr(wv, "_eval", lambda *a, **k: "gone")
    assert wv.probe("helper")["program"] == ""


def test_each_new_pause_gets_its_own_press_but_a_stuck_one_only_one():
    pr = wv.Progress()
    assert pr.update(10, 0) == "ok"
    pr.pressed = True  # pressed at this pause
    assert pr.update(10, 5) == "ok" and pr.pressed  # still the same pause: no second press
    assert pr.update(12, 8) == "ok" and not pr.pressed  # it played on: the next pause may be pressed


def test_next_js_prefers_sibling_lessons_over_the_side_menu():
    js = wv._NEXT_JS
    assert "sib.length >= 2" in js and "q.length === mine.length" in js
    assert js.index("const sib") < js.index("a[rel~=next]")  # siblings are tried before the generic rules


def test_play_also_installs_the_resume_after_pause_and_not_when_there_is_no_video(monkeypatch):
    sent = []
    monkeypatch.setattr(wv, "_eval", lambda js, target, **k: sent.append(js) or "ok")
    assert wv.find_and_play("helper") is True
    assert len(sent) == 2 and "addEventListener('pause'" in sent[1] and "!v.ended" in sent[1]
    sent.clear()
    monkeypatch.setattr(wv, "_eval", lambda js, target, **k: sent.append(js) or "none")
    assert wv.find_and_play("helper") is False and len(sent) == 1


def test_list_lessons_looks_again_until_the_list_stops_growing(monkeypatch):
    rounds = iter([[], ["https://x.example/programs/a/b/1"], ["https://x.example/programs/a/b/1", "https://x.example/programs/a/b/2"]]
                  + [["https://x.example/programs/a/b/1", "https://x.example/programs/a/b/2"]] * 5)
    monkeypatch.setattr(wv, "_eval", lambda js, target, *a, **k: json.dumps(next(rounds)))
    monkeypatch.setattr(wv.time, "sleep", lambda s: None)
    assert wv.list_lessons("helper") == ["https://x.example/programs/a/b/1", "https://x.example/programs/a/b/2"]
    assert "aria-expanded" in wv._LESSONS_JS and "scrollTop" in wv._LESSONS_JS  # sections are opened, the page scrolled


def test_list_lessons_gives_nothing_when_the_page_shows_no_lesson(monkeypatch):
    monkeypatch.setattr(wv, "_eval", lambda js, target, *a, **k: "[]")
    monkeypatch.setattr(wv.time, "sleep", lambda s: None)
    t = iter([0, 1, 100])
    monkeypatch.setattr(wv.time, "monotonic", lambda: next(t))
    assert wv.list_lessons("helper", wait=10) == []


def test_lesson_links_match_a_programs_path_that_has_a_prefix_before_it():
    # the real addresses are /app/<school>/programs/<a>/<b>/<c>: the pattern must not be anchored at the start
    assert "/^\\/programs" not in wv._LESSONS_JS and "programs\\/[^\\/]+\\/[^\\/]+)/" in wv._LESSONS_JS
