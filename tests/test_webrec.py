"""HelpServer finalize (user's rule 2026-12-09): the clip is joined, checked and archived ON HelpServer;
nothing is written under the VPS's recordings folder, and an existing NAS name is never overwritten."""

from pathlib import Path

from course_recorder import helper, quality, webrec


def rec(monkeypatch, tmp_path, names=None, ok=True, archived=True, segments=("/h/web1-1/part-1-000.mkv",)):
    calls = {"join": [], "archive": [], "delete": [], "check": []}
    monkeypatch.setattr(webrec.cfg, "RECORDINGS_DIR", tmp_path)
    monkeypatch.setattr(helper, "stop", lambda rid: None)
    monkeypatch.setattr(helper, "parts", lambda rid: list(segments))
    monkeypatch.setattr(helper, "nas_names", lambda folder: names or {})
    monkeypatch.setattr(helper, "join_remote", lambda segs, out: calls["join"].append((list(segs), out)))
    monkeypatch.setattr(helper, "archive_remote", lambda path, name: calls["archive"].append((path, name)) or archived)
    monkeypatch.setattr(helper, "delete", lambda rid: calls["delete"].append(rid))

    def check(path, expected_s, lead_s=0.0, run=None):
        calls["check"].append((str(path), run))
        return {"ok": ok, "problems": [] if ok else ["x"], "measures": {"duration_s": 100.0}}
    monkeypatch.setattr(quality, "check", check)
    r = webrec.ServerRec(join=None)
    seq = type("S", (), {"id": "s1"})()
    clip = type("C", (), {"order": 1})()
    return r.stop_clip(seq, clip, "برنامج/درس", 100, 0.0), calls


def test_clip_is_checked_and_archived_on_helpserver_and_nothing_lands_on_the_vps(monkeypatch, tmp_path):
    fin, calls = rec(monkeypatch, tmp_path)
    res = fin()
    assert res["file"] == "برنامج/درس.mp4" and res["archived"] is True
    assert calls["join"] == [(["/h/web1-1/part-1-000.mkv"], "/h/web1-1/final.mp4")]
    assert calls["check"] == [("/h/web1-1/final.mp4", helper.exec_args)]  # the check runs over there
    assert calls["archive"] == [("/h/web1-1/final.mp4", "برنامج/درس.mp4")]
    assert calls["delete"] == ["webs1-1"]
    assert list(tmp_path.iterdir()) == []  # no copy on the VPS


def test_an_existing_nas_name_is_never_overwritten(monkeypatch, tmp_path):
    fin, calls = rec(monkeypatch, tmp_path, names={"درس.mp4": 5, "درس_2.mp4": 5})
    assert fin()["file"] == "برنامج/درس_3.mp4"
    assert calls["archive"][0][1] == "برنامج/درس_3.mp4"


def test_a_failed_check_keeps_the_files_on_helpserver_for_a_look(monkeypatch, tmp_path):
    fin, calls = rec(monkeypatch, tmp_path, ok=False)
    res = fin()
    assert res["quality"]["ok"] is False and calls["delete"] == [] and calls["archive"]


def test_a_failed_archive_keeps_the_files_on_helpserver(monkeypatch, tmp_path):
    fin, calls = rec(monkeypatch, tmp_path, archived=False)
    assert fin()["archived"] is False and calls["delete"] == []


def test_several_pieces_are_joined_on_helpserver(monkeypatch, tmp_path):
    segs = ("/h/web1-1/part-1-000.mkv", "/h/web1-1/part-1-001.mkv")
    fin, calls = rec(monkeypatch, tmp_path, segments=segs)
    fin()
    assert calls["join"][0][0] == list(segs)


def test_quality_check_can_run_somewhere_else(tmp_path):
    seen = []

    def fake(args, timeout=3600):
        seen.append(args[0])
        class P: returncode, stdout, stderr = 1, "", ""
        return P()
    res = quality.check(Path("/remote/x.mp4"), 10, run=fake)
    assert seen == ["ffprobe"] and res["ok"] is False
