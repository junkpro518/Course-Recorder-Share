"""HelpServer control, feature 008: the saved sign-in, the sign-in browser, courses first."""

import pytest

from course_recorder import config as cfg
from course_recorder import helper


@pytest.fixture
def sent(monkeypatch):
    """Record every command sent to HelpServer; answers come from `sent.answers`."""
    class Box(list):
        answers: dict = {}
    box = Box()

    def fake_run(cmd, timeout=60, stdin=None):
        box.append(cmd)
        for key, out in box.answers.items():
            if key in cmd:
                return out
        return ""
    monkeypatch.setattr(helper, "run", fake_run)
    return box


def test_close_signin_says_whether_a_browser_was_open(sent):
    sent.answers = {"echo OPEN": "OPEN\n"}
    assert helper.close_signin() is True
    sent.answers = {}
    assert helper.close_signin() is False
    assert all(cfg.HELPER_SIGNIN_TOOL in c and " stop" in c for c in sent)  # the tool itself closes it


def test_screen_check_accepts_the_sign_in_screen_as_free(sent, monkeypatch):
    monkeypatch.setattr(helper, "available", lambda: True)
    sent.answers = {"df -BG": "20G\n4000\n"}
    ok, _ = helper.ready()
    assert ok
    cmd = sent[-1]
    # the lock owner is accepted when it is in the course pid file OR in the sign-in pid file
    assert cfg.HELPER_SIGNIN_PIDS in cmd and helper._PIDS in cmd


def test_screen_taken_by_another_project_still_blocks(sent, monkeypatch):
    monkeypatch.setattr(helper, "available", lambda: True)
    sent.answers = {"df -BG": "20G\n4000\nDISPLAY\n"}
    assert helper.ready() == (False, "display")


def test_course_start_uses_the_private_profile_and_closes_sign_in_first(sent):
    sent.answers = {"echo OPEN": "OPEN\n"}
    closed = helper.start()
    assert closed is True
    first, last = sent[0], sent[-1]
    assert " stop" in first and cfg.HELPER_SIGNIN_TOOL in first
    assert f"--user-data-dir={helper.PROFILE}" in last
    assert cfg.HELPER_SIGNIN_PROFILE not in last


def test_sequence_start_uses_the_saved_profile_and_never_wipes_it(sent):
    helper.start(persistent=True)
    last = sent[-1]
    assert f"--user-data-dir={cfg.HELPER_SIGNIN_PROFILE}" in last
    assert "--hide-crash-restore-bubble" in last
    assert "Singleton" in last  # a stale lock after a killed browser is cleared
    assert "about:blank" in last
    assert not any(f"rm -rf {cfg.HELPER_SIGNIN_PROFILE}" in c for c in sent)
    # cleanup after a sequence never deletes it either
    helper.cleanup()
    assert not any(f"rm -rf {cfg.HELPER_SIGNIN_PROFILE}" in c for c in sent)


def test_forget_signin_stops_the_browser_then_removes_only_the_profile(sent):
    sent.answers = {"echo GONE": "GONE\n"}
    assert helper.forget_signin() is True
    assert " stop" in sent[0]
    assert f"rm -rf {cfg.HELPER_SIGNIN_PROFILE}" in sent[-1]


def test_forget_signin_reports_nothing_removed(sent):
    assert helper.forget_signin() is False


def test_open_signin_passes_whole_minutes_only(sent):
    helper.open_signin(30)
    assert f"{cfg.HELPER_SIGNIN_TOOL} start --minutes 30" in sent[-1]
    with pytest.raises(ValueError):
        helper.open_signin("30; rm -rf ~")
