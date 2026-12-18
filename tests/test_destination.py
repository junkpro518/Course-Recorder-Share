"""Feature 009: where finished recordings are kept (this machine, rclone, NAS)."""

import json
import logging
from pathlib import Path

import pytest

from course_recorder import destination, helper


def setenv(monkeypatch, **kv):
    for k in ("NAS_SSH", "NAS_DIR", "RECORDING_DESTINATION", "KEEP_LOCAL_COPY", "LOCAL_DIR", "RCLONE_REMOTE"):
        monkeypatch.delenv(k, raising=False)
    for k, v in kv.items():
        monkeypatch.setenv(k, v)


class Runner:
    """Stands in for `helper.run`: records commands, answers from a table of (substring -> output)."""

    def __init__(self, monkeypatch, answers=None):
        self.cmds, self.answers = [], answers or {}
        monkeypatch.setattr(helper, "run", self)
        monkeypatch.setattr(helper, "available", lambda: True)

    def __call__(self, cmd, timeout=60, stdin=None):
        self.cmds.append(cmd)
        for key, out in self.answers.items():
            if key in cmd:
                if isinstance(out, list):  # successive answers; the last one repeats
                    out = out.pop(0) if len(out) > 1 else out[0]
                if isinstance(out, Exception):
                    raise out
                return out
        return ""


# --- kind / label / keep_local -------------------------------------------------------------

def test_default_kind_is_nas_when_configured_else_local(monkeypatch):
    setenv(monkeypatch)
    assert destination.kind() == "local"
    setenv(monkeypatch, NAS_SSH="u@nas", NAS_DIR="/x/")
    assert destination.kind() == "nas"
    setenv(monkeypatch, NAS_SSH="u@nas", NAS_DIR="/x/", RECORDING_DESTINATION="rclone")
    assert destination.kind() == "rclone"
    setenv(monkeypatch, RECORDING_DESTINATION="LOCAL")
    assert destination.kind() == "local"


def test_labels_name_the_real_destination(monkeypatch):
    setenv(monkeypatch, RECORDING_DESTINATION="nas")
    assert "NAS" in destination.label()
    setenv(monkeypatch, RECORDING_DESTINATION="rclone")
    assert "السحابي" in destination.label()
    setenv(monkeypatch, RECORDING_DESTINATION="local")
    assert "جهاز التسجيل" in destination.label()


def test_keep_local_policy_defaults(monkeypatch):
    setenv(monkeypatch, NAS_SSH="u@nas", NAS_DIR="/x/")
    assert destination.keep_local() is False  # an existing NAS install keeps today's behaviour
    setenv(monkeypatch, RECORDING_DESTINATION="rclone", RCLONE_REMOTE="d:v")
    assert destination.keep_local() is True
    setenv(monkeypatch, RECORDING_DESTINATION="rclone", RCLONE_REMOTE="d:v", KEEP_LOCAL_COPY="delete")
    assert destination.keep_local() is False
    setenv(monkeypatch, NAS_SSH="u@nas", NAS_DIR="/x/", KEEP_LOCAL_COPY="keep")
    assert destination.keep_local() is True
    setenv(monkeypatch, RECORDING_DESTINATION="local", KEEP_LOCAL_COPY="delete")
    assert destination.keep_local() is True  # nothing is ever deleted when this machine is the destination


# --- local ---------------------------------------------------------------------------------

def test_local_names_lists_folder_sizes(monkeypatch):
    setenv(monkeypatch, RECORDING_DESTINATION="local", LOCAL_DIR="/data/rec")
    r = Runner(monkeypatch, {"find": "درس.mp4\t5\nدرس_2.mp4\t7\n"})
    assert destination.names("برنامج") == {"درس.mp4": 5, "درس_2.mp4": 7}
    assert "/data/rec/" in r.cmds[0] or "data/rec" in r.cmds[0]


def test_local_store_remote_moves_without_overwriting_and_checks_size(monkeypatch):
    setenv(monkeypatch, RECORDING_DESTINATION="local", LOCAL_DIR="/data/rec")
    r = Runner(monkeypatch)
    assert destination.store_remote("/h/w1/final.mp4", "برنامج/درس.mp4") is True
    cmd = r.cmds[0]
    assert "mv -n" in cmd and "stat -c %s" in cmd and "[ ! -e" in cmd


def test_local_store_failure_returns_false_and_never_raises(monkeypatch):
    setenv(monkeypatch, RECORDING_DESTINATION="local")
    Runner(monkeypatch, {"mv": helper.HelperError("full")})
    assert destination.store_remote("/h/a.mp4", "a.mp4") is False


def test_local_store_local_is_a_verified_noop_for_files_already_kept(monkeypatch, tmp_path):
    setenv(monkeypatch, RECORDING_DESTINATION="local")
    f = tmp_path / "a.mp4"
    f.write_bytes(b"x")
    assert destination.store_local(f, "a.mp4") is True
    assert destination.store_local(tmp_path / "missing.mp4", "m.mp4") is False


def test_home_relative_folder_is_expanded_on_the_recording_machine(monkeypatch):
    setenv(monkeypatch, RECORDING_DESTINATION="local")  # default folder is under the home directory
    r = Runner(monkeypatch)
    destination.store_remote("/h/a.mp4", "a.mp4")
    assert '"$HOME"' in r.cmds[0]


# --- rclone --------------------------------------------------------------------------------

def rc(monkeypatch, listing, **extra):
    setenv(monkeypatch, RECORDING_DESTINATION="rclone", RCLONE_REMOTE="gd:Courses", **extra)
    return Runner(monkeypatch, {"lsjson": json.dumps(listing), "stat -c %s": "5\n"})


def test_rclone_names_parses_lsjson(monkeypatch):
    rc(monkeypatch, [{"Name": "a.mp4", "Size": 5}, {"Name": "b.mp4", "Size": 9}])
    assert destination.names("p") == {"a.mp4": 5, "b.mp4": 9}


def test_rclone_missing_folder_is_empty_other_errors_raise(monkeypatch):
    setenv(monkeypatch, RECORDING_DESTINATION="rclone", RCLONE_REMOTE="gd:Courses")
    Runner(monkeypatch, {"lsjson": helper.HelperError("helper command failed (3): directory not found")})
    assert destination.names("p") == {}
    Runner(monkeypatch, {"lsjson": helper.HelperError("helper command failed (1): token expired")})
    with pytest.raises(helper.HelperError):
        destination.names("p")


def test_rclone_store_remote_copies_then_compares_size(monkeypatch):
    r = rc(monkeypatch, [{"Name": "a.mp4", "Size": 5}])
    assert destination.store_remote("/h/w/final.mp4", "p/a.mp4") is True
    assert any("rclone copyto" in c and "--ignore-existing" in c for c in r.cmds)
    r = rc(monkeypatch, [{"Name": "a.mp4", "Size": 3}])  # cut short
    assert destination.store_remote("/h/w/final.mp4", "p/a.mp4") is False


def test_rclone_error_keeps_the_file_and_returns_false(monkeypatch):
    setenv(monkeypatch, RECORDING_DESTINATION="rclone", RCLONE_REMOTE="gd:Courses")
    Runner(monkeypatch, {"copyto": helper.HelperError("quota")})
    assert destination.store_remote("/h/a.mp4", "a.mp4") is False


def test_rclone_store_local_streams_through_the_recording_machine(monkeypatch, tmp_path):
    f = tmp_path / "a.mp4"
    f.write_bytes(b"12345")
    setenv(monkeypatch, RECORDING_DESTINATION="rclone", RCLONE_REMOTE="gd:Courses")
    r = Runner(monkeypatch, {"lsjson": ["[]", json.dumps([{"Name": "a.mp4", "Size": 5}])]})
    assert destination.store_local(f, "a.mp4") is True
    assert any("rclone rcat" in c for c in r.cmds)
    # a retry of an upload that already finished is accepted, a different file under that name is not
    r = rc(monkeypatch, [{"Name": "a.mp4", "Size": 5}])
    assert destination.store_local(f, "a.mp4") is True and not any("rcat" in c for c in r.cmds)
    r = rc(monkeypatch, [{"Name": "a.mp4", "Size": 9}])
    assert destination.store_local(f, "a.mp4") is False and not any("rcat" in c for c in r.cmds)


def test_rclone_remote_with_unsafe_characters_is_refused(monkeypatch):
    setenv(monkeypatch, RECORDING_DESTINATION="rclone", RCLONE_REMOTE="x; rm -rf /")
    Runner(monkeypatch)
    ok, why = destination.check()
    assert ok is False and "RCLONE_REMOTE" in why
    assert destination.store_remote("/h/a.mp4", "a.mp4") is False


# --- check ---------------------------------------------------------------------------------

def test_check_names_what_is_missing(monkeypatch):
    setenv(monkeypatch, RECORDING_DESTINATION="bogus")
    ok, why = destination.check()
    assert ok is False and "RECORDING_DESTINATION" in why
    setenv(monkeypatch, RECORDING_DESTINATION="nas")
    assert destination.check()[0] is False
    setenv(monkeypatch, RECORDING_DESTINATION="rclone")
    assert destination.check() == (False, "RCLONE_REMOTE ناقص في .env")
    setenv(monkeypatch, RECORDING_DESTINATION="rclone", RCLONE_REMOTE="gd:C")
    Runner(monkeypatch, {"command -v rclone": helper.HelperError("none")})
    ok, why = destination.check()
    assert ok is False and "rclone" in why
    setenv(monkeypatch, RECORDING_DESTINATION="local")
    Runner(monkeypatch)
    assert destination.check()[0] is True


# --- privacy -------------------------------------------------------------------------------

def test_nothing_secret_is_logged(monkeypatch, caplog):
    setenv(monkeypatch, RECORDING_DESTINATION="rclone", RCLONE_REMOTE="gd:Courses")
    Runner(monkeypatch, {"copyto": helper.HelperError("https://secret.example/zoom?pwd=abc")})
    with caplog.at_level(logging.DEBUG):
        destination.store_remote("/h/a.mp4", "a.mp4")
    assert "secret.example" not in caplog.text and "pwd=" not in caplog.text
