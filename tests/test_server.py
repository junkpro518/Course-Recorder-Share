"""Feature 003: HelpServer records, the Mac takes over when it fails (all remote calls faked)."""

from datetime import timedelta

import pytest

from course_recorder import daemon, helper
from course_recorder.store import Course, Store
from test_daemon import M, S, fake  # noqa: F401  (fixture)

REAL_TRY_PULL = daemon.try_pull  # the daemon fixture replaces it


@pytest.fixture
def srv(fake, monkeypatch):
    fake.helper_ready, fake.helper_up, fake.join_status = (True, ""), True, "joined"
    fake.helper_state, fake.ffmpeg, fake.archived = "in", True, True
    monkeypatch.setattr(helper, "run", lambda *a, **k: (_ for _ in ()).throw(AssertionError("real helper call")))
    monkeypatch.setattr(helper, "ready", lambda: fake.helper_ready)
    monkeypatch.setattr(helper, "available", lambda: fake.helper_up)
    for name in ("start", "stop", "delete", "cleanup"):
        monkeypatch.setattr(helper, name, lambda *a, n=name: fake.calls.append(f"h.{n}"))
    monkeypatch.setattr(helper, "record", lambda cid: fake.calls.append("h.record") or f"/h/{cid}/part-1.mkv")
    monkeypatch.setattr(helper, "recording", lambda cid: fake.ffmpeg)
    monkeypatch.setattr(helper, "parts", lambda cid: [f"/h/{cid}/part-1.mkv"])
    monkeypatch.setattr(helper, "archive", lambda path, name: fake.archived)
    monkeypatch.setattr(daemon.webjoin, "join", lambda link, name, timeout=90, target="mac":
                        fake.calls.append(f"join:{target}") or fake.join_status)
    monkeypatch.setattr(daemon.webjoin, "state", lambda target="mac", link="": fake.helper_state if target == "helper" else fake.web_state)
    monkeypatch.setattr(daemon.webjoin, "leave_and_close", lambda target="mac", link="": fake.calls.append(f"leave:{target}"))
    monkeypatch.setattr(daemon.webjoin, "_evaluate", lambda *a, **k: "left")
    return fake


def server_course(**kw):
    base = dict(id="s1", name="دورة", start=S, end=S + 60 * M, link="L", recorder="server")
    base.update(kw)
    return Course(**base)


def test_server_check_open_record(srv):
    c = server_course()
    daemon.srv_check(c)
    assert c.status == "ready" and c.steps["check"]["ok"]
    daemon.srv_open(c)
    assert c.status == "opening" and c.admitted and "join:helper" in srv.calls
    daemon.srv_record(c)
    assert c.status == "recording" and c.steps["server_parts"] == ["/h/s1/part-1.mkv"]
    assert "HelpServer" in srv.sent[-1][0]


def test_not_ready_moves_to_ready_mac(srv):
    srv.helper_ready = (False, "offline")
    c = server_course(status="scheduled")
    daemon.srv_check(c)
    assert c.recorder == "mac" and c.status == "scheduled" and c.steps["takeover"]["reason"] == "offline"
    assert srv.sent[-1][0].startswith("🔁 الماك استلم")


def test_neither_ready_alerts_once_and_retries(srv):
    srv.helper_ready, srv.problems = (False, "offline"), ["unreachable"]
    c = server_course()
    daemon.srv_check(c)
    daemon.srv_check(c)  # still inside the 2-minute wait: nothing new
    assert c.recorder == "server" and "srv_retry_at" in c.steps
    assert sum("لا HelpServer ولا الماك" in t for t, _ in srv.sent) == 1


def test_signin_wall_hands_to_mac(srv):
    srv.join_status = "signin"
    c = server_course(status="ready", steps={"check": {"ok": True}})
    daemon.srv_open(c)
    assert c.recorder == "mac" and c.steps["takeover"]["reason"] == "signin"
    assert "تسجيل دخول" in srv.sent[-1][0]


def test_busy_mac_keeps_course_on_server_and_retries(srv, monkeypatch):
    other = Course(id="m1", name="الأولى", start=S, end=S + 90 * M, link="L2", recorder="mac",
                   status="opening")
    monkeypatch.setattr(daemon, "courses", lambda: [other])
    srv.join_status = "signin"
    c = server_course(status="ready", steps={"check": {"ok": True}})
    daemon.srv_open(c)
    assert c.recorder == "server" and "takeover" not in c.steps and "open" not in c.steps
    assert "srv_retry_at" in c.steps and "مشغول بـ«الأولى»" in srv.sent[-1][0]
    calls = len(srv.calls)
    daemon.srv_open(c)  # inside the 2-minute wait: nothing
    assert len(srv.calls) == calls and sum("مشغول" in t for t, _ in srv.sent) == 1
    other.status = "saved"  # the Mac is free again: the next failure hands it over
    c.steps.pop("srv_retry_at")
    daemon.srv_open(c)
    assert c.recorder == "mac" and c.steps["takeover"]["reason"] == "signin"


def test_open_retries_once_after_a_devtools_timeout(srv, monkeypatch):
    tries = []

    def flaky(link, name, timeout=90, target="mac"):
        tries.append(target)
        if len(tries) == 1:
            raise TimeoutError("websocket")
        return "joined"
    monkeypatch.setattr(daemon.webjoin, "join", flaky)
    c = server_course(status="ready", steps={"check": {"ok": True}})
    daemon.srv_open(c)
    assert tries == ["helper", "helper"] and c.recorder == "server" and c.admitted


def test_drop_for_three_minutes_mac_takes_over_and_keeps_part(srv):
    c = server_course(status="recording", admitted=True,
                      steps={"server_parts": ["/h/s1/part-1.mkv"], "record_started_at": S.isoformat()})
    srv.helper_up = False
    daemon.srv_watch(c)
    srv.now += 2 * M
    daemon.srv_watch(c)
    assert c.recorder == "server"
    srv.now += 1 * M
    daemon.srv_watch(c)
    assert c.recorder == "mac" and c.steps["server_parts"] == ["/h/s1/part-1.mkv"]
    assert c.steps["record_started_at"] == S.isoformat()


def test_ffmpeg_died_restarts_a_new_part(srv):
    c = server_course(status="recording", admitted=True, steps={"server_parts": ["/h/s1/part-1.mkv"]})
    srv.ffmpeg = False
    daemon.srv_watch(c)
    assert len(c.steps["server_parts"]) == 2


def test_early_end_then_unknown_page_waits_instead_of_taking_over(srv):
    # 2026-10-28: the meeting ended 12 minutes early; while HelpServer reopened the link the page
    # read "unknown", that counted as lost, and the Mac joined a closed meeting 6 minutes later.
    c = server_course(status="recording", admitted=True, end=S + 90 * M,
                      steps={"server_parts": ["/h/s1/part-1.mkv"]})
    srv.helper_state, srv.now = "ended", S + 48 * M
    daemon.srv_watch(c)
    srv.helper_state = "unknown"
    for _ in range(8):
        srv.now += 1 * M
        daemon.srv_watch(c)
    assert c.recorder == "server" and c.status == "recording" and "takeover" not in c.steps
    srv.now += 3 * M
    daemon.srv_watch(c)
    assert c.recorder == "server" and c.status == "stopping"


def test_not_in_meeting_five_minutes_after_start(srv):
    srv.helper_state = "unknown"
    c = server_course(status="opening", steps={"check": {}, "open": {}})
    srv.now = S + 6 * M
    daemon.srv_watch(c)
    assert c.recorder == "mac" and c.steps["takeover"]["reason"] == "not_in_meeting"


def test_server_save_pulls_cleans_and_archives(srv, tmp_path, monkeypatch):
    monkeypatch.setattr(daemon.cfg, "RECORDINGS_DIR", tmp_path)
    monkeypatch.setattr(daemon, "try_pull", REAL_TRY_PULL)
    pulled = []
    def pull(seg, local):
        pulled.append(seg)
        local.parent.mkdir(parents=True, exist_ok=True)
        local.write_bytes(b"x")
        return local
    monkeypatch.setattr(helper, "pull", pull)
    monkeypatch.setattr(daemon, "join", lambda parts, out, reencode=False: out.write_bytes(b"v"))
    monkeypatch.setattr(daemon, "verify", lambda path, c: {"verified": True, "problems": [], "duration_s": 3600})
    c = server_course(status="stopping", recording={"partial": False, "stop_pending": True})
    daemon.srv_complete_stop(c)
    assert c.status == "saved" and pulled == ["/h/s1/part-1.mkv"]
    assert "h.delete" in srv.calls and "h.cleanup" in srv.calls and "quit_apps" not in srv.calls
    assert c.recording["archive"]["done"]


def test_cleanup_runs_even_when_delete_fails(srv, tmp_path, monkeypatch):
    """2026-10-31: delete failed, so Chromium and Xvfb stayed on HelpServer until the next course."""
    monkeypatch.setattr(daemon.cfg, "RECORDINGS_DIR", tmp_path)
    monkeypatch.setattr(daemon, "try_pull", REAL_TRY_PULL)
    def pull(seg, local):
        local.parent.mkdir(parents=True, exist_ok=True)
        local.write_bytes(b"x")
        return local
    monkeypatch.setattr(helper, "pull", pull)
    monkeypatch.setattr(helper, "delete", lambda cid: (_ for _ in ()).throw(helper.HelperError("x")))
    monkeypatch.setattr(daemon, "join", lambda parts, out, reencode=False: out.write_bytes(b"v"))
    monkeypatch.setattr(daemon, "verify", lambda path, c: {"verified": True, "problems": [], "duration_s": 3600})
    c = server_course(status="stopping", recording={"partial": False, "stop_pending": True})
    daemon.srv_complete_stop(c)
    assert c.status == "saved" and "h.cleanup" in srv.calls


def test_archive_failure_retries_then_alerts(srv, tmp_path):
    srv.archived = False
    f = tmp_path / "a.mp4"
    f.write_bytes(b"v")
    c = server_course(status="saved", recording={"server_path": str(f)})
    daemon.archive(c)
    assert c.recording["archive"]["next_try"]
    srv.now += timedelta(hours=25)
    daemon.archive(c)
    assert c.recording["archive"]["next_try"] is None and "NAS" in srv.sent[-1][0]


def test_mac_after_takeover_joins_server_part_first(srv, tmp_path, monkeypatch):
    monkeypatch.setattr(daemon.cfg, "RECORDINGS_DIR", tmp_path)
    order, joined = [], {}
    def pull(seg, local):
        order.append(seg)
        local.parent.mkdir(parents=True, exist_ok=True)
        local.write_bytes(b"x")
        return local
    monkeypatch.setattr(helper, "pull", pull)
    monkeypatch.setattr(daemon.mac, "pull", pull)
    monkeypatch.setattr(daemon, "join", lambda parts, out, reencode=False: joined.update(n=len(parts), re=reencode) or out.write_bytes(b"v"))
    monkeypatch.setattr(daemon, "verify", lambda path, c: {"verified": True, "problems": [], "duration_s": 3600})
    c = Course(id="m1", name="دورة", start=S, end=S + 60 * M, link="L", recorder="mac", status="stopping",
               steps={"server_parts": ["/h/m1/part-1.mkv"]},
               recording={"segments": ["/Users/x/mac.mkv"], "base": "b", "pull_attempts": 0,
                          "first_pull_at": S.isoformat(), "stopped_at": S.isoformat()})
    REAL_TRY_PULL(c)
    assert order == ["/h/m1/part-1.mkv", "/Users/x/mac.mkv"] and joined == {"n": 2, "re": True}
    assert "h.delete" in srv.calls and "quit_apps" in srv.calls


def test_helper_start_never_carries_the_link(monkeypatch):
    cmds = []
    monkeypatch.setattr(helper, "run", lambda cmd, **k: cmds.append(cmd) or "")
    helper.start()
    # cmds[0] closes the sign-in browser (feature 008); the last one starts the screen and browser
    assert cmds and "zoom" not in cmds[-1].lower() and "about:blank" in cmds[-1]


def test_helper_ready_reasons(monkeypatch):
    monkeypatch.setattr(helper, "available", lambda: True)
    for out, want in (("400G\n6000\n", (True, "")), ("3G\n6000\n", (False, "disk")),
                      ("400G\n900\n", (False, "memory")), ("400G\n6000\nBUSY\n", (False, "busy")),
                      ("400G\n6000\nDISPLAY\n", (False, "display"))):
        monkeypatch.setattr(helper, "run", lambda cmd, o=out, **k: o)
        assert helper.ready() == want


def test_helper_start_stops_when_screen_is_taken(monkeypatch):
    """Another program on :99 is never killed; opening fails instead (FR-011e)."""
    cmds = []
    monkeypatch.setattr(helper, "run", lambda cmd, **k: cmds.append(cmd) or "")
    helper.start()
    cmd = cmds[-1]  # cmds[0] closes the sign-in browser (feature 008)
    kill, check = cmd.index(helper._KILL), cmd.index("/tmp/.X99-lock")
    assert kill < check < cmd.index("nohup Xvfb") and "exit 1" in cmd
    assert "pkill" not in cmd and "killall" not in cmd


def test_pick_recorder_overlap(monkeypatch):
    from course_recorder import schedule
    monkeypatch.setattr(schedule.cfg, "DEFAULT_RECORDER", "server")
    a = server_course(id="a")
    b = server_course(id="b", start=S + 30 * M, end=S + 90 * M)
    assert schedule.pick_recorder(b, [a]) == "mac"
    b.recorder = "mac"
    third = server_course(id="c", start=S + 10 * M, end=S + 40 * M)
    assert schedule.pick_recorder(third, [a, b]) is None
    assert schedule.pick_recorder(server_course(id="d", start=S + 5 * 60 * M, end=S + 6 * 60 * M), [a, b]) == "server"


def test_nas_archive_streams_over_sftp_and_checks_size(tmp_path, monkeypatch):
    f = tmp_path / "دورة 2026-10-21.mp4"
    f.write_bytes(b"x" * 5)
    calls, listing = [], {"text": ""}
    monkeypatch.setattr(helper, "run", lambda cmd, timeout=60, stdin=None:
                        calls.append(cmd) or listing["text"])
    monkeypatch.setattr(helper.cfg, "env", lambda k: None)
    assert helper.archive(f, f.name) is False and calls == []
    env = {"NAS_SSH": "u@nas:22", "NAS_DIR": "/share/recordings/"}
    monkeypatch.setattr(helper.cfg, "env", env.get)
    listing["text"] = f"-rwxrwxrwx 1 u users 5 Oct 21 22:00 {f.name}\n"
    assert helper.archive(f, f.name) is True
    assert "-T - sftp://u@nas:22/share/recordings/%D8%AF" in calls[0]
    assert "id_ed25519_nas_recorder" in calls[0] and "cat >" not in calls[0]
    listing["text"] = f"-rwxrwxrwx 1 u users 3 Oct 21 22:00 {f.name}\n"  # cut short
    assert helper.archive(f, f.name) is False


# Feature 005: HelpServer records in 10-minute pieces that leave it during the course.

def test_record_cuts_ten_minute_pieces_with_a_closed_list(monkeypatch):
    cmds = []
    monkeypatch.setattr(helper, "run", lambda cmd, **k: cmds.append(cmd) or "/h/s1/part-1-%03d.mkv\n")
    assert helper.record("s1") == "/h/s1/part-1-%03d.mkv"
    cmd = cmds[0]
    assert "-f segment -segment_time 600" in cmd and "n_forced*600" in cmd
    assert "-segment_list run-$r.csv -segment_list_type csv" in cmd and "part-$r-%03d.mkv" in cmd


def test_closed_lists_listed_pieces_in_order(monkeypatch):
    cmds = []
    monkeypatch.setattr(helper, "run", lambda cmd, **k: cmds.append(cmd) or "/h/s1/part-1-000.mkv\n/h/s1/part-1-001.mkv\n")
    assert helper.closed("s1") == ["/h/s1/part-1-000.mkv", "/h/s1/part-1-001.mkv"]
    assert "run-*.csv" in cmds[0] and "sort -V" in cmds[0]


@pytest.fixture
def pieces(srv, tmp_path, monkeypatch):
    """Fake HelpServer pieces: `srv.closed` are closed; copies finish on the next watch."""
    monkeypatch.setattr(daemon.cfg, "RECORDINGS_DIR", tmp_path)
    daemon._copies.clear()
    srv.closed, srv.copy_ok, srv.saved = [], True, []
    monkeypatch.setattr(daemon, "persist", lambda c: srv.saved.append(list(c.steps.get("server_copied", []))))
    monkeypatch.setattr(helper, "closed", lambda cid: list(srv.closed))
    def remove(path):
        srv.calls.append(f"rm:{path}")
        srv.closed.remove(path)
    monkeypatch.setattr(helper, "remove", remove)
    class Proc:
        def kill(self):
            srv.calls.append("kill")
    def start(path, local):
        srv.calls.append(f"copy:{path}")
        return Proc()
    def finish(proc, path, local):
        if not srv.copy_ok:
            raise helper.HelperError("size mismatch")
        local.parent.mkdir(parents=True, exist_ok=True)
        local.write_bytes(b"x")
        return local
    monkeypatch.setattr(helper, "start_pull", start)
    monkeypatch.setattr(helper, "finish_pull", finish)
    return srv


def test_closed_piece_is_copied_saved_then_deleted(pieces):
    c = server_course(status="recording", admitted=True, steps={"server_parts": ["/h/s1/part-1-%03d.mkv"]})
    pieces.closed = ["/h/s1/part-1-000.mkv"]
    daemon.srv_watch(c)
    assert pieces.calls[-1] == "copy:/h/s1/part-1-000.mkv" and "rm:/h/s1/part-1-000.mkv" not in pieces.calls
    daemon.srv_watch(c)
    assert c.steps["server_copied"] == ["part-1-000.mkv"] and pieces.saved[-1] == ["part-1-000.mkv"]
    assert "rm:/h/s1/part-1-000.mkv" in pieces.calls and pieces.closed == []


def test_failed_copy_never_deletes_and_alerts_once_after_30_minutes(pieces):
    c = server_course(status="recording", admitted=True, steps={"server_parts": ["/h/s1/part-1-%03d.mkv"]})
    pieces.closed, pieces.copy_ok = ["/h/s1/part-1-000.mkv"], False
    for _ in range(4):
        daemon.srv_watch(c)
        pieces.now += 10 * M
    assert not any(x.startswith("rm:") for x in pieces.calls) and c.steps["server_copied"] == []
    assert c.status == "recording" and "h.stop" not in pieces.calls
    alerts = [m for m, *_ in pieces.sent if "أجزاء التسجيل" in m]
    assert len(alerts) == 1
    pieces.copy_ok = True
    daemon.srv_watch(c)
    daemon.srv_watch(c)
    assert c.steps["server_copied"] == ["part-1-000.mkv"] and pieces.closed == []


def test_copied_piece_left_on_helpserver_is_deleted_not_copied_again(pieces):
    c = server_course(status="recording", admitted=True,
                      steps={"server_parts": ["/h/s1/part-1-%03d.mkv"], "server_copied": ["part-1-000.mkv"]})
    pieces.closed = ["/h/s1/part-1-000.mkv"]
    daemon.srv_watch(c)
    assert "rm:/h/s1/part-1-000.mkv" in pieces.calls and not any(x.startswith("copy:") for x in pieces.calls)


def test_end_joins_copied_pieces_then_the_rest_and_counts_runs(pieces, monkeypatch):
    monkeypatch.setattr(daemon, "try_pull", REAL_TRY_PULL)
    pulled, joined = [], {}
    def pull(seg, local):
        pulled.append(seg)
        local.parent.mkdir(parents=True, exist_ok=True)
        local.write_bytes(b"x")
        return local
    monkeypatch.setattr(helper, "pull", pull)
    monkeypatch.setattr(helper, "parts", lambda cid: ["/h/s1/part-1-000.mkv", "/h/s1/part-1-001.mkv"])
    monkeypatch.setattr(daemon, "join", lambda parts, out, reencode=False: joined.update(
        names=[p.name for p in parts], re=reencode) or out.write_bytes(b"v"))
    monkeypatch.setattr(daemon, "verify", lambda path, c: {"verified": True, "problems": [], "duration_s": 1500})
    c = server_course(status="stopping", recording={"partial": False, "stop_pending": True},
                      steps={"server_parts": ["/h/s1/part-1-%03d.mkv"], "server_copied": ["part-1-000.mkv"]})
    (daemon.cfg.RECORDINGS_DIR / ".parts" / "s1").mkdir(parents=True)
    (daemon.cfg.RECORDINGS_DIR / ".parts" / "s1" / "server-part-1-000.mkv").write_bytes(b"x")
    daemon.srv_complete_stop(c)
    assert pulled == ["/h/s1/part-1-001.mkv"]
    assert joined == {"names": ["server-part-1-000.mkv", "server-part-1-001.mkv"], "re": False}
    assert c.status == "saved" and not any("أجزاء" in m for m, *_ in pieces.sent)


def test_takeover_puts_copied_pieces_before_the_mac_part(pieces, monkeypatch):
    monkeypatch.setattr(daemon, "try_pull", REAL_TRY_PULL)
    names = []
    def pull(seg, local):
        local.parent.mkdir(parents=True, exist_ok=True)
        local.write_bytes(b"x")
        return local
    monkeypatch.setattr(helper, "pull", pull)
    monkeypatch.setattr(daemon.mac, "pull", pull)
    monkeypatch.setattr(helper, "parts", lambda cid: ["/h/m1/part-1-000.mkv", "/h/m1/part-1-001.mkv"])
    monkeypatch.setattr(daemon, "join", lambda parts, out, reencode=False: names.extend(p.name for p in parts) or out.write_bytes(b"v"))
    monkeypatch.setattr(daemon, "verify", lambda path, c: {"verified": True, "problems": [], "duration_s": 3600})
    (daemon.cfg.RECORDINGS_DIR / ".parts" / "m1").mkdir(parents=True)
    (daemon.cfg.RECORDINGS_DIR / ".parts" / "m1" / "server-part-1-000.mkv").write_bytes(b"x")
    c = Course(id="m1", name="دورة", start=S, end=S + 60 * M, link="L", recorder="mac", status="stopping",
               steps={"server_parts": ["/h/m1/part-1-%03d.mkv"], "server_copied": ["part-1-000.mkv"]},
               recording={"segments": ["/Users/x/mac.mkv"], "base": "b", "pull_attempts": 0,
                          "first_pull_at": S.isoformat(), "stopped_at": S.isoformat()})
    REAL_TRY_PULL(c)
    assert names == ["server-part-1-000.mkv", "server-part-1-001.mkv", "mac.mkv"]
    assert any("كان على 2 أجزاء" in m for m, *_ in pieces.sent)


def test_takeover_keeps_the_copied_list_and_stops_the_copy(pieces):
    c = server_course(status="recording", admitted=True, steps={"server_parts": ["/h/s1/part-1-%03d.mkv"]})
    pieces.closed = ["/h/s1/part-1-000.mkv", "/h/s1/part-1-001.mkv"]
    daemon.srv_watch(c)
    daemon.srv_watch(c)  # first copied, second copy running
    daemon.to_mac(c, "removed")
    assert c.recorder == "mac" and c.steps["server_copied"] == ["part-1-000.mkv"]
    assert "kill" in pieces.calls and "s1" not in daemon._copies


def test_no_answer_from_helpserver_never_starts_a_second_recording(srv, monkeypatch):
    c = server_course(status="recording", admitted=True, steps={"server_parts": ["/h/s1/part-1-%03d.mkv"]})
    monkeypatch.setattr(helper, "recording", lambda cid: (_ for _ in ()).throw(helper.HelperError("timeout")))
    daemon.srv_watch(c)
    assert len(c.steps["server_parts"]) == 1 and "h.record" not in srv.calls


def test_recording_reads_yes_or_no_and_raises_without_an_answer(monkeypatch):
    monkeypatch.setattr(helper, "run", lambda cmd, **k: "no\n")
    assert helper.recording("s1") is False
    monkeypatch.setattr(helper, "run", lambda cmd, **k: "yes\n")
    assert helper.recording("s1") is True
    monkeypatch.setattr(helper, "run", lambda cmd, **k: (_ for _ in ()).throw(helper.HelperError("255")))
    with pytest.raises(helper.HelperError):
        helper.recording("s1")


def _taken_over(tmp_pieces, covered_pieces, stop_after_min, mac_began_after_min):
    """A course the Mac took over after HelpServer went quiet: `covered_pieces` 10-minute pieces are here."""
    names = [f"part-1-{i:03d}.mkv" for i in range(covered_pieces)]
    parts = daemon.cfg.RECORDINGS_DIR / ".parts" / "m1"
    parts.mkdir(parents=True, exist_ok=True)
    for n in names:
        (parts / f"server-{n}").write_bytes(b"x")
    return Course(id="m1", name="دورة", start=S, end=S + 60 * M, link="L", recorder="mac", status="stopping",
                  steps={"server_parts": ["/h/m1/part-1-%03d.mkv"], "server_copied": names,
                         "record_started_at": S.isoformat(),
                         "record": {"done_at": (S + mac_began_after_min * M).isoformat(), "ok": True}},
                  recording={"segments": ["/Users/x/mac.mkv"], "base": "b", "pull_attempts": 0,
                             "first_pull_at": S.isoformat(), "stopped_at": (S + stop_after_min * M).isoformat()})


@pytest.fixture
def takeover_join(pieces, monkeypatch):
    seen = {"joined": None, "mac_pulled": False}
    monkeypatch.setattr(helper, "parts", lambda cid: [])
    monkeypatch.setattr(daemon, "_duration", lambda p: 600.0 if p.name.startswith("server-") else 1500.0)
    def mac_pull(seg, local):
        seen["mac_pulled"] = True
        local.parent.mkdir(parents=True, exist_ok=True)
        local.write_bytes(b"x")
        return local
    monkeypatch.setattr(daemon.mac, "pull", mac_pull)
    def join(parts, out, reencode=False, trims=None):
        seen["joined"] = ([p.name for p in parts], trims)
        out.write_bytes(b"v")
    monkeypatch.setattr(daemon, "join", join)
    monkeypatch.setattr(daemon, "verify", lambda path, c: {"verified": True, "problems": [], "duration_s": 6000})
    return seen


def test_mac_part_is_dropped_when_helpserver_covered_the_whole_course(takeover_join):
    """2026-11-11: HelpServer never stopped; 10 pieces reach 79 s before the stop, so the Mac adds nothing."""
    c = _taken_over(None, 10, stop_after_min=101, mac_began_after_min=76)
    REAL_TRY_PULL(c)
    names, trims = takeover_join["joined"]
    assert not takeover_join["mac_pulled"] and "mac.mkv" not in names and len(names) == 10 and not trims
    assert c.recording["mac_dropped"] is True


def test_mac_part_is_trimmed_by_its_overlap_with_helpserver(takeover_join):
    c = _taken_over(None, 6, stop_after_min=90, mac_began_after_min=50)  # coverage ends at minute 60
    REAL_TRY_PULL(c)
    names, trims = takeover_join["joined"]
    assert names[-1] == "mac.mkv" and trims == {6: 600.0}


def test_mac_part_is_kept_whole_when_helpserver_stopped_before_it_began(takeover_join):
    c = _taken_over(None, 6, stop_after_min=90, mac_began_after_min=65)  # a gap, nothing repeated
    REAL_TRY_PULL(c)
    names, trims = takeover_join["joined"]
    assert names[-1] == "mac.mkv" and not trims


def test_helpserver_recording_is_stopped_cleanly_before_its_pieces_are_collected(takeover_join, pieces):
    c = _taken_over(None, 6, stop_after_min=90, mac_began_after_min=65)
    REAL_TRY_PULL(c)
    assert "h.stop" in pieces.calls


def test_every_silent_watch_is_logged_with_its_count(srv, caplog):
    c = server_course(status="recording", admitted=True, steps={"server_parts": ["/h/s1/part-1-%03d.mkv"]})
    srv.helper_up = False
    with caplog.at_level("INFO"):
        daemon.srv_watch(c)
        srv.now += timedelta(seconds=30)
        daemon.srv_watch(c)
    lines = [r.getMessage() for r in caplog.records if "no answer" in r.getMessage()]
    assert len(lines) == 2 and "#2" in lines[1]


YT = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"


@pytest.fixture
def yt(srv, monkeypatch):
    """HelpServer's YouTube tab: `srv.yt_play` says whether the stream starts, `srv.yt_state` how it looks later."""
    srv.yt_play, srv.yt_state, srv.stopped = True, "in", []
    monkeypatch.setattr(daemon.webjoin, "watch_youtube", lambda url, **k: srv.calls.append("yt.open") or srv.yt_play)
    monkeypatch.setattr(daemon.webjoin, "youtube_state", lambda: srv.yt_state)
    monkeypatch.setattr(daemon.webjoin, "leave", lambda target="mac", link="": srv.calls.append("zoom.leave"))
    monkeypatch.setattr(daemon, "stop_and_save", lambda c, text: srv.stopped.append(text))
    return srv


def lost_zoom_course(**kw):
    base = dict(status="recording", admitted=True, youtube=YT, steps={"server_parts": ["/h/s1/part-1-%03d.mkv"]})
    base.update(kw)
    return server_course(**base)


def test_zoom_removed_and_rejoin_failed_moves_helpserver_to_youtube(yt):
    yt.helper_state, yt.join_status = "removed", "blocked"
    c = lost_zoom_course()
    daemon.srv_watch(c)
    assert c.recorder == "server" and c.via_youtube and c.status == "recording"
    assert "yt.open" in yt.calls and "h.stop" not in yt.calls and "h.record" not in yt.calls  # same recording, no cut
    assert any("يوتيوب" in m for m, *_ in yt.sent) and not any(YT in m for m, *_ in yt.sent)


def test_youtube_that_never_plays_hands_the_course_to_the_mac(yt):
    yt.helper_state, yt.join_status, yt.yt_play = "removed", "blocked", False
    c = lost_zoom_course()
    daemon.srv_watch(c)
    assert c.recorder == "mac" and not c.via_youtube and c.steps["takeover"]["reason"] == "removed"


def test_without_a_youtube_link_a_lost_zoom_goes_straight_to_the_mac(yt):
    yt.helper_state, yt.join_status = "removed", "blocked"
    c = lost_zoom_course(youtube="")
    daemon.srv_watch(c)
    assert c.recorder == "mac" and "yt.open" not in yt.calls


def test_zoom_never_joined_does_not_use_youtube(yt):
    """User decision 2026-11-13: only when the meeting is lost after HelpServer was inside it."""
    yt.helper_state = "gone"
    c = lost_zoom_course(admitted=False, status="opening", steps={"open": {"ok": True}})
    yt.now = S + 6 * M
    daemon.srv_watch(c)
    assert c.recorder == "mac" and "yt.open" not in yt.calls


def test_zoom_gone_for_five_minutes_also_moves_to_youtube(yt):
    yt.helper_state = "unknown"
    c = lost_zoom_course()
    daemon.srv_watch(c)
    assert c.lost_since and not c.via_youtube
    yt.now += 6 * M
    daemon.srv_watch(c)
    assert c.via_youtube and c.recorder == "server"


def test_while_on_youtube_a_playing_stream_changes_nothing(yt):
    c = lost_zoom_course(via_youtube=True)
    daemon.srv_watch(c)
    assert c.recorder == "server" and c.status == "recording" and "join:helper" not in yt.calls and not yt.stopped


def test_while_on_youtube_zoom_is_never_rejoined_and_a_dead_stream_hands_over(yt):
    yt.yt_state = "unknown"
    c = lost_zoom_course(via_youtube=True)
    daemon.srv_watch(c)
    assert c.recorder == "server" and "join:helper" not in yt.calls
    yt.now += 6 * M
    daemon.srv_watch(c)
    assert c.recorder == "mac" and c.steps["takeover"]["reason"] == "youtube_lost"


def test_an_ended_stream_stops_and_saves_without_reopening_zoom(yt):
    yt.yt_state = "ended"
    c = lost_zoom_course(via_youtube=True, end=S + 5 * M)
    daemon.srv_watch(c)
    assert yt.stopped and "join:helper" not in yt.calls


# --- feature 008: courses come first over the user's sign-in browser -------------------------------

def test_a_course_closes_the_sign_in_browser_tells_the_user_and_stays_on_helpserver(srv, monkeypatch):
    monkeypatch.setattr(helper, "start", lambda *a, **k: srv.calls.append("h.start") or True)
    c = server_course()
    daemon.srv_check(c)
    daemon.srv_open(c)
    assert c.recorder == "server" and c.status == "opening"
    assert any("قفلت متصفح الدخول" in t and "الدورة" in t for t, _ in srv.sent)


def test_no_note_when_no_sign_in_browser_was_open(srv):
    c = server_course()
    daemon.srv_check(c)
    daemon.srv_open(c)
    assert not any("متصفح الدخول" in t for t, _ in srv.sent)


def test_a_course_start_never_asks_for_the_saved_profile(monkeypatch):
    seen = []
    monkeypatch.setattr(helper, "run", lambda cmd, **k: seen.append(cmd) or "")
    helper.start()
    assert "hs-screen-profile" not in seen[-1]
