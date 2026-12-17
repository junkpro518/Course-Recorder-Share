from datetime import datetime

import pytest

from course_recorder.sequence import Clip, Sequence, SequenceStore

SECRET = "https://secret-site.example/lesson/1"


def make(seq_id="aa11bb22", **kw):
    return Sequence(id=seq_id, url=SECRET, created_at=datetime(2026, 12, 4, 10, 0), **kw)


def test_round_trip(tmp_path):
    store = SequenceStore(tmp_path / "sequences.json")
    seq = make(recorder="mac", limit=3)
    seq.clips.append(Clip(order=1, title="الدرس الأول", page=SECRET + "/a",
                          started_at=datetime(2026, 12, 4, 10, 1), quality={"ok": True, "problems": []}))
    store.add(seq)
    back = store.get("aa11bb22")
    assert back.url == SECRET and back.recorder == "mac" and back.limit == 3
    assert back.clips[0].title == "الدرس الأول"
    assert back.clips[0].started_at == datetime(2026, 12, 4, 10, 1)
    assert back.clips[0].quality == {"ok": True, "problems": []}


def test_repr_never_shows_addresses():
    seq = make()
    seq.clips.append(Clip(order=1, title="t", page=SECRET + "/a"))
    text = repr(seq) + repr(seq.clips[0])
    assert "secret-site" not in text


def test_file_is_private(tmp_path):
    store = SequenceStore(tmp_path / "sequences.json")
    store.add(make())
    assert (tmp_path / "sequences.json").stat().st_mode & 0o777 == 0o600


def test_only_one_active_sequence(tmp_path):
    store = SequenceStore(tmp_path / "sequences.json")
    store.add(make("aaaa0001"))
    with pytest.raises(ValueError, match="busy"):
        store.add(make("aaaa0002"))
    done = store.get("aaaa0001")
    done.state = "ended"
    store.put(done)
    store.add(make("aaaa0002"))  # allowed once the first has ended
    assert store.active().id == "aaaa0002"


def test_stop_request_is_not_lost_by_a_later_save(tmp_path):
    store = SequenceStore(tmp_path / "sequences.json")
    store.add(make())
    working_copy = store.get("aa11bb22")  # the daemon's copy, saved after the CLI asked to stop
    assert store.request_stop("aa11bb22")
    working_copy.state = "recording"
    store.put(working_copy)
    assert store.get("aa11bb22").stop_requested is True


def test_stop_request_ignores_finished_sequence(tmp_path):
    store = SequenceStore(tmp_path / "sequences.json")
    seq = make(state="ended")
    store.add(seq)
    assert store.request_stop("aa11bb22") is False


def test_bad_values_are_refused():
    with pytest.raises(ValueError):
        make(state="nope")
    with pytest.raises(ValueError):
        make(recorder="cloud")
    with pytest.raises(ValueError):
        make(limit=0)


# --- the step machine, with fake browser / recorder / clock -------------------------------------

from datetime import timedelta  # noqa: E402

from course_recorder import sequence as sq  # noqa: E402


class Clock:
    def __init__(self):
        self.t = datetime(2026, 12, 4, 10, 0, 0)

    def now(self):
        return self.t

    def sleep(self, s):
        self.t += timedelta(seconds=s)

    def tick(self, s=10):
        self.t += timedelta(seconds=s)


class Fut:
    def __init__(self, value=None, done=True, error=None):
        self.value, self._done, self.error = value, done, error

    def done(self):
        return self._done

    def result(self):
        if self.error:
            raise self.error
        return self.value


def video(state="playing", current=10.0, duration=100.0, sid=7, title="الدرس الأول | موقع", program=""):
    return {"state": state, "title": title, "duration": duration, "current": current, "sid": sid,
            "program": program}


class FakeWeb:
    def __init__(self, probes=(), nexts=(), pages=None):
        self.probes, self.nexts, self.calls, self.n = list(probes), list(nexts), [], 0
        self.pages, self.sids = pages, []

    def open_page(self, url, target):
        self.calls.append("open")
        self.opened = getattr(self, "opened", []) + [url]
        return True

    def descend(self, target, done):
        return self.find_next(target, done, 0)

    def list_programs(self, target):
        return getattr(self, "programs", [])

    def list_lessons(self, target):
        return getattr(self, "lessons", [])

    def probe(self, target):
        self.calls.append("probe")
        return self.probes.pop(0) if len(self.probes) > 1 else self.probes[0]

    def current_url(self, target):
        self.n += 1
        if self.pages:
            return self.pages.pop(0) if len(self.pages) > 1 else self.pages[0]
        return f"https://private.example/{self.n}"

    def prepare(self, target):
        self.calls.append("prepare")

    def fullscreen(self, target):
        self.calls.append("fullscreen")

    def find_and_play(self, target):
        self.calls.append("play")

    def press_play_once(self, target, progress):
        if progress.pressed:
            return False
        progress.pressed = True
        self.calls.append("press")
        return True

    def close(self, target):
        self.calls.append("close")

    def reload(self, target):
        self.calls.append("reload")

    def find_next(self, target, done, last_sid=0):
        self.calls.append("next")
        self.sids.append(last_sid)
        return self.nexts.pop(0) if self.nexts else None


class FakeRec:
    def __init__(self, start_ok=True):
        self.start_ok, self.calls, self.stopped = start_ok, [], []  # start_ok: bool, or a list (one per clip)

    def begin(self, seq):
        self.calls.append("begin")
        return True

    def start_clip(self, seq, clip):
        self.calls.append("start")
        if isinstance(self.start_ok, list):
            return self.start_ok.pop(0) if len(self.start_ok) > 1 else self.start_ok[0]
        return self.start_ok

    def stop_clip(self, seq, clip, base, expected_s, lead_s=0.0):
        self.stopped.append((clip.order, base, expected_s))
        return lambda: {"file": base + ".mp4", "duration_s": 100.0, "quality": {"ok": True, "problems": [], "measures": {}},
                        "archived": True}

    def end(self, seq):
        self.calls.append("end")


def make_env(web, rec=None, soon=False, disk=True, submit=None):
    clock = Clock()
    env = sq.Env(now=clock.now, notify=lambda text, **k: env.said.append(text), web=web, rec=rec or FakeRec(),
                 course_soon=lambda r, m: soon, disk_ok=lambda r: disk,
                 submit=submit or (lambda fn: Fut(fn())), ask_destination=lambda s: env.asked.append(s.id),
                 sleep=clock.sleep)
    env.said, env.asked, env.clock = [], [], clock
    return env


def run_until_done(seq, env, limit=40):
    for _ in range(limit):
        if not seq.active:
            return
        sq.step(seq, env)
        env.clock.tick()
    raise AssertionError(f"still {seq.state}")


def test_one_video_is_recorded_named_checked_and_asked_once():
    web = FakeWeb([video(current=0), video(current=40), video(state="ended", current=100)])
    env = make_env(web)
    seq = make()
    run_until_done(seq, env)
    assert seq.state == "ended" and seq.summary["reason"] == "no_next" and seq.summary["recorded"] == 1
    clip = seq.clips[0]
    assert clip.title == "الدرس الأول" and clip.file == "الدرس الأول.mp4" and clip.quality["ok"]
    assert clip.partial is False
    assert env.asked == [seq.id]
    assert any("الجودة: ممتازة" in s for s in env.said)
    # rewound and full screen before the recorder; play only after it started
    assert web.calls.index("prepare") < web.calls.index("fullscreen") < web.calls.index("play")


def test_the_videos_own_length_goes_to_the_quality_check():
    web = FakeWeb([video(current=0), video(state="ended", current=100)])
    env = make_env(web)
    seq = make()
    run_until_done(seq, env)
    _, _, expected = env.rec.stopped[0]
    assert expected == 100.0


def test_no_title_uses_date_and_number():
    web = FakeWeb([video(title="", current=0), video(state="ended", current=100, title="")])
    env = make_env(web)
    seq = make()
    run_until_done(seq, env)
    assert seq.clips[0].file == "2026-12-04_فيديو_1.mp4"


def test_a_course_needing_the_recorder_stops_it_before_any_clip():
    web = FakeWeb([video()])
    env = make_env(web, soon=True)
    seq = make()
    run_until_done(seq, env)
    assert seq.state == "ended_for_course" and not seq.clips and "open" not in web.calls


def test_low_disk_ends_with_a_message():
    env = make_env(FakeWeb([video()]), disk=False)
    seq = make()
    run_until_done(seq, env)
    assert seq.state == "failed" and seq.summary["reason"] == "disk"
    assert any("المساحة" in s for s in env.said)


def test_stop_saves_the_current_clip_partial_and_starts_none_after():
    web = FakeWeb([video(current=0), video(current=30)], nexts=["page2"])
    env = make_env(web)
    seq = make()
    for _ in range(3):
        sq.step(seq, env)
        env.clock.tick()
    assert seq.state == "recording"
    seq.stop_requested = True
    run_until_done(seq, env)
    assert seq.state == "stopped" and len(seq.clips) == 1 and seq.clips[0].partial is True
    assert "next" not in web.calls


def test_clip_that_does_not_start_is_skipped_and_told_and_counts_for_the_limit():
    web = FakeWeb([video(current=0)], nexts=["page2"])
    env = make_env(web, rec=FakeRec(start_ok=False))
    seq = make(limit=1)
    run_until_done(seq, env)
    assert seq.state == "ended" and seq.summary["reason"] == "limit"
    assert seq.clips[0].file is None and seq.clips[0].quality["ok"] is False
    assert any("التسجيل ما بدأ" in s for s in env.said)
    assert env.asked == []  # nothing saved → nothing to ask about


def test_stalled_video_is_saved_partial_and_told():
    web = FakeWeb([video(current=0)] + [video(current=5)] * 30)
    env = make_env(web)
    seq = make()
    run_until_done(seq, env, limit=60)
    assert seq.clips[0].partial is True
    assert any("وقف ما يتقدّم" in s for s in env.said)


def test_paused_video_gets_one_press():
    web = FakeWeb([video(current=0), video(state="paused", current=5), video(state="paused", current=5),
                   video(state="ended", current=100)])
    env = make_env(web)
    seq = make()
    run_until_done(seq, env)
    assert web.calls.count("press") == 1


def test_next_clip_starts_before_the_previous_one_is_saved():
    pending = []

    def submit(fn):
        f = Fut(None, done=False)
        f.fn = fn
        pending.append(f)
        return f

    web = FakeWeb([video(current=0), video(state="ended", current=100), video(current=0, sid=8, title="الدرس الثاني"),
                   video(state="ended", current=100, sid=8, title="الدرس الثاني")], nexts=["p2"])
    env = make_env(web, submit=submit)
    seq = make()
    for _ in range(12):
        sq.step(seq, env)
        env.clock.tick()
        if len(seq.clips) == 2:
            break
    assert len(seq.clips) == 2 and not seq.clips[0].file  # clip 2 began while clip 1 still saves
    for f in pending:  # now the background work finishes
        f.value, f._done = f.fn(), True
    env.submit = lambda fn: Fut(fn())  # later saves finish at once
    run_until_done(seq, env)
    assert [c.file for c in seq.clips] == ["الدرس الأول.mp4", "الدرس الثاني.mp4"]
    assert env.asked == [seq.id]


def test_failed_save_is_reported_not_lost():
    web = FakeWeb([video(current=0), video(state="ended", current=100)])
    env = make_env(web, submit=lambda fn: Fut(error=RuntimeError("disk")))
    seq = make()
    run_until_done(seq, env)
    assert seq.clips[0].file is None and any("ما قدرت أحفظ" in s for s in env.said)


def test_recover_after_restart_saves_the_cut_clip_partial_and_goes_on():
    web = FakeWeb([video(current=0)], nexts=[])
    env = make_env(web)
    seq = make(state="recording")
    seq.clips.append(Clip(order=1, title="درس", page="p1", started_at=env.clock.now()))
    sq.recover(seq, env)
    assert seq.clips[0].partial is True and seq.state == "finishing"
    run_until_done(seq, env)
    assert seq.clips[0].file == "درس.mp4" and seq.state == "ended"
    assert any("انعادت" in s for s in env.said)
    assert "begin" not in env.rec.calls  # the browser session was not restarted


def test_unexpected_errors_end_the_sequence_after_a_few_and_never_log_text(caplog):
    class Boom(FakeWeb):
        def open_page(self, url, target):
            raise RuntimeError("secret-site.example refused")

    env = make_env(Boom([video()]))
    seq = make()
    for _ in range(8):
        sq.safe_step(seq, env)
    assert seq.state == "failed" and seq.summary["reason"] == "error"
    assert "secret-site" not in caplog.text
    assert any("خطأ غير متوقع" in s for s in env.said)


def test_failure_in_the_middle_of_a_start_makes_no_duplicate_clip():
    class Flaky(FakeWeb):
        fails = 1

        def fullscreen(self, target):
            if self.fails:
                self.fails -= 1
                raise OSError("tunnel")
            super().fullscreen(target)

    web = Flaky([video(current=0), video(state="ended", current=100)])
    env = make_env(web)
    seq = make()
    for _ in range(40):
        if not seq.active:
            break
        sq.safe_step(seq, env)
        env.clock.tick()
    assert len(seq.clips) == 1 and seq.state == "ended"


# --- course priority (FR-013) -------------------------------------------------------------------

from course_recorder.store import Course  # noqa: E402

T0 = datetime(2026, 12, 4, 10, 0, tzinfo=None)


def course(start_in_min, status="scheduled", recorder="server", length_min=60):
    start = T0 + timedelta(minutes=start_in_min)
    return Course(id="c1", name="دورة", start=start, end=start + timedelta(minutes=length_min),
                  link="https://zoom.us/j/1", status=status, recorder=recorder)


def test_server_sequence_yields_to_a_course_within_20_minutes():
    assert sq.course_blocks([course(15)], "server", 20, T0)
    assert not sq.course_blocks([course(30)], "server", 20, T0)


def test_server_sequence_ignores_a_mac_course_but_mac_sequence_does_not():
    assert not sq.course_blocks([course(5, recorder="mac")], "server", 20, T0)
    assert sq.course_blocks([course(5, recorder="server")], "mac", 20, T0)


def test_active_course_always_blocks_and_finished_ones_never():
    assert sq.course_blocks([course(-30, status="recording")], "server", 20, T0)
    assert not sq.course_blocks([course(-300, status="saved")], "server", 20, T0)
    assert not sq.course_blocks([course(-300, status="scheduled", length_min=60)], "server", 20, T0)  # long past


def test_sequence_ends_with_a_summary_when_a_course_gets_close_mid_sequence():
    state = {"soon": False}
    web = FakeWeb([video(current=0), video(state="ended", current=100)], nexts=["p2"])
    env = make_env(web)
    env.course_soon = lambda r, m: state["soon"] and m >= 20
    seq = make()
    for _ in range(3):
        sq.step(seq, env)
        env.clock.tick()
    assert seq.state == "finishing"
    state["soon"] = True  # clip 1 finished; a course now needs the recorder
    run_until_done(seq, env)
    assert seq.state == "ended_for_course" and len(seq.clips) == 1 and "next" not in web.calls
    assert any("دورة قربت" in s for s in env.said)


# --- Telegram buttons -----------------------------------------------------------------------------

from course_recorder import config as cfg  # noqa: E402
from course_recorder import daemon  # noqa: E402


def test_stop_button_asks_the_sequence_to_stop(tmp_path, monkeypatch):
    monkeypatch.setattr(cfg, "SEQUENCES_FILE", tmp_path / "sequences.json")
    store = SequenceStore(cfg.SEQUENCES_FILE)
    store.add(make())
    replies = []
    monkeypatch.setattr(daemon, "answer", lambda cb, text: replies.append(text))
    daemon.handle_web_press("cb1", "web:stop:aa11bb22")
    assert store.get("aa11bb22").stop_requested is True and "أوقف" in replies[0]
    daemon.handle_web_press("cb2", "web:stop:nope")
    assert "واقف" in replies[1]


def test_destination_button_copies_every_clip_once(tmp_path, monkeypatch):
    rec_dir, dest = tmp_path / "recordings", tmp_path / "Inbox"
    rec_dir.mkdir()
    dest.mkdir()
    (rec_dir / "a.mp4").write_bytes(b"1")
    (rec_dir / "b.mp4").write_bytes(b"22")
    monkeypatch.setattr(cfg, "SEQUENCES_FILE", tmp_path / "sequences.json")
    monkeypatch.setattr(cfg, "RECORDINGS_DIR", rec_dir)
    monkeypatch.setattr(cfg, "DESTINATIONS", {"edu": ("التدريس", dest)})
    SequenceStore(cfg.SEQUENCES_FILE).add(make(state="ended", clips=[Clip(order=1, file="a.mp4"), Clip(order=2, file="b.mp4")]))
    monkeypatch.setattr(daemon, "answer", lambda cb, text: None)
    monkeypatch.setattr(daemon, "notify", lambda *a, **k: None)
    daemon.handle_web_press("cb", "web:dest:edu:aa11bb22")
    daemon.handle_web_press("cb", "web:dest:edu:aa11bb22")  # a second press makes no duplicate
    assert sorted(p.name for p in dest.iterdir()) == ["a.mp4", "b.mp4"]


def test_waits_for_the_videos_length_before_starting():
    web = FakeWeb([video(current=0, duration=0), video(current=0, duration=5.7),
                   video(state="ended", current=5.7, duration=5.7)])
    env = make_env(web)
    seq = make()
    run_until_done(seq, env)
    assert seq.clips[0].expected_s == pytest.approx(5.7)


def test_a_live_stream_without_length_starts_after_the_wait():
    web = FakeWeb([video(current=0, duration=0)])
    env = make_env(web)
    seq = make()
    for _ in range(6):
        sq.step(seq, env)
        env.clock.tick()
    assert len(seq.clips) == 1 and seq.clips[0].expected_s is None


# --- next clip, loop guard, limit, failures (US2) -----------------------------------------------

def second_clip_probes():
    return [video(current=0), video(state="ended", current=100),
            video(current=0, sid=8, title="الدرس الثاني | موقع"),
            video(state="ended", current=100, sid=8, title="الدرس الثاني | موقع")]


def test_clips_are_recorded_in_the_order_the_page_gives_them():
    web = FakeWeb(second_clip_probes(), nexts=["button"])
    env = make_env(web)
    seq = make()
    run_until_done(seq, env)
    assert [c.order for c in seq.clips] == [1, 2]
    assert [c.file for c in seq.clips] == ["الدرس الأول.mp4", "الدرس الثاني.mp4"]
    assert seq.summary["recorded"] == 2 and seq.summary["reason"] == "no_next"
    assert env.asked == [seq.id]  # the destination is asked once, after the last clip (FR-006)


def test_find_next_is_told_which_video_just_ended():
    web = FakeWeb(second_clip_probes(), nexts=["autoplay"])
    run_until_done(make(), make_env(web))
    assert web.sids[0] == 7


def test_loop_back_to_a_recorded_video_ends_the_sequence():
    # lesson 1, lesson 2, then the page's list wraps round to lesson 1 again
    web = FakeWeb([video(current=0), video(state="ended", current=100),
                   video(current=0, sid=8, title="الدرس الثاني"), video(state="ended", current=100, sid=8),
                   video(current=0, sid=7)], nexts=["list", "list"],
                  pages=["https://private.example/a", "https://private.example/b", "https://private.example/a"])
    env = make_env(web)
    seq = make()
    run_until_done(seq, env)
    assert len(seq.clips) == 2 and seq.summary["reason"] == "loop"
    assert any("رجعت لمقطع سبق" in s for s in env.said)
    assert "private.example" not in " ".join(env.said)


def test_a_single_page_site_that_swaps_its_video_is_not_a_loop():
    # the address never changes, but the video's source does
    web = FakeWeb(second_clip_probes(), nexts=["button"], pages=["https://private.example/app"])
    env = make_env(web)
    seq = make()
    run_until_done(seq, env)
    assert len(seq.clips) == 2 and seq.summary["reason"] == "no_next"


def test_the_old_video_is_not_recorded_twice_while_the_page_is_moving():
    # after the click the page still shows the finished video for a few ticks
    web = FakeWeb([video(current=0), video(state="ended", current=100), video(state="ended", current=100),
                   video(state="ended", current=100), video(current=0, sid=8, title="الدرس الثاني"),
                   video(state="ended", current=100, sid=8, title="الدرس الثاني")], nexts=["button"],
                  pages=["https://p.example/a", "https://p.example/a", "https://p.example/a", "https://p.example/b"])
    env = make_env(web)
    seq = make()
    run_until_done(seq, env)
    assert [c.title for c in seq.clips] == ["الدرس الأول", "الدرس الثاني"]


def test_a_page_that_never_moves_ends_the_sequence_not_a_second_copy():
    web = FakeWeb([video(current=0), video(state="ended", current=100)], nexts=["button"],
                  pages=["https://p.example/a"])
    env = make_env(web)
    seq = make()
    run_until_done(seq, env, limit=80)
    assert len(seq.clips) == 1 and seq.summary["reason"] == "no_next"


def test_a_failed_clip_is_skipped_told_and_the_next_one_is_recorded():
    web = FakeWeb(second_clip_probes(), nexts=["button"])
    env = make_env(web, rec=FakeRec(start_ok=[False, True]))
    seq = make()
    run_until_done(seq, env)
    assert [bool(c.file) for c in seq.clips] == [False, True]
    assert any("التسجيل ما بدأ" in s for s in env.said)
    assert seq.summary["recorded"] == 1 and seq.summary["problems"] == 1


def test_the_limit_counts_a_failed_clip():
    web = FakeWeb(second_clip_probes(), nexts=["button", "button"])
    env = make_env(web, rec=FakeRec(start_ok=[False, True]))
    seq = make(limit=2)
    run_until_done(seq, env)
    assert len(seq.clips) == 2 and seq.summary["reason"] == "limit"


def test_the_summary_is_told_once_with_the_counts():
    web = FakeWeb(second_clip_probes(), nexts=["button"])
    env = make_env(web)
    seq = make()
    run_until_done(seq, env)
    ends = [s for s in env.said if s.startswith("🏁")]
    assert len(ends) == 1 and "سجّلت 2 مقطع" in ends[0]


# --- sign-in: wait for the user, never give up, never type (US3) ----------------------------------

def mac_seq(**kw):
    seq = make(**kw)
    seq.recorder = "mac"
    return seq


def steps(seq, env, n):
    for _ in range(n):
        sq.step(seq, env)
        env.clock.tick()


def test_signin_page_on_the_mac_waits_and_tells_with_buttons():
    web = FakeWeb([video(state="signin", title="Login")])
    env = make_env(web)
    seq = mac_seq()
    sent = []
    env.notify = lambda text, **k: sent.append((text, k.get("buttons")))
    steps(seq, env, 4)
    assert seq.state == "waiting_signin" and not seq.clips
    text, buttons = sent[-1]
    flat = [d for row in buttons for _, d in row]
    assert f"web:signed:{seq.id}" in flat and f"web:stop:{seq.id}" in flat
    assert "private.example" not in text


def test_waiting_has_no_give_up_and_reminds_every_30_minutes():
    web = FakeWeb([video(state="signin")])
    env = make_env(web)
    seq = mac_seq()
    steps(seq, env, 3)
    told = len(env.said)
    env.clock.tick(29 * 60)
    steps(seq, env, 1)
    assert seq.state == "waiting_signin" and len(env.said) == told  # not yet
    env.clock.tick(2 * 60)
    steps(seq, env, 1)
    assert len(env.said) == told + 1 and "أنتظر" in env.said[-1]
    env.clock.tick(5 * 3600)  # hours later it still waits
    steps(seq, env, 1)
    assert seq.state == "waiting_signin"


def test_signed_button_resumes_the_same_video():
    web = FakeWeb([video(state="signin")] * 4 + [video(current=0), video(state="ended", current=100)])
    env = make_env(web)
    seq = mac_seq()
    steps(seq, env, 3)
    assert seq.state == "waiting_signin"
    env.runs[seq.id].signed = True
    run_until_done(seq, env)
    assert "reload" in web.calls and len(seq.clips) == 1 and seq.clips[0].file


def test_the_page_showing_the_video_by_itself_resumes():
    web = FakeWeb([video(state="signin")] * 4 + [video(current=0), video(state="ended", current=100)])
    env = make_env(web)
    seq = mac_seq()
    run_until_done(seq, env)
    assert len(seq.clips) == 1 and seq.summary["reason"] == "no_next"


def test_stop_ends_the_wait():
    web = FakeWeb([video(state="signin")])
    env = make_env(web)
    seq = mac_seq()
    steps(seq, env, 3)
    seq.stop_requested = True
    steps(seq, env, 2)
    assert seq.state == "stopped"


def test_a_course_ends_the_wait_with_a_summary():
    web = FakeWeb([video(state="signin")])
    env = make_env(web)
    seq = mac_seq()
    steps(seq, env, 3)
    env.course_soon = lambda r, m: True
    steps(seq, env, 2)
    assert seq.state == "ended_for_course" and any(s.startswith("🏁") for s in env.said)


def test_a_server_page_that_needs_sign_in_stays_on_helpserver_and_frees_the_screen():
    """Feature 008 (FR-006, FR-016): no move to the Mac; the screen is freed so the user can sign in."""
    web = FakeWeb([video(state="signin")] * 3 + [video(current=0), video(state="ended", current=100)])
    rec = FakeRec()
    env = make_env(web, rec=rec)
    seq = make()  # recorder = server
    sent = []
    env.notify = lambda text, **k: sent.append(text)
    steps(seq, env, 5)
    assert seq.recorder == "server" and seq.state == "waiting_signin"
    assert rec.calls.count("end") == 1 and env.runs[seq.id].session is False
    assert any("HelpServer" in t for t in sent) and not any("الماك" in t for t in sent)
    assert not any("private.example" in t for t in sent)


def test_signed_button_on_helpserver_takes_the_screen_back_and_continues_from_the_same_video():
    web = FakeWeb([video(state="signin"), video(current=0), video(state="ended", current=100)])
    rec = FakeRec()
    env = make_env(web, rec=rec)
    seq = make()
    steps(seq, env, 4)
    assert seq.state == "waiting_signin" and rec.calls.count("begin") == 1
    env.runs[seq.id].signed = True
    run_until_done(seq, env)
    assert rec.calls.count("begin") == 2  # a new session, which closes the sign-in browser first
    assert seq.recorder == "server" and len(seq.clips) == 1 and seq.clips[0].file
    assert web.calls.count("open") == 2  # the same page opened again


def test_a_waiting_server_sequence_does_not_probe_a_browser_that_is_closed():
    web = FakeWeb([video(state="signin")])
    env = make_env(web)
    seq = make()
    steps(seq, env, 3)
    probes = web.calls.count("probe")
    steps(seq, env, 3)
    assert web.calls.count("probe") == probes and seq.state == "waiting_signin"


def test_signin_in_the_middle_of_a_clip_saves_it_partial_then_waits_and_records_the_video_again():
    web = FakeWeb([video(current=0)] + [video(state="signin")] * 8
                  + [video(current=0), video(state="ended", current=100)], pages=["https://private.example/a"])
    env = make_env(web)
    seq = mac_seq()
    steps(seq, env, 5)
    assert seq.state == "waiting_signin" and seq.clips[0].partial is True
    env.runs[seq.id].signed = True
    run_until_done(seq, env)
    assert len(seq.clips) == 2 and seq.clips[1].partial is False  # the same page again is not a loop


def test_nothing_is_typed_the_machine_only_asks_the_user():
    import inspect
    src = inspect.getsource(sq)
    assert "insertText" not in src and "password" not in src.lower().replace("passcode", "")


# --- Telegram: «سجّلت دخولي», «أعد هذا المقطع»; `course web-forget` --------------------------------

def test_signed_button_sets_the_flag_only_while_waiting(tmp_path, monkeypatch):
    monkeypatch.setattr(cfg, "SEQUENCES_FILE", tmp_path / "sequences.json")
    store = SequenceStore(cfg.SEQUENCES_FILE)
    store.add(make(state="waiting_signin", recorder="mac"))
    replies = []
    monkeypatch.setattr(daemon, "answer", lambda cb, text: replies.append(text))
    env = make_env(FakeWeb([video()]))
    monkeypatch.setattr(daemon, "_web_env", env)
    daemon.handle_web_press("cb", "web:signed:aa11bb22")  # no run in memory yet
    assert "ما أنتظر" in replies[-1]
    env.runs["aa11bb22"] = sq.Run()
    daemon.handle_web_press("cb", "web:signed:aa11bb22")
    assert env.runs["aa11bb22"].signed is True and "تمام" in replies[-1]


def test_redo_button_makes_a_one_clip_sequence_for_that_page(tmp_path, monkeypatch):
    monkeypatch.setattr(cfg, "SEQUENCES_FILE", tmp_path / "sequences.json")
    store = SequenceStore(cfg.SEQUENCES_FILE)
    store.add(make(state="ended", clips=[Clip(order=1, page="https://private.example/a", file="a.mp4"),
                                         Clip(order=2, page="https://private.example/b")]))
    monkeypatch.setattr(daemon, "answer", lambda cb, text: None)
    told = []
    monkeypatch.setattr(daemon, "notify", lambda text, **k: told.append(text))
    daemon.handle_web_press("cb", "web:redo:aa11bb22:2")
    new = store.active()
    assert new is not None and new.limit == 1 and new.url == "https://private.example/b"
    assert all("private.example" not in t for t in told)
    replies = []
    monkeypatch.setattr(daemon, "answer", lambda cb, text: replies.append(text))
    daemon.handle_web_press("cb", "web:redo:aa11bb22:1")  # one at a time
    assert "شغّال" in replies[0]


def test_redo_of_an_unknown_clip_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(cfg, "SEQUENCES_FILE", tmp_path / "sequences.json")
    SequenceStore(cfg.SEQUENCES_FILE).add(make(state="ended", clips=[Clip(order=1)]))
    replies = []
    monkeypatch.setattr(daemon, "answer", lambda cb, text: replies.append(text))
    daemon.handle_web_press("cb", "web:redo:aa11bb22:1")
    assert "ما أقدر" in replies[0]


def test_web_forget_deletes_only_the_web_profile(tmp_path, monkeypatch, capsys):
    from course_recorder import cli
    monkeypatch.setattr(cfg, "SEQUENCES_FILE", tmp_path / "sequences.json")
    ran = []
    monkeypatch.setattr(cli.mac, "run", lambda cmd, *a, **k: ran.append(cmd) or "")
    monkeypatch.setattr(cli.helper, "run", lambda *a, **k: "GONE\n")  # HelpServer's saved sign-in too
    with pytest.raises(SystemExit) as e:
        cli.cmd_web_forget(None, None)
    assert e.value.code in (0, None)
    assert len(ran) == 1 and ran[0].startswith("rm -rf ") and ran[0].rstrip("'").endswith("/.cr-web-profile")


def test_web_forget_refuses_while_a_sequence_runs_or_the_path_is_odd(tmp_path, monkeypatch):
    from course_recorder import cli
    monkeypatch.setattr(cfg, "SEQUENCES_FILE", tmp_path / "sequences.json")
    ran = []
    monkeypatch.setattr(cli.mac, "run", lambda cmd, *a, **k: ran.append(cmd) or "")
    monkeypatch.setattr(cli.helper, "run", lambda *a, **k: ran.append("helper") or "")
    SequenceStore(cfg.SEQUENCES_FILE).add(make())
    with pytest.raises(SystemExit):
        cli.cmd_web_forget(None, None)
    monkeypatch.setattr(cfg, "SEQUENCES_FILE", tmp_path / "other.json")
    monkeypatch.setattr(cfg, "WEB_PROFILE", "~/Documents")
    with pytest.raises(SystemExit):
        cli.cmd_web_forget(None, None)
    assert ran == []


# --- privacy sweep (SC-007, FR-014): the address and host appear nowhere visible --------------------

SECRET_URL = "https://secret-host.example/private/path?token=abc123"


def test_the_address_never_reaches_messages_logs_status_or_reprs(tmp_path, monkeypatch, caplog, capsys):
    import logging

    from course_recorder import cli
    caplog.set_level(logging.DEBUG)
    monkeypatch.setattr(cfg, "SEQUENCES_FILE", tmp_path / "sequences.json")
    web = FakeWeb(second_clip_probes() + [video(state="signin")], nexts=["button"],
                  pages=[SECRET_URL + "/1", SECRET_URL + "/2"])
    env = make_env(web)
    seq = make()
    seq.url = SECRET_URL
    SequenceStore(cfg.SEQUENCES_FILE).add(seq)
    run_until_done(seq, env)
    # a broken step (its text could hold the address) is logged by type only
    boom = make()
    boom.url = SECRET_URL
    env2 = make_env(FakeWeb([video()]))
    env2.web.probe = lambda t: (_ for _ in ()).throw(RuntimeError(SECRET_URL))
    for _ in range(sq.STEP_ERRORS_MAX + 1):
        sq.safe_step(boom, env2)
    SequenceStore(cfg.SEQUENCES_FILE).put(seq)
    with pytest.raises(SystemExit):
        cli.cmd_web_status(None, type("A", (), {"id": seq.id})())
    seen = " ".join(env.said + env2.said + [r.getMessage() for r in caplog.records]
                    + [repr(seq), repr(seq.clips), capsys.readouterr().out, str(seq.summary)])
    for needle in ("secret-host", "token=abc123", "private/path"):
        assert needle not in seen


# --- feature 008: program folders, skipped lessons, following each video ---------------------------

def test_a_lesson_with_a_program_is_saved_in_that_programs_folder():
    web = FakeWeb([video(current=0, program="الشهر ١"), video(state="ended", current=100, program="الشهر ١"),
                   video(current=0, sid=8, title="الدرس الثاني | موقع", program="الشهر ١"),
                   video(state="ended", current=100, sid=8, title="الدرس الثاني | موقع", program="الشهر ١")],
                  nexts=["list"])
    env = make_env(web)
    seq = make()
    run_until_done(seq, env)
    assert [c.file for c in seq.clips] == ["الشهر ١/الدرس الأول.mp4", "الشهر ١/الدرس الثاني.mp4"]
    assert all(c.program == "الشهر ١" for c in seq.clips)


def test_no_program_means_the_old_flat_name():
    web = FakeWeb(second_clip_probes(), nexts=["button"])
    seq = make()
    run_until_done(seq, make_env(web))
    assert all("/" not in c.file for c in seq.clips)


def test_unsafe_characters_in_a_program_name_cannot_make_a_path():
    seq = make()
    c = Clip(order=1, title="درس", program="../../etc/passwd")
    name = sq.clip_basename(seq, c)
    assert name.count("/") == 1 and not name.startswith(("/", "."))


def test_a_lesson_without_a_video_is_skipped_listed_and_not_a_failure():
    none = video(state="none", title="قراءة | موقع", duration=0, current=0, sid=0, program="الشهر ١")
    web = FakeWeb([video(current=0, program="الشهر ١"), video(state="ended", current=100, program="الشهر ١")]
                  + [none] * 9
                  + [video(current=0, sid=8, title="الدرس الثاني | موقع", program="الشهر ١"),
                     video(state="ended", current=100, sid=8, title="الدرس الثاني | موقع", program="الشهر ١")],
                  nexts=["list", "list"])
    env = make_env(web)
    seq = make(limit=2)
    run_until_done(seq, env, limit=80)
    assert len(seq.clips) == 2 and seq.summary["problems"] == 0 and seq.summary["recorded"] == 2
    assert seq.skipped == [{"program": "الشهر ١", "title": "قراءة"}] and seq.summary["skipped"] == 1
    assert any("تخطيت 1 درس" in t for t in env.said)  # told in the summary


def test_skipped_lessons_do_not_count_toward_the_limit():
    none = video(state="none", title="قراءة | موقع", duration=0, current=0, sid=0)
    web = FakeWeb([video(current=0), video(state="ended", current=100)] + [none] * 9
                  + [video(current=0, sid=8, title="ب | موقع"), video(state="ended", current=100, sid=8, title="ب | موقع")],
                  nexts=["list", "list"])
    seq = make(limit=2)
    run_until_done(seq, make_env(web), limit=80)
    assert len(seq.clips) == 2  # the skipped lesson was not the second of the two


def test_a_first_page_without_a_video_still_fails_as_before():
    none = video(state="none", title="صفحة | موقع", duration=0, current=0, sid=0)
    seq = make()
    run_until_done(seq, make_env(FakeWeb([none])), limit=40)
    assert seq.state == "failed" and seq.summary["reason"] == "no_video"


def test_every_clip_after_the_first_gets_a_start_line_with_its_program():
    web = FakeWeb([video(current=0, program="الشهر ١"), video(state="ended", current=100, program="الشهر ١"),
                   video(current=0, sid=8, title="الدرس الثاني | موقع", program="الشهر ١"),
                   video(state="ended", current=100, sid=8, title="الدرس الثاني | موقع", program="الشهر ١")],
                  nexts=["list"])
    env = make_env(web)
    run_until_done(make(), env)
    starts = [t for t in env.said if t.startswith(("🔴", "🎬"))]
    assert len(starts) == 2 and "الشهر ١" in starts[0] and "رقم 2" in starts[1] and "الدرس الثاني" in starts[1]


def test_restart_while_a_server_sequence_waits_for_sign_in_has_no_browser_up():
    seq = make(state="waiting_signin")
    env = make_env(FakeWeb([video()]))
    sq.recover(seq, env)
    assert env.runs[seq.id].session is False
    mac = make("bb22cc33", state="waiting_signin", recorder="mac")
    sq.recover(mac, env)
    assert env.runs[mac.id].session is True


def test_all_programs_runs_each_program_in_order_one_folder_each():
    a = lambda **k: video(program="أ", **k)
    b = lambda **k: video(program="ب", **k)
    gap = [video(state="none", title="", duration=0, current=0, sid=0)] * 9  # a program page: no video
    web = FakeWeb(gap + [a(current=0), a(state="ended", current=100)] + gap
                  + [b(current=0, sid=9, title="درس ب | موقع"), b(state="ended", current=100, sid=9, title="درس ب | موقع")],
                  nexts=["list", None, "list"])
    web.programs = ["https://x.example/p/1", "https://x.example/p/2"]
    env = make_env(web)
    seq = make(all_programs=True)
    run_until_done(seq, env, limit=200)
    assert [c.file for c in seq.clips] == ["أ/الدرس الأول.mp4", "ب/درس ب.mp4"]
    assert seq.program_index == 1 and web.opened[-1] == "https://x.example/p/2"
    assert not any("x.example" in t for t in env.said)  # the pages never reach a message


def test_all_programs_with_no_program_cards_fails_clearly():
    web = FakeWeb([video(state="none", title="", duration=0, current=0, sid=0)])
    seq = make(all_programs=True)
    run_until_done(seq, make_env(web), limit=40)
    assert seq.state == "failed"


def test_a_programs_run_records_the_lessons_of_the_programs_own_list_and_skips_the_known_ones():
    gap = [video(state="none", title="", duration=0, current=0, sid=0)] * 9  # the program page: no video yet
    one = lambda n: [video(current=0, sid=n, title=f"درس {n}"), video(state="ended", current=100, sid=n, title=f"درس {n}")]
    web = FakeWeb(one(1) + one(3), nexts=[])
    web.programs = ["https://x.example/p/1"]
    web.lessons = ["https://x.example/p/1/a", "https://x.example/p/1/b", "https://x.example/p/1/c"]
    env = make_env(web)
    seq = make(all_programs=True, known=["/p/1/b"])  # the middle lesson was recorded in an earlier run
    run_until_done(seq, env, limit=300)
    assert web.opened[-2:] == ["https://x.example/p/1/a", "https://x.example/p/1/c"]  # b never opened
    assert [c.title for c in seq.clips] == ["درس 1", "درس 3"] and seq.summary["reason"] == "no_next"
    assert not any("x.example" in t for t in env.said)


def test_a_programs_run_with_every_lesson_known_moves_on_to_the_next_program():
    gap = [video(state="none", title="", duration=0, current=0, sid=0)] * 12
    web = FakeWeb(gap)
    web.programs = ["https://x.example/p/1", "https://x.example/p/2"]
    web.lessons = ["https://x.example/p/1/a"]
    env = make_env(web)
    seq = make(all_programs=True, known=["/p/1/a"])
    run_until_done(seq, env, limit=300)
    assert seq.program_index == 1 and "https://x.example/p/1/a" not in web.opened


def test_a_programs_run_with_a_lesson_list_does_not_stop_after_many_lessons_without_video():
    gap = [video(state="none", title="", duration=0, current=0, sid=0)] * 400
    web = FakeWeb(gap + [video(current=0, sid=7, title="درس أخير"), video(state="ended", current=100, sid=7, title="درس أخير")])
    web.programs = ["https://x.example/p/1"]
    web.lessons = [f"https://x.example/p/1/l{n}" for n in range(30)]
    seq = make(all_programs=True)
    run_until_done(seq, make_env(web), limit=2000)
    assert len(seq.skipped) >= 26 and seq.summary["reason"] == "no_next"
    assert "https://x.example/p/1/l29" in web.opened  # the last lesson of the list was still reached


def test_a_program_page_that_opens_on_a_playing_known_lesson_is_not_recorded_again():
    web = FakeWeb([video(current=0, sid=1, title="درس معروف")])
    web.programs = ["https://x.example/p/1"]
    web.lessons = ["https://x.example/p/1/a", "https://x.example/p/1/b"]
    seq = make(all_programs=True, known=["/p/1/a"])
    env = make_env(web)
    for _ in range(3):
        sq.step(seq, env)
        env.clock.tick()
    assert web.opened[-1] == "https://x.example/p/1/b"  # the list decided...
    assert web.calls.index("probe") == 3 and web.opened.index("https://x.example/p/1/b") == 2  # ...before any video was looked at
    assert "https://x.example/p/1/a" not in web.opened
