"""Daemon decisions with the Mac, OBS and Telegram replaced by fakes."""

from contextlib import contextmanager
from datetime import datetime, timedelta

import pytest

from course_recorder import daemon
from course_recorder.config import TZ
from course_recorder.store import Course, Store

S = datetime(2026, 10, 20, 18, 0, tzinfo=TZ)
M = timedelta(minutes=1)


class Fake:
    def __init__(self):
        self.sent, self.calls = [], []
        self.now = S
        self.state = "in"
        self.problems = []
        self.meeting_window = False
        self.web = "joined"
        self.web_state = "in"
        self.segments = ["/Users/macuser/Movies/CourseRecorder/2026-10-20 17-55-00.mkv"]


@pytest.fixture
def fake(monkeypatch):
    f = Fake()

    @contextmanager
    def connect():
        yield object()

    monkeypatch.setattr(daemon, "now", lambda: f.now)
    monkeypatch.setattr(daemon, "notify", lambda text, photo=None, buttons=None: f.sent.append((text, buttons)))
    monkeypatch.setattr(daemon, "snap", lambda c=None: None)
    monkeypatch.setattr(daemon, "readiness_problems", lambda: list(f.problems))
    monkeypatch.setattr(daemon.time, "sleep", lambda s: None)
    monkeypatch.setattr(daemon.obs, "connect", connect)
    monkeypatch.setattr(daemon.obs, "ensure_window_capture", lambda *a: False)
    for name in ("ensure_scene", "select_meeting_window", "start", "switch_to_browser"):
        monkeypatch.setattr(daemon.obs, name, lambda *a, n=name: f.calls.append(n))
    monkeypatch.setattr(daemon.obs, "is_recording", lambda c: True)
    monkeypatch.setattr(daemon.obs, "stop", lambda c: "/Users/macuser/Movies/CourseRecorder/raw.mkv")
    monkeypatch.setattr(daemon.mac, "reachable", lambda: True)
    monkeypatch.setattr(daemon.mac, "zoom_state", lambda: f.state)
    monkeypatch.setattr(daemon.mac, "in_meeting", lambda: f.state == "in")
    monkeypatch.setattr(daemon.webjoin, "join", lambda link, name, timeout=90, target="mac": f.calls.append("webjoin") or f.web)
    monkeypatch.setattr(daemon.webjoin, "state", lambda target="mac", link="": f.web_state)
    monkeypatch.setattr(daemon.webjoin, "leave_and_close", lambda target="mac", link="": f.calls.append("web_leave"))
    for name in ("open_meeting", "keep_awake", "focus",
                 "dismiss_zoom_popups", "launch_obs"):
        monkeypatch.setattr(daemon.mac, name, lambda *a, n=name: f.calls.append(n) or True)
    monkeypatch.setattr(daemon.mac, "list_dir", lambda p: set())
    monkeypatch.setattr(daemon.mac, "recent_recordings", lambda folder, since: list(f.segments))
    monkeypatch.setattr(daemon.mac, "rename", lambda a, b: f.calls.append(("rename", b)))
    monkeypatch.setattr(daemon, "try_pull", lambda c: f.calls.append("pull"))
    monkeypatch.setattr(daemon.mac, "quit_recording_apps", lambda: f.calls.append("quit_apps"))
    monkeypatch.setattr(daemon.obs, "audio_peak", lambda s=10: 0.5)
    monkeypatch.setattr(daemon.mac, "unminimize_meeting", lambda: False)
    monkeypatch.setattr(daemon.mac, "has_meeting_window", lambda: f.meeting_window)
    # never touch the real Mac from tests
    monkeypatch.setattr(daemon.mac, "run", lambda *a, **k: (_ for _ in ()).throw(AssertionError("real Mac call")))
    for name, value in (("sleep_disabled", True), ("set_sleep_disabled", True), ("ensure_record_dir", None),
                        ("unlocked", True), ("on_ac", True), ("free_gb", 50.0), ("host_name", ""),
                        ("prejoin_prompt", ""), ("set_speaker_view", True), ("ensure_muted", "muted"),
                        ("leave_meeting", None), ("output_volume", (50, False)),
                        ("set_output_volume", None)):
        monkeypatch.setattr(daemon.mac, name, lambda *a, v=value: v, raising=False)
    monkeypatch.setattr(daemon.mac, "pass_preview", lambda: f.calls.append("preview") or "Join")
    return f


def recording_course(**kw):
    base = dict(id="c1", name="دورة", start=S, end=S + 60 * M, link="L", status="recording",
                admitted=True)
    base.update(kw)
    return Course(**base)


def test_check_alerts_once_retries_then_recovers(fake):
    c = Course(id="c1", name="دورة", start=S, end=None, link="L")
    fake.now, fake.problems = S - 20 * M, ["unreachable"]
    daemon.do_check(c)
    assert c.status == "failed" and "check" not in c.steps
    assert c.steps["check_retry_at"] == (S - 18 * M).isoformat()
    daemon.do_check(c)
    assert len(fake.sent) == 1 and "نايم" in fake.sent[0][0]
    fake.problems = []
    daemon.do_check(c)
    assert c.status == "ready" and c.steps["check"]["ok"]
    assert "✅" in fake.sent[-1][0]


def test_check_gives_up_near_start_but_open_still_runs(fake):
    c = Course(id="c1", name="دورة", start=S, end=None, link="L")
    fake.now, fake.problems = S - 6 * M, ["locked"]
    daemon.do_check(c)
    assert c.steps["check"]["ok"] is False
    daemon.do_open(c)
    assert c.status == "opening" and "open_meeting" in fake.calls


def test_host_ended_stops_and_saves(fake):
    c = recording_course(end=None)
    fake.state = "ended"
    daemon.watch(c)
    assert c.status == "stopping" and "pull" in fake.calls
    assert any("🏁" in t for t, _ in fake.sent)
    assert c.recording["segments"] == ["/Users/macuser/Movies/CourseRecorder/دورة_2026-10-20.mkv"]


def test_several_segments_are_named_in_order(fake):
    c = recording_course(end=None)
    fake.segments = ["/x/a.mkv", "/x/b.mkv"]
    fake.state = "ended"
    daemon.watch(c)
    assert [p.rsplit("/", 1)[1] for p in c.recording["segments"]] == ["دورة_2026-10-20_جزء1.mkv",
                                                                       "دورة_2026-10-20_جزء2.mkv"]


def test_stop_waits_for_offline_mac(fake, monkeypatch):
    c = recording_course()

    @contextmanager
    def broken():
        raise OSError("no route")
        yield

    monkeypatch.setattr(daemon.obs, "connect", broken)
    monkeypatch.setattr(daemon.mac, "reachable", lambda: False)
    daemon.stop_and_save(c, "stop")
    assert c.status == "stopping" and c.recording["stop_pending"]
    assert any("مو متصل" in t for t, _ in fake.sent)


def test_after_announced_end_it_asks_instead_of_stopping(fake):
    from course_recorder.schedule import due_steps
    c = recording_course(next_health_at=S + 90 * M)
    for k in ("check", "open", "record"):
        c.steps[k] = {}
    assert "ask" not in due_steps(c, S + 59 * M)
    assert "ask" in due_steps(c, S + 61 * M)
    fake.now = S + 61 * M
    daemon.do_ask(c)
    text, buttons = fake.sent[-1]
    assert "عدّت وقت نهايتها" in text and buttons and c.status == "recording"


def test_removed_rejoins_in_browser_once(fake):
    c = recording_course()
    fake.state = "removed"
    daemon.watch(c)
    assert c.joined_via == "browser"
    assert "webjoin" in fake.calls and "switch_to_browser" in fake.calls
    assert any("↩️" in t for t, _ in fake.sent)


def test_dropped_reopens_zoom(fake):
    c = recording_course()
    fake.state = "dropped"
    daemon.watch(c)
    assert "open_meeting" in fake.calls and c.status == "recording"


def test_unknown_sends_buttons(fake):
    c = recording_course()
    fake.state = "unknown"
    daemon.watch(c)
    text, buttons = fake.sent[-1]
    assert "❓" in text and buttons == [("أوقف", "stop:c1"), ("ادخل من جديد", "rejoin:c1")]


def test_lost_more_than_5_minutes_stops_partial(fake):
    c = recording_course()
    fake.state = "dropped"
    daemon.watch(c)
    fake.now = S + 6 * M
    daemon.watch(c)
    assert c.status == "stopping" and c.recording["partial"]


def test_waiting_room_retries_then_gives_up(fake):
    c = recording_course(admitted=False)
    fake.state, fake.now = "unknown", S - 4 * M
    daemon.watch(c)
    assert "open_meeting" in fake.calls and not any("غرفة انتظار" in t for t, _ in fake.sent)
    fake.now = S + 1 * M
    daemon.watch(c)
    assert any("غرفة انتظار" in t for t, _ in fake.sent)
    fake.now = S + 11 * M
    daemon.watch(c)
    assert c.status == "stopping"


def test_stale_button_press(fake, tmp_path, monkeypatch):
    store = Store(tmp_path / "c.json")
    store.add(recording_course(status="saved"))
    answers = []
    monkeypatch.setattr(daemon.telegram, "answer_callback", lambda cid, text: answers.append(text))
    daemon.handle_press(store, "q1", "stop:c1")
    assert answers == ["التسجيل واقف من قبل."]


def test_continue_press_pushes_next_ask(fake, tmp_path, monkeypatch):
    store = Store(tmp_path / "c.json")
    store.add(recording_course(end=None))
    monkeypatch.setattr(daemon.telegram, "answer_callback", lambda cid, text: None)
    daemon.handle_press(store, "q1", "continue:c1")
    assert store.get("c1").next_ask_at == S + 10 * M


def _make_video(path, audio: str):
    import subprocess
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=10",
                    "-f", "lavfi", "-i", audio, "-t", "5", "-c:v", "libx264", "-c:a", "aac", str(path)],
                   check=True)


def test_verify_real_file(tmp_path):
    good = tmp_path / "good.mp4"
    _make_video(good, "sine=frequency=440")
    c = recording_course(steps={"record_started_at": S.isoformat()},
                         recording={"stopped_at": (S + 5 * timedelta(seconds=1)).isoformat()})
    r = daemon.verify(good, c)
    assert r["verified"], r["problems"]
    silent = tmp_path / "silent.mp4"
    _make_video(silent, "anullsrc")
    assert "الصوت صامت" in daemon.verify(silent, c)["problems"]


def test_join_concatenates_segments(tmp_path):
    a, b = tmp_path / "a b.mkv", tmp_path / "b'.mkv"
    _make_video(a, "sine=frequency=440")
    _make_video(b, "sine=frequency=660")
    out = tmp_path / "out.mp4"
    daemon.join([a, b], out)
    import json, subprocess
    d = float(json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                         "-of", "json", str(out)], capture_output=True, text=True).stdout)["format"]["duration"])
    assert 9.5 < d < 10.5


def test_two_source_join_converts_only_the_odd_part(tmp_path, monkeypatch):
    """A 2-hour HelpServer recording plus 14 s from the Mac (2026-10-27): only the Mac part is
    re-encoded to HelpServer's format, then everything is joined losslessly."""
    import json, subprocess
    srv = tmp_path / "server-part-1-000.mkv"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=640x360:rate=15",
                    "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000", "-t", "5", "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-ac", "2", str(srv)], check=True)
    mac = tmp_path / "mac.mkv"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=30",
                    "-f", "lavfi", "-i", "sine=frequency=660:sample_rate=44100", "-t", "3", "-c:v", "libx264",
                    "-c:a", "aac", "-ac", "1", str(mac)], check=True)
    runs = []
    real = subprocess.run
    monkeypatch.setattr(daemon.subprocess, "run", lambda cmd, **k: runs.append(cmd) or real(cmd, **k))
    out = tmp_path / "out.mp4"
    daemon.join([srv, mac], out, reencode=True)
    encodes = [c for c in runs if c[0] == "ffmpeg" and "libx264" in c]
    assert len(encodes) == 1 and str(mac) in encodes[0]  # the server part is never re-encoded
    info = json.loads(real(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=width,height",
                            "-of", "json", str(out)], capture_output=True, text=True).stdout)
    assert 7.5 < float(info["format"]["duration"]) < 8.5
    assert {(s.get("width"), s.get("height")) for s in info["streams"] if s.get("width")} == {(640, 360)}
    assert real(["ffmpeg", "-v", "error", "-i", str(out), "-f", "null", "-"],
                capture_output=True, text=True).stderr == ""
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted([srv.name, mac.name, out.name])


def test_trimmed_mac_part_loses_only_the_repeated_seconds(tmp_path):
    """FR-004f: a Mac part of the same format is still cut exactly where HelpServer's coverage ends."""
    import json, subprocess
    a, b = tmp_path / "a.mkv", tmp_path / "b.mkv"
    _make_video(a, "sine=frequency=440")
    _make_video(b, "sine=frequency=660")
    out = tmp_path / "out.mp4"
    daemon.join([a, b], out, reencode=True, trims={1: 2.0})
    d = float(json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                         "-of", "json", str(out)], capture_output=True, text=True).stdout)["format"]["duration"])
    assert 7.5 < d < 8.6  # 5 s + (5 s - 2 s)


def test_watch_while_opening_only_handles_admission(fake, monkeypatch):
    calls = []
    monkeypatch.setattr(daemon.mac, "set_speaker_view", lambda: calls.append("speaker") or True)
    monkeypatch.setattr(daemon.mac, "ensure_muted", lambda: "fixed")
    c = recording_course(status="opening", admitted=False)
    fake.state, fake.now = "ended", S - 6 * M
    daemon.watch(c)
    assert c.status == "opening"  # nothing to stop before recording
    fake.state = "in"
    daemon.watch(c)
    assert c.admitted and calls == ["speaker"]
    assert any("كتمته" in t for t, _ in fake.sent)


def test_sleep_shortcut_turned_on_and_restored(fake, monkeypatch):
    state = {"disabled": False}
    monkeypatch.setattr(daemon.mac, "sleep_disabled", lambda: state["disabled"])

    def set_sleep(want):
        state["disabled"] = want
        return True

    monkeypatch.setattr(daemon.mac, "set_sleep_disabled", set_sleep)
    monkeypatch.setattr(daemon.mac, "ensure_record_dir", lambda: None)
    c = Course(id="c1", name="دورة", start=S, end=None, link="L", status="ready")
    daemon.do_open(c)
    assert state["disabled"] and c.steps["sleep_toggled"]
    c.status, c.admitted = "recording", True
    fake.state = "ended"
    daemon.watch(c)
    assert state["disabled"] is False


def test_sleep_shortcut_left_alone_when_user_had_it_on(fake, monkeypatch):
    calls = []
    monkeypatch.setattr(daemon.mac, "sleep_disabled", lambda: True)
    monkeypatch.setattr(daemon.mac, "set_sleep_disabled", lambda want: calls.append(want) or True)
    monkeypatch.setattr(daemon.mac, "ensure_record_dir", lambda: None)
    c = Course(id="c1", name="دورة", start=S, end=S + 60 * M, link="L", status="ready")
    daemon.do_open(c)
    c.status, c.admitted = "recording", True
    fake.state = "ended"
    daemon.watch(c)
    assert calls == []


def test_not_admitted_before_recording_fails_cleanly(fake, monkeypatch):
    restored = []
    monkeypatch.setattr(daemon, "restore_sleep", lambda c: restored.append(c.id))
    c = recording_course(status="opening", admitted=False)
    fake.state, fake.now = "unknown", S + 11 * M
    daemon.watch(c)
    assert c.status == "failed" and c.steps["record"]["ok"] is False and restored == ["c1"]


def _reminder_course(**kw):
    base = dict(id="r1", name="دورة", start=S, end=None, link="", source="reminder",
                reminder_event_id="e1", occurrence_date="2026-10-20")
    base.update(kw)
    return Course(**base)


def test_link_reply_sets_link(fake, tmp_path):
    store = Store(tmp_path / "c.json")
    store.add(_reminder_course(link_ask_ids=[42]))
    store.add(_reminder_course(id="r2", reminder_event_id="e2", link_ask_ids=[43]))
    fake.now = S - 30 * M
    daemon.handle_text(store, "تفضل https://zoom.us/j/123456789?pwd=a", 43)
    assert store.get("r2").link == "https://zoom.us/j/123456789?pwd=a" and store.get("r1").link == ""
    assert any("وصل رابط" in t for t, _ in fake.sent)


def test_plain_link_only_when_one_course_lacks_it(fake, tmp_path):
    store = Store(tmp_path / "c.json")
    store.add(_reminder_course())
    store.add(_reminder_course(id="r2", reminder_event_id="e2"))
    fake.now = S - 30 * M
    daemon.handle_text(store, "https://zoom.us/j/123456789", None)
    assert store.get("r1").link == "" and store.get("r2").link == ""
    store.put(_reminder_course(id="r2", reminder_event_id="e2", link="https://zoom.us/j/1"))
    daemon.handle_text(store, "https://zoom.us/j/123456789", None)
    assert store.get("r1").link == "https://zoom.us/j/123456789"


def test_reply_without_link(fake, tmp_path):
    store = Store(tmp_path / "c.json")
    store.add(_reminder_course(link_ask_ids=[42]))
    fake.now = S - 30 * M
    daemon.handle_text(store, "مدري", 42)
    assert fake.sent[-1][0] == "أحتاج رابط Zoom أو Webex."


def test_sync_cancel_offers_restore_and_restore_detaches(fake, tmp_path, monkeypatch):
    store = Store(tmp_path / "c.json")
    store.add(_reminder_course(link="https://zoom.us/j/1"))
    state = {}
    fake.now = S - 120 * M
    daemon.apply_sync_action(store, {"kind": "cancel", "course_id": "r1"}, state)
    text, buttons = fake.sent[-1]
    assert store.get("r1").status == "cancelled" and buttons == [("رجّعها", "restore:r1")]
    monkeypatch.setattr(daemon.telegram, "answer_callback", lambda cid, t: None)
    daemon.handle_press(store, "q", "restore:r1")
    c = store.get("r1")
    assert c.status == "scheduled" and c.detached


def test_overlap_notified_once(fake, tmp_path):
    store = Store(tmp_path / "c.json")
    state = {}
    a = {"kind": "overlap", "key": ("e1", "2026-10-20"), "name": "أ", "with_name": "ب"}
    daemon.apply_sync_action(store, a, state)
    daemon.apply_sync_action(store, a, state)
    assert sum("تتعارض" in t for t, _ in fake.sent) == 1


def test_preview_is_passed_instead_of_reopening(fake):
    c = recording_course(status="opening", admitted=False)
    fake.state, fake.now, fake.meeting_window = "unknown", S - 6 * M, True
    daemon.watch(c)
    assert "preview" in fake.calls and "open_meeting" not in fake.calls


def test_window_gone_probes_by_rejoining_then_ends(fake):
    c = recording_course(end=None)
    fake.state = "gone"
    daemon.watch(c)
    assert "open_meeting" in fake.calls and c.status == "recording"
    fake.now = S + 3 * M
    daemon.watch(c)
    assert c.status == "stopping" and any("انتهى" in t for t, _ in fake.sent)


def test_probe_that_gets_back_in_was_a_drop(fake):
    c = recording_course()
    fake.state = "gone"
    daemon.watch(c)
    fake.state, fake.now = "in", S + 1 * M
    daemon.watch(c)
    assert c.status == "recording" and "probe_at" not in c.steps


def test_failed_web_join_offers_buttons(fake):
    c = recording_course()
    fake.state, fake.web = "removed", "captcha"
    daemon.watch(c)
    text, buttons = fake.sent[-1]
    assert c.joined_via == "zoom" and buttons and "captcha" in text


def test_early_end_waits_for_host_to_reopen(fake):
    c = recording_course(end=S + 60 * M)
    fake.state, fake.now = "ended", S + 40 * M
    daemon.watch(c)
    assert c.status == "recording" and "open_meeting" in fake.calls
    fake.state, fake.now = "in", S + 45 * M
    daemon.watch(c)
    assert any("انفتح من جديد" in t for t, _ in fake.sent) and c.status == "recording"


def test_early_end_gives_up_after_ten_minutes(fake):
    c = recording_course(end=S + 60 * M)
    fake.state, fake.now = "ended", S + 40 * M
    daemon.watch(c)
    fake.now = S + 51 * M
    daemon.watch(c)
    assert c.status == "stopping"


def test_health_asks_when_host_leaves(fake, monkeypatch):
    names = iter(["الدكتور", "طالب"])
    monkeypatch.setattr(daemon.mac, "host_name", lambda: next(names))
    c = recording_course(next_health_at=S)
    daemon.do_health(c)
    assert not any("أوقف ولا أكمّل" in t for t, _ in fake.sent)
    daemon.do_health(c)
    assert any("المضيف (الدكتور) طلع" in t for t, _ in fake.sent)


def test_health_relaunches_crashed_obs(fake, monkeypatch):
    calls = {"n": 0}

    @contextmanager
    def flaky():
        calls["n"] += 1
        if calls["n"] == 1:
            raise ConnectionRefusedError
        yield object()

    monkeypatch.setattr(daemon.obs, "connect", flaky)
    assert "OBS طاح" in daemon.ensure_recording()
    assert "launch_obs" in fake.calls and "start" in fake.calls


def test_browser_mode_host_end_stops_and_leaves(fake):
    c = recording_course(end=None, joined_via="browser")
    fake.web_state = "ended"
    daemon.watch(c)
    assert c.status == "stopping" and "web_leave" in fake.calls


def test_muted_mac_gets_audible_and_restored(fake, monkeypatch):
    sets = []
    monkeypatch.setattr(daemon.mac, "output_volume", lambda: (0, True))
    monkeypatch.setattr(daemon.mac, "set_output_volume", lambda v, m: sets.append((v, m)))
    monkeypatch.setattr(daemon.mac, "ensure_record_dir", lambda: None)
    c = Course(id="c1", name="دورة", start=S, end=None, link="L", status="ready")
    daemon.do_open(c)
    assert sets == [(15, False)] and c.steps["open"]["ok"]
    c.status, c.admitted = "recording", True
    fake.state = "ended"
    daemon.watch(c)
    assert sets[-1] == (0, True)


def test_failing_sleep_shortcut_does_not_block_open(fake, monkeypatch):
    def boom(want):
        raise daemon.MacError("-60007")
    monkeypatch.setattr(daemon.mac, "sleep_disabled", lambda: False)
    monkeypatch.setattr(daemon.mac, "set_sleep_disabled", boom)
    monkeypatch.setattr(daemon.mac, "ensure_record_dir", lambda: None)
    c = Course(id="c1", name="دورة", start=S, end=None, link="L", status="ready")
    daemon.do_open(c)
    assert c.steps["open"]["ok"] and "open_meeting" in fake.calls


def test_apps_quit_after_save_unless_next_course_soon(fake, tmp_path, monkeypatch):
    monkeypatch.setattr(daemon.cfg, "DATA_FILE", tmp_path / "c.json")
    c = recording_course(end=None)
    daemon.quit_apps_unless_busy(c)
    assert "quit_apps" in fake.calls
    fake.calls.clear()
    Store(tmp_path / "c.json").add(Course(id="n", name="التالية", start=S + 20 * M, end=None, link="L"))
    daemon.quit_apps_unless_busy(c)
    assert "quit_apps" not in fake.calls


def _saved_with_file(tmp_path, monkeypatch):
    rec = tmp_path / "rec"
    rec.mkdir()
    src = rec / "دورة_2026-10-21.mp4"
    src.write_bytes(b"video")
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    monkeypatch.setattr(daemon.cfg, "DESTINATIONS", {"edu": ("التدريس", tmp_path / "edu"),
                                                     "business": ("الأعمال", inbox)})
    c = recording_course(status="saved", recording={"server_path": str(src)})
    return c, src, inbox


def test_destination_asked_and_copied_only_on_press(fake, tmp_path, monkeypatch):
    c, src, inbox = _saved_with_file(tmp_path, monkeypatch)
    daemon.ask_destination(c)
    text, rows = fake.sent[-1]
    assert text.startswith("📁 وين أحفظه؟")
    assert rows == [[("التدريس", "dest-edu:c1"), ("الأعمال", "dest-business:c1")]]
    assert list(inbox.iterdir()) == []  # nothing moves before a press (FR-031)
    store = Store(tmp_path / "c.json")
    store.add(c)
    answers = []
    monkeypatch.setattr(daemon.telegram, "answer_callback", lambda cid, text: answers.append(text))
    daemon.handle_press(store, "q1", "dest-business:c1")
    assert (inbox / src.name).read_bytes() == b"video"
    assert src.exists()  # the permanent copy stays in recordings/
    assert store.get("c1").recording["dest"] == str(inbox / src.name)
    assert answers == ["تمام، في الأعمال."]


def test_destination_takes_the_pdf_and_a_second_press_makes_no_duplicate(fake, tmp_path, monkeypatch):
    c, src, inbox = _saved_with_file(tmp_path, monkeypatch)
    pdf = src.with_name(src.stem + "_العرض.pdf")
    pdf.write_bytes(b"slides")
    store = Store(tmp_path / "c.json")
    store.add(c)
    monkeypatch.setattr(daemon.telegram, "answer_callback", lambda cid, text: None)
    daemon.handle_press(store, "q1", "dest-business:c1")
    daemon.handle_press(store, "q2", "dest-business:c1")  # a double press (FR-031)
    assert sorted(p.name for p in inbox.iterdir()) == sorted([src.name, pdf.name])
    pdf2 = src.with_name(src.stem + "_العرض_2.pdf")  # added later: only the missing file is copied
    pdf2.write_bytes(b"more")
    daemon.handle_press(store, "q3", "dest-business:c1")
    assert sorted(p.name for p in inbox.iterdir()) == sorted([src.name, pdf.name, pdf2.name])
    assert store.get("c1").recording["dest"] == str(inbox / src.name)


def test_destination_missing_folder_is_reported(fake, tmp_path, monkeypatch):
    c, src, _ = _saved_with_file(tmp_path, monkeypatch)
    store = Store(tmp_path / "c.json")
    store.add(c)
    monkeypatch.setattr(daemon.telegram, "answer_callback", lambda cid, text: None)
    daemon.handle_press(store, "q1", "dest-edu:c1")
    assert "المجلد مو موجود" in fake.sent[-1][0]
    assert "dest" not in store.get("c1").recording


def test_destination_reasked_once_after_a_day(fake, tmp_path, monkeypatch):
    c, _, _ = _saved_with_file(tmp_path, monkeypatch)
    monkeypatch.setattr(daemon.telegram, "clear_buttons", lambda mid: None)
    c.recording.update(dest_asked_at=(fake.now - 25 * 60 * M).isoformat(), dest_msg=7)
    store = Store(tmp_path / "c.json")
    store.add(c)
    daemon.tick(store, {})
    assert [t for t, _ in fake.sent if t.startswith("📁")] and store.get("c1").recording["dest_reasked"]
    fake.sent.clear()
    fake.now += 25 * 60 * M
    daemon.tick(store, {})
    assert not [t for t, _ in fake.sent if t.startswith("📁")]


def test_stopping_is_saved_before_the_long_save(fake, monkeypatch):
    # 2026-10-20: a restart during the pull reloaded the course as "recording" and reopened it
    saved = []
    monkeypatch.setattr(daemon, "persist", lambda c: saved.append((c.status, dict(c.recording))))
    c = recording_course()
    daemon.stop_and_save(c, "stop")
    assert saved[0] == ("stopping", {"partial": False, "stop_pending": True})


def test_resumed_save_keeps_names_given_before(fake):
    fake.segments = ["/Users/macuser/Movies/CourseRecorder/دورة_2026-10-20.mkv"]
    c = recording_course()
    daemon.stop_and_save(c, "stop")
    assert c.recording["segments"] == fake.segments
    assert not any(isinstance(x, tuple) and x[0] == "rename" for x in fake.calls)


WEBEX = "https://company.webex.com/meet/someone"


def test_webex_mac_open_joins_in_the_browser(fake, monkeypatch):
    monkeypatch.setattr(daemon.mac, "ensure_record_dir", lambda: None)
    monkeypatch.setattr(daemon.mac, "sleep_disabled", lambda: True)
    monkeypatch.setattr(daemon.mac, "output_volume", lambda: (50, False))
    c = Course(id="c1", name="دورة", start=S, end=None, link=WEBEX, status="ready")
    daemon.do_open(c)
    assert c.joined_via == "browser" and "webjoin" in fake.calls and "switch_to_browser" in fake.calls
    assert "open_meeting" not in fake.calls and c.steps["open"]["ok"]


def test_webex_password_page_alerts_once(fake, monkeypatch):
    monkeypatch.setattr(daemon.mac, "ensure_record_dir", lambda: None)
    monkeypatch.setattr(daemon.mac, "sleep_disabled", lambda: True)
    monkeypatch.setattr(daemon.mac, "output_volume", lambda: (50, False))
    fake.web = "password"
    c = Course(id="c1", name="دورة", start=S, end=None, link=WEBEX, status="ready")
    daemon.do_open(c)
    daemon.join_problem(c, "password")
    assert sum("كلمة سر" in t for t, _ in fake.sent) == 1


def test_webex_removed_rejoins_once_then_alerts(fake):
    c = recording_course(link=WEBEX, joined_via="browser")
    fake.web_state = "removed"
    fake.web = "joined"
    daemon.watch(c)
    assert fake.calls.count("webjoin") == 1 and any("رجعت دخلت" in t for t, _ in fake.sent)
    daemon.watch(c)
    assert fake.calls.count("webjoin") == 1 and any("مرة ثانية" in t for t, _ in fake.sent)


def test_webex_untested_note_only_for_webex(monkeypatch):
    monkeypatch.setattr(daemon.cfg, "WEBEX_TESTED", False)
    assert "ما تجرّب" in daemon.webex_note(WEBEX)
    assert daemon.webex_note("https://zoom.us/j/123456789") == ""
    monkeypatch.setattr(daemon.cfg, "WEBEX_TESTED", True)
    assert daemon.webex_note(WEBEX) == ""


def test_zoom_open_still_uses_the_app(fake, monkeypatch):
    monkeypatch.setattr(daemon.mac, "ensure_record_dir", lambda: None)
    monkeypatch.setattr(daemon.mac, "sleep_disabled", lambda: True)
    monkeypatch.setattr(daemon.mac, "output_volume", lambda: (50, False))
    c = Course(id="c1", name="دورة", start=S, end=None, link="https://zoom.us/j/123456789", status="ready")
    daemon.do_open(c)
    assert c.joined_via == "zoom" and "open_meeting" in fake.calls and "webjoin" not in fake.calls


def test_snap_command_sends_a_screenshot_of_each_running_course(fake, tmp_path, monkeypatch):
    photos = []
    monkeypatch.setattr(daemon, "notify", lambda text, photo=None, buttons=None: photos.append((text, photo)))
    monkeypatch.setattr(daemon, "snap", lambda c=None: f"jpg-{c.id}".encode())
    store = Store(tmp_path / "c.json")
    store.add(Course(id="a", name="الأولى", start=S, end=None, link="L", status="recording"))
    store.add(Course(id="b", name="الثانية", start=S, end=None, link="L", status="scheduled"))
    daemon.handle_text(store, "/snap", None)
    assert len(photos) == 1 and photos[0][1] == b"jpg-a" and "الأولى" in photos[0][0]


def test_snap_command_says_when_nothing_runs_or_the_screenshot_fails(fake, tmp_path):
    store = Store(tmp_path / "c.json")
    daemon.handle_text(store, "لقطة", None)
    assert "ما فيه محاضرة" in fake.sent[-1][0]
    store.add(Course(id="a", name="الأولى", start=S, end=None, link="L", status="opening"))
    daemon.handle_text(store, "/snap@CourseBot", None)  # snap() is faked to fail (None)
    assert "ما قدرت" in fake.sent[-1][0] and "الأولى" in fake.sent[-1][0]


def test_new_link_replaces_the_link_of_an_unadmitted_recording_course(fake, tmp_path):
    store = Store(tmp_path / "c.json")
    c = Course(id="a", name="ويبينار", start=S, end=None, link="OLD", status="recording",
               source="reminder", admitted=False)
    store.add(c)
    daemon.handle_text(store, "https://us06web.zoom.us/w/99999999925?tk=abc", None)
    got = store.get("a")
    assert "/w/99999999925" in got.link and got.status == "recording"
    got.admitted = True
    store.put(got)
    before = got.link
    daemon.handle_text(store, "https://us06web.zoom.us/j/12345678901", None)
    assert store.get("a").link == before  # an admitted course keeps its link


def _pdf_setup(monkeypatch, tmp_path, got):
    monkeypatch.setattr(daemon.cfg, "RECORDINGS_DIR", tmp_path / "rec")
    monkeypatch.setattr(daemon.telegram, "download", lambda file_id: b"%PDF-1.4 x")
    monkeypatch.setattr(daemon, "notify", lambda text, *a, **k: got.append(text))


def test_pdf_is_saved_next_to_the_running_course(fake, tmp_path, monkeypatch):
    got = []
    _pdf_setup(monkeypatch, tmp_path, got)
    store = Store(tmp_path / "c.json")
    store.add(Course(id="a", name="الأولى", start=S, end=None, link="L", status="recording"))
    daemon.handle_file(store, {"file_id": "f", "name": "x.pdf", "mime": "application/pdf", "size": 100})
    files = list((tmp_path / "rec").iterdir())
    assert [f.name for f in files] == [f"الأولى_{S:%Y-%m-%d}_العرض.pdf"] and files[0].read_bytes().startswith(b"%PDF")
    assert "الأولى" in got[-1]


def test_non_pdf_big_or_unmatched_files_are_refused(fake, tmp_path, monkeypatch):
    got = []
    _pdf_setup(monkeypatch, tmp_path, got)
    store = Store(tmp_path / "c.json")
    daemon.handle_file(store, {"file_id": "f", "name": "x.pdf", "mime": "application/pdf", "size": 100})
    assert "ما لقيت دورة" in got[-1]
    store.add(Course(id="a", name="الأولى", start=S, end=None, link="L", status="recording"))
    daemon.handle_file(store, {"file_id": "f", "name": "x.zip", "mime": "application/zip", "size": 100})
    assert "PDF" in got[-1]
    daemon.handle_file(store, {"file_id": "f", "name": "x.pdf", "mime": "application/pdf", "size": 30_000_000})
    assert "كبير" in got[-1] and not (tmp_path / "rec").exists()
