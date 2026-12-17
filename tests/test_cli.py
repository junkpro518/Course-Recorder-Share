"""CLI commands of feature 008: the sign-in browser and «forget» (HelpServer is always faked)."""

import json
from datetime import datetime, timedelta

import pytest

from course_recorder import cli, helper
from course_recorder import config as cfg
from course_recorder.sequence import Clip, Sequence, SequenceStore
from course_recorder.store import Course


class Args:
    minutes = 30


def call(fn, capsys, args=Args()):
    with pytest.raises(SystemExit) as e:
        fn(StoreStub(), args)
    captured = capsys.readouterr()
    return e.value.code or 0, json.loads(captured.out.strip().splitlines()[-1]), captured.err


class StoreStub:
    def __init__(self, courses=()):
        self.courses = list(courses)

    def all(self):
        return self.courses


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(cfg, "SEQUENCES_FILE", tmp_path / "sequences.json")
    monkeypatch.setattr(helper, "available", lambda: True)
    opened = []
    monkeypatch.setattr(helper, "open_signin", lambda minutes: opened.append(minutes) or "ok")
    monkeypatch.setattr(helper, "close_signin", lambda: True)
    return opened


def server_course(minutes_from_now, status="scheduled"):
    t = datetime.now(cfg.TZ) + timedelta(minutes=minutes_from_now)
    return Course(id="c1", name="x", start=t, end=t + timedelta(hours=1), link="L", recorder="server",
                  status=status)


def test_signin_opens_when_it_is_safe(env, capsys):
    code, data, err = call(cli.cmd_signin, capsys)
    assert code == 0 and data["ok"] is True and env == [30]
    assert "vnc" not in err and "http" not in err


def test_signin_refuses_when_helpserver_is_offline(env, monkeypatch, capsys):
    monkeypatch.setattr(helper, "available", lambda: False)
    code, data, _ = call(cli.cmd_signin, capsys)
    assert code == 2 and data["error"] == "offline" and env == []


def test_signin_refuses_when_a_course_is_close_on_helpserver(env, monkeypatch, capsys):
    monkeypatch.setattr(StoreStub, "all", lambda self: [server_course(40)])
    code, data, _ = call(cli.cmd_signin, capsys)
    assert code == 1 and data["error"] == "course_soon" and data["minutes"] == cfg.SIGNIN_GUARD_MIN and env == []


def test_signin_refuses_during_a_recording_course(env, monkeypatch, capsys):
    monkeypatch.setattr(StoreStub, "all", lambda self: [server_course(-10, status="recording")])
    code, data, _ = call(cli.cmd_signin, capsys)
    assert code == 1 and data["error"] == "course_soon" and env == []


def test_a_course_far_away_does_not_block(env, monkeypatch, capsys):
    monkeypatch.setattr(StoreStub, "all", lambda self: [server_course(240)])
    code, data, _ = call(cli.cmd_signin, capsys)
    assert code == 0 and env == [30]


def test_signin_refuses_while_a_sequence_records_but_not_while_it_waits_for_sign_in(env, capsys):
    store = SequenceStore(cfg.SEQUENCES_FILE)
    store.add(Sequence(id="aa11bb22", url="https://x.example/", created_at=datetime.now(cfg.TZ),
                       recorder="server", state="recording"))
    code, data, _ = call(cli.cmd_signin, capsys)
    assert code == 1 and data["error"] == "busy" and env == []
    seq = store.get("aa11bb22")
    seq.state = "waiting_signin"
    store.put(seq)
    code, data, _ = call(cli.cmd_signin, capsys)
    assert code == 0 and env == [30]


def test_signin_stop_closes_it_and_keeps_the_saved_sign_in(env, capsys):
    code, data, err = call(cli.cmd_signin_stop, capsys)
    assert code == 0 and data["ok"] is True and "باقي" in err


def test_forget_reports_only_what_was_removed(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cfg, "SEQUENCES_FILE", tmp_path / "sequences.json")
    monkeypatch.setattr(cli.mac, "run", lambda *a, **k: "")
    monkeypatch.setattr(helper, "run", lambda *a, **k: "")  # nothing saved on HelpServer
    code, data, _ = call(cli.cmd_web_forget, capsys)
    assert code == 0 and data["removed"] == ["mac"]
    monkeypatch.setattr(helper, "run", lambda cmd, *a, **k: "GONE\n" if "rm -rf" in cmd else "")
    code, data, _ = call(cli.cmd_web_forget, capsys)
    assert data["removed"] == ["helpserver", "mac"]


def test_forget_says_so_when_helpserver_does_not_answer(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cfg, "SEQUENCES_FILE", tmp_path / "sequences.json")
    monkeypatch.setattr(cli.mac, "run", lambda *a, **k: "")

    def down(*a, **k):
        raise helper.HelperError("down")
    monkeypatch.setattr(helper, "run", down)
    code, data, err = call(cli.cmd_web_forget, capsys)
    assert code == 2 and data["error"] == "unreachable" and data["removed"] == ["mac"] and "HelpServer" in err


# --- FR-012: progress on demand (state of the current clip, elapsed time, videos remaining) ----------

def _seq_with(clip, queue=None):
    return Sequence(id="aa11bb22", url="https://x.example/", state="recording", clips=[clip], queue=queue)


def test_progress_of_a_clip_being_recorded_shows_elapsed_and_remaining():
    now = datetime.now(cfg.TZ)
    s = _seq_with(Clip(order=1, title="الدرس", started_at=now - timedelta(seconds=90)), queue=["/a", "/b"])
    out = cli._web_public(s)
    assert out["clip_state"] == "playing" and out["remaining"] == 2
    assert 89 <= out["elapsed_s"] <= 100


def test_progress_unknown_remaining_and_clip_states():
    now = datetime.now(cfg.TZ)
    started = now - timedelta(seconds=60)
    checking = Clip(order=1, started_at=started, ended_at=now)
    saved = Clip(order=1, started_at=started, ended_at=now, quality={"ok": True})
    failed = Clip(order=1, started_at=started, ended_at=now, partial=True, quality={"ok": False})
    assert cli._web_public(_seq_with(checking))["clip_state"] == "checking"
    out = cli._web_public(_seq_with(saved))
    assert out["clip_state"] == "saved" and out["remaining"] is None and out["elapsed_s"] is None
    assert cli._web_public(_seq_with(failed))["clip_state"] == "failed"


def test_progress_without_any_clip_is_empty():
    out = cli._web_public(Sequence(id="aa11bb22", url="https://x.example/"))
    assert out["clip_state"] is None and out["elapsed_s"] is None
